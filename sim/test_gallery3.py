"""The clocked gallery (fw/gallery3): the chip as a SPI flash that the real
flashrom reads, erases, writes and verifies, and at the same time as a SPI
master and an I2S source.

flashrom talks serprog to harness/serprog_server.py; every SPI operation it
asks for is played on the chip's pins by sim/spi_player.v. flashrom identifies
the chip by its JEDEC ID, reads a sector, and writes an image that differs
in one page, which takes a sector erase and a page program. That write runs
under a wire breakpoint on the erase command: the hart halts in the debugger,
the lane goes on answering the status register with "busy" while it is halted,
flashrom waits, and after the resume it finishes and verifies.
sigrok's decoders judge both SPI buses and the I2S tone (gallery_judge.judge3).

FERMATA_FLASHROM names the flashrom binary; FLASH_FULL=1 also reads the whole
64 KB; FLASH_HZ is the SPI clock flashrom asks for (default 1000000).
"""
import json
import os
import queue
import subprocess
import threading
import time

import cocotb
from cocotb.triggers import Timer
from cocotb.utils import get_sim_time

from test_usb_dut import start

LOG = os.environ.get('WIRELOG', '')
FLASHROM = os.environ.get('FERMATA_FLASHROM', os.path.expanduser(
    '~/.local/share/fermata/flashrom/root/usr/bin/flashrom'))
HZ = int(os.environ.get('FLASH_HZ', 1000000))
REGION = (0x3000, 0x4000)                       # sector 3
NEW_PAGE = 0x3400
TEXT = b'Written by flashrom into a chip that a debugger was holding still. '
STAT_POLLS = 6                                  # answered from the halted hart's lane before it resumes


def factory(a):
    return (a >> 8 ^ a) & 0xff


