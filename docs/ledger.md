# Verification ledger

What the AI agents did, and which check caught each of their mistakes: one
entry per block, with every disagreement and who was wrong. Commit names
(`fermata-verif 1033d92`) point into the two working repositories.

## How a block is checked

1. The design agent writes the block's spec (`docs/blocks/<block>.md`) from
   public references, before or apart from the RTL, and the RTL from the spec.
2. A second agent running another vendor's model writes tests and its own model of the block from the spec alone, in a
   separate repository (`fermata-verif`, published here as `blind/`) that
   holds no RTL, and makes its suite pass on its own model.
3. The second agent's transcript is searched for any read of this repository.
4. Its frozen suite runs against the RTL. Combinational blocks are also
   proven equal to its model for every input with Yosys.
5. Every failure is settled against the spec, and the entry says whether the
   spec, the RTL or the test was wrong.

## Entries

### `fermata_rvc` and `fermata_crc`, 2026-11-09

- Specs: `docs/blocks/rvc.md` and `docs/blocks/crc.md`, version 1 (a756767).
- RTL: `src/fermata_rvc.v` and `src/fermata_crc.v` from the week-1 spike
  (2226b28), written before the specs.
- Blind suite (fermata-verif 1033d92), 8 checks. Expander: 10,005 random
  32-bit words pass through; all 65,536 halfwords, each with two random upper
  halves, against the manual; all 49,152 compressed encodings against
  `llvm-mc` 23.1.3. CRC: 20,000 random vectors; the check values of
  CRC-32/ISO-HDLC, CRC-16/USB, CRC-5/USB, CRC-16/XMODEM and CRC-32/BZIP2 over
  "123456789", reached with 8-, 4-, 2- and 1-step calls.
- Audit: 150 tool calls and no read of this repository in the transcript
  Orca retains (it clips some long tool inputs). Sources used: the RISC-V
  Unprivileged manual 20240411, Greg Cook's CRC catalogue, one Verilator
  warning page.
- Against the RTL: 8 of 8 on the first run. A planted bug (`c.j` linking x1)
  fails 2 checks on all 4,096 `c.j` encodings, so the suite reaches the RTL.
- Equivalence: Yosys 0.70's SAT solver proves the model and the RTL equal for
  every input (the expander's `out` compared only when the encoding is
  legal, per rule 6). The planted bug yields a counterexample, `0x461db3b1`,
  a `c.j`.
- Disagreements: none. The verifier recorded 28 points where it had to make a
  choice (`NOTES.md` in fermata-verif); all agree with the specs, and none
  needed a spec change.
- Limit: one agent wrote both the RTL and the specs, so a misreading of the
  manual shared by both would pass the suite. `llvm-mc` guards the expander
  against that, and the catalogue's check values guard the CRC unit.

### `fermata_core`: the execute/write-back split, 2026-11-10

- Change: X keeps the register read, the load/store address and the
  data-SRAM and I/O requests; W re-decodes a registered copy of the
  instruction and makes every other decision (9d3e648). The address then
  became a carry-select adder.
- Reference: the previous core (66b5b60), which passed the spike
  simulations and the live OpenOCD session.
