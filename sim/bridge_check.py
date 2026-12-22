"""fw/host/jtag_bridge.py's protocol code against the simulated chip, with
OpenOCD in front: the chip boots with every hart halted and empty SRAMs
(sim/run.py spike, SPIKE_LOAD=1, live), the bridge runs in CPython with pins
that forward to the simulation's own remote_bitbang server (as the RP2350's
GPIOs would drive the pads), and OpenOCD, connected to the bridge, loads
fw/spike/fw.elf, verifies it and resumes the harts, whose counters must move.

    .venv/bin/python sim/bridge_check.py
"""
import os
import socket
import subprocess
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, 'harness'), os.path.join(ROOT, 'fw', 'host'), os.path.join(ROOT, 'sim')]
from jtag_bridge import serve  # noqa: E402
from ocd_tcl import OpenOcd  # noqa: E402
from live_spike import wait_for  # noqa: E402

LOGS = os.path.join(ROOT, 'sim', 'live')
SIM_PORT, BRIDGE_PORT = 44853, 44860


def bridge():
    """Accept OpenOCD on BRIDGE_PORT; forward pin changes to the simulation as its pads would see them."""
    chip = socket.create_connection(('127.0.0.1', SIM_PORT))
    chip.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    ls = socket.socket()
    ls.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    ls.bind(('127.0.0.1', BRIDGE_PORT))
    ls.listen(1)
    ocd, _ = ls.accept()
    ocd.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    pend = bytearray()

    def set_pins(tck, tms, tdi):                   # the GPIOs: one pad change
        pend.append(0x30 | tck << 2 | tms << 1 | tdi)

    def tdo():                                     # read the TDO pad
        chip.sendall(bytes(pend) + b'R')
        pend.clear()
        return chip.recv(1) == b'1'

    def read():
        if pend and not select_ready(ocd):         # flush pin changes before blocking on OpenOCD
            chip.sendall(bytes(pend))
            pend.clear()
        return ocd.recv(1)

    serve(read, ocd.sendall, set_pins, tdo)
    chip.close()
    ocd.close()


def select_ready(s):
    import select
    return bool(select.select([s], [], [], 0)[0])


def main():
    os.makedirs(LOGS, exist_ok=True)
    sim_log, ocd_log, cfg = (os.path.join(LOGS, n) for n in ('bridge_sim.log', 'bridge_openocd.log',
                                                             'bridge_openocd.cfg'))
    for f in (sim_log, ocd_log):                # an old log would satisfy wait_for at once
        if os.path.exists(f):
            os.remove(f)
    open(cfg, 'w').write(open(os.path.join(ROOT, 'sim', 'openocd-fermata.cfg')).read()
                         .replace(str(SIM_PORT), str(BRIDGE_PORT)))
    env = dict(os.environ, SPIKE_LIVE='1', SPIKE_JTAG_ONLY='1', SPIKE_LOAD='1', LIVE_IDLE_S='60')
    sim = subprocess.Popen(['systemd-run', '--user', '--scope', '-p', 'CPUQuota=100%', '-q', sys.executable,
                            os.path.join(ROOT, 'sim', 'run.py'), 'spike', '--testcase', 'live'],
                           stdout=open(sim_log, 'w'), stderr=subprocess.STDOUT, env=env, cwd=ROOT)
    ok, ocd = False, None
    try:
        wait_for(sim_log, 'READY:', 900, sim)
        threading.Thread(target=bridge, daemon=True).start()
        time.sleep(0.5)
        ocd = subprocess.Popen(['openocd', '-f', cfg, '-l', ocd_log], stdout=subprocess.DEVNULL,
                               stderr=subprocess.STDOUT, cwd=ROOT)
        wait_for(ocd_log, 'Listening on port 3336', 900, ocd)
        o = OpenOcd()
        o.cmd('targets fermata.hart0')
        for _ in range(120):
            if all(o.cmd(f'fermata.hart{h} curstate').strip() == 'halted' for h in range(4)):
                break
            time.sleep(0.5)
        elf = os.path.join(ROOT, 'fw', 'spike', 'fw.elf')
        t = time.time()
        r1 = o.cmd(f'load_image {elf}')
        r2 = o.cmd(f'verify_image {elf}')
        t_load = time.time() - t
        for h in range(4):
            o.cmd(f'targets fermata.hart{h}')
            o.cmd('resume')
        time.sleep(3)
        o.cmd('targets fermata.hart0')
        o.cmd('halt')
        c1 = [int(x, 16) for x in o.cmd('mdw 0x4 4').split(':')[1].split()]
        o.cmd('resume')
        time.sleep(2)
        o.cmd('halt')
        c2 = [int(x, 16) for x in o.cmd('mdw 0x4 4').split(':')[1].split()]
        print(f'through the bridge: {r1.strip().splitlines()[-1] if r1.strip() else r1!r}; '
              f'{r2.strip().splitlines()[-1] if r2.strip() else "verified"}; {t_load:.1f} s; counters {c1} -> {c2}')
        ok = 'bytes written' in r1 and 'verified' in r2.lower() and all(b > a for a, b in zip(c1[1:], c2[1:]))
        o.sock.sendall(b'shutdown\x1a')
        o.close()
        ocd.wait(30)
    finally:
        if ocd is not None and ocd.poll() is None:      # it would hold the ports against the next run
            ocd.terminate()
        try:
            sim.wait(120)
        except subprocess.TimeoutExpired:
            sim.terminate()
    print('BRIDGE:', 'PASS' if ok else 'FAIL')
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
