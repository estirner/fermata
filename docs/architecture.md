# Fermata: a protocol chip you can pause while a real computer talks to it

Fermata is the chip; its mechanism is safepoints. This file says what the
chip is and why. `docs/blocks/` holds the exact behaviour of each block,
`docs/isa.md` the instruction set, `docs/verification.md` what was checked and
how, and `docs/layout.md` how the layout came to be. The design does not claim
to be first; it claims to do one thing better than anyone.

The idea has ancestors, credited before anything else. TI's C2000 peripherals
have long decided, per peripheral, what happens on the wire when a debugger
halts the CPU: an I2C master holds SCL low from its next low phase and a target
finishes its byte, serial ports finish the character or stop at once, and CAN
waits for a frame boundary or bus idle (TI SPRUHM8). Managed runtimes such as
HotSpot stop a thread only at a safepoint, where its state is consistent, which
gives the design its name. Section 5 lists the rest.

## 1. The idea

A halt from gdb runs every conversation of the halted thread to the next point
where its protocol allows a pause, and the conversation waits there. The wire
keeps doing what the protocol requires while nobody runs: a USB device answers
NAK to every poll, an I2C target holds the clock low, an Ethernet port keeps its
link pulses going. Linux sees a slow but polite device. gdb sees an ordinary
halted RISC-V hart. The other threads keep their exact timing, so a second
conversation on the same chip goes on as if nothing had happened.

Fixed peripherals get this for free because their protocol logic is hardware. A
protocol emulator has none: its protocols are firmware, and when firmware stops,
a bit-banged wire freezes mid-bit. Every halt we found in the contest field does
exactly that or releases the pins (shanebri's HALT "retains the outputs",
kdp1965's halted shard freezes its pins, TeslaCoilerOW and kaikino release every
output enable). Safepoints give firmware-defined wires what fixed silicon has,
for any protocol the firmware speaks, and they turn wire events into standard
RISC-V breakpoints.

### 1.1 Polite halts and exact halts

A hart stops for two kinds of reason, and the design treats them differently.

A **polite halt** comes from outside the instruction stream: the debugger's
halt request (OpenOCD sends one whenever gdb attaches, `examine` in
`riscv-013.c`), a wire trigger (section 1.4), or a step in safe-step mode. It
takes effect at the first instruction boundary where every resource the hart
owns agrees that it may stop:

| Source | Knows a safepoint by | Example |
|---|---|---|
| A lane | its own state: between units (a transaction, a frame) | the USB lane after the handshake |
| A pin | a level condition firmware set | SCL reads low |
| The firmware | executing `pe.safe`, a safepoint poll as in a managed runtime, or waiting in `pe.wait` | a bit-banged UART between characters |

A hart waiting in `pe.wait` counts as at a firmware safepoint, as a HotSpot
thread blocked in native code does. A hart that owns no lane and asks for no
condition halts at once. A bound (2 ms by default, set per hart) caps the
wait: when it expires the hart halts anyway, its lanes truncate the unit in
flight, and a custom CSR records the halt as forced. The bound covers a full
Ethernet frame (1.2 ms) and keeps every halt and step inside the 256
`dmstatus` polls with which OpenOCD waits for a hart (`riscv013_halt_go` and
`riscv013_step_or_resume_current_hart`, about 6 ms of chip time at TCK =
clk/15).

An **exact halt** belongs to an instruction: the `ebreak` that gdb plants for
a software breakpoint, an address trigger, and a step in the debug
specification's default mode, which executes one instruction. The hart stops
where the specification says, and each resource it owns parks at its own next
safepoint: a pin rule waits for its condition, and a lane finishes what
firmware has already queued. A lane whose unit needs more than was queued
truncates it, as a forced halt does. Software breakpoints therefore belong
where firmware is between units, and the halt map (`docs/verification.md` section 6) shows where
that is.

A halted hart cannot start a new lane transfer, so a lane at a boundary stays
there. A polite halt that meets a new transfer on the same instruction wins,
and `dpc` points to the instruction that would have started the transfer. A
lane leaves park at its next boundary after resume, and a pin returns to its
firmware value at the hart's next instruction.

