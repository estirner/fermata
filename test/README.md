# The short test

One [cocotb](https://docs.cocotb.org/) test that shows what the chip is for,
the same on the Verilog and on the hardened netlist:

1. The chip comes out of reset with empty SRAMs and all four harts (hardware
   threads) stopped.
2. The test loads `program.txt` (built from `../fw/hello`) through the RISC-V
   debug module, over JTAG, and starts it. Hart 0 sends text on `uo[2]` as a
   1 Mbaud UART; hart 1 makes a square wave on `uo[6]`, an edge every 100
   clocks.
3. The test halts hart 0 in the middle of a character, waits, and lets it go
   on.

It passes when every character arrives whole, no text is lost across the halt,
and no edge of hart 1's wave moves.

## Run it

```sh
pip install -r requirements.txt    # and Icarus Verilog 12 or later
make -B
```

About half a minute. On the hardened netlist, copy it here first and point
`PDK_ROOT` at the PDK:

```sh
cp ../gds/tt_um_estirner_fermata.v gate_level_netlist.v
PDK_ROOT=... make -B GATES=yes     # about 7 minutes
```

`make program` rebuilds `program.txt` (needs clang with the RISC-V target, lld
and llvm). `sram/` holds IHP's own models of the SRAM macros, unchanged
(IHP-Open-PDK, Apache-2.0).

The large suites (Linux, flashrom and sigrok as judges, the proofs, the RISC-V
architecture tests) are described in `../docs/verification.md`.
