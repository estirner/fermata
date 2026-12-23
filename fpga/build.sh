#!/bin/sh
# Fermata as an ECPIX-5 bitstream: fpga/build.sh [45|85], the size of the board's ECP5 (default 85).
# Needs yosys, nextpnr-ecp5 and ecppack (the OSS CAD Suite has them). Writes fpga/build/fermata_<size>.bit
# and prints the space used and the highest clock; fails if 60 MHz is not met.
set -e
cd "$(dirname "$0")"
size=${1:-85}
case $size in 45|85) ;; *) echo "usage: build.sh [45|85]" >&2; exit 2;; esac
mkdir -p build
yosys -q -l build/yosys.log -p "read_verilog -sv sram.v ecpix5.v ../src/project.v $(ls ../src/fermata_*.v ../src/hazard3/*.v | tr '\n' ' ')
synth_ecp5 -abc9 -top ecpix5 -json build/fermata.json" > /dev/null 2>&1 || { tail -5 build/yosys.log; exit 1; }
nextpnr-ecp5 --um5g-${size}k --package CABGA554 --speed 8 --lpf ecpix5.lpf --json build/fermata.json --textcfg build/$size.cfg \
    --report build/report_$size.json --seed "${SEED:-1}" > build/nextpnr_$size.log 2>&1 || { tail -5 build/nextpnr_$size.log; exit 1; }
ecppack --compress build/$size.cfg build/fermata_$size.bit
python3 - build/report_$size.json <<'P'
import json, sys
r = json.load(open(sys.argv[1]))
print(', '.join(f"{n} {r['utilization'][k]['used']:,} of {r['utilization'][k]['available']:,}" for k, n in
                (('TRELLIS_COMB', 'logic'), ('TRELLIS_FF', 'flip-flops'), ('DP16KD', 'block RAMs'))))
for k, v in r['fmax'].items(): print(f"{'JTAG' if 'ui' in k else 'core'} clock: {v['achieved']:.1f} MHz, {v['constraint']:.0f} needed")
P
