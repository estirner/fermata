#!/bin/sh
# The simulated chip for flex/run.py: build/libfermata.so, from src/ as it is laid out.
set -e
cd "$(dirname "$0")"
root=..; sram=$root/sim/.cache/sram
if [ "$SRAM" = fpga ]; then sram=$root/fpga/sram.v                # the FPGA's memories (fpga/README.md) instead of IHP's
else [ -f $sram/RM_IHPSG13_2P_core_behavioral_ideal.v ] || python3 -I fetch_sram.py $sram; sram="$sram/*.v"; fi
mkdir -p build
echo 'public_flat_rw -module "SRAM_1P_behavioral_bm_bist" -var "memory"' | sed '1i `verilator_config' > build/mem.vlt
verilator --cc --build -j 6 --no-timing -O3 --x-assign fast --x-initial fast --noassert -DFUNCTIONAL \
    -Wno-fatal -Wno-lint -Wno-style -Wno-STMTDLY -Wno-TIMESCALEMOD -Wno-MULTIDRIVEN --top-module flex_top --Mdir build/obj \
    -CFLAGS '-O3 -fPIC -march=native' -MAKEFLAGS 'OPT_FAST=-O3 OPT_SLOW=-O1 VK_GLOBAL_OBJS=' \
    build/mem.vlt top.v $root/src/project.v $root/src/fermata_*.v $root/src/hazard3/*.v $sram > build/verilate.log 2>&1 || { tail -30 build/verilate.log; exit 1; }
inc=$(verilator --getenv VERILATOR_ROOT)/include
g++ -O3 -march=native -fPIC -shared -std=c++20 -Ibuild/obj -I$inc -I$inc/vltstd sim.cpp $inc/verilated.cpp $inc/verilated_threads.cpp \
    build/obj/*.a -o build/libfermata.so -lpthread
ls -la build/libfermata.so
