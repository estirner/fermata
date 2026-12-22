#!/bin/sh
# The execute/write-back split (formal/ref/core_2.v; later the I/O accesses
# moved to W, checked in formal/iow) against the core before it (core_1.v): two
# bounded proofs of 28 cycles (harts running from reset; harts halted and
# driven by injected instructions), about 25 minutes each on one core, and
# the carry-select address against rs1 + offset. Needs the OSS CAD Suite.
set -e
cd "$(dirname "$0")"
export PATH="$HOME/.local/share/fermata/oss-cad-suite/bin:$PATH"    # or wherever it is on the PATH
cp ../ref/core_2.v split_core.v
sed 's/^module fermata_core #(/module fermata_core_ref #(/' ../ref/core_1.v > ref_core.v
yosys -q -p 'read_verilog agu_eq.v; prep -top agu_eq; sat -prove ok 1 -verify' && echo 'agu_eq: proved'
for t in xw_run xw_halted; do
    ../cap.sh sby -f "$t.sby"
done
