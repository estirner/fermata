"""Act 2 live: an emulated sensor edited while the kernel reads it.

    .venv/bin/python sim/live_act2.py [--reads 8]

The simulation serves fw/act2 (an i2c-tiny-usb adapter whose I2C bus carries
an LM75 played by hart 2) over USB/IP; a virtme-ng VM (this machine's kernel,
as root) binds the mainline i2c-tiny-usb driver, instantiates the mainline
lm75 driver at 0x48 and reads temp1_input once a second (sim/vm_i2c.sh).
After the second reading, OpenOCD sets an execute breakpoint on hart 2's
lm75_register(); the next temperature read stops the sensor between the
address and the data, its SCL park rule holds the clock low (the master hart
waits), the debugger writes 42.0 degrees into lm75_temp and resumes, and the
kernel's read, inside i2c-tiny-usb's 2 s limit, returns 42000.
"""
import argparse
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'harness'))
from ocd_tcl import OpenOcd  # noqa: E402
from live_spike import wait_for  # noqa: E402

LOGS = os.path.join(ROOT, 'sim', 'live')


def symbols():
    nm = subprocess.run(['llvm-nm', os.path.join(ROOT, 'fw', 'act2', 'fw.elf')], capture_output=True, text=True,
                        check=True).stdout
    return {l.split()[-1]: int(l.split()[0], 16) for l in nm.splitlines() if len(l.split()) == 3}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--reads', type=int, default=8)
    a = ap.parse_args()
    os.makedirs(LOGS, exist_ok=True)
    sim_log, ocd_log, vm_log = (os.path.join(LOGS, n) for n in ('act2_sim.log', 'act2_openocd.log', 'act2_vm.log'))
    for f in (sim_log, ocd_log, vm_log):
        if os.path.exists(f):
            os.remove(f)
    env = dict(os.environ, HID_LIVE='1', LIVE_IDLE_S='120', FW_IMAGE='fw/act2')
    # one whole core: the simulation is single-threaded, and the debugger's commands must fit inside the
    # driver's 2 s while the kernel waits (at half a core they took 3.3 s)
    sim = subprocess.Popen(['systemd-run', '--user', '--scope', '-p', 'CPUQuota=100%', '-q', sys.executable,
                            os.path.join(ROOT, 'sim', 'run.py'), 'hid', '--testcase', 'chip_live'],
                           stdout=open(sim_log, 'w'), stderr=subprocess.STDOUT, env=env, cwd=ROOT)
    ocd = vm = None
    r = {}
    try:
        wait_for(sim_log, 'READY:', 900, sim)
        vm = subprocess.Popen(['vng', '--run', '--user', 'root', '--network', 'user', '--memory', '1G', '--cpus', '1',
                               '--rwdir', LOGS, '--', 'sh', os.path.join(ROOT, 'sim', 'vm_i2c.sh'), str(a.reads),
                               vm_log], stdout=open(os.path.join(LOGS, 'act2_vng.log'), 'w'),
                              stderr=subprocess.STDOUT, cwd=ROOT)
        ocd = subprocess.Popen(['openocd', '-f', os.path.join(ROOT, 'sim', 'openocd-fermata.cfg'), '-l', ocd_log],
                               stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, cwd=ROOT)
        wait_for(ocd_log, 'Listening on port 3336', 900, ocd)
        sym = symbols()
        o = OpenOcd()
        o.cmd('targets fermata.hart2')
        wait_for(vm_log, 'TEMP', 1200, vm)
        while open(vm_log).read().count('TEMP') < 2:
            time.sleep(0.05)
        # Arm the breakpoint between two reads (the VM waits 1 s after each):
        # while its hart is stopped the sensor acknowledges no address, and a
        # read then fails with ENXIO, as with a real sensor that is off.
        t = time.time()
        o.cmd(f'poll off; halt; reg tselect 0; reg tdata2 {sym["lm75_register"]:#x}; '
              f'reg tdata1 {2 << 28 | 1 << 27 | 1 << 12 | 1 << 6 | 1 << 2:#x}; resume; poll on')   # execute, M mode, enter debug
        r['arm_wall_s'] = round(time.time() - t, 2)
        t = time.time()
        while o.cmd('fermata.hart2 curstate').strip() != 'halted' and time.time() - t < 120:
            time.sleep(0.05)
        r['breakpoint_wall_s'] = round(time.time() - t, 2)
        t = time.time()
        # one Tcl command, OpenOCD's polling paused: read dcsr, 42.0 degrees, the trigger off, resume
        reply = o.cmd(f'poll off; set d [reg dcsr]; mww {sym["lm75_temp"]:#x} 0x2a00; reg tdata1 0; resume; '
                      f'poll on; return $d')
        r['edit_and_resume_wall_s'] = round(time.time() - t, 2)
        try:
            r['cause'] = int(reply.split(':')[-1].strip().split()[0], 16) >> 6 & 7
        except (ValueError, IndexError):
            r['cause'] = reply.strip()[:60]
        r['halt_reason'] = [l.strip() for l in open(ocd_log, errors='replace') if 'halted due to' in l][-1:]
        print(f'breakpoint hit (cause {r["cause"]}) after {r["breakpoint_wall_s"]} s; edited and resumed in '
              f'{r["edit_and_resume_wall_s"]} s')
        vm.wait(1200)
        o.sock.sendall(b'shutdown\x1a')
        o.close()
        ocd.wait(30)
    finally:
        for p in (ocd, vm):
            if p is not None and p.poll() is None:
                p.terminate()
        try:
            sim.wait(300)
        except subprocess.TimeoutExpired:
            sim.terminate()
    text = open(vm_log).read()
    temps = [line.split()[2] for line in text.splitlines() if line.startswith('TEMP')]
    r['bus'] = next((l for l in text.splitlines() if l.startswith('BUS')), None)
    r['temps'] = temps
    r['sensors'] = [l[8:] for l in text.splitlines() if l.startswith('SENSORS') and 'temp1' in l]
    print(r)
    ok = (r.get('cause') == 2 and temps[:2] == ['25500', '25500'] and '42000' in temps
          and all(t in ('25500', '42000') for t in temps))
    print('LIVE ACT 2:', 'PASS' if ok else 'FAIL')
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
