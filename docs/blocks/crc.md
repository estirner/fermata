# Block spec: `fermata_crc`, the CRC step unit

Version 1, 2026-11-09. This page is the contract for the block. The RTL and
the blind verification suite are both written from it, independently.

## Ports

The module is combinational: no clock, no reset, no state. The instruction
`pe.crc` uses it to advance a CRC register by 1, 2, 4 or 8 bits.

| Port | Direction | Width | Meaning |
|---|---|---|---|
| `state` | input | 32 | the CRC register before the steps |
| `poly` | input | 32 | the polynomial, laid out for the chosen direction (below) |
| `nsel` | input | 2 | number of steps: 0, 1, 2, 3 select 1, 2, 4, 8 |
| `msb` | input | 1 | 0: shift right (reflected, LSB first); 1: shift left (MSB first) |
| `out` | output | 32 | the CRC register after the steps |

```verilog
module fermata_crc (
    input  wire [31:0] state,
    input  wire [31:0] poly,
    input  wire [1:0]  nsel,
    input  wire        msb,
    output wire [31:0] out
);
```

## Behaviour

Let `n` be 1, 2, 4 or 8 for `nsel` 0, 1, 2 or 3. Start with `s = state`,
apply one step `n` times, and set `out = s`. All shifts are logical and
32 bits wide; the bit shifted out is dropped.

- `msb = 0`: `s = (s >> 1) ^ (s[0] ? poly : 0)`.
- `msb = 1`: `s = (s << 1) ^ (s[31] ? poly : 0)`.

Firmware feeds data by XORing it into `state` before stepping; the block
itself never sees data bits. For a reflected CRC of width `w`, the register
sits in bits `[w-1:0]` and `poly` is the reflected polynomial in the same
bits (CRC-32 uses `0xEDB88320`), and a byte enters as `state ^ byte`. For an
MSB-first CRC of width `w`, the register sits in bits `[31:32-w]`, `poly` is
the normal polynomial shifted left by `32 - w` (CRC-16/XMODEM uses
`0x1021 << 16`), and a byte enters as `state ^ (byte << 24)`.

## Checks the suite must make

- Random vectors over all four values of `nsel` and both values of `msb`,
  against the suite's own model.
- Published check values, computed by driving the block 8 steps per byte over
  the ASCII string `123456789` with each algorithm's init, reflection and
  final XOR applied around it. Take the parameters from Greg Cook's
  *Catalogue of parametrised CRC algorithms* (reveng.sourceforge.io/crc-catalogue):
  CRC-32/ISO-HDLC (check `0xCBF43926`), CRC-16/USB (`0xB4C8`), CRC-5/USB
  (`0x19`), CRC-16/XMODEM (`0x31C3`) and CRC-32/BZIP2 (`0xFC891918`). The
  same values, reached with 1-, 2- and 4-step calls in place of 8.
