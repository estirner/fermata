# How Fermata was verified

Fermata's claim is behavioural: a debugger can stop any hart in the middle
of a real protocol conversation, and the conversation survives. So every
check below compares the chip with something outside it, and wherever
possible the judge is software we did not write: Linux's own drivers, the
network stack, sigrok's protocol decoders, OpenOCD, gdb, `llvm-mc`, a
published CRC catalogue. Where a judge had to be ours, a different AI model
wrote it from the spec alone, without seeing the RTL. Every disagreement is
in `docs/ledger.md` with who was wrong.

Status, December 2026: everything here runs on the RTL. The full design is
laid out in 8x4 tiles with no design-rule or circuit errors and meets timing at
every corner, and section 7 lists what runs on its netlist.

## 1. The checks at a glance

| Check | Judge | What it covers | Result | Run it |
|---|---|---|---|---|
| Act 1, USB | Linux usbcore, usbhid, hidraw (virtme-ng VM, USB/IP) | a USB HID device in firmware; a 5 s debugger halt; a wire breakpoint | enumerates, reports in sequence, no failed URB across the halt | `sim/live_chip.py [--trigger]`, `sim/run.py hid` |
| Act 1, Ethernet | Linux's network stack, `ping` (TAP in a user namespace) | 10BASE-T in firmware: ARP, ICMP; isolation of the two harts | 5 of 5 replies; each hart halted without disturbing the other | `sim/live_eth.sh`, `sim/run.py act1` |
| Act 2, I2C | Linux i2c-tiny-usb, lm75, lm-sensors | three harts: a USB-I2C adapter, an I2C master, an LM75 on the chip's own pins | 25.5 C read; a breakpoint holds SCL, the edit returns +42.0 C inside the driver's 2 s | `sim/live_act2.py`, `sim/run.py act2` |
| Galleries 1 and 2 | sigrok's uart, spi + spiflash, can, rgb_led_ws281x, dali, dmx512, ir_nec, onewire decoders | eight protocols the chip was not designed for, as firmware | all eight decode; a polite halt mid-CAN-frame leaves the frame whole, a forced one cuts it | `sim/run.py gallery`, `gallery2` |
| Flexibility trial | sigrok's decoders for 82 protocols in an order that a public random value set, and for JTAG, SWD and PS/2 | each protocol sends a random payload, does it again through six halts in mid-transfer, and fails with one bit flipped | 85 of 85 (section 3a) | `flex/run.py` |
| Gallery 3 | the real `flashrom` program; sigrok's spi, spiflash and i2s decoders | the chip as a SPI flash, as a 15 MHz SPI master and as an I2S source, at the same time | flashrom identifies, reads, erases, writes and verifies the chip while a debugger halts it on the erase command | `sim/run.py gallery3` |
| Real lines | the limits in USB 2.0 and IEEE 802.3 | line crossovers, edge jitter, clock offset, short and long end-of-packet | USB: every packet at every limit; Ethernet: every frame up to 12 ns of jitter, 18 of 20 at the standard's 13.5 ns | `sim/run.py phy` |
| Netlist equals RTL | Yosys, ABC | all 4,124 flip-flops, every SRAM pin and output | proven (section 5b) | `formal/gate/run.sh` |
| Act 3, halt map | the harness's USB host model | a halt request at every bit of a USB transaction (181 offsets) | every transaction intact | `sim/run.py haltmap` |
| Architecture tests | riscv-arch-test (ACT4), expected values from Sail | RV32E base and Zca: every instruction the core implements | 64 of 64 on the RTL | `sim/arch_run.py` |
| Blind suites | a second model's tests and reference model, from the specs | `fermata_rvc`, `fermata_crc`, `fermata_lane`, `fermata_pins` | 46 of 46 against the RTL, after the settlements in section 4 | `blind/run.sh src` |
| Proofs | SymbiYosys, Yosys SAT | parked lanes, the halt bound, the safepoint logic, the pipeline splits, isolation between harts, the later lane and core changes | all hold (section 5) | `formal/*/run.sh` |
| Gate level | IHP's cell models in Icarus | the final netlist: debug access, JTAG load, safepoints and triggers, acts 1 and 2, the gallery | pass (section 7) | `sim/run.py <target> --gl` |
| RTL unit tests | the harness's USB host model, Manchester decoder, SPI peers | the lane's codings, replies, stuffing, clocked modes; safepoints and triggers | pass | `sim/run.py lane`, `sync`, `safept` |
| Mutants | the line and clock tests | twelve planted bugs in the lane | 12 of 12 caught | `sim/mutants.py` |