### 1.2 Parking: firmware writes its absence in advance

Firmware gives each lane and pin a park rule before its hart uses it: what
the wire shows, and which duties it keeps, while the hart is not running. The
rules are data, built from five primitives, with nothing specific to one
protocol:

| Primitive | Does | Used for |
|---|---|---|
| hold | keep a pin at a level, from its next low phase or after a set delay | SCL stretch, an I2C master's SCL after its high phase, /CS held, RTS dropped, UART idle |
| release | stop driving | an SPI target's MISO |
| match and reply | check a unit's CRC5 or CRC16, compare its first 24 bits with a pattern and care mask, and let its type field pick the action: a prepared reply after it, a reply after the packet that follows it, or accept | NAK to an IN token, NAK after an OUT token's data |
| accept | store the packet that follows a matched unit when its CRC16 is good, and acknowledge it | a USB SETUP, which a device may not NAK (USB 2.0 section 8.4.6.4) |
| pulse | repeat a short waveform on a timer | 10BASE-T link pulses every 16 ms |

The reset values release everything, so a hart that never set a rule parks
its pins released.

### 1.3 What each protocol becomes

| Protocol and role | Safepoint | Parked wire and standing duties | Halt latency |
|---|---|---|---|
| USB low-speed device, lane | between transactions | NAK every IN token addressed to it with a good CRC5, and the data after every such OUT token; ACK a SETUP whose CRC16 is good, into a mailbox (a newer SETUP replaces it, as USB 2.0 section 8.5.3 requires); keep the D- pull-up; note a bus reset | one transaction, about 0.1 ms |
| I2C target, thread on pins | any SCL low phase | SCL held low (a clock stretch), SDA held | at most one SCL period (10 us at 100 kHz) |
| I2C master, thread on pins | SCL low | SCL held low | one SCL period; SMBus peers give up after 25 to 35 ms |
| 10BASE-T, half duplex, lane | between frames | link pulses every 16 ms; frames that arrive are dropped, which Ethernet allows | one frame, at most 1.2 ms |
| UART transmitter, thread | `pe.safe` between characters | line idle high; RTS dropped where flow control exists | one character |
| SPI master, thread | between bytes | SCK idle, /CS held | one byte |
| SPI target, thread | /CS high | MISO released | the master's frame, which may exceed the bound and force the halt |

The latency column is a polite halt's wait. The table also says where a halt
cannot be polite. A UART receiver without
flow control loses what arrives. An SPI target cannot slow its master, and
Linux's spi-nor driver polls a flash chip's busy bit only after program and
erase, so a read cannot be deferred (`DEFAULT_READY_WAIT_JIFFIES`, 40 s).
Host timeouts bound every pause from the outside: usbcore fails a control
transfer after 5 s and i2c-tiny-usb a request after 2 s, while an interrupt
IN endpoint waits forever.

### 1.4 Wire events as breakpoints

The lanes' matchers and a few pin-event comparators feed the RISC-V trigger
module's external inputs (Sdtrig `tmexttrigger`, type 7, up to 16 inputs; the
action "enter Debug Mode"). A trigger halts the hart at its next safepoint,
so "break when the host polls endpoint 1", "break on the next SETUP for a
string descriptor" and "break on an I2C START" are ordinary hardware
breakpoints that gdb sets. Steps follow the specification by default and
execute one instruction. A custom CSR switches a hart to safe steps, which run
to its next safepoint: one instruction when the hart is already at one,
otherwise to the end of the unit in flight.

### 1.5 One conversation stops, the others do not

Four harts share one pipeline in a fixed rotation, so a halted hart's slots go
to the debug module's injected instructions and to nobody else. A halt of hart
*h* changes no cycle of any pin or lane that *h* does not own, which
`formal/iso` proves for all time. The exceptions are what harts share. On an
I2C bus, a halted target's clock stretch makes the master on the same bus
wait, which is what the protocol says should happen; and a hart that waits for
another hart's lane notices when that hart stops. Isolation is also not
protection: nothing stops a hart, or a debugger, from overwriting memory or
settings that another hart uses. The harts also share one instruction SRAM, so
a software breakpoint stops every hart that runs through it: in the first live
test, gdb's `ebreak` for hart 0 halted harts 1-3 as faults. Hardware triggers
belong to one hart. The acts therefore give each hart its own code, and the
wire breakpoints are triggers.

