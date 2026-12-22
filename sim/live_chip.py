"""The chip's own USB device, live: Linux holds it while gdb's debugger halts
the hart that speaks USB.

    .venv/bin/python sim/live_chip.py [--halt-s 5] [--reports 8] [--host]

By default the kernel that judges is a virtme-ng VM (this machine's kernel,
booted as root with QEMU user networking), which attaches the simulation over
USB/IP and reads reports from /dev/hidraw0 (sim/vm_hid.sh); hart 0 is halted
after the second report and resumed --halt-s seconds later, so `cat` on
hidraw simply waits and then carries on. --host attaches to this machine's
kernel instead (enumeration only: its hidraw nodes are root-only).

Starts `sim/run.py hid --testcase chip_live` (fw/hid on lane 0), attaches the
device to Linux (`sudo -n usbip attach`, allowed by
/etc/sudoers.d/usbip-harness), waits for a driver to bind and a hidraw node,
starts OpenOCD on sim/openocd-fermata.cfg, halts hart 0 (which owns lane 0)
for --halt-s seconds of wall time and resumes it. While it is halted the lane
NAKs every poll by itself (its park rule), so the kernel's interrupt URBs wait
instead of failing. Then it detaches, and checks sim/hid_session.json: no URB
failed, the bus carried NAKs while the hart was halted, and reports kept
counting after the resume. Logs go to sim/live/.
"""
import argparse
import glob
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'harness'))
from ocd_tcl import OpenOcd  # noqa: E402
from live_spike import usb_bound, wait_for  # noqa: E402

LOGS = os.path.join(ROOT, 'sim', 'live')


