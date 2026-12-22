#!/bin/sh
# I/O accesses in W and the address region from rs1: the region bits against
# the adder's (Yosys sat, every input), the I/O block against the one before
# (k-induction, for all time, seconds), and the core against the core before
# it (formal/ref/core_3.v against core_2.v, which has I/O in X and a plain
# address): two bounded proofs of 28 cycles, harts running from reset and harts
# halted and driven by injected instructions. Needs the OSS CAD Suite.
set -e
cd "$(dirname "$0")"
export PATH="$HOME/.local/share/fermata/oss-cad-suite/bin:$PATH"    # or wherever it is on the PATH
sed -e 's/^module fermata_core #(/module fermata_core_ref #(/' -e 's/fermata_decode/fermata_decode_ref/g' ../ref/core_2.v > ref_core.v
yosys -q -p 'read_verilog ../../src/fermata_rvc.v ../../src/fermata_crc.v ../ref/core_3.v region_eq.v;
              prep -flatten -top region_eq; sat -prove ok 1 -verify' && echo 'region_eq: proved'
for t in io_eq iow_run iow_halted; do
    ../cap.sh sby -f "$t.sby"
done