## 2. What it shows

The README lists every demonstration with its judge and its command. Three of
them carry the idea:

- **A USB device stopped mid-conversation.** Linux reads reports from the chip
  through `/dev/hidraw0` and pings it at the same time. A wire breakpoint, "the
  next IN token for endpoint 1", halts the USB hart after that transaction.
  The lane NAKs every poll from then on, the ping goes on, the debugger edits
  the report and continues, and Linux prints the edited report.
- **A sensor edited while the kernel reads it.** The chip is an i2c-tiny-usb
  adapter, and another of its harts plays an LM75 temperature sensor on the
  same I2C pins. A breakpoint on the temperature read holds SCL low, the
  debugger changes the value, and `sensors` prints the new temperature.
- **A flash chip halted while it erases.** The real `flashrom` writes to the
  chip as to any SPI flash. A breakpoint halts the hart on the erase command,
  the lane answers every status read with "busy", and flashrom waits, then
  finishes and verifies.

The same debugger session works on silicon through the demo board's RP2350,
which runs `fw/host/jtag_bridge.py` as the JTAG adapter.

## 3. The machine

### 3.1 Four harts in one pipeline

The core is RV32EC with four hardware threads in a fixed rotation (F, D, X,
W; thread *t* fetches in the cycles where *c* mod 4 = *t*). Every instruction
takes four cycles, `pe.wait` holds until its event, and nothing else delays a
thread: no caches, stalls, interrupts or branch prediction. Firmware is plain C
built with clang.

The register file answers late in X (5.6 ns after the clock at the slow
corner), so X does only what the data SRAM needs in X: the load/store address,
and enables qualified by the faults that can stop a data access (illegal
encoding, misaligned address, halt request). W starts from registered
operands and makes every other decision: the ALU, branch compares, most of
`pe.crc`, faults, debug entry and the next PC. A thread fetches again one cycle
after its W, so the split costs no cycles.

The I/O bus has two halves. In X the core gives only a read address, and the
I/O block registers that address's data for W with no side effect. In W the
core gives the access itself, decided: address, read and write strobes, byte
enables and write data. A write, or a read that changes something (a FIFO
pop), happens only for an instruction that completes. When a W access and an
X read meet at one register in the same cycle, the read must see the W
access's effect (a written value, or the entry after a popped one), because
the W access belongs to the older instruction; with that rule every hart sees
I/O accesses in the same order as when they all happened in X. Every I/O
block must keep it.

| Instruction | Effect |
|---|---|
| `pe.wait rd, rs1, rs2` | hold until an event in the mask `rs1` fires or, unless `rs2` is `x0`, the cycle counter reaches `rs2` |
| `pe.crc rd, rs1, rs2` | 1, 2, 4 or 8 steps of a CRC of state `rs1` with polynomial `rs2`, either bit order |
| `pe.safe` | a safepoint poll: halts here if a halt is pending and every other source agrees |

### 3.2 Debug

Hazard3's debug module (Apache-2.0, the one inside the RP2350, debug
specification 0.13.2, pinned at commit 8af99293) treats the four threads as
four harts. Its interface fits the barrel as it is: per-hart halt request,
resume request, halted and running signals, and an injected instruction that
the halted hart executes in its own slots. Its abstract `data0` is one
register aliased to every hart as CSR 0xBFF, so the cores hold no copy. The
debugger writes memory through the module's two-word program buffer, which
the halted hart executes. A hart in Debug Mode may store to the instruction
range: the write waits in a one-entry buffer and goes to the instruction
SRAMs in that hart's own fetch slot, which it leaves unused while it runs
injected instructions. Firmware outside Debug Mode cannot store there. This
path is what gdb's `load` and its software breakpoints use. Each hart adds
`dpc`, `dcsr`, debug-mode entry and `dret`, and one trigger that is either an
address match (type 2) or `tmexttrigger` (type 7, eight inputs).

