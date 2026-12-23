#!/bin/sh
# The chip's short test (test/test.py: load a program over JTAG, halt it in the middle of a character)
#   fpga/test.sh board      through the board's top, ecpix5.v: clock divider, reset, pads (tb_board.v; half a minute)
#   fpga/test.sh netlist    on the netlist that yosys makes for the ECP5, with Yosys's models of its cells (20 minutes).
#                           The memories stay Verilog (sram.v): Yosys has no simulation model of the block RAM.
# Both need Icarus and cocotb, the second also yosys. No argument runs both.
set -e
cd "$(dirname "$0")"
here=$PWD
chip="$here/../src/project.v $(ls "$here"/../src/fermata_*.v "$here"/../src/hazard3/*.v | tr '\n' ' ')"
run() {     # name, compile arguments, sources
    (cd ../test && rm -f results.xml && make -B SIM_BUILD="sim_build/fpga_$1" FST= COMPILE_ARGS="$2" VERILOG_SOURCES="$3 $here/../sim/jtag_player.v" &&
        [ -f results.xml ] && if grep -qE '<(failure|error)' results.xml; then exit 1; fi) || { echo "fpga/test.sh: $1 failed" >&2; exit 1; }
}
case ${1:-both} in board|both) RESET_US=60 run board -DFUNCTIONAL "$here/sram.v $here/ecpix5.v $chip $here/tb_board.v";; esac
case ${1:-both} in netlist|both)
    mkdir -p build
    yosys -q -l build/netlist.log -p "read_verilog -lib sram.v; read_verilog -sv $chip
synth_ecp5 -abc9 -noiopad -top tt_um_estirner_fermata; write_verilog -noattr build/netlist.v" > /dev/null 2>&1 || { tail -5 build/netlist.log; exit 1; }
    cells=$(yosys-config --datdir)/ecp5
    run netlist "-DFUNCTIONAL -I$cells -I$cells/../lattice" "$cells/cells_sim.v $here/sram.v $here/build/netlist.v $here/../test/tb.v";; esac
