#!/bin/sh
# Every RTL suite, JOBS at a time (default 4), one line each; logs in
# sim/logs/. sim/all.sh [suite ...]. Firmware images are rebuilt first.
cd "$(dirname "$0")/.."
mkdir -p sim/logs
for d in spike safept hid act1 act2 gallery gallery2 gallery3; do [ -d fw/$d ] && { fw/build.sh fw/$d || exit 1; }; done
export PY=.venv/bin/python
[ $# -gt 0 ] || set -- lane phy:usb_skew phy:usb_worst phy:eth_phy sync spike hid act1 act2 safept gallery gallery2 $([ -d fw/gallery3 ] && echo gallery3)
printf '%s\n' "$@" | systemd-run --user --scope -p CPUQuota=$((${JOBS:-4} * 100))% -q xargs -P "${JOBS:-4}" -I{} sh -c '
    n={}; s=${n%%:*}; t=${n#*:}; log=sim/logs/$(echo $n | tr : _).log
    [ "$t" = "$n" ] && t= || t="--testcase $t"
    a=$(date +%s); $PY sim/run.py $s $t > $log 2>&1
    r=$(grep -o "TESTS=[0-9]* PASS=[0-9]* FAIL=[0-9]* SKIP=[0-9]*" $log | tail -1)
    case "$r" in *"FAIL=0 "*) v=pass;; *) v=FAIL;; esac
    echo "$v $n ($(($(date +%s) - a)) s) ${r:-did not run: $(tail -c 200 $log)}"' | tee sim/logs/summary.txt
! grep -q "^FAIL" sim/logs/summary.txt
