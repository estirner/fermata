# The chip on an FPGA board

The chip's Verilog, unchanged, on an ECPIX-5 board (LambdaConcept; a Lattice
ECP5), with open tools only. **It has not run on a board yet**; what was checked
is below.

    fpga/build.sh 85        # or 45, the size of the board's FPGA: fpga/build/fermata_85.bit
    openFPGALoader -b ecpix5 fpga/build/fermata_85.bit

The first three Pmod headers are Tiny Tapeout's three: Pmod 0 is `ui`, Pmod 1
`uo`, Pmod 2 `uio`, all at 3.3 V. As on the chip, everything starts halted and
empty, and the program comes in over JTAG: TCK on `ui[0]`, TMS on `ui[1]`, TDI on
`ui[2]`, TDO on `uo[7]`. Any adapter that OpenOCD knows will do: put its lines
in place of the first ones of `sim/openocd-fermata.cfg`, then load with gdb as
`docs/info.md` says. The board's reset button is the chip's reset.

| File | What it is |
|---|---|
| `ecpix5.v`, `ecpix5.lpf` | the 60 MHz clock from the board's 100, the reset, the pins |
| `sram.v` | the chip's five SRAM macros in Verilog that maps to the FPGA's memories; nothing in `src/` changes |
| `build.sh` | Yosys, nextpnr and ecppack (the OSS CAD Suite has all three) |
| `test.sh`, `tb_board.v` | the chip's short test through the board's top, and on the synthesised netlist |

| Check | Result |
|---|---|
| Space, 45F | 12,889 of 43,848 logic cells, 4,210 flip-flops, 5 of 108 block RAMs |
| Timing (nextpnr's static analysis) | 90 MHz where 60 is needed, on both sizes |
| All 85 protocols of `flex/` with `sram.v` for the memories (`SRAM=fpga flex/build.sh`, then `flex/run.py`) | 85 of 85 |
| The chip's short test (load over JTAG, halt in the middle of a character) through `ecpix5.v`: power-up, reset button, clock divider, pads; stand-ins for the PLL and the pad cells (`test.sh board`, in CI) | passes |
| The same test on the chip's netlist of ECP5 cells (`test.sh netlist`, 20 minutes); the memories stay `sram.v`, because Yosys has no simulation model of the block RAM | passes |

The ULX3S has a slower grade of the same FPGA. The design reaches 53 MHz there,
too slow for firmware timed for 60.
