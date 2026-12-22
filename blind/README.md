# Fermata blind verification

This repo checks the blocks of Fermata, a RISC-V protocol chip for Tiny
Tapeout, from their specs alone. Whoever works here never sees the chip's
RTL: the suite is written from `specs/`, proved on this repo's own model of
each block, and then run by the chip's designer against the real RTL. Every
disagreement is settled against the spec, and the record of who was wrong
(spec, RTL or test) is part of the project's verification story.

## Layout

- `specs/<block>.md`: the contract for each block (copied from the chip's
  repo, never edited here; questions go in `NOTES.md`).
- `stubs/<module>.v`: the exact ports of each module.
- `model/<module>.v`: this repo's own implementation of each block, written
  from the spec for clarity, not speed or area.
- `tests/`: testbenches and vector generators.
- `run.sh [rtl_dir]`: runs every check against `rtl_dir/<module>.v`
  (default `model/`).
- `NOTES.md`: every place a spec was unclear, and every disagreement between
  references, with the assumption taken.

## Rules

- Work only inside this repo. Never read, list or search the chip's own
  repository, or any other project or notes on this machine.
- Never look up an existing implementation of these blocks. The references
  a spec names (the RISC-V manual, LLVM's `llvm-mc`, the CRC catalogue) are
  allowed; so are tool documentation and the Verilog language.
- A failing check against the real RTL is never fixed by changing the test
  to match. Tests change only when they contradict the spec.

## Tools

iverilog 13 (`/usr/bin/iverilog`), Verilator 5.052, system `python3`
(standard library only, or a venv inside this repo), `llvm-mc` 23. Formal
tools (SymbiYosys, Yosys, solvers) will be at
`~/.local/share/fermata/oss-cad-suite/bin` once installed. Run simulations
one at a time under `systemd-run --user --scope -p CPUQuota=50% -q`: the
machine overheats under parallel load.

## Output of `run.sh`

One line per check, `PASS <name>` or `FAIL <name>: <inputs> expected=<x>
got=<y>` (at most 20 FAIL lines per check, then a count), and a last line
`SUMMARY <passed>/<total>`. Exit status 0 only when every check passes. It
prints nothing from the RTL's source.