- Check 1, bounded equivalence (SBY 0.70, `abc bmc3`): both cores driven by
  the same free inputs (SRAM and register-file read data, events, the debug
  module's inputs), with two assumptions: the debug module injects into one
  hart at a time, and the debugger resets no hart. Every cycle from reset,
  instruction-SRAM, register-file, data-SRAM and I/O accesses must be
  identical, and the caught-ebreak, caught-exception and data0-write
  handshakes must equal the old core's one cycle earlier. Harts running from
  reset: no failure in 28 cycles (seven instructions per hart, 1,351 s).
  Harts halted from reset, driven by injected instructions: none in 28
  cycles (1,279 s).
- Check 2, the carry-select address: Yosys `sat -prove` shows it equal to
  rs1 plus the sign-extended offset for every input. It replaces one
  combinational function with an equal one, so check 1 still holds.
- Check 3, simulation: `core_runs` and `dmi_transport` pass, and so does the
  live OpenOCD session with `--load` (firmware loaded over JTAG, a step halts
  with cause 4, harts 1-3 count while hart 0 is halted).
- Disagreements: one, not the core's. The first live run failed: OpenOCD saw
  the harts as "unknown", `load_image` wrote nothing, and the harts ran an
  empty SRAM. The machine was busy (two proofs and a simulation). The old
  core passed the next run and the new core the two after it;
  `sim/live_spike.py` now waits for the harts to report halted and stops if
  the load wrote nothing.
- Limit: the equivalence is bounded at 28 cycles and leaves out debugger
  resets (the simulations cover them); the debug module is free inputs, so
  its reaction to handshakes one cycle later was checked by reading
  `hazard3_dm.v` (its state machine and `instr_data_vld` are registers) and
  by the live session.

### `fermata_core` and `fermata_io`: I/O accesses in W, and the address region from rs1, 2026-11-10

- Change 1: the core gives I/O only a read address in X; the access itself
  (strobes, address, byte enables, write data) moves to W, qualified by W's
  decision to complete the instruction. The I/O register moves into its own
  module, `fermata_io`, which registers the read address's data every cycle
  and forwards a same-cycle W write into it.
- Change 2: address bits 31 and 16 (the region) come from `fermata_region`,
  which computes those bits of rs1[31:12] + 1 and - 1 from rs1 alone, so
  the low carry only picks among them (from branch `xw-region`, a2d31d6).
- Reference: the core and I/O register before (bd15365), which passed the
  spike simulations, the live session and the split's proofs.
- Check 1, the I/O block (SBY, k-induction, for all time): the old register
  gets any stream of accesses, one per cycle at most; the new block gets the
  same accesses one cycle later and, as its read address, the old access's
  address whenever that access is a read. The read data matches in the
  cycle after every read, and the new pins equal the old pins one cycle
  earlier. Without the forwarding the proof fails at once (checked).
- Check 2, the core (SBY 0.70, `abc bmc3`): the new core against bd15365's,
  driven by the same free inputs, with the split's two assumptions. Every
  SRAM and register-file access and every debug handshake must be identical
  in every cycle; the I/O read address must equal the old access's address
  whenever the old access is a read; and the I/O access must equal the old
  one a cycle later. The new core gets the I/O read data only in the cycle
  after an old read and a free value otherwise, so it cannot use the data
  at any other time. Harts running from reset: no failure in 28 cycles
  (1,169 s). Harts halted from reset, driven by injected instructions: none
  in 28 cycles (1,151 s).
- Check 3, the region: Yosys `sat -prove` shows fermata_region's bits equal
  to bits 31 and 16 of rs1 plus the sign-extended offset for every input
  (`formal/iow/region_eq.v`); check 2 covers it too, since the old core has
  the plain address.
- Check 4, simulation: `core_runs` and `dmi_transport` pass (the GPIO pins
  follow hart 0's counter), and so does the live OpenOCD session with
  `--load` (144 bytes loaded and verified over JTAG, a step halts with cause
  4, harts 1-3 count while hart 0 is halted, usbhid bound).
- Together: check 2 gives the new I/O block exactly the inputs check 1
  assumes (the old core's accesses a cycle later, and the read address on
  every read), and check 1 gives the new core the read data check 2 needs
  (the old data in the cycle after every read). So the new chip makes the
  same register-file writes and data-SRAM accesses as the old one, cycle for
  cycle, and its GPIO pins change one cycle later.
- Disagreements: none.
- Limit: check 2 is bounded at 28 cycles, as for the split, and assumes no
  debugger resets. One difference lies there: an I/O store in X when the
  debugger resets its hart was performed by the old core and is now dropped
  with the rest of the instruction.

### `fermata_lane`, 2026-11-14

- Spec: `docs/blocks/lane.md`. Version 1 (fermata-verif d438496); 1.1 the same
  day, adding TXGO bit 19 (flush), which the firmware turned out to need
  while the blind agent was at work, sent to it as a message; 1.2 after the
  first run against the RTL (below).
- RTL: `src/fermata_lane.v`, written from the spec by the design agent
  (b95e7a2), with its own tests in `sim/test_lane.py` against the harness's
  USB host model and Manchester decoder.
- Blind suite (fermata-verif 200d13b, then 1b5be5e), 14 checks for the lane:
  the bus rule and every register; transmit coding, stuffing and tails; USB
  IN with its reply timing, an armed packet, SETUP into the mailbox, OUT data,
  the parked column, bus reset; 10BASE-T transmit and receive with CRC-32,
  link pulses; and two settings the chip was not designed for, CAN-like
  any-level stuffing with an MSB-first CRC-15 and UART-like NRZ framing. Its
  own encoders and decoders (`tests/lane_proto.py`) were written from USB 2.0
  and IEEE 802.3. It ran 28 deliberate mutations of its model; every one that
  changed behaviour failed a check.
- Audit: the agent's transcript (omp, 163 messages, 157 tool calls) names a
  forbidden path only in the result of its first tool call, reading its own
  README's rules.
- Against the RTL, first run: 11 of 22. Settled against the spec:
  1. A TXGO write of bit 19 alone (flush) also started a packet, and the
     start and the flush in one clock underflowed the FIFO count. RTL wrong.
  2. TEND was taken at the end condition, a clock before the end event, where
     the spec puts it. RTL wrong.
  3. The RTL drove the idle level for one symbol before a packet's first
     symbol, so packets were a symbol and a clock long and started two clocks
     after TXGO. The spec did not state the timing; the suite took the plain
     reading (first symbol on the clock after the start, every symbol a whole
     period, `tx_oe` with it). RTL changed; 1.2 states it.
  4. The suite wrote 1s into CRCCFG bits outside its fields and read them back;
     the RTL stores only the fields. Spec silent; 1.2 says such bits read 0;
     the check writes only field bits.
  5. The CAN-like check streamed words on a fixed schedule with 5 clocks of
     slack; the RTL takes an entry out of the TX FIFO when its first symbol
     goes out, the model a symbol earlier, so one write found the two-entry
     FIFO full and the frame lost a word. Spec silent; 1.2 states the RTL's
     rule; the check now writes when TXD reports room, as firmware does.
- Second run (1b5be5e): 22 of 22. The RTL's own tests, the chip tests
  (`sim/run.py act1`, `act2`, `hid`) and the live sessions pass on the fixed
  RTL.
- Third run (fermata-verif 3487813), after spec 1.3 (a start scheduled by a
  TXGO cycle holds `at_safe` low; proof 2 found the gap) and 1.4 (the
  parameter FULL; lane 1 is built without the reply engine): the agent
  instantiated lane 1 with FULL = 0 in its model and every bench and added
  two checks, `lane_sched_safe` (lane 0: a scheduled start holds `at_safe`
  low until the packet has gone, an armed one does not) and `lane_full0`
  (lane 1: the dropped registers read 0 and ignore writes, bit 17 arms
  nothing, every unit reaches the RX FIFO, `trig` on a matching unit). Its
  lane-1 scenarios (10BASE-T, link pulses, CAN-like) used no reply engine and
  stayed on lane 1. 16 of 16 lane checks pass against the RTL.
- Noted by the blind agent and left as they are: ENDMODE 2 keeps sampling
  idle-line bits until QUIET, so a unit can carry up to 8 extra idle-level
  bits and, with any-level stuffing, a stuff error at its tail; the transmit
  stuffing run includes a SYNC that firmware sends while the receive run
  starts after the start pattern (no standard PID can tell the difference).

### `fermata_pins`, 2026-11-14

- Spec: `docs/blocks/pins.md`. Version 1 (fermata-verif d94291c); 1.1 after
  the first run against the RTL (below).
- RTL: `src/fermata_pins.v`, written from the spec by the design agent, used
  by every chip test (`sim/run.py act1`, `act2`, `hid`, `safept`).
- Blind suite (fermata-verif 3098de7, then 601d3b0 and 0d9ec9c), 10 checks, then 11: reset
  values; the bus rule and per-hart OUT; every source with push-pull and
  open-drain on `uo` and `uio` pins; the open-drain OR of four harts; a
  two-hart I2C conversation (START, a byte, ACK, STOP) on two pins with a
  pull-up in the bench; every park rule on every kind of pin, halting and
  resuming; safepoint conditions and `res_safe`; lane input routing from
  all 16 pins; all six event slots with qualifiers; the synchroniser and
  output-flop latencies.
- Audit: the agent's transcript (omp, both tasks, 105 tool calls) names a
  forbidden path only in the result of its first tool call, reading its own
  README's rules.
- Against the RTL, first run: 9 of 10, with 8 mismatches inside `pins_park`.
  Settled against the spec:
  1. PARK 2 (hold low from the next low phase) engaged a clock after the
     suite expected: the RTL latched "the pin reads low" into a register and
     only then switched the output flop. Spec silent on the latency; the
     suite took the plain reading (hold from the clock the synchronised
     input reads low). RTL changed (the hold takes effect in that clock,
     three clocks after the pad); 1.1 states it. Act 2, whose sensor parks
     SCL with PARK 2, passes on the changed RTL.
  2. Release (PARK 3) on an open-drain `uo` pin: the suite read "a `uo` pin
     drives PL" as covering open-drain pins; the RTL shows 1 (no pull), as
     an open-drain `uo` pin does whenever nobody pulls. Spec ambiguous; 1.1
     says release means no pull, and PL applies to push-pull only. The
     checks changed.
  3. Lane-sourced pins: the suite applied PARK to them; the RTL makes a lane
     pin follow its lane, which parks by its own rules (a USB lane keeps
     NAKing). The spec's parenthetical could be read either way; 1.1 says a
     lane pin ignores PARK. The checks changed.
- Second run (601d3b0): 10 of 10; with the lane and the earlier blocks, 34 of
  34.
- A fourth settlement came from the agent's notes rather than a failing
  check: version 1 left SRC 5-7, SAFE 3 and event edge code 0 undefined. The
  agent's model read them as firmware, never safe and off; the RTL took SRC
  5-7 as lane 1's `tx_b` and SAFE 3 as always safe. The model's reading is
  the safer one (a wrong SAFE value must not claim a safepoint), so the RTL
  changed to it and 1.2 defines the three codes.
- Third run (0d9ec9c), with spec 1.2 and an eleventh check, `pins_reserved`
  (SRC 5-7 against SRC 0 with the lanes driving a different level, SAFE 3
  holding `res_safe` low, edge 0 never firing; the agent's mutations of each
  fail it): 11 of 11, and 35 of 35 over every block. Act 1, act 2, the HID
  enumeration, the safepoint tests and the lane tests pass on the changed
  RTL.
- Noted by the blind agent and left as they are: a push-pull `uio` pin with
  DIR = 0 cannot drive low, so hold and hold-low leave it undriven; changing
  PARK while parked clears the hold-low latch, which the spec does not
  discuss; `uio_out` is unspecified while `uio_oe` is 0; the SRC field
  stores 5-7 and reads them back.

### The core against the RISC-V architecture tests (ACT4), 2026-11-14

- Tests: riscv-arch-test (the ACT4 framework, commit 1c3e9f2 of 2026-11-14),
  configured for Fermata by the second agent (omp) in `fermata-verif/arch`
  from `docs/isa.md` alone: a UDB configuration (RV32E, Zca), its own
  `rvmodel_macros.h` (the result word at 0xfff0, then `ebreak`, which halts
  the hart since the chip has no trap vector) and linker script. The
  framework computes every expected value on Sail (0.16, the RISC-V golden
  model) and compiles it into the test, so each ELF checks itself. The agent
  ran all 64 on Sail: each reaches its pass label.
- Which tests: 38 of the 39 RV32E base tests and all 26 Zca tests. Left
  out: `E-jal-00`, whose offset coverage needs 123 KB of code (the
  instruction region is 64 KB); Zicsr, Zicntr and Zifencei (they require
  the I base and CSRs the chip lacks, such as `mtvec`); the privileged
  suites (they need a trap handler); every extension the chip does not have.
- Memory: the tests need up to 49 KB of code and 36 KB of data, so the core
  takes the SRAMs' address widths as parameters (12 and 11 bits on the chip)
  and the bench `sim/tb_arch.v` builds it with 64 KB of IHP's own behavioural
  SRAM each (`FERMATA_ARCH_MEM`). Yosys's equivalence checker proves the
  parameterised core at the chip's widths equal to the core before the
  change (4,650 equivalence points, `equiv_induct`).
- Against the RTL (`sim/arch_run.py`): 64 of 64. A test passes when hart 0
  halts on the ELF's own pass `ebreak` with 1 at 0xfff0.
- Reach: making `sltu` signed fails `E-sltu-00` and `E-sltiu-00` at once.
  A subtler planted bug, `sltu` wrong only when rs1's low byte is 0x80,
  passes every test: the tests check the specification's corner values, not
  every value. The blind suites and the chip tests cover the rest.

### `fermata_lane` 1.5 and `fermata_pins` 1.3, 2026-12-22

- Spec: lane 1.5 (a differential pair's held level, averaged edges, full
  duplex, a clock line in or out, chip select) and pins 1.3 (chip-select
  routing). The RTL and its own tests (`sim/test_phy.py`, `sim/test_sync.py`)
  came first; the same blind agent then extended its model and suite from the
  spec alone: 10 new lane checks and 1 for the pins, 46 in all.
- Against the RTL, first run: 41 of 46. Settled against the spec:
  1. **RTL wrong.** In a chip select the action table is asked once, after the
     first word. The RTL's test for "first word" was "fewer than 16 bits so
     far", so with 8-bit words the second one asked again: two triggers, and a
     second answer. On a flash chip's bus the lane sent its status word after
     the ID, unasked. Our own test and `flashrom` had both read exactly as many
     bytes as the first answer held. The layout finished an hour earlier had
     the bug and was thrown away. `sim/test_sync.py` now reads on past the
     answer (`target_once`); it fails on the old RTL.
  2. Inside a frame, a Manchester pair with equal halves: the spec had the
     receiver take a bit, the RTL skips it. Neither the earlier suite nor ours
     had noticed since November. The RTL's way keeps the idle line from adding
     a bit to a frame, so lane 1.6 says that.
  3. When a pushed entry shows in `ev`, STAT and RXD: the spec did not say.
     1.6 states the RTL's two clocks.
  4. When a reply starts: the spec said "after DELAY clocks", and the old
     check allowed 4 clocks either way. The new one was exact, and a clock
     early. 1.6 states the clock.
  5. The suite expected `at_safe` in the clock the packet ends; the spec says
     one clock behind. Suite wrong.
  6. AVG's error: the spec truncated the error to 1/256, the RTL truncates the
     phase before subtracting, 1/256 of a symbol apart for some edges. Found by
     reading, while the agent was making its check of that arithmetic exact.
     That is far below what the lane can see (at 10BASE-T one clock is a third
     of a symbol); 1.6 says what the RTL does.
- Second run, on lane 1.6 and the fixed RTL: 46 of 46. The agent also
  tightened its November checks (USB replies are now held to the exact clock)
  and planted 28 bugs in its model. Four of the averaging ones got through at
  first, so it made that check exact; now all 28 are caught, the chip's real
  bug among them.
- Audit: none of the 380 tool calls in the agent's transcript names the chip's
  repository or any note outside its own.
- The repair itself was wrong too, and no suite said so. It read "the unit has
  exactly RXLEN+1 bits", which holds a second time when the firmware changes
  RXLEN after an 8-bit command to read 16-bit data. That came out by accident:
  the repaired RTL routed badly, and writing the line in other ways to get a
  different netlist showed that the ways were not equal. The line now asks
  whether the word that just ended is the unit's first (as many bits in the
  unit as in the word); `target_reword` fails on the first repair and passes on
  this one, and lane 1.7 says that firmware may do this.

### Review of December 2026: what the first round had missed

After the layout of November every check was green. A second look at the whole
design started from the question "what does no check cover?" and found these.

- **Perfect wires.** Every test drove ideal edges. Against the limits in
  USB 2.0 and IEEE 802.3 (`sim/test_phy.py`) the November lane failed: a line
  crossover longer than 33 ns ended a USB packet (the standard allows 210 ns),
  and 10BASE-T frames were lost from 4 ns of jitter (the standard allows
  13.5 ns). Wrong: the lane's spec, written by the design agent, which had
  never mentioned real edges, so the blind suite could not notice. Lane 1.5
  fixes USB completely and Ethernet up to 12 ns.
- **A slow SPI only.** Firmware-timed pins reach about 1 MHz. Lane 1.5 adds a
  clock line in or out, so a lane is an SPI master at 15 MHz, an SPI target,
  or an I2S source. With every new field at 0 it is proven to be the old lane
  (`formal/lane15`).
- **The debug clock had no timing constraint**, and the layout had given it
  1.26 ns of skew and 0.01 ns of hold margin. Now constrained at 10 MHz.
- **The main claim had no proof.** "One hart stops, the others do not" was
  tested in every act but proven nowhere. `formal/iso` proves it for the core,
  the lanes and the pins.
- **Netlist against RTL was an open item**, because EQY's proofs came back
  "unknown". `formal/gate` proves it in 20 seconds.
- **The architecture document described things that were never built** (a
  cycle-exact C simulator, a second halt sweep, a sampled TCK). Removed.

Mistakes made during the review, and what caught them:

- the flash firmware rearmed its ID reply while the last one was going out,
  so every second read was garbled: sigrok's decoder, after flashrom had
  accepted it;
- the I2S word select changed one bit late: sigrok's i2s decoder;
- the netlist proof assumed a bound on the receive FIFO's pointers that is
  not true (that FIFO has 8 entries): the proof itself refused it;
- the first broken lane for `formal/iso` was reported as "missed", because
  the bounded search was shorter than a received word: read by hand, and the
  script now says which of the two ways a fault was refused;
- the test bench released reset with the Ethernet input floating. November's
  netlist passed act 1 that way; the final one kept an unknown bit and failed.
  Two guesses came first, a race between clock branches and an unknown SRAM
  word, and a run with a delay on every flip-flop ruled the first one out.
  Comparing the flip-flops of both designs clock by clock named the bit in 20
  seconds; that comparison should have come first. The first explanation
  written here was wrong as well (it read the reason off the source; the
  recording showed another), and no test had ever held that pin at 1 while
  reset ended: `rx_pin_at_reset` does now. Its first run on the
  netlist failed too, by its own mistake: it started only hart 1, whose
  start-up waits for hart 0, and on the RTL an earlier test had hidden that;
- the live Linux sessions, which the README leads with, had last run in
  November, before the lane changed. They were rerun on 2026-12-23 and all
  pass. Two scripts failed first through races of their own: one took an old
  log for the new one, and one armed its breakpoint while Linux was reading
  the sensor, which answers nobody while its hart is stopped.

The blind suite keeps lane spec 1.6 (`blind/specs/lane.md`): 1.7 adds one
sentence, that RXLEN may change inside a chip select, and `target_reword`
checks it, a test by the design agent and not the blind one.
