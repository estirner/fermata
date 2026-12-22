# Fermata: a protocol chip you can pause

> 22 December 2026: this is the final layout. Four long gate-level simulations
> of it (the safepoint tests, acts 1 and 2, the gallery) are still running; what
> `docs/verification.md` section 7 says about them was true of the layout before.

Fermata is a programmable I/O processor for Tiny Tapeout's IHP shuttle (8x4
tiles), an entry to Jane Street's protocol emulator ASIC competition. Its
protocols are firmware: four RISC-V hardware threads (harts) and two
programmable serial lanes speak USB, Ethernet, I2C or whatever the firmware
says. Its one idea: you can stop any hart in a debugger, in the middle of a
conversation with a real computer, and the conversation survives. The halt
waits for the protocol's next legal pause point (a *safepoint*), the wire
then keeps doing what the protocol requires (a USB device NAKs, an I2C
sensor stretches the clock), and the other harts keep their exact timing.
gdb sees an ordinary halted RISC-V hart; Linux sees a slow but polite device.

![A debugger halts the USB hart for 3.7 ms. The host's three polls in that time get a NAK, the reports resume with none lost, and the Ethernet hart answers every ping throughout. Close up: the halt was requested in the middle of a packet and took effect 31 us later, after the packet's ACK.](docs/pause.svg)

Fixed peripherals have had this for decades (TI's C2000 "emulation suspend");
a chip whose protocols are firmware did not, because when firmware stops, a
bit-banged wire freezes mid-bit. `docs/architecture.md` has the design, its
lineage and the reasons.

## What it does, checked by software we did not write

Every claim below runs in simulation with the chip's RTL (and the gate-level
netlist where noted), judged by software we did not write: the Linux
kernel's own drivers, and sigrok's protocol decoders reading the simulated
wire.

| Act | What happens | Judge | Run it |
|---|---|---|---|
| 1, USB | Hart 0 is a low-speed USB HID device in firmware. Linux enumerates it (`usbhid` binds, `/dev/hidraw0` appears) and reads its reports. OpenOCD halts hart 0 for 5 s: the lane NAKs every poll by itself, no URB fails, and the reports resume in sequence. A wire breakpoint (a RISC-V trigger on "the next IN token") stops the hart after the transaction; the debugger edits the report counter and continues. | Linux in a virtme-ng VM: usbcore, usbhid, hidraw | `sim/live_chip.py`, `sim/live_chip.py --trigger` |
| 1, Ethernet | Hart 1 is a 10BASE-T port in firmware (ARP, ICMP echo). The host's `ping 10.77.0.2` gets 5 of 5 replies through a TAP device. Halting the USB hart does not disturb ping; halting the Ethernet hart does not disturb USB. | Linux's network stack, in an unprivileged network namespace | `sim/live_eth.sh`, `sim/run.py act1` |
| 2, I2C | The chip becomes an i2c-tiny-usb adapter (hart 0); hart 1 is the I2C master and hart 2 an LM75 temperature sensor, on the chip's own two open-drain pins. Linux's mainline `i2c-tiny-usb` and `lm75` drivers read 25.5 degrees. A breakpoint on the sensor's register read holds SCL low (the master waits), the debugger writes 42.0 and continues in 1.4 s, inside the driver's 2 s limit, and `sensors` prints +42.0 C. | Linux in a VM: i2c-tiny-usb, lm75, lm-sensors | `sim/live_act2.py`, `sim/run.py act2` |
| Gallery | Four protocols the chip was not designed for, as firmware on one image: UART 115200 8N1 on lane 0 (echoes a line in capitals), a SPI master by hand on three pins (a flash chip's JEDEC ID), CAN 2.0A at 500 kbit/s on lane 1 (CAN's stuffing, CRC-15 by `pe.crc`, a bench node acknowledging), WS2812 LEDs timed by the barrel's exact clock. A debugger halt requested mid-CAN-frame waits for the end of the chip's transmission (3 clocks after its last bit), and one forced after 64 clocks cuts the frame (its CRC then fails); a halt with SPI's chip select low waits until it rises. The wire log's own halt signals prove the timing. | sigrok's decoders on the simulated wire: uart, spi + spiflash, can, rgb_led_ws281x | `sim/run.py gallery` |
| Gallery 2 | Four more: DALI forward frames (Manchester at 1200 bit/s, lane 0), DMX512 universes (250 kbit/s with break and mark after break, lane 1), an IR remote's NEC frame (pins), and a 1-Wire master that reads a DS18B20-style ROM from a device in the bench and checks its CRC-8 with `pe.crc`. | sigrok's dali, dmx512, ir_nec, onewire_link + onewire_network | `sim/run.py gallery2` |
| Gallery 3 | The chip is a SPI flash (hart 0), and the real `flashrom` finds it by its ID, reads it, erases, writes and verifies. A wire breakpoint halts the hart on the erase command for 16 ms: its lane answers every status read with "busy" by itself, flashrom waits as it would for any flash, and after the resume it finishes. Meanwhile hart 1 is a 15 MHz SPI master and an I2S source, and its timing does not move by a clock. | `flashrom` 1.8.0; sigrok's spi, spiflash and i2s | `sim/run.py gallery3` |
| 3, the halt map | One USB transaction, repeated 181 times with the halt request landing one bit later each time: every transaction completes intact, the halt waits for the transaction's end (up to 5,868 clocks) or lands before it starts (then the parked lane NAKs once). | The harness's USB host model | `sim/run.py haltmap` |

