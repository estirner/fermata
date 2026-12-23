#!/bin/sh
# The chip's short test (test/test.py: load a program over JTAG, halt it in the middle of a character)
# on the netlist that yosys makes for the ECP5, with Yosys's models of its cells. The memories stay
# Verilog (sram.v), because no model of the ECP5's block RAM is public. Needs yosys, Icarus and cocotb.
set -e
cd "$(dirname "$0")"
mkdir -p build
yosys -q -l build/netlist.log -p "read_verilog -lib sram.v; read_verilog -sv ../src/project.v $(ls ../src/fermata_*.v ../src/hazard3/*.v | tr '\n' ' ')
synth_ecp5 -abc9 -noiopad -top tt_um_estirner_fermata; write_verilog -noattr build/netlist.v" > /dev/null 2>&1 || { tail -5 build/netlist.log; exit 1; }
cells=$(yosys-config --datdir)/ecp5
here=$PWD
cd ../test
make -B SIM_BUILD=sim_build/fpga COMPILE_ARGS="-DFUNCTIONAL -I$cells -I$cells/../lattice" \
    VERILOG_SOURCES="$cells/cells_sim.v $here/sram.v $here/build/netlist.v $PWD/../sim/jtag_player.v $PWD/tb.v"