def flashrom(port, d, *args):
    """One flashrom run: (exit status, its output)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith('PYTHON') and k != 'LD_PRELOAD'}
    lib = os.path.join(os.path.dirname(os.path.dirname(FLASHROM)), 'lib')
    env['LD_LIBRARY_PATH'] = lib
    r = subprocess.run([FLASHROM, '-p', f'serprog:ip=127.0.0.1:{port},spispeed={HZ}', *args], cwd=d,
                       capture_output=True, text=True, timeout=1200, env=env)
    return r.returncode, r.stdout + r.stderr


@cocotb.test()
async def gallery3(dut):
    from dm_driver import DebugModule
    from serprog_server import SerprogServer
    log = dut._log
    assert LOG, 'run with WIRELOG=<path> (sim/run.py gallery3 sets it)'
    d = os.path.dirname(LOG)
    dut.sp_en.value = 1
    dut.sp_go.value = 0
    dut.sp_tx.value = 0
    dut.sp_ntx.value = 0
    dut.sp_nrx.value = 0
    dut.sp_half.value = 500
    await start(dut, own_clock=True)
    dut.eth_rx.value = 0
    dm = DebugModule(dut)
    await dm.start()
    for h in range(4):
        if await dm.halted(h):
            await dm.resume(h)
    await Timer(100, unit='us')

    srv = SerprogServer()
    srv.start()
    half = 500
    counts = dict(ops=0, bytes=0, busy=0)

    async def spi(w, nr):
        dut.sp_tx.value = int.from_bytes(w, 'little')
        dut.sp_ntx.value = len(w)
        dut.sp_nrx.value = nr
        dut.sp_half.value = half
        await Timer(1, unit='ns')
        dut.sp_go.value = 1
        await Timer((len(w) + nr) * 16 * half + 4 * half, unit='ns')
        while not int(dut.sp_done.value):
            await Timer(half, unit='ns')
        rx = int(dut.sp_rx.value).to_bytes(520, 'little')[:nr]
        dut.sp_go.value = 0
        await Timer(5, unit='us')               # a programmer's gap between operations
        counts['ops'] += 1
        counts['bytes'] += len(w) + nr
        return rx

    async def serve(job, on_op=None):
        """Runs `job` (a flashrom call) in a thread and its operations on the wire."""
        nonlocal half
        box = {}

        def work():
            try:
                box['r'] = job()
            except Exception as e:              # noqa: BLE001  the simulation reports it
                box['r'] = (-1, repr(e))
        t = threading.Thread(target=work, daemon=True)
        t.start()
        while t.is_alive() or not srv.ops.empty():
            try:
                kind, args, reply = srv.ops.get(timeout=0.05)
            except queue.Empty:
                continue
            if kind == 'spi':
                rx = await spi(*args)
                if on_op:
                    await on_op(args[0], rx)
                reply(rx)
            elif kind == 'delay':
                # flashrom waits 10 ms between polls and 100 ms before a read; a wait changes nothing on the
                # wire, so the bench keeps 3 ms of it (longer than this chip's longest busy time, 2 ms)
                await Timer(min(max(args, 1), 3000), unit='us')
                reply(b'')
            else:
                half = max(1, round(0.5e9 / args))
                reply(round(0.5e9 / half))
        return box['r']

    def check(r, what, *words):
        ok = r[0] == 0 and all(w in r[1] for w in words)
        with open(os.path.join(d, 'flashrom.txt'), 'a') as f:
            f.write(f'## {what}\n{r[1]}\n')
        assert ok, f'{what}: exit {r[0]}\n{r[1]}'

    for f in ('flashrom.txt', 'dump.bin', 'after.bin'):
        if os.path.exists(os.path.join(d, f)):
            os.remove(os.path.join(d, f))
    with open(os.path.join(d, 'layout.txt'), 'w') as f:
        f.write(f'{REGION[0]:08x}:{REGION[1] - 1:08x} region\n')
    sel = ('-c', 'GD25Q512', '-l', 'layout.txt', '-i', 'region')
    w0 = time.perf_counter()

    # 1. Which chip is this? flashrom tries every chip it knows
    check(await serve(lambda: flashrom(srv.port, d)), 'probe', 'Found GigaDevice flash chip "GD25Q512" (64 kB, SPI)')
    log.info(f'flashrom found a GigaDevice GD25Q512 after {counts["ops"]} operations')

    # 2. Read one sector (or everything) and compare with the factory content
    if os.environ.get('FLASH_FULL') == '1':
        check(await serve(lambda: flashrom(srv.port, d, '-c', 'GD25Q512', '-r', 'dump.bin')), 'full read', 'done')
        lo, hi = 0, 0x10000
    else:
        check(await serve(lambda: flashrom(srv.port, d, *sel, '-r', 'dump.bin')), 'read', 'done')
        lo, hi = REGION
    with open(os.path.join(d, 'dump.bin'), 'rb') as f:
        dump = f.read()
    assert len(dump) == 0x10000 and dump[lo:hi] == bytes(factory(a) for a in range(lo, hi)), 'the read differs'
    log.info(f'flashrom read {hi - lo} bytes, all correct')

    # 3. Write: sector 3 blank but for one page, with a breakpoint on the erase command
    image = bytearray(factory(a) for a in range(0x10000))
    image[0x3000:0x4000] = b'\xff' * 0x1000
    image[NEW_PAGE:NEW_PAGE + 256] = (TEXT * 4)[:256]
    with open(os.path.join(d, 'new.bin'), 'wb') as f:
        f.write(image)
    await dm.halt(0)
    await dm.csr_write(0x7a1, 7 << 28 | 1 << 27 | 1 << 6)       # tmexttrigger on lane 0's trigger
    await dm.resume(0)
    halt = dict(at=None, busy=0, cause=None, resumed=None)

    async def on_op(w, rx):
        if w[0] == 0x20 and halt['at'] is None:
            for _ in range(20):
                if int(dut.halted0.value):
                    break
                await Timer(1, unit='us')
            assert int(dut.halted0.value), 'the erase command did not halt the hart'
            halt['at'] = get_sim_time('ns')
            halt['cause'] = await dm.csr_read(0x7b0) >> 6 & 7
        elif w[0] == 0x05 and halt['at'] and not halt['resumed']:
            assert rx[0] & 1, f'a halted flash chip answered {rx.hex()}, not busy'
            assert int(dut.halted0.value)
            halt['busy'] += 1
            if halt['busy'] == STAT_POLLS:
                await dm.csr_write(0x7a1, 0)
                await dm.resume(0)
                halt['resumed'] = get_sim_time('ns')

    r = await serve(lambda: flashrom(srv.port, d, *sel, '-N', '-w', 'new.bin'), on_op)
    check(r, 'write', 'VERIFIED')
    assert halt['resumed'] and halt['cause'] == 2, halt
    log.info(f'flashrom wrote and verified; its erase command halted hart 0 (cause {halt["cause"]}), and '
             f'{halt["busy"]} status reads over {(halt["resumed"] - halt["at"]) / 1e6:.2f} ms got "busy" from the lane')

    # 4. Read back with a fresh flashrom, and compare here
    check(await serve(lambda: flashrom(srv.port, d, *sel, '-r', 'after.bin')), 'read back', 'done')
    with open(os.path.join(d, 'after.bin'), 'rb') as f:
        after = f.read()
    assert after[REGION[0]:REGION[1]] == bytes(image[REGION[0]:REGION[1]]), 'the write differs'
    t_end = get_sim_time('ns')

    nm = subprocess.run(['llvm-nm', os.path.join(os.environ['FW_DIR'], 'fw.elf')], capture_output=True,
                        text=True).stdout
    sym = {x.split()[-1]: int(x.split()[0], 16) for x in nm.splitlines() if len(x.split()) == 3}
    await dm.halt(0)
    fw = {v: await dm.mem_read(sym[v]) for v in ('fl_reads', 'fl_programs', 'fl_erases', 'fl_lost', 'm_runs')}
    await dm.resume(0)
    log.info(f'{counts["ops"]} SPI operations, {counts["bytes"]} bytes at {0.5e3 / half:.2f} MHz, '
             f'{t_end / 1e6:.0f} ms simulated in {time.perf_counter() - w0:.0f} s; firmware: {fw}')
    assert fw['fl_erases'] == 1 and fw['fl_programs'] == 1 and fw['fl_lost'] == 0 and fw['m_runs'] > 2, fw

    import gallery_judge
    with open(os.path.join(d, 'marks.json'), 'w') as f:
        json.dump(dict(end=t_end, fw=fw, halt=halt, new_page=NEW_PAGE, text=(TEXT * 4)[:256].hex()), f)
    v = gallery_judge.judge3(d)
    for k, x in v.items():
        log.info(f'judge {k}: {x}')
    bad = [k for k, x in v.items() if not x['ok']]
    assert not bad, f'judges disagree: {bad}'
