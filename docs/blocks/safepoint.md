# Block spec: safepoints, triggers and the custom CSRs in `fermata_core`

Version 1, 2026-11-14. This adds to the core of `src/fermata_core.v` what
`docs/architecture.md` sections 1.1, 1.4 and 3.3 describe: polite halts that
wait for every resource a hart owns to be between units, a bound that forces
the halt when they take too long, a firmware mode that halts only at `pe.safe`
or `pe.wait`, safe steps, and one trigger per hart (an execute address match,
or wire events through Sdtrig's `tmexttrigger`).

References: RISC-V External Debug Support 0.13.2 (dcsr, dpc, halt causes and
their priority, `mcontrol` type 2) and 1.0 (`tmexttrigger` type 7, `tinfo`).

## 1. New core ports

| Port | Width | Dir | Meaning |
|---|---|---|---|
| `res_safe` | 4 | in | per hart: every lane and pin it owns is at a safepoint (1 when it owns none); registered by the I/O block |
| `ext_trig` | 8 | in | wire-event pulses: bit 0 lane 0's `trig`, bit 1 lane 1's, bits 2-7 pin events |
| `dbg_halted` | 4 | out | (existing) per hart: halted; the I/O block parks the hart's resources with it |

## 2. Halts

**Exact halts** are unchanged: `ebreak` with `dcsr.ebreakm`, faults (cause 7),
a default step (cause 4), and now an execute-address trigger (cause 2, section
4). The hart stops at the instruction, before it executes.

**Polite halts.** A hart *h* has a halt pending when any of these holds:

- the debug module requests a halt (`hart_req_halt[h]`, a level the debugger
  holds until it sees the hart halted);
- its trigger has fired on a wire event (section 4) since it last halted;
- it is resuming in safe-step mode and has executed one instruction (section 5).

The instruction of *h* in X is taken for the halt (squashed, `dpc` = its
address, the hart enters Debug Mode in W) when a halt is pending and:

- `res_safe[h]` = 1, or the bound has expired; and
- MSAFE.FW = 0, or the instruction is `pe.safe` or `pe.wait`, or the bound has
  expired.

The halt's cause is 2 (trigger) if the trigger fired, else 4 (step) for a safe
step, else 3 (haltreq). When the halt is taken with `res_safe[h]` = 0 (the
bound forced it), MSAFE.FORCED sets.

**The bound.** A counter per hart runs while a halt is pending and the hart is
not halted, in steps of 64 clocks, and clears when no halt is pending. The
bound has expired when the counter is at least MSAFE.BOUND (BOUND = 0: at
once). The reset value is 1875 (2 ms at 60 MHz), which covers a 1.2 ms
Ethernet frame and stays inside the 256 `dmstatus` polls with which OpenOCD
waits for a hart.

With `res_safe[h]` = 1, no trigger, MSAFE.FW = 0 and no safe step, the halt
is taken exactly when the debug module requests it, as before this block.

## 3. MSAFE, CSR 0x7c0 (per hart, machine and debug mode)

| Bits | Field | Access | Meaning |
|---|---|---|---|
| 0 | FW | RW | halt only at `pe.safe` or `pe.wait` (or when the bound expires) |
| 1 | SAFESTEP | RW | a step runs to the hart's next safepoint (section 5) |
| 2 | FORCED | R, W0 | the last polite halt was forced by the bound; writing 0 clears it, writing 1 is ignored |
| 31:16 | BOUND | RW | the bound in 64-clock steps |

Reset: FW 0, SAFESTEP 0, FORCED 0, BOUND 1875.

## 4. The trigger (one per hart)

| CSR | Name | Value |
|---|---|---|
| 0x7a0 | tselect | reads 0; writes ignored (one trigger) |
| 0x7a1 | tdata1 | type 2 or type 7, below |
| 0x7a2 | tdata2 | 32 bits, the match address for type 2 |
| 0x7a4 | tinfo | reads 0x84 (types 2 and 7) |

`tdata1` and `tdata2` are written only in Debug Mode (`dmode` is fixed at 1);
writes from machine mode are ignored. A write whose type field is 2 makes an
`mcontrol`: `execute` (bit 2) and `m` (bit 6) are kept, `action` reads 1
(enter Debug Mode), `match` 0 (equal), `timing` 0 (before), `select` 0, and
`load`, `store`, `chain`, `s` and `u` read 0. A write whose type is 7 makes a
`tmexttrigger`: bits 13..6 of `select` (inputs 0-7) are kept, `intctl` reads
0, `action` 1. Any other type makes a disabled `mcontrol` (type 2, nothing
enabled), so a debugger that clears the trigger by writing 0 still finds a
type-2 trigger here. Reset: a disabled `mcontrol`. The `hit` bit (bit 20 in
type 2, 26 in type 7) sets when the trigger fires and is cleared by a write.

- **Type 2, execute**: fires when an instruction of the hart reaches X with
  `execute` = 1, `m` = 1 and its address equal to `tdata2`; an exact halt
  before the instruction, cause 2.
- **Type 7**: fires when `ext_trig & select` is non-zero while the hart runs;
  that makes a halt pending (polite, cause 2), and the trigger fires once per
  halt.

## 5. Safe steps

A resume with `dcsr.step` = 1 executes one instruction and halts (cause 4) as
before, unless MSAFE.SAFESTEP = 1: then after that instruction a halt is
pending, and the hart halts at its next safepoint by the rules of section 2,
with cause 4. A hart already at a safepoint therefore halts after one
instruction, and one in the middle of a unit after the unit.

## 6. What is not here

Which resources a hart owns and their `at_safe` (`docs/blocks/lane.md`,
`docs/blocks/pins.md`; the I/O block's OWN registers), and how a halted hart's
resources park (they receive `dbg_halted` of their owner).
