"""The week-1 spike, end to end: one simulation, Linux and OpenOCD at once.

    .venv/bin/python sim/live_spike.py [--no-usb] [--load]

Starts `sim/run.py spike --testcase live`, attaches the reference USB device
to Linux (`sudo -n usbip attach`, allowed by /etc/sudoers.d/usbip-harness),
starts OpenOCD on sim/openocd-fermata.cfg, and then, through OpenOCD's Tcl
port, halts and resumes hart 0 while the other harts run and usbhid holds the
device. It prints the wall time of each debugger operation, checks that the
halted hart's counter stands still while the others move, and tears it all
down (OpenOCD shutdown, usbip detach, which ends the simulation). Logs go to
sim/live/. With --load the chip boots with every hart halted and both SRAMs
empty, and OpenOCD loads fw/spike/fw.elf through the debug port before the
harts start, as on silicon, which has no ROM.
"""
import argparse
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'harness'))
from ocd_tcl import OpenOcd  # noqa: E402

LOGS = os.path.join(ROOT, 'sim', 'live')


def wait_for(path, text, timeout, proc=None):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if os.path.exists(path) and text in open(path, errors='replace').read():
            return
        if proc is not None and proc.poll() is not None:
            raise SystemExit(f'{proc.args[0]} exited with {proc.returncode}; see {path}')
        time.sleep(0.5)
    raise SystemExit(f'timed out waiting for "{text}" in {path}')


