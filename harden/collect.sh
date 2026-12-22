#!/bin/sh
# harden/collect.sh RUN_DIR: copies a finished LibreLane run into gds/, the
# files the repository ships: the layout, its outline (LEF) and its netlist,
# and what formal/gate needs to match registers by name: the synthesis
# netlist and the synthesis log's lines on re-encoded state machines.
set -e
cd "$(dirname "$0")/.."
run=$1
top=tt_um_estirner_fermata
[ -d "$run/final" ] || { echo "usage: harden/collect.sh RUN_DIR (a finished run)" >&2; exit 2; }
syn=$(ls -d "$run"/*yosys-synthesis)
mkdir -p gds
cp "$run/final/gds/$top.gds" "$run/final/lef/$top.lef" gds/
cp "$run/final/nl/$top.nl.v" gds/$top.v
cp "$syn/$top.nl.v" gds/$top.synth.v
python3 - "$syn/yosys-synthesis.log" gds/$top.synth.log <<'P'
import re, sys
m = re.findall(r"Recoding FSM .*?\n.*?\n(?:  [01]+ -> [-1]+\n)+", open(sys.argv[1]).read())
open(sys.argv[2], 'w').write('\n'.join(m))
P
(cd gds && rm -f SHA256SUMS && sha256sum $top.* > SHA256SUMS && cat SHA256SUMS)