`sim/all.sh` runs every RTL suite in about two and a half minutes, and
`test/` holds one short test that runs the same on the RTL and the netlist.

## 2. Linux as the judge

The harness wraps the Verilator simulation in the interfaces a real host
uses, so the kernel cannot tell it from hardware except by speed:

- **USB** through USB/IP: `harness/usbip_server.py` turns URBs into bus
  transactions of a cocotb host model (NRZI, stuffing, CRC, keep-alive,
  reset), and `vhci_hcd` in a virtme-ng VM attaches the device. usbcore
  enumerates it, usbhid binds, and `/dev/hidraw0` delivers reports. The VM
  runs as root inside itself, so the host needs no privileges beyond the
  `usbip attach` sudo rule.
- **Ethernet** through a TAP device in an unprivileged user and network
  namespace (`unshare -Urn`): Manchester frames from the chip's pins are
  decoded into tap0, and the kernel's replies are encoded back onto the
  receive pin. `ping` is the judge.
- **I2C** through the same USB path: the chip is an i2c-tiny-usb adapter
  (1c40:0534); the mainline driver, `lm75` and `sensors` read a temperature
  sensor played by another hart on the chip's own open-drain pins.

The debugger is real too: OpenOCD over remote_bitbang into the simulated
JTAG port, with Hazard3's debug module treating each hart as a RISC-V hart.
Halts, wire breakpoints and register edits go through OpenOCD's Tcl port or
gdb (`fw/host/fermata_gdb.py`).

What this proves: the protocol behaviour that Linux checks (timeouts, data
toggles, NAK handling, CRCs, ARP and ICMP framing, i2c-tiny-usb's request
sequence) holds while a hart is stopped. The limit is speed: the simulation
runs about five times slower than silicon, so usbcore's 5 s and
i2c-tiny-usb's 2 s limits are tighter here than on the chip; act 2's edit
fits (1.5 s, five runs of five) with a scripted debugger. Every session here,
and the demo board's bridge, last ran on 2026-12-23 on the final RTL.

## 3. Protocol decoders as judges: the gallery