def usb_bound():
    for d in os.listdir('/sys/bus/usb/devices'):
        p = f'/sys/bus/usb/devices/{d}'
        try:
            if open(f'{p}/idVendor').read().strip() == '1209' and open(f'{p}/idProduct').read().strip() == '0001':
                drv = f'{p}/{d}:1.0/driver'
                return os.path.basename(os.readlink(drv)) if os.path.exists(drv) else 'no driver'
        except OSError:
            continue
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--no-usb', action='store_true', help='leave the USB device unattached')
    ap.add_argument('--load', action='store_true', help='boot halted and load the firmware through OpenOCD')
    a = ap.parse_args()
    os.makedirs(LOGS, exist_ok=True)
    sim_log, ocd_log = os.path.join(LOGS, 'sim.log'), os.path.join(LOGS, 'openocd.log')
    for f in (sim_log, ocd_log):
        if os.path.exists(f):
            os.remove(f)
    env = dict(os.environ, SPIKE_LIVE='1', LIVE_IDLE_S='300', SPIKE_JTAG_ONLY='1' if a.no_usb else '0',
               SPIKE_LOAD='1' if a.load else '0')
    if os.path.exists('/sys/class/net/tap0'):
        env['TAP'] = 'tap0'
    sim = subprocess.Popen([sys.executable, os.path.join(ROOT, 'sim', 'run.py'), 'spike', '--testcase', 'live'],
                           stdout=open(sim_log, 'w'), stderr=subprocess.STDOUT, env=env, cwd=ROOT)
    ocd = None
    attached = False
    try:
        wait_for(sim_log, 'READY:', 600, sim)
        if not a.no_usb:
            subprocess.run(['sudo', '-n', 'modprobe', 'vhci-hcd'], check=True)
            subprocess.run(['sudo', '-n', 'usbip', 'attach', '-r', '127.0.0.1', '-b', '1-1'], check=True)
            attached = True
        t0 = time.time()
        ocd = subprocess.Popen(['openocd', '-f', os.path.join(ROOT, 'sim', 'openocd-fermata.cfg'), '-l', ocd_log],
                               stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, cwd=ROOT)
        wait_for(ocd_log, 'Listening on port 3336', 600, ocd)
        print(f'OpenOCD examined 4 harts in {time.time() - t0:.1f} s')
        if attached:
            time.sleep(2)
            print(f'USB device 1209:0001 bound to: {usb_bound()}')

        o = OpenOcd()
        o.cmd('targets fermata.hart0')

        def timed(c):
            t = time.time()
            r = o.cmd(c)
            return r, time.time() - t

        def counters():
            r = o.cmd('mdw 0x4 4')
            return [int(x, 16) for x in r.split(':')[1].split()]

        if a.load:
            # On a busy machine OpenOCD's first poll of the harts can come after
            # 'Listening'; a load before it writes nothing and the harts then
            # run an empty SRAM (illegal instruction, cause 7)
            for _ in range(120):
                states = [o.cmd(f'fermata.hart{h} curstate').strip() for h in range(4)]
                if all(s == 'halted' for s in states):
                    break
                time.sleep(0.5)
            print('states before load:', states)
            elf = os.path.join(ROOT, 'fw', 'spike', 'fw.elf')
            r, t_load = timed(f'load_image {elf}')
            print(f'load_image: {r.strip()} ({t_load:.1f} s)')
            if 'bytes written' not in r:
                raise RuntimeError(f'load_image wrote nothing: {r.strip()!r}')
            r, t_verify = timed(f'verify_image {elf}')
            print(f'verify_image: {r.strip().splitlines()[-1] if r.strip() else "ok"} ({t_verify:.1f} s)')
            for h in range(4):
                o.cmd(f'targets fermata.hart{h}')
                o.cmd('resume')
            o.cmd('targets fermata.hart0')
            time.sleep(1)
        print(o.cmd('targets').strip())
        state = o.cmd('fermata.hart0 curstate').strip()
        if state != 'halted':
            timed('halt')
        rows = []
        for _ in range(3):
            _, t_resume = timed('resume')
            time.sleep(0.5)
            _, t_halt = timed('halt')
            pc, t_pc = timed('reg pc')
            _, t_regs = timed('reg')
            t = time.time()
            c = counters()
            rows.append((t_resume, t_halt, t_pc, t_regs, time.time() - t, pc.strip(), c))
        for r in rows:
            print(f'resume {r[0]:.3f} s, halt {r[1]:.3f} s, pc {r[2]:.3f} s, all registers {r[3]:.3f} s, '
                  f'4 words {r[4]:.3f} s; {r[5]}; counters {r[6]}')
        # Debug-mode checks: a step halts with cause 4; OpenOCD set ebreakm on
        # every hart it examined; the register list of an E target
        def dcsr(h):
            o.cmd(f'targets fermata.hart{h}')
            v = int(o.cmd('reg dcsr force').split(':')[-1].strip(), 16)
            return v, (v >> 6) & 7, (v >> 15) & 1
        o.cmd('targets fermata.hart0')
        o.cmd('step')
        v, cause, _ = dcsr(0)
        print(f'after a step: dcsr {v:#010x}, cause {cause}' + ('' if cause == 4 else '  STEP CAUSE WRONG'))
        for h in (1, 2, 3):
            o.cmd(f'targets fermata.hart{h}')
            o.cmd('halt')
            v, cause, ebreakm = dcsr(h)
            o.cmd(f'reg dcsr {v | 1 << 15:#x}')               # set ebreakm through the debug port
            v2, _, ebreakm2 = dcsr(h)
            print(f'hart {h}: dcsr {v:#010x}, ebreakm {ebreakm}; after writing ebreakm: {v2:#010x}, ebreakm {ebreakm2}')
            if not ebreakm2:
                print(f'DCSR WRITE FAILED on hart {h}')
            o.cmd(f'reg dcsr {v:#x}')
            o.cmd('resume')
        o.cmd('targets fermata.hart0')
        regs = o.cmd('reg')
        print('register list has x16-x31:', any(f'x{n} ' in regs or f'(/32): ' in regs and f' x{n}' in regs
                                                for n in range(16, 32)), '; a6 present:', ' a6 ' in regs)
        c1 = counters()
        time.sleep(3)
        c2 = counters()
        moved = [b - a for a, b in zip(c1, c2)]
        print(f'hart 0 halted for 3 s of wall time: counters moved by {moved}')
        if moved[0] != 0 or min(moved[1:]) <= 0:
            print('ISOLATION FAILED')
        if attached:
            print(f'USB device 1209:0001 bound to: {usb_bound()}')
        o.cmd('resume')
        o.sock.sendall(b'shutdown\x1a')
        o.close()
        ocd.wait(30)
    finally:
        if ocd is not None and ocd.poll() is None:
            ocd.terminate()
        if attached:
            subprocess.run(['sudo', '-n', 'usbip', 'detach', '-p', '00'])
        try:
            sim.wait(120)
        except subprocess.TimeoutExpired:
            subprocess.run(['pkill', '-x', 'tb_spike'])      # the simulator, not this script
            sim.terminate()
    print(open(sim_log).read().rsplit('session:', 1)[-1].splitlines()[0] if 'session:' in open(sim_log).read()
          else 'no session summary')


if __name__ == '__main__':
    main()
