#!/bin/sh
# The hardened netlist against the RTL (gate_eq.py): formal/gate/run.sh [RUN_DIR [NETLIST]]
# Without arguments, the netlist in gds/, with the synthesis netlist beside it
# (tt_um_estirner_fermata.synth.v) for the register names. Otherwise those of a
# LibreLane run, and NETLIST instead of its final one.
# Then the check of the check: copies of the netlist with one gate changed must fail.
set -e
cd "$(dirname "$0")/../.."
top=tt_um_estirner_fermata
if [ -n "$1" ]; then
    net=${2:-$1/final/nl/$top.nl.v}
    syn=$(ls "$1"/*yosys-synthesis/$top.nl.v)
else
    net=gds/$top.v
    syn=gds/$top.synth.v
fi
cap=formal/cap.sh
$cap python3 formal/gate/gate_eq.py "$net" "$syn"

work=formal/gate/work
$cap python3 - "$net" $work <<'P'
import random, re, sys
s = open(sys.argv[1]).read()
swap = {'nand2_1': 'nor2_1', 'nor2_1': 'nand2_1', 'a21oi_1': 'o21ai_1', 'o21ai_1': 'a21oi_1', 'xor2_1': 'xnor2_1'}
at = [m for m in re.finditer(r'sg13cmos5l_(\w+) (_\d+_)', s) if m[1] in swap]
if len(at) < 1000:
    sys.exit('no gates to change')
for k in range(4):
    m = random.Random(k).choice(at)
    t = s[:m.start()] + f'sg13cmos5l_{swap[m[1]]} {m[2]}' + s[m.end():]
    open(f'{sys.argv[2]}/wrong{k}.v', 'w').write(t)
    print(f'wrong{k}: {m[2]}, {m[1]} made {swap[m[1]]}')
P
check() {
    if $cap python3 formal/gate/gate_eq.py $work/wrong$1.v "$syn" --work $work/w$1 > $work/wrong$1.log 2>&1; then
        echo "wrong$1: PROVEN, so the check is broken"; return 1
    fi
    echo "wrong$1: $(grep differ $work/wrong$1.log || tail -n1 $work/wrong$1.log)"
}
check 0 & a=$!; check 1; wait $a
check 2 & a=$!; check 3; wait $a
