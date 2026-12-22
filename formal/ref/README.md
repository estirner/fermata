Earlier versions of the RTL, which the equivalence proofs compare against.
Each step of the design was proven equal to the one before it:

| File | What it is | Compared in |
|---|---|---|
| `core_1.v` | the first core, every decision in the execute stage | `formal/xw` |
| `core_2.v` | the write-back stage decides | `formal/xw`, `formal/iow` |
| `core_3.v`, `soc_3.v` | I/O accesses in write-back too | `formal/iow`, `formal/sp` |
| `src/fermata_core.v` | today's core: safepoints and triggers | `formal/sp` |
| `lane_14.v` | the lane before spec 1.5 | `formal/lane15` |
