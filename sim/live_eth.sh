#!/bin/sh
# The chip's 10BASE-T port (fw/act1, hart 1) pinged by the Linux network stack,
# with no root: an unprivileged user and network namespace (unshare -Urn)
# holds tap0 at 10.77.0.1, the simulation (sim/run.py act1 --testcase
# eth_live) bridges tap0 to the chip's pins, and `ping 10.77.0.2` judges.
#   sh sim/live_eth.sh [count]
cd "$(dirname "$0")/.." || exit 1
mkdir -p sim/live
count=${1:-5}
exec unshare -Urn sh -c '
set -e
ip link set lo up
ip tuntap add dev tap0 mode tap
ip link set tap0 address 02:00:00:00:00:fe
sysctl -qw net.ipv6.conf.tap0.disable_ipv6=1 || true
ip addr add 10.77.0.1/24 dev tap0
ip link set tap0 up
ip neigh replace 10.77.0.2 lladdr 02:00:00:00:00:01 dev tap0
ETH_LIVE=1 TAP=tap0 LIVE_IDLE_S=20 .venv/bin/python sim/run.py act1 --testcase eth_live > sim/live/eth_sim.log 2>&1 &
sim=$!
for i in $(seq 900); do grep -q READY: sim/live/eth_sim.log 2>/dev/null && break; sleep 1; done
echo "simulation ready; pinging 10.77.0.2"
ping -c '"$count"' -W 10 10.77.0.2 || true
wait $sim
grep "session:" sim/live/eth_sim.log | tail -1
'