The JTAG transport is Hazard3's own. TCK clocks its registers, and a bridge
carries each debug access into the core clock. TCK has its own clock tree and
timing constraint (10 MHz, `src/fermata.sdc`), and the debug tests pass at that
speed; an access needs five Run-Test/Idle cycles. The cycle counter keeps running in Debug Mode
(`dcsr.stopcount` and `stoptime` read 0), because the other harts and the lanes'
TXAT and timestamps share it. The debug port also loads firmware, so the chip
needs no loader: every hart boots halted, and OpenOCD's `load_image` fills the
empty SRAMs. Faults
halt with `dcsr.cause` 7 and extcause 0, which current OpenOCD reports as a
critical error; the installed snapshot (0.12.0-01004, 2026-08-27) logs "Unknown
DCSR cause field" and carries on. OpenOCD's configuration declares one target
per hart. OpenOCD has no command for `tmexttrigger`, so a
gdb Python command writes `tselect` and `tdata1` through OpenOCD's CSR access.

### 3.3 The safepoint controller

Each hart has a pending-halt flag set by the debug module or a trigger, the
bound counter, a mode bit that makes it wait for `pe.safe` or `pe.wait`, and an
AND over the "at safepoint" signals of the lanes and pins it owns. Ownership is
a register per lane and per output pin. The controller raises the hart's halt at
the first instruction boundary where the AND holds or the bound expires, and it
hands every owned resource the "parked" signal until resume.

### 3.4 Lanes

Two lanes carry the bits a thread cannot handle one at a time. Each is a
serializer and a receiver: a 24-bit phase accumulator resynchronised on edges
(on every edge, or on their average for a jittery line), NRZ, NRZI or
Manchester, bit stuffing, start-pattern hunting, end detection, a 16-bit
timestamp, and TXAT to start a word on a set cycle. A lane can also run from
a clock pin, as an SPI target in any of the four modes, or drive one, as an
SPI or I2S master, in half or full duplex. To this it adds:

