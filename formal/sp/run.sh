#!/bin/sh
# Safepoints and triggers change nothing unused: the core against the one
# before them (formal/ref/core_3.v), bounded proofs of 28 cycles from reset, harts running
# and harts halted and driven by injected instructions. Needs the OSS CAD Suite.
set -e
cd "$(dirname "$0")"
export PATH="$HOME/.local/share/fermata/oss-cad-suite/bin:$PATH"    # or wherever it is on the PATH
sed -e 's/^module fermata_core #(/module fermata_core_ref #(/' -e 's/fermata_decode/fermata_decode_ref/g' \
        -e 's/fermata_region/fermata_region_ref/g' ../ref/core_3.v > ref_core.v
cap=../cap.sh
$cap sby -f sp_run.sby & run=$!             # one core each, at the same time
$cap sby -f sp_halted.sby
wait $run
