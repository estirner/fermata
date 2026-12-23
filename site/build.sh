#!/bin/sh
# The chip as WebAssembly: site/fermata.js and fermata.wasm, from flex/build/obj (flex/build.sh first).
set -e
cd "$(dirname "$0")/.."
inc=$(verilator --getenv VERILATOR_ROOT)/include
docker run --rm --cpus=5 -u "$(id -u):$(id -g)" -e EM_CACHE=/tmp/emcache -v "$PWD":/w -v "$inc":/vinc:ro emscripten/emsdk:4.0.20 bash -c '
cd /w && emcc -O3 -c site/stubs.c -o /tmp/stubs.o && em++ -O3 -w -std=c++20 -Iflex/build/obj -I/vinc -I/vinc/vltstd flex/sim.cpp /tmp/stubs.o \
  $(ls flex/build/obj/Vflex_top*.cpp | grep -v -e ALL -e Dpi) /vinc/verilated.cpp /vinc/verilated_threads.cpp \
  -sMODULARIZE=1 -sEXPORT_NAME=Fermata -sALLOW_MEMORY_GROWTH=1 -sENVIRONMENT=web,worker,node -sWASM_BIGINT=1 \
  -sEXPORTED_RUNTIME_METHODS=HEAPU8,HEAPU32 -sEXPORTED_FUNCTIONS=_malloc,_free,_sim_new,_sim_mem,_sim_run,_sim_pads,_sim_cycle,_sim_ui,_sim_uio,_sim_jtag,_sim_jtag_busy,_sim_jtag_take,_sim_peek,_sim_clashes,_sim_free,_sim_log_len,_sim_log_t,_sim_log_v,_sim_log_clear \
  -o site/fermata.js'
fw/build.sh fw/act1
python3 - <<'P'
import json
d = {k: [int(x, 16) for x in open(f'fw/act1/{f}.hex').read().split()] for k, f in (('even', 'imem_even'), ('odd', 'imem_odd'), ('dmem', 'dmem'))}
json.dump(d, open('site/act1.json', 'w'), separators=(',', ':'))
P
ls -la site/
