# Block spec: `fermata_rvc`, the compressed-instruction expander

Version 1, 2026-11-09. This page is the contract for the block. The RTL and
the blind verification suite are both written from it, independently.

## Ports

The module is combinational: no clock, no reset, no state.

| Port | Direction | Width | Meaning |
|---|---|---|---|
| `in` | input | 32 | the instruction word as fetched; when `in[1:0] != 2'b11`, only `in[15:0]` is an instruction |
| `out` | output | 32 | the 32-bit instruction that `in` stands for |
| `compressed` | output | 1 | high when `in[1:0] != 2'b11` |
| `illegal` | output | 1 | high when `in[15:0]` is a compressed encoding Fermata does not execute |

```verilog
module fermata_rvc (
    input  wire [31:0] in,
    output reg  [31:0] out,
    output wire        compressed,
    output reg         illegal
);
```

## Behaviour

The reference is *The RISC-V Instruction Set Manual, Volume I: Unprivileged
Architecture*, version 20240411, the chapter on the "C" extension for
compressed instructions (its instruction descriptions, the RVC opcode map and
the RVC instruction set listings). Fermata implements RV32EC with Zicsr: an
RV32 machine with compressed instructions and no floating point. It has none
of Zcb, Zcmp, Zcmt, Zcf or Zcd.

1. A 32-bit instruction passes through. When `in[1:0] == 2'b11`, `out = in`,
   `compressed = 0` and `illegal = 0`.
2. When `in[1:0] != 2'b11`, `out` and `illegal` depend on `in[15:0]` only;
   `in[31:16]` is ignored.
3. Every compressed instruction the manual defines for RV32 without floating
   point expands to the 32-bit instruction the manual gives as its expansion,
   bit for bit, with `illegal = 0`. Where the manual writes the expansion in
   assembly (`c.mv rd, rs2` is `add rd, x0, rs2`), `out` is the standard
   32-bit encoding of that instruction.
4. HINTs are legal. Every encoding the manual marks as a HINT for RV32C
   expands to the base instruction the manual derives it from, with
   `illegal = 0`. Those instructions write x0 or change nothing, so the core
   needs no special case.
5. Every other compressed encoding sets `illegal = 1`: the encodings the
   manual reserves, the ones it designates for custom extensions in RV32, the
   ones that exist only in RV64 or RV128, every floating-point load and
   store, and every encoding that belongs to an extension Fermata lacks.
6. When `illegal = 1`, `out` is don't-care.
7. A 5-bit register field passes through unchanged even when it names
   x16-x31. The expander does not flag those registers; the core's decoder
   rejects them for the E base. So `c.mv x20, x5` is legal here and expands to
   `add x20, x0, x5`.

## Checks the suite must make

- All 65,536 values of `in[15:0]`, each with a random upper half, for rules
  2-7; random 32-bit words with `in[1:0] == 2'b11` for rule 1.
- An oracle outside the suite's own reading of the manual: LLVM's
  `llvm-mc` (version 23, `/usr/bin/llvm-mc`). Disassembling a compressed
  encoding with `-triple=riscv32 -mattr=+c` names its instruction or rejects
  it, and assembling that instruction's 32-bit form without `+c` gives the
  expected `out`. Record every case where `llvm-mc` and the manual disagree
  (HINTs are the likely ones) and follow the manual.