- a matcher (pattern and care mask over a unit's first 24 bits) with a
  16-entry action table indexed by the unit's type field, used by park rules
  and as a trigger input;
- CRC5 and CRC16 checkers on the received bits, so the lane can answer a
  packet without the thread;
- the park rules of section 1.2 and an "at safepoint" output;
- on lane 0, an 8-byte SETUP mailbox.

Lane 1 is built without the reply engine (the action table, the prepared
replies and the mailbox): Ethernet needs no automatic reply, and the cut
saves about 29,000 um2.

A lane is at a safepoint when it is neither receiving nor sending, owes no
reply and awaits none; the action table tells it when a matched unit makes it
owe one, and a configured window bounds how long it waits for the peer's.

Lane 0 serves low-speed USB on `uio[0-1]`. Lane 1 serves 10BASE-T in half
duplex: it receives from an external comparator on `ui[3]` and transmits on
`uo[0-1]`, which is also what a laptop's NIC chooses against a partner that
sends only link pulses. The lane reports a frame that arrives during a
transmission, which in half duplex is a collision, and firmware sends the jam
and retries after the standard backoff. A lane's inputs can be any of the 16
input pins, so the same two lanes also serve UART, CAN, DMX512, DALI, SPI
and I2S. I2C, 1-Wire and slower protocols run on threads through the pins.

### 3.5 Pins

A part is a thread or a lane, and several parts can share a pin. An
open-drain pin's pull-down is the OR of every part's request and every part
reads the same pad, so a master hart and a target hart hold an I2C
conversation on two pins inside the chip. Each output pin has an owner, a
park rule and an optional safepoint condition. The bidirectional `uio` pads
keep their input live while driving (`assign p2c = pad;` in the PDK model);
the `uo` pads have no input path. Every output leaves through a flip-flop,
because sign-off budgets 12.5 ns from a user output to the pad.

| Pin | Use |
|---|---|
| ui[0-2], uo[7] | JTAG TCK, TMS, TDI, TDO |
| ui[3] | 10BASE-T receive, from an external comparator |
| ui[4-7] | general inputs (an SPI target's SCK, MOSI and CS on ui[4-6]) |
| uo[0-1] | 10BASE-T TD+ and TD-, into a MagJack through 2 x 47 ohm and 470 ohm |
| uo[2-6] | general outputs (UART TX, SPI) |
| uio[0-1] | USB D+ and D- |
| uio[2] | 1.5 kohm pull-up on D-, driven high to attach |
| uio[3-4] | I2C SDA and SCL, shared by every part on the bus |
| uio[5-7] | general, with read-back |

### 3.6 Memories

| Memory | Macro | Holds |
|---|---|---|
| Instructions, 4 KB | 2 x RM_IHPSG13_1P_1024x16 (even and odd halfwords) | one image at a time, for example USB HID with ARP and ping, or the I2C adapter with its sensor |
| Data, 2 KB | RM_IHPSG13_1P_512x32 | descriptors, reports, four stacks, a 256-byte frame buffer, register maps |
| Registers | 2 x RM_IHPSG13_2P_64x32 | 4 harts x 16 registers, one macro per read port |

## 4. Verification

`docs/verification.md` is the write-up. The property under test is that a halt
changes when things happen on the wire, never what happens. The chip's tests
therefore compare a conversation with and without halts, and leave the verdict
to software written by other people: Linux's drivers, flashrom, sigrok,
OpenOCD. Proofs cover what tests cannot exhaust: that a parked lane starts
nothing but its prepared replies, that a pending halt takes effect within its
bound, and that the laid-out netlist is the Verilog.

That halting one hart changes no cycle of any pin or lane it does not own
follows from the fixed rotation; it is proven for all time (`formal/iso`), and
every test in `flex/` measures it on another hart's wire.

## 5. Prior art

**Outside the contest**

- TI's C2000 emulation suspend (TMS320F2837xD manual SPRUHM8): I2C's `FREE`
  bit (as master, "If SCL is low when the breakpoint occurs, the I2C module stops
  immediately and keeps driving SCL low ... If SCL is high, the I2C module
  waits until SCL becomes low and then stops"; as slave, it stops "when the
  current transmission/reception is complete"); SCI and SPI's FREE and SOFT
  ("Immediate stop on suspend", "Complete current receive/transmit sequence
  before stopping", "Free run"); DCAN, which waits for a frame boundary or bus
  idle before debug mode. This is the model, for fixed peripherals.
- STM32's DBGMCU freeze bits, which stop timers and SMBus timeouts during a
  halt while the fixed blocks carry on; Segger's Monitor Mode, which halts the
  application while high-priority interrupts keep a radio link alive.
- Cadence's SpeedBridge for Ethernet, which stops an emulated design and holds
  the real peer with PAUSE frames.
- Facedancer and its MAX3420, whose USB chip NAKs while the host script is not
  ready; V-USB's default NAK.
- US patent 6985980, which drains on-chip bus transactions before freezing the
  clock at a breakpoint.
- HotSpot's GC safepoints, for the concept and the name; RISC-V Sdtrig
  `tmexttrigger`, the standard input this design uses for wire breakpoints;
  XMOS and FlexPRET for threads whose timing others cannot disturb.

**Inside the contest**

- Cyan-28/ProtoEmul (hsyad) swaps a channel's image only at a SAFE boundary
  the program declares, holding its pins, with a watchdog. `pe.safe` is that
  idea used for the debugger.
- kdp1965's PRISM breaks on wire conditions inside its state machines; its
  halted shards freeze their pins.
- Escapement's `v1.4-line` branch has a real Linux kernel enumerating its
  instruction-set simulator over USB/IP since 2026-10-20, and its line unit
  drops late replies and relies on the protocol's retry. This design runs the
  RTL live but claims nothing for USB/IP.
- JessicaTemplet, dishishshawn and fjpolo hold SCL or NAK while firmware is
  busy, which is one park rule without a debugger.
- Chameleon (vignesh-nagarajan-vn/Chameleon-ASIC) relays an I2C bus under
  Linux; since 2026-12-23 a stock gdb, through a stub on the host, stops the
  bus at a watchpoint by stretching SCL on both sides, and edits the byte. Act
  2 here, published 2026-12-22, does that to a sensor that is itself firmware.
- matthiasgoergens' `second-layer/README.md` names "a legal pause point" for
  a peripheral with save states.

The claim is the whole of it, for firmware-defined wires: safepoints from
lanes, pins and firmware together; park rules as data; wire events as
standard RISC-V triggers; one hart halted while three keep exact time; and
every halt judged by Linux, sigrok and OpenOCD, written by other people.

## 6. Layout

The design is hardened in 8x4 tiles (1724.16 x 710.64 um) on sg13cmos5l with
Tiny Tapeout's own tools. It meets 60 MHz at every corner, with 0.79 ns to
spare at the slowest (1.08 V, 125 C), and passes the design-rule check, the
layout-against-circuit check and Tiny Tapeout's precheck. The five SRAM macros
take 28 percent of the die and decide the floorplan. `docs/layout.md` has the
numbers, the floorplans tried and what each one taught.

## 7. Known limits and risks

| Limit or risk | What it means |
|---|---|
| Half-duplex Ethernet, received through an external comparator | the chip has no analog input; a laptop's port accepts a half-duplex partner |
| 10BASE-T receive jitter | every frame arrives up to 12 ns of edge jitter; at the standard's limit of 13.5 ns some are lost |
| Exact halts inside a USB transmission | an `ebreak` in the transmit handler truncates the packet, as the RISC-V specification requires a breakpoint to stop at once; the host retries. Wire breakpoints do not have this problem |
| An SPI target cannot slow its master | a halt in the middle of a long read is forced after the bound; between commands it is polite |
| The SRAM macros | no cmos5l shuttle has carried them yet; if the register-file macro fails, the chip fails. The rotation never reads and writes one address in the same cycle, which the macro does not define |
| The demo board's RP2350 on D+ and D- | its GPIO25 and GPIO26 share the USB nets, and A2 silicon has erratum E9: keep those inputs disabled |

## 8. Bring-up: data IHP does not have yet

We found no published measurement of cmos5l silicon, and IHP-Open-PDK has an
open request for SRAM validation on cmos5l (issue #1185). The same debug port
and the demo board's RP2350 can produce what IHP lacks: a march test of all
five SRAM macros at speed with a clock sweep, their power-up contents, and the
pad delay from an output looped back to an input. The results go to
IHP-Open-PDK upstream.

## Sources

- Contest page: https://blog.janestreet.com/protocol-emulator-asic-competition/
- USB 2.0 specification, sections 8.4.6.4 (a function may not NAK a SETUP) and
  8.5.3 (a new SETUP aborts the control transfer in progress)
- TI TMS320F2837xD technical reference manual (SPRUHM8):
  https://www.ti.com/lit/ug/spruhm8i/spruhm8i.pdf
- Segger Monitor Mode: https://kb.segger.com/Monitor_Mode_Debugging
- Facedancer: https://github.com/greatscottgadgets/facedancer
- RISC-V Sdtrig v1.0: https://docs.riscv.org/reference/debug/v1.0/Sdtrig.html
- Hazard3: https://github.com/Wren6991/Hazard3 ; OpenOCD:
  https://github.com/openocd-org/openocd (`src/target/riscv/riscv-013.c`,
  `riscv.h`)
- riscv-tests debug suite: https://github.com/riscv-software-src/riscv-tests/tree/master/debug
- Linux: `drivers/usb/usbip/vhci_hcd.c`, `drivers/i2c/busses/i2c-tiny-usb.c`,
  `drivers/hwmon/lm75.c`, `drivers/mtd/spi-nor/core.c` at
  https://github.com/torvalds/linux
- Cyan-28/ProtoEmul: https://github.com/Cyan-28/ProtoEmul ; kdp1965 PRISM:
  https://github.com/kdp1965/ihp-um-janestreet-prism ; Escapement `v1.4-line`:
  https://github.com/parthDOOM/escapement/tree/v1.4-line
- IHP pad models and SRAM validation gap:
  https://github.com/IHP-GmbH/IHP-Open-PDK/tree/dev/ihp-sg13cmos5l/libs.ref/sg13cmos5l_io ,
  https://github.com/IHP-GmbH/IHP-Open-PDK/issues/1185
- RP2350 erratum E9: https://datasheets.raspberrypi.com/rp2350/rp2350-datasheet.pdf