Loading needs nothing but the debug port: the chip boots with every hart
halted and empty memories, and OpenOCD (or `harness/dm_driver.py`) loads the
firmware through JTAG. On the demo board the RP2350 is the JTAG adapter
(`fw/host/jtag_bridge.py`, checked against the simulated chip by
`sim/bridge_check.py`).

## How it works

- **Four harts in one pipeline** (RV32EC, a fixed rotation, every
  instruction exactly 4 clocks at 60 MHz), with custom instructions
  `pe.wait` (sleep until an event or a cycle), `pe.crc` (up to 8 CRC steps)
  and `pe.safe` (a safepoint poll). Hazard3's RISC-V debug module treats
  each thread as a hart. `docs/isa.md`.
- **Two lanes**, programmable serializers: NRZ, NRZI or Manchester, bit
  stuffing (USB's ones or CAN's any-level), start-pattern hunting, three end
  rules, clocked transfers as master or target (SPI, I2S), two CRC checkers, and a matcher with a 16-entry action table that
  sends prepared replies without the hart, and different ones while its hart
  is halted (a NAK; an ACK into a SETUP mailbox). Lane 0 does low-speed USB;
  lane 1 does 10BASE-T and is built without the reply engine (Ethernet needs
  no automatic replies, and the cut saves about 29,000 um2). The gallery runs
  UART on lane 0 and CAN on lane 1; the blind suite also runs CAN-like and
  UART-like settings through the lane.
  `docs/blocks/lane.md`.
- **Pins**: every output has an owner, a source (a hart or a lane), a park
  rule (keep, hold, hold low from the next low phase, release) and a
  safepoint condition; open-drain pins pull low when any hart asks, so two
  harts hold an I2C conversation inside the chip. Six edge-event slots make
  pin events into `pe.wait` events and breakpoints. `docs/blocks/pins.md`.
- **Safepoints**: a debugger halt, a wire trigger or a safe step takes effect
  only when every lane and pin the hart owns is between units, or when its
  bound (2 ms by default) runs out, which marks the halt as forced. One
  trigger per hart: an execute address, or Sdtrig's `tmexttrigger` on wire
  events. `docs/blocks/safepoint.md`.

## How it was verified

