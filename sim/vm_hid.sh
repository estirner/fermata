#!/bin/sh
# Runs inside the virtme-ng VM as root (sim/live_chip.py starts it): attaches
# the simulated chip from the host's USB/IP server (10.0.2.2:3240 is the
# host's loopback under QEMU user networking), then reads N reports from its
# hidraw node, each stamped with the VM's wall time, and detaches.
n=${1:-8}
[ -n "$2" ] && exec > "$2" 2>&1                     # a host directory shared read-write (vng --rwdir)
modprobe vhci-hcd
ok=0
for i in $(seq 30); do                               # the VM's network may still be coming up
    usbip attach -r 10.0.2.2 -b 1-1 && { ok=1; break; }
    sleep 1
done
[ $ok = 1 ] || { echo "ATTACH FAILED"; exit 1; }
for i in $(seq 150); do [ -e /dev/hidraw0 ] && break; sleep 0.2; done
echo "HIDRAW $(ls /dev/hidraw* 2>&1)"
dmesg | grep -i -E "1209|hid-generic|usbhid|hidraw" | tail -6 | sed 's/^/DMESG /'
python3 -I -c "
import os, sys, time
fd = os.open('/dev/hidraw0', os.O_RDONLY)
t0 = time.time()
for i in range($n):
    r = os.read(fd, 64)
    print(f'REPORT {time.time() - t0:9.3f} {r.hex()}', flush=True)
"
usbip detach -p 0
echo "VM DONE"
