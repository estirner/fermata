#!/bin/sh
# Isolation: stopping one hart, or anything else the debugger or another hart
# does, changes nothing about when a hart runs or what its pins do. Three
# proofs by induction, for all time, that meet at the core's I/O bus:
#   iso.sv      the core: a hart's fetches, registers, loads, stores and I/O
#   lane_iso.v  a lane: other harts' reads leave it alone
#   pins.sv     the pads and lanes a hart owns
# then six broken designs, which must be refused: five with a run from reset
# that breaks the claim, the FIFO one at the induction step (from reset it
# needs a received word first). About half a minute.
cd "$(dirname "$0")" || exit 1
export PATH="$HOME/.local/share/fermata/oss-cad-suite/bin:$PATH"    # or wherever it is on the PATH
rm -rf work && mkdir work

job() {     # directory, sby file, task: one core, in a directory of its own
    mkdir -p "work/$1"
    [ -f "work/$1/$2.sby" ] || sed "s#^../../src#../../../../src#; s#^[a-z_]*\.\(sv\|v\|txt\)\$#../../&#" "$2.sby" > "work/$1/$2.sby"
    (cd "work/$1" && ../../../cap.sh sby -f "$2.sby" "$3" > log 2>&1)
}
proof() {   # what, directory, sby file, task
    if job "$2" "$3" "$4"; then echo "PROVEN   $1"; else echo "FAILED   $1 (work/$2/log)"; touch work/bad; fi
}
broken() {  # what, directory, sby file, task, source, old text, new text
    mkdir -p "work/$2"
    python3 - "../../src/$5" "work/$2/$5" "$6" "$7" <<'P' || { touch work/bad; return; }
import sys
src, dst, old, new = sys.argv[1:]
s = open(src).read()
assert s.count(old) == 1, (old, s.count(old))
open(dst, 'w').write(s.replace(old, new))
P
    sed "s#^../../src#../../../../src#; s#^[a-z_]*\.\(sv\|v\|txt\)\$#../../&#; s#^.*/src/$5#$5#" "$3.sby" > "work/$2/$3.sby"
    job "$2" "$3" "$4"
    if grep -q "DONE (FAIL" "work/$2/log"; then echo "refused  $1"
    elif grep -q "returned FAIL for induction" "work/$2/log"; then echo "refused  $1 (at the induction step)"
    else echo "MISSED   $1 (work/$2/log)"; touch work/bad; fi
}

proof "the core" core iso prove &
proof "lane 0" lane0 lane lane0 &
proof "lane 1" lane1 lane lane1 &
wait
proof "the pins" pins pins prove &
proof "(reached: h stores while its neighbour is halted in A only)" core_cover iso cover &
proof "(reached: h drives a pin while its neighbour is parked in A only)" pins_cover pins cover &
wait
broken "a debugger access that takes the next hart's fetch slot" m_steal iso refute fermata_core.v \
    'wire f_buf = buf_v && buf_hart == slot;' 'wire f_buf = buf_v;' &
broken "a halt that stops every hart, as most debuggers do" m_allstop iso refute fermata_core.v \
    'dbg[w_hart] <= 1'"'"'b1;
                    dpc[w_hart] <= w_pc;' 'dbg <= 4'"'"'hf;
                    dpc[w_hart] <= w_pc;' &
broken "a waiting hart that holds the rotation" m_hold iso refute fermata_core.v \
    'slot <= slot + 2'"'"'d1;' 'slot <= slot + {1'"'"'b0, !hold};' &
wait
broken "a pin that parks when any hart halts" m_park pins refute fermata_pins.v \
    'parked_p = en && halted[oh];' 'parked_p = en && halted != 4'"'"'d0;' &
broken "a lane that parks when any hart halts" m_lpark pins refute fermata_pins.v \
    'own[2] && halted[own[1:0]]' 'own[2] && halted != 4'"'"'d0' &
broken "a receive FIFO that another hart's read can pop" m_pop lane lane0 fermata_lane.v \
    'wire       rx_pop = re && addr == A_RXD &&' 'wire       rx_pop = raddr == A_RXD &&' &
wait
[ ! -e work/bad ]