- **Judges we did not write**: Linux's usbcore, usbhid and hidraw over
  USB/IP; i2c-tiny-usb, lm75 and `sensors`; the network stack and `ping`
  through TAP; `flashrom`; sigrok's uart, spi, spiflash, can and rgb_led_ws281x
  decoders (and dali, dmx512, ir_nec, onewire, i2s) on the galleries' wire
  logs; OpenOCD and gdb for every halt. The kernel runs in a
  virtme-ng VM (as root, so no host privileges) or an unprivileged network
  namespace.
- **Blind verification by a second AI agent**: for each block, another
  vendor's model writes tests and its own reference model from the block's
  spec alone, in a separate repository that holds no RTL (`blind/`); its
  frozen suite then runs against the RTL, and every disagreement is settled
  against the spec. `docs/ledger.md` records each round, including who was
  wrong: the lane's first run found two RTL bugs, a timing the RTL then
  adopted, and two gaps in the spec; the pins' found a latency the RTL then
  adopted, two ambiguous rules and three undefined codes; December's lane
  features had one more RTL bug, which `flashrom` and our own tests had both
  missed. 46 of 46 checks pass now.
- **The RISC-V architecture tests** (riscv-arch-test's ACT4, with Sail's
  expected values): 64 of 64 (38 RV32E base, 26 Zca) pass on the RTL
  (`sim/arch_run.py`).
- **Real lines**: USB receives every packet with the worst line crossover,
  jitter, clock offset and end of packet that USB 2.0 allows, all at once;
  10BASE-T receives every frame up to 12 ns of edge jitter (the standard's
  limit is 13.5 ns, where 18 of 20 arrive). `sim/run.py phy`.
- **The netlist is the RTL**: all 4,124 flip-flops, SRAM pins and outputs of
  the laid-out netlist are proven equal to the Verilog in 20 seconds
  (`formal/gate`), and copies with one gate changed are refused.
- **One stops, the others do not**: proven for all time (`formal/iso`).
  While the debugger halts, steps or resets the other harts, a hart, its
  lanes and its pins do the same thing in every clock. The condition is that
  the others leave its settings and memory alone and it does not wait for
  their lanes.
- **Proofs** (SymbiYosys): a parked lane starts nothing but its prepared
  replies, unbounded (`formal/lane`; its first counterexample was a real
  gap, now closed); a hart with a halt pending and its
  bound expired is halted within 8 clocks whatever it runs (`formal/halt`);
  the safepoint logic changes nothing when unused, against the core before it
  (`formal/sp`); and the earlier pipeline splits were proven equal to the
  cores before them (`formal/xw`, `formal/iow`).
- **Gate level**: the final netlist runs in Icarus with IHP's cell models
  (`sim/run.py <target> --gl`): see `docs/verification.md` section 7 for
  which tests pass on it.
- **The halt map** (act 3) on the RTL.

`docs/verification.md` is the full write-up: every check, its judge, its
result, its limits, and which check caught each mistake.

## Status and limits (December 2026)

![The finished die: five SRAMs on the edges, lane 1 on the left, lane 0 in the middle, the core on the right, pins, debug logic and clock tree in the upper corners.](docs/die.png)

- The full design is laid out in 8x4 tiles with Tiny Tapeout's own tools; the
  files are in `gds/`. Design rules, layout against circuit and Tiny Tapeout's
  precheck are clean, and 60 MHz is met at every corner (0.79 ns to spare at
  the slowest). `docs/layout.md` has the numbers, the warnings left and the
  floorplans that failed first.
- Nothing here has met silicon. The demo board's JTAG bridge is checked only
  against the simulation.
- The simulation runs about five times slower than real time, so a live
  session's wall-clock limits (usbcore's 5 s, i2c-tiny-usb's 2 s) are tighter
  than on silicon; act 2 fits with a scripted debugger.

## How it was made

The author directed the work; an AI coding agent wrote most of the RTL,
firmware, harness and documents under that direction, and a second agent
running another vendor's model wrote the blind test suites and configured the
architecture tests, from the documents alone. `docs/ledger.md` records
which check caught each of the agents' mistakes. `BUILD.md` covers building,
simulating, hardening and the traps met on the way.