The FAQ weighs flexibility most: can the chip be reprogrammed for protocols
it was not designed for? `fw/gallery` and `fw/gallery2` run eight, four on
each image, one per hart, and `sim/gallery_judge.py` hands the simulated wire
(tb_chip's pad log, as VCD) to sigrok's decoders:

| Protocol | How the chip does it | Judge and result |
|---|---|---|
| UART 115200 8N1 | lane 0: NRZ, a one-bit start pattern sampled mid-bit, 8-bit units; echoes a line in capitals | `uart`: "hello, fermata" in, "HELLO, FERMATA" out, no framing errors |
| SPI master, mode 0, 1 MHz | three firmware pins, deadlines from `pe.wait`; CS is the hart's safepoint condition | `spi` + `spiflash`: 34 JEDEC ID reads, manufacturer 0xEF, type 0x40, device 0x18, from a flash model in the bench |
| CAN 2.0A, 500 kbit/s | lane 1: NRZ, any-level stuffing after 5, MSB first, CRC-15 by `pe.crc`, open drain; a bench node acknowledges | `can`: 21 frames, every one with ID 0x123 and consecutive sequence numbers; the judge recomputes each CRC-15 from sigrok's fields |
| WS2812 LEDs | a hand-scheduled loop timed to the clock (`ws_send`): 0.40/0.73 us highs in a 1.33 us bit | `rgb_led_ws281x`: 40 frames of red, green, blue rotating, every colour exact |
| DALI forward frames | lane 0: Manchester at 1200 bit/s, MSB first, idle high (`fw/gallery2`) | `dali`: broadcast direct arc power at 128, 254, 0, in turn |
| DMX512 | lane 1: NRZ at 250 kbit/s, a 96 us break, a 12 us mark after break, 512 slots of 8N2 | `dmx512`: 3 universes, start code 0, the 16 set channels in sequence, no invalid bits |
| IR remote, NEC | a pin timed by `pe.wait` deadlines (9 ms leader, 562.5 us units) | `ir_nec`: address 0x00, command 0x45, both complements |
| 1-Wire master | an open-drain pin; reset, READ ROM, 64 bits; CRC-8 by `pe.crc` | `onewire_link` + `onewire_network`: 11 reads of ROM 0x720201efbeadde28 from the bench's device, no timing warnings; the firmware's own CRC check agrees |

The halt experiments on the same wire, asserted from the wire log's own
halt-request and halted signals (`halts()` in `sim/gallery_judge.py`): a
debugger halt request that reached the hart 18.4 us before the end of the
chip's CAN transmission took effect 50 ns (3 clocks) after it (lane 1 belongs
to the hart, and a transmitting lane is not at a safepoint); the rest of the
frame (the delimiters, the receiver's ACK, EOF) is recessive and ran on
unchanged, and sigrok decodes the frame whole. The same request with the
bound set to 64 clocks is forced: the hart halted 350 ns later, 84 us before
its frame would have ended, MSAFE.FORCED is set, the lane's FIFO runs dry,
and the frame's CRC-15 fails in sigrok's reading and in the bench node's. A
request that reached the SPI hart while chip select was low took effect 50 ns
after it rose. This is the difference safepoints make, measured by a decoder
that knows nothing about Fermata.

### The chip as a flash chip, under the real flashrom

`fw/gallery3` turns hart 0 and lane 0 into a 64 KB SPI flash chip, a
GigaDevice GD25Q512. The chip has 2 KB of data memory, so the factory
content is a formula, an erased sector is one bit, and one programmed page
is stored: enough for a host that changes one page. The judge is `flashrom`, the program people use to
write BIOS chips. It speaks the serprog protocol to a small server in the
bench, which plays every SPI operation on the chip's pins. In one test
flashrom

1. finds the chip by its JEDEC ID and reads a 4 KB sector,
2. writes an image that differs in one page, which takes a sector erase, a
   page program and a verify.

During the write a wire breakpoint stops hart 0 on the erase command. The
hart stands still for 16 ms, and the lane answers all six status reads that
flashrom sends in that time with "busy", as a flash that is erasing would.
Then the debugger resumes the hart, flashrom finishes and verifies the
image. flashrom cannot tell that its chip was in a debugger.

Meanwhile hart 1 drives lane 1 as a 15 MHz SPI master (36 reads and
programs on a flash model in the bench, all correct) and plays an I2S tone
(381 of 381 words decode), and its 5.5 ms cycle stays constant within 1 ns
through hart 0's halt. sigrok decodes both buses.

sigrok also found a bug here that flashrom had accepted: every second JEDEC
ID read was garbled, because the firmware rearmed its reply while the last
one was still going out.

The gallery also found a real bug: its 9-byte `.rodata` left crt0's
`bss_ready` word misaligned, so every hart faulted at boot. The shared
linker script now word-aligns `.data` and `.bss`.

## 3a. Protocols drawn at random

The galleries show protocols we chose. `flex/` lets chance choose: the rules,
the pool (82 decoders of sigrok's catalogue) and the checksums of the frozen
chip were public before the random value that ordered the pool and set the
payloads. The first 24 were the trial; all 82 are done, and all pass.
`flex/README.md` has the rules and what each judge could not see,
`flex/RESULTS.md` the table.

Three runs guard against three ways to fool oneself. The **pauses** run shows
that a clean decode is not luck of timing: six halts land inside a unit, none
may be forced, and another hart's square wave may not move by one clock. The
**wrong** run shows that the judge would notice: one payload bit flipped must
be refused. And because a decoder accepts a clock that is too fast, every
clock was measured on the recorded waveforms. That audit found two protocols
that had passed while breaking their limits for a moment (an SD host at 1 MHz
where 400 kHz is allowed, a converter's clock at 1.1 MHz instead of 1). Both
are corrected, and the runner now enforces the limits.

## 3b. Real lines, not perfect ones

Every test above drives perfect edges, and a cable does not. In December
the lane met the worst line that the standards allow (`sim/test_phy.py`),
and the hardened version of November failed: it took any moment when both
USB lines were low for longer than 33 ns as the end of a packet, where USB
2.0 allows 210 ns at every crossover, and it lost 10BASE-T frames from 4 ns
of jitter. On a real cable the chip would have been unreliable, although
every simulation, proof and decoder had passed. Lane 1.5 fixes both, and
with the new fields at 0 it is proven to be the old lane
(`formal/lane15`).

| Condition | The standard | Result |
|---|---|---|
| USB: both lines low, or both high, at a crossover | up to 210 ns | 0 failures in 80 transactions at each of 7 points |
| USB: with 75 ns of jitter, the clock off by 1.5 percent, an end of packet of 670 to 1,500 ns, a last bit stretched by 300 ns | all allowed together | 0 failures in 80 at each of 8 points; replies after 3.3 to 4.5 bit times (2 to 6.5 allowed) |
| 10BASE-T: every edge moved at random, the clock off by 100 ppm | up to 13.5 ns | every frame up to 12 ns; 18 of 20 at 13.5 ns |

The last row is a limit of the chip: it samples every 16.7 ns, and at
13.5 ns of jitter the usable part of a bit is 23 ns wide.

Eleven planted bugs in the new logic are all caught by these tests
(`sim/mutants.py`). One of them is the bug the blind suite found first
(section 4); the test that catches it was written afterwards.

## 4. Blind verification by a second model

For each block, the design agent writes the spec in
`docs/blocks/`, then the RTL. A second agent running another vendor's
model gets only the spec and the port list, in a
separate repository with no RTL (here, `blind/`). It writes its own
reference model and a self-checking suite, and makes the suite pass on its
model. Then the frozen suite runs against the RTL, and every failure is
settled against the spec. Its transcripts are searched afterwards for any
read of the design repository: each names a forbidden path only where it
read its own rules.

| Block | Checks | First run against the RTL | Settled | Now |
|---|---|---|---|---|
| `fermata_rvc`, `fermata_crc` | 8; all 65,536 halfwords, `llvm-mc` on all 49,152 compressed encodings, five catalogue CRCs | 8 of 8 | none needed; Yosys also proves model and RTL equal for every input | 8 of 8 |
| `fermata_lane` | 16: the bus, coding and stuffing, USB IN/SETUP/OUT/reset, 10BASE-T with CRC-32 and link pulses, CAN-like and UART-like settings, a scheduled start, FULL = 0 | 11 of 22 (with its sub-checks) | 2 RTL bugs (a flush also started a packet; TEND a clock early), 1 timing the RTL adopted, 2 spec gaps | 16 of 16 |
| `fermata_lane` 1.5 and 1.6 (December: pairs, averaged edges, clock line, chip select) | 10 more | 41 of 46, every block | 1 RTL bug (the action table asked again at a chip select's second byte; the first repair missed a case, which our own `target_reword` now holds), 3 gaps in the spec, 1 error in the suite | 26 of 26 |
| `fermata_pins` | 12: sources, open drain over four harts, a two-hart I2C exchange, every park rule, safepoint conditions, events, latencies, reserved codes, chip-select routing | 9 of 10 | 1 RTL change (hold-low latency), 2 spec ambiguities, 1 RTL change from the agent's notes (reserved codes) | 12 of 12 |

Limit: one agent wrote both the spec and the RTL, so a misreading shared by
both passes. External oracles guard where they exist (`llvm-mc`, the CRC
catalogue, USB 2.0 and IEEE 802.3 encoders written by the second agent).

## 5. Proofs

| Proof | Claim | Method | Result |
|---|---|---|---|
| Proof 2, `formal/lane` | a lane parked from a safepoint, with no bus writes, starts only prepared reply words (a NAK, an ACK) and pushes nothing to its RX FIFO, whatever arrives on the wire | SymbiYosys, abc pdr, unbounded; both lane builds | holds; covers show the window opens and a reply starts inside it (step 8). Its first counterexample was a real gap: a start scheduled by a TXGO cycle left `at_safe` high. Fixed (lane spec 1.3) |
| Proof 1 (core part), `formal/halt` | a hart with a halt pending and its bound expired is halted within 8 clocks, whatever it runs and whatever its resources say | abc pdr, unbounded, with a cover | holds; the cover is reached at step 9 |
| Isolation, `formal/iso` | whatever the other harts run or the debugger does to them, a hart, its lanes and its pins do the same thing in every clock, unless something they share carries it over (below) | three proofs by induction over pairs of copies | proven for all time; six broken designs refused |
| `formal/sp` | the safepoint logic changes nothing unused: with every resource at a safepoint and no wire events, the core equals the one before it | miter, BMC | no difference in 28 cycles, harts running and halted |
| `formal/xw`, `formal/iow` | the execute/write-back split and moving I/O accesses to W change nothing observable | miters, BMC and k-induction (the I/O block, for all time) | no difference in 28 cycles; the I/O block proven for all time |
| `formal/lane15` | lane 1.5 with every new field at 0 is the lane before it | miter, k-induction; both lane builds | proven for all time |
| `formal/addr` | the jump-range check, moved from execute to write-back for speed, gives the old answer | k-induction, at the chip's address widths and at the architecture tests' | proven for all time |
| SAT checks | the carry-select address and `fermata_region` equal plain addition | Yosys `sat -prove` | equal for every input |

**One conversation stops, the others do not.** This is the chip's main
claim, so it is proven as well as tested. Take two copies of the design and
one hart. The hart gets the same instructions, data and wires in both, while
the other three run different programs, are halted, stepped or reset, or have
their registers and the memory rewritten. Then, for all time, the hart does
the same thing in both copies in every clock:

- in the core, every fetch, register access, load, store and I/O access
  (`iso.sv`);
- in the lanes it owns, every register and output, apart from the two that
  hold the last value read (`lane_iso.v`);
- at the pads, every pin it owns (`pins.sv`).

The proof is about hardware that harts do not mean to share. What they do
share can carry one hart's halt to another, and is assumed away in the
benches:

- memory that another hart writes;
- the events, triggers and registers of a lane or pin that the hart does not
  own: a hart that waits for another hart's lane notices when that hart stops;
- an open-drain wire that two harts pull, as on an I2C bus;
- the ownership, input-select and event-slot registers, and the hart's own
  lane and pin settings. Nothing in the hardware stops another hart from
  writing them, so the firmware must leave them alone;
- the debugger running instructions on the hart itself, and a reset of the
  whole system.

The proofs take half a minute with their checks. Covers show that the cases
happen. Six designs with a planted fault are refused, among them a halt that
stops every hart, as most debuggers do: five with a run from reset that
breaks the claim, one (a receive FIFO that another hart's read can pop) at
the induction step only.

Proof 1's other half holds by construction and by test: a polite halt
needs `res_safe`, the AND of the owner's lanes' `at_safe` and its pins'
conditions, and otherwise waits for the bound and is marked forced
(`sim/run.py safept`, the gallery's CAN and SPI halts).

## 5b. The netlist is the RTL

`formal/gate/gate_eq.py` proves that the laid-out netlist computes what the
Verilog says, in about 20 seconds. It cuts both designs at every flip-flop
and SRAM pin, ties each of the netlist's 4,124 flip-flops to its RTL
register, and lets ABC prove that the logic between them is the same: the
input, clock and reset of every flip-flop, every SRAM input and every chip
output, 13,246 functions. By induction the two then never differ.

- The ties come from names, and ABC judges them: a wrong tie shows up as a
  difference. Yosys keeps an RTL name on 4,043 of the flip-flops and stores
  the registers that reset to 1 inverted; the JTAG state is re-encoded from
  4 bits to 16.
- The proof needed one fact that the RTL leaves implicit. Lane 0's transmit
  FIFO has 6 entries and 3-bit pointers, so entry 6 is undefined in Verilog
  and synthesis picked a value. The proof carries "the pointers stay below
  6" along in the same induction.
- Anyone can repeat it: without arguments `formal/gate/run.sh` takes the
  netlist in `gds/`, and GitHub runs it with six of the other proofs on every
  push (`.github/workflows/formal.yaml`).
- The check is checked: `formal/gate/run.sh` also changes one gate at a time
  in copies of the netlist, and each copy is refused, with the name of the
  flip-flop that differs.
- It replaces EQY, whose bounded proofs came back "unknown" after five
  minutes per partition.

What it trusts: Yosys's reading of the Verilog and the cell functions in
the foundry's Liberty file. Gate-level simulation covers the second point
with the foundry's Verilog models.

## 6. The halt map

One interrupt IN transaction, repeated 181 times with the debugger's halt
request landing one bit later each time (`sim/run.py haltmap`,
`docs/haltmap.html`): every transaction completed intact. A request during
the transaction waited for its end (up to 5,868 clocks); one before it
landed first, and the parked lane NAKed the token by itself.

![The wait from the halt request to the halt, for 181 requests one bit apart: it falls steadily from 5,868 clocks to 0 across the transaction, and is 0 before and after it.](haltmap.svg)

## 6b. The RISC-V architecture tests

The official architectural certification tests (riscv-arch-test, ACT4),
configured for Fermata by the second agent from `docs/isa.md` alone, with
every expected value computed by Sail, the RISC-V golden model, and compiled
into the test. 64 tests (38 of the 39 RV32E base tests, all 26 Zca tests)
pass on the RTL: hart 0 halts on each ELF's own pass `ebreak` with 1 at the
result word. They need up to 49 KB of code and 36 KB of data, so the bench
(`sim/tb_arch.v`) builds the core with 64 KB SRAMs through two address-width
parameters; Yosys proves the core at the chip's widths equal to the core
before the parameters. A planted bug that makes `sltu` signed fails two
tests at once; one that breaks `sltu` for a single low byte passes them, so
these tests prove the instruction set's corner cases, not every value.

## 7. Gate level

The final netlist (`gds/tt_um_estirner_fermata.v`) runs in Icarus with
IHP's standard-cell models and zero delays (`sim/run.py <target> --gl`; the
chip boots with every hart halted, as built, and the tests resume or load it
over JTAG):

| Test | On the netlist |
|---|---|
| `spike_gl`: the JTAG transport (IDCODE, DTMCS, DMI) and debug resume | pass |
| `spike_gl` with `SPIKE_LOAD=1`: empty SRAMs, the firmware loaded through the program buffer (36 words in 1.18 ms of chip time), then all four harts count | pass |
| the safepoint tests: a polite halt held off by lane 1 until its gap, a safe step, a forced halt while streaming (MSAFE.FORCED), firmware mode halting at `pe.safe`, an execute trigger and a `tmexttrigger` wire breakpoint | pass (101 min wall) |
| act 1: USB HID enumeration and reports over the host model, ARP and ping over 10BASE-T; the USB hart halted (the lane NAKs, ping still answered) and the Ethernet hart halted (its ping dropped, USB still delivered, ping answered after resume) | pass (68 min wall) |
| act 1's Ethernet port with its input low, high, toggling, or high whenever there is no frame while reset ends | pass (15 min wall) |
| act 2: i2c-tiny-usb enumeration and requests over the USB host model, the I2C master and the LM75 on the chip's own pins (25.5 degrees), a breakpoint that holds SCL low, the edited 42.0 degrees read back | pass (109 min wall, four runs at once) |
| the gallery: sigrok decodes UART, SPI (34 JEDEC reads), CAN (21 frames, the one cut by the forced halt the only bad one) and WS2812 (39 frames) from the netlist's pads; the polite, forced and SPI halts behave as on the RTL through JTAG | pass (50 min wall; the halt-timing judge reads signals the flat netlist does not have, so it runs on the RTL only) |

Four harness problems showed only here, none in the chip. Icarus starts the
SRAM models at X (unknown), so a register the firmware never wrote scanned out
as X (the JTAG player now counts an unknown bit as 0). An undriven testbench
input is Z (floating) in Icarus and 0 in Verilator. The wire log saw the JTAG
pins undriven at time 0. And on the final netlist act 1 failed at first: USB
enumerated, but the Ethernet hart never answered. With the same test and
simulator the RTL passed, so the flip-flops of both were recorded and compared
clock by clock (2,774 of the 4,124; Icarus does not record register arrays).
The first difference was one unknown bit in lane 1's receive phase counter,
five clocks after the test released reset with the Ethernet input still
floating. An edge on that input was then unknown, and with it the choice
"restart the counter or let it run". The RTL's `?:` still gives a known
result, because at that moment both choices are 0; the mapped gates give
unknown. From there it spread to the counter of quiet bit times, which decides
whether the next edge may restart the phase, so it never cleared. A real pin
is 0 or 1, and then the two designs are equal (section 5b).

Nothing had tested that pin at 1 while reset ends, so `rx_pin_at_reset` now
does: low, high, a 5 MHz square wave until 20 us after reset, and high whenever
there is no frame. The port answers three ARP requests out of three each time,
on the RTL and on the netlist. The chip bench now drives the pin from the
start and stops if any of the chip's inputs floats when reset ends.

## 8. What is not verified (yet)

- Gate level: the second and third galleries (83 and 201 ms of chip time,
  about 9 and 20 hours in Icarus) and the live sessions were not run on the
  netlist; for what they use, the proof that the netlist is the RTL (section
  5b) stands alone. Timing is covered by static analysis, not by
  delay-annotated simulation.
- The layout's remaining warnings: at the slow corner 7 SRAM inputs see
  slower edges, and three SRAM outputs more wire, than the SRAMs' timing tables
  cover (`docs/layout.md`).
- 10BASE-T reception between 12 and 13.5 ns of jitter loses some frames
  (section 3b).
- Hardware: nothing here has met silicon, and the FPGA build (`fpga/`) has not
  met a board; its timing is analysed, its top and its netlist simulated. The demo
  board's JTAG bridge is checked only against the simulation
  (`sim/bridge_check.py`).
- The architecture tests leave out `E-jal-00` (123 KB of code), the CSR and
  privileged suites (no trap handler, missing CSRs), and they check corner
  values rather than every value (section 6b).
- Bounded proofs stop at 28 cycles and leave out debugger resets, which the
  simulations cover.

## 9. Mistakes and the check that caught each

| Mistake | Caught by |
|---|---|
| a lane flush also started a packet; TEND latched a clock early | the blind lane suite |
| a scheduled lane start did not hold `at_safe` low | proof 2's counterexample |
| PARK 2 engaged a clock late | the blind pin suite |
| reserved pin codes claimed a safepoint (SAFE 3) or drove a lane (SRC 5-7) | the blind agent's notes |
| `.data` not word-aligned: every hart faulted with a 9-byte `.rodata` | the gallery |
| the USB firmware took split units as whole, and a stale zero-length status packet as data | act 2's simulation |
| the LM75 released SCL on resume before SDA held the first bit | act 2's simulation |
| act 2's debugger edit took 3.3 s, over i2c-tiny-usb's 2 s | the live session |
| shared loop variables gave Yosys 66 multiple-driver errors | the hardening flow's checks |
| the WS2812 loop missed its deadlines (compiled code too slow for a 1.25 us bit) | sigrok's decoder on the gallery's wire |
| a USB line crossover longer than 33 ns ended the packet (the standard allows 210), and 4 ns of jitter lost Ethernet frames | the line-level tests, after every other check had passed |
| the flash firmware rearmed its ID while the last one was going out: every second read garbled | sigrok's decoder; flashrom had accepted it |
| a flash chip's lane answered twice: with 8-bit words, the second byte of a chip select asked the action table again | the blind suite; `flashrom` and our own test had read no further than the first answer |
| the repair of that bug still asked twice when the firmware changed the word length after the command | rewriting the line to get a netlist that routes, then `target_reword` |
| the I2S word select changed one bit late, so every word was shifted | sigrok's i2s decoder |
| the debug port's clock had no timing constraint, so the layout gave it 1.26 ns of skew and 0.01 ns of hold margin | a review of the final layout's clock report |
| the test bench left the Ethernet input floating while reset ended; the RTL hid it | act 1 on the final netlist, then a flop-by-flop comparison with the RTL |
| `sim/run.py` returned success when a test had failed (the scripts that call it read the result line, so none was fooled) | reading the log of that act 1 run |
| the live Linux sessions had not been run since November, before the lane changed | the last review; they pass, after two races in their scripts were fixed (an old log read as new; the breakpoint armed while Linux was reading the sensor) |
| (none found) the instruction set against Sail's expected values | the architecture tests, 64 of 64 |
| routing signals on Metal1 gave a clean router report but 8,442 KLayout DRC errors and 3,417 LVS net differences | KLayout DRC and LVS in the full hardening run |