def hidraw():
    nodes = glob.glob('/sys/bus/usb/devices/*/*:1.0/0003:1209:0001.*/hidraw/hidraw*')
    return os.path.basename(nodes[0]) if nodes else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--halt-s', type=float, default=5.0)
    ap.add_argument('--reports', type=int, default=8)
    ap.add_argument('--host', action='store_true')
    ap.add_argument('--trigger', action='store_true',
                    help='a wire breakpoint instead of a plain halt: tmexttrigger on lane 0\'s IN tokens, '
                         'then report_n set to 0x42 before resuming')
    a = ap.parse_args()
    vm_log = os.path.join(LOGS, 'chip_vm.log')
    vm = None
    os.makedirs(LOGS, exist_ok=True)
    sim_log, ocd_log = os.path.join(LOGS, 'chip_sim.log'), os.path.join(LOGS, 'chip_openocd.log')
    for f in (sim_log, ocd_log):
        if os.path.exists(f):
            os.remove(f)
    env = dict(os.environ, HID_LIVE='1', LIVE_IDLE_S='120')
    if os.path.exists('/sys/class/net/tap0'):
        env['TAP'] = 'tap0'
    sim = subprocess.Popen(['systemd-run', '--user', '--scope', '-p', 'CPUQuota=50%', '-q', sys.executable,
                            os.path.join(ROOT, 'sim', 'run.py'), 'hid', '--testcase', 'chip_live'],
                           stdout=open(sim_log, 'w'), stderr=subprocess.STDOUT, env=env, cwd=ROOT)
    ocd = None
    attached = False
    result = {}
    try:
        wait_for(sim_log, 'READY:', 900, sim)
        t0 = time.time()
        if a.host:
            subprocess.run(['sudo', '-n', 'modprobe', 'vhci-hcd'], check=True)
            subprocess.run(['sudo', '-n', 'usbip', 'attach', '-r', '127.0.0.1', '-b', '1-1'], check=True)
            attached = True
            while time.time() - t0 < 60 and not (usb_bound() == 'usbhid' and hidraw()):
                time.sleep(0.5)
            result['driver'], result['hidraw'] = usb_bound(), hidraw()
        else:
            if os.path.exists(vm_log):
                os.remove(vm_log)
            vm = subprocess.Popen(['vng', '--run', '--user', 'root', '--network', 'user', '--memory', '1G',
                                   '--cpus', '1', '--rwdir', LOGS, '--', 'sh', os.path.join(ROOT, 'sim', 'vm_hid.sh'),
                                   str(a.reports), vm_log],
                                  stdout=open(os.path.join(LOGS, 'chip_vng.log'), 'w'), stderr=subprocess.STDOUT,
                                  cwd=ROOT)
            wait_for(vm_log, 'REPORT', 900, vm)
            text = open(vm_log).read()
            result['driver'] = 'usbhid' if 'hid-generic' in text or 'usbhid' in text else 'unknown'
            result['hidraw'] = 'hidraw0' if '/dev/hidraw0' in text else None
            wait_for(vm_log, 'REPORT', 900, vm)
            while open(vm_log).read().count('REPORT') < 2:
                time.sleep(0.2)
        print(f'1209:0001 bound to {result["driver"]}, {result["hidraw"]} after {time.time() - t0:.1f} s')

        ocd = subprocess.Popen(['openocd', '-f', os.path.join(ROOT, 'sim', 'openocd-fermata.cfg'), '-l', ocd_log],
                               stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, cwd=ROOT)
        wait_for(ocd_log, 'Listening on port 3336', 600, ocd)
        o = OpenOcd()
        o.cmd('targets fermata.hart0')
        time.sleep(2)
        t = time.time()
        if a.trigger:
            o.cmd('halt')
            o.cmd('reg tselect 0')
            o.cmd(f'reg tdata1 {7 << 28 | 1 << 27 | 1 << 6 | 1:#x}')      # tmexttrigger, input 0: lane 0's trig
            result['tdata1_set'] = o.cmd('reg tdata1 force').split(':')[-1].strip()
            o.cmd('resume')
            t = time.time()
            for _ in range(600):
                if o.cmd('fermata.hart0 curstate').strip() == 'halted':
                    break
                time.sleep(0.1)
            result['trigger_wall_s'] = round(time.time() - t, 2)
        else:
            o.cmd('halt')
        result['halt_wall_s'] = round(time.time() - t, 3)
        print(f'hart 0 (USB) halted in {result["halt_wall_s"]} s: {o.cmd("fermata.hart0 curstate").strip()}')
        dcsr = int(o.cmd('reg dcsr force').split(':')[-1].strip(), 16)
        result['dcsr_cause'] = dcsr >> 6 & 7
        if a.trigger:
            nm = subprocess.run(['llvm-nm', os.path.join(ROOT, 'fw', 'hid', 'fw.elf')], capture_output=True,
                                text=True, check=True).stdout
            addr = next(int(l.split()[0], 16) for l in nm.splitlines() if l.split()[-1] == 'report_n')
            result['report_n_before'] = o.cmd(f'mdw {addr:#x}').split(':')[-1].strip()
            o.cmd(f'mww {addr:#x} 0x42')
            o.cmd(f'reg tdata1 0')
            print(f'trigger fired: cause {result["dcsr_cause"]}, report_n {result["report_n_before"]} -> 0x42')
        open(os.path.join(LOGS, 'chip_marks.txt'), 'w').write('halt\n')
        time.sleep(a.halt_s)
        n_halted = open(vm_log).read().count('REPORT') if vm else None
        result['bound_while_halted'] = usb_bound() if a.host else 'vm'
        o.cmd('resume')
        result['reports_during_halt'] = (open(vm_log).read().count('REPORT') - n_halted) if vm else None
        print(f'resumed after {a.halt_s} s')
        if vm:
            vm.wait(900)
        else:
            time.sleep(3)
        o.sock.sendall(b'shutdown\x1a')
        o.close()
        ocd.wait(30)
    finally:
        if ocd is not None and ocd.poll() is None:
            ocd.terminate()
        if vm is not None and vm.poll() is None:
            vm.terminate()
        if attached:
            subprocess.run(['sudo', '-n', 'usbip', 'detach', '-p', '00'])
        try:
            sim.wait(300)
        except subprocess.TimeoutExpired:
            sim.terminate()

    s = json.load(open(os.path.join(ROOT, 'sim', 'hid_session.json')))
    urbs, pkts = s['urbs'], s['packets']
    failed = [u for u in urbs if u.get('status') not in (0, None)]
    naks = sum(1 for _, d, p in pkts if d == 'd2h' and p == '5a')
    reports = [bytes.fromhex(p)[1:9] for _, d, p in pkts if d == 'd2h' and p[:2] in ('c3', '4b') and len(p) == 22]
    counts = [int.from_bytes(r[:4], 'little') for r in reports if r[4:] == b'PE!\n']
    result.update(urbs=len(urbs), failed_urbs=len(failed), naks=naks, reports=len(counts),
                  counts_increase=all(b == a + 1 for a, b in zip(counts, counts[1:])))
    if vm:
        vm_reports = [line.split() for line in open(vm_log) if line.startswith('REPORT')]
        vm_counts = [int.from_bytes(bytes.fromhex(r[2])[:4], 'little') for r in vm_reports]
        result['vm_reports'] = len(vm_reports)
        result['vm_counts_consecutive'] = all(b == a + 1 for a, b in zip(vm_counts, vm_counts[1:]))
        gaps = [float(b[1]) - float(a[1]) for a, b in zip(vm_reports, vm_reports[1:])]
        result['vm_longest_gap_s'] = round(max(gaps), 2) if gaps else None
        result['vm_counts'] = vm_counts
        if a.trigger:
            # The halt comes after the triggering IN transaction, whose ACK may still wait in the RX FIFO: the
            # firmware then counts it once more on resume, so the next report is the edit or the edit + 1
            k = next((i for i, c in enumerate(vm_counts) if c >= 0x42), -1)
            result['edited_report_seen'] = k > 0 and vm_counts[k] in (0x42, 0x43)
            result['vm_counts_consecutive'] = k > 0 and all(b == a + 1 for a, b in zip(vm_counts[:k], vm_counts[1:k])) \
                and all(b == a + 1 for a, b in zip(vm_counts[k:], vm_counts[k + 1:]))
    print(json.dumps(result, indent=1))
    ok = (result['driver'] == 'usbhid' and result['hidraw'] and not failed
          and result['dcsr_cause'] == (2 if a.trigger else 3))
    if vm:
        ok = ok and naks > 0 and result['vm_reports'] == a.reports and result['vm_counts_consecutive'] \
            and result['reports_during_halt'] == 0
    print('LIVE CHIP:', 'PASS' if ok else 'FAIL')
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
