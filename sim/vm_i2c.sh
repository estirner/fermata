#!/bin/sh
# Runs inside the virtme-ng VM as root (sim/live_act2.py starts it): attaches
# the simulated chip (fw/act2, an i2c-tiny-usb adapter) from the host's USB/IP
# server, lets the mainline i2c-tiny-usb driver bind, instantiates the mainline
# lm75 driver at 0x48 on that bus, and reads the temperature N times, a second
# apart, stamped with the VM's wall time; then `sensors`, and detach.
n=${1:-6}
[ -n "$2" ] && exec > "$2" 2>&1
modprobe vhci-hcd
modprobe i2c-dev
ok=0
for i in $(seq 30); do
    usbip attach -r 10.0.2.2 -b 1-1 && { ok=1; break; }
    sleep 1
done
[ $ok = 1 ] || { echo "ATTACH FAILED"; exit 1; }
bus=
for i in $(seq 300); do
    for d in /sys/bus/i2c/devices/i2c-*; do
        grep -q "i2c-tiny-usb" "$d/name" 2>/dev/null && bus=${d##*i2c-}
    done
    [ -n "$bus" ] && break
    sleep 0.2
done
echo "BUS i2c-$bus: $(cat /sys/bus/i2c/devices/i2c-$bus/name 2>&1)"
dmesg | grep -i -E "i2c-tiny-usb|1c40" | tail -4 | sed 's/^/DMESG /'
modprobe lm75
echo lm75 0x48 > /sys/bus/i2c/devices/i2c-$bus/new_device
t=
for i in $(seq 300); do
    t=$(ls /sys/bus/i2c/devices/$bus-0048/hwmon/hwmon*/temp1_input 2>/dev/null | head -1)
    [ -n "$t" ] && break
    sleep 0.2
done
dmesg | grep -i lm75 | tail -2 | sed 's/^/DMESG /'
echo "HWMON $t"
python3 -I -c "
import time
t0 = time.time()
for i in range($n):
    try:
        v = open('$t').read().strip()
    except OSError as e:
        v = 'error ' + str(e)
    print(f'TEMP {time.time() - t0:8.2f} {v}', flush=True)
    time.sleep(1)
"
sensors 2>&1 | sed 's/^/SENSORS /'
usbip detach -p 0
echo "VM DONE"
