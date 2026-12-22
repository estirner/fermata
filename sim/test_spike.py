"""Week-1 spike: Fermata's debug port and the reference USB device together.

`core_runs` checks the core alone: the spike firmware (fw/spike) counts on
every hart, and hart 0 shows its count on the GPIO pins.

`live` (SPIKE_LIVE=1) serves OpenOCD's remote_bitbang on 127.0.0.1:44853 and
the reference HID device over USB/IP on 127.0.0.1:3240 from the same
simulation, so gdb can halt and resume harts while Linux holds the device.
With TAP=tap0 the reference 10BASE-T transmitter's echo requests go into the
TAP device and the kernel's replies are counted. The simulation advances
while a URB is waiting, the debugger has bytes to process or Ethernet is on,
and stands still otherwise. The session ends when the device is detached
(or, with SPIKE_JTAG_ONLY=1, when OpenOCD disconnects) or after LIVE_IDLE_S
seconds with nothing to do.
"""
import collections
import json
import os
import subprocess
import time

import cocotb
from cocotb.triggers import ClockCycles, Timer
from cocotb.utils import get_sim_time

import eth10 as E
import jtag_bitbang
from test_eth_tap import burst
from test_usb_dut import start
from usbip_live import LiveUsb, probe
from usbip_server import UsbipServer

SIM = os.path.dirname(os.path.abspath(__file__))
FW = os.environ.get('FW_DIR', os.path.join(os.path.dirname(SIM), 'fw', 'spike'))
ETH_COUNT = 200                         # tb_spike's echo requests, one per 20 ms of simulated time


def symbol(name):
    out = subprocess.run(['llvm-nm', os.path.join(FW, 'fw.elf')], capture_output=True, text=True, check=True)
    for line in out.stdout.splitlines():
        addr, _, sym = line.split()
        if sym == name:
            return int(addr, 16)
    raise KeyError(name)


_SRAMS = {}


def sram(dut, name):
    """An SRAM model's array: chip.soc.<name> in the RTL; in the hardened
    netlist (sim/run.py spike_gl) the flat instance \\soc.<name> , found by
    walking the hierarchy because a lookup by name splits at its dot."""
    if name not in _SRAMS:
        try:
            _SRAMS[name] = dut.chip.soc[name].i_SRAM_1P_behavioral_bm_bist.memory
        except (AttributeError, KeyError):
            h = _child(dut.chip, f'soc.{name}')
            _SRAMS[name] = _child(_child(h, 'i_SRAM_1P_behavioral_bm_bist'), 'memory')
    return _SRAMS[name]


def _child(h, name):
    return next(c for c in h if c._name == name)


def dmem_word(dut, addr):
    return int(sram(dut, 'dmem')[addr >> 2].value)


GL = os.environ.get('GL_TEST') == '1'                       # the hardened netlist (sim/run.py spike_gl)
LOAD = os.environ.get('SPIKE_LOAD') == '1'                   # empty SRAMs: the debugger loads the firmware
HALTED = GL or LOAD or os.environ.get('SPIKE_HALTED') == '1'  # harts leave reset halted, as the chip does


@cocotb.test(skip=os.environ.get('SPIKE_LIVE') == '1' or HALTED)
async def core_runs(dut):
    await start(dut, own_clock=True)
    counters = symbol('counters')
    await ClockCycles(dut.clk, 2000)
    c0 = [dmem_word(dut, counters + 4 * h) for h in range(4)]
    await ClockCycles(dut.clk, 20000)
    c1 = [dmem_word(dut, counters + 4 * h) for h in range(4)]
    dut._log.info(f'counters {c0} -> {c1}, gpio {int(dut.gpio.value)}')
    assert all(b - a == 20 for a, b in zip(c0, c1)), (c0, c1)
    assert int(dut.gpio.value) == c1[0] & 0x7f


async def ethernet(dut, tap, stats, log):
    """Decode each frame on td_p/td_n, hand it to the kernel, wait for its echo reply."""
    want = E.echo_request()
    while True:
        edges, t_end = await burst(dut)
        frame = E.frame_from_bits(E.manchester_decode(edges, t_end))
        if frame is None:
            stats['other bursts'] += 1
            continue
        body, fcs = frame[:len(want)], frame[len(want):len(want) + 4]
        if E.crc32(body) != int.from_bytes(fcs, 'little') or body != want:
            stats['bad frames'] += 1
            continue
        stats['frames'] += 1
        tap.write(body)
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            f = tap.read()
            p = E.parse_ipv4_icmp(f) if f else None
            if p and p[2] == 0 and p[0] == E.TAP_IP and p[1] == E.DUT_IP:
                stats['kernel replies'] += 1
                break
            await Timer(5, unit='us')
        else:
            stats['no reply'] += 1


@cocotb.test(skip=os.environ.get('SPIKE_LIVE') != '1')
async def live(dut):
    log = dut._log
    host = await start(dut, own_clock=True)
    jtag = jtag_bitbang.start(dut, port=int(os.environ.get('JTAG_PORT', 44853)), log=log.info)
    device, interfaces, endpoints = await probe(host, log.info)
    server = UsbipServer(device, interfaces, port=int(os.environ.get('USBIP_PORT', 3240)), log=log.info)
    server.start()
    server.ready.wait(5)
    log.info('READY: remote_bitbang on 127.0.0.1:44853, USB/IP on 127.0.0.1:3240')

    jtag_only = os.environ.get('SPIKE_JTAG_ONLY') == '1'
    eth = collections.Counter()
    tap = E.Tap(os.environ['TAP']) if os.environ.get('TAP') else None
    if tap:
        cocotb.start_soon(ethernet(dut, tap, eth, log.info))

    async def idle():
        if jtag_only and jtag.connections and jtag.conn is None:
            live.detached = True                     # OpenOCD has gone: end the session
            return True
        eth_on = tap is not None and int(dut.frames_sent.value) < ETH_COUNT
        if jtag.pending(0.0 if eth_on else 0.05):
            await Timer(8, unit='us')
            return True
        if eth_on:
            await Timer(8, unit='us')               # pings still to come: keep time moving
        return False

    live = LiveUsb(host, server, endpoints, log.info)
    await live.run(idle_limit=float(os.environ.get('LIVE_IDLE_S', 900)), idle=idle)

    server.close()
    jtag.close()
    out = os.path.join(SIM, 'spike_session.json')
    with open(out, 'w') as fh:
        json.dump(dict(urbs=live.record, ethernet=dict(eth), jtag_tck_cycles=jtag.tck_cycles, jtag_batches=jtag.batches,
                       jtag_samples=jtag.samples, jtag_connections=jtag.connections), fh, indent=1)
    if tap:
        tap.close()
    log.info(f'session: {dict(live.counts)}; ethernet {dict(eth)}; {jtag.tck_cycles} TCK cycles, {jtag.samples} TDO samples in '
             f'{jtag.batches} batches over {jtag.connections} OpenOCD connections (player {jtag.t_play:.1f} s, '
             f'reply to next batch {jtag.t_peer:.1f} s); written to {out}')
    if jtag_only:
        assert jtag.batches, 'OpenOCD sent nothing'
    else:
        assert any(r.get('status') == 0 for r in live.record), 'the kernel submitted no successful URB'



@cocotb.test(skip=os.environ.get('SPIKE_LIVE') == '1')
async def dmi_transport(dut):
    """IDCODE, DTMCS, and DMI accesses through Hazard3's transport and the
    TCK-to-clk bridge: an access needs five Run-Test/Idle cycles before the
    next scan, one more than the DTMCS idle hint of 4, and OpenOCD adds the
    difference by itself."""
    from jtag_driver import IR_DTMCS, IR_IDCODE, JtagDriver
    await start(dut, own_clock=True)
    j = JtagDriver(dut)
    await j.reset()
    await j.set_ir(IR_IDCODE)
    assert await j.dr(0, 32) == 0x1fe4a001
    await j.set_ir(IR_DTMCS)
    dtmcs = await j.dr(0, 32)
    assert dtmcs & 0xf == 1 and (dtmcs >> 4) & 0x3f == 7, hex(dtmcs)      # version 1, abits 7
    needed = None
    for idle in range(8):
        await j.set_ir(IR_DTMCS)
        await j.dr(1 << 16, 32)                                          # dmireset
        await j.dmi(2, 0x10, 1, idle)                                    # dmcontrol.dmactive = 1
        st, _, _ = await j.dmi(1, 0x11, 0, idle)                         # read dmstatus
        st2, _, dmstatus = await j.dmi(0, 0, 0, idle)
        if st == 0 and st2 == 0 and needed is None:
            needed = idle
            assert dmstatus & 0xf == 2 and dmstatus & (1 << 22), hex(dmstatus)   # version 0.13, impebreak
    dut._log.info(f'a DMI access needs {needed} idle cycles')
    assert needed is not None and (needed == 5 or 'JTAG_HALF' in os.environ)      # fewer clocks a TCK, more cycles


@cocotb.test(skip=os.environ.get('SPIKE_LIVE') == '1' or not HALTED or LOAD)
async def debug_resume(dut):
    """The chip as built: every hart leaves reset halted (BOOT_HALTED 4'b1111)
    with the firmware preloaded. Over JTAG the debug module sees four halted
    harts, resumes them in one write (hart array mask), and they count; hart 2
    is halted alone while harts 0, 1 and 3 keep counting, its sp and a0 are
    read with abstract commands, and it resumes. The data memory, the GPIO pins and
    the register read are written to sim/debug_snapshot_{gl,rtl}.json, so the
    netlist can be compared with the RTL word for word."""
    from dm_driver import ALLHALTED, ALLRESUMEACK, ALLRUNNING, HALTREQ, RESUMEREQ, DebugModule
    log = dut._log
    await start(dut, own_clock=True)
    dm = DebugModule(dut)
    counters = symbol('counters')

    def count():
        return [dmem_word(dut, counters + 4 * h) for h in range(4)]

    snap = {}
    await dm.start()
    await dm.select(mask=0xf)                                    # hart 0 and the mask: all four
    await dm.until(ALLHALTED, 'not all halted at boot')
    c = count()
    assert c == [0, 0, 0, 0], c
    await ClockCycles(dut.clk, 5000)
    assert count() == c, 'a halted hart counted'

    await dm.select(mask=0xf, extra=RESUMEREQ)
    await dm.until(ALLRESUMEACK | ALLRUNNING, 'not all resumed')
    await ClockCycles(dut.clk, 3000)
    c0 = count()
    await ClockCycles(dut.clk, 20000)
    c1 = count()
    log.info(f'running: counters {c0} -> {c1}, gpio {int(dut.gpio.value)}')
    assert all(b - a == 20 for a, b in zip(c0, c1)), (c0, c1)
    assert int(dut.gpio.value) == c1[0] & 0x7f
    snap['running'] = [c0, c1]

    await dm.select(2, extra=HALTREQ)                            # hart 2 alone (hasel cleared)
    await dm.until(ALLHALTED, 'hart 2 did not halt')
    await dm.select(2)
    sp, a0 = await dm.gpr(2), await dm.gpr(10)
    log.info(f'hart 2 halted, sp {sp:#x}, a0 {a0}')
    assert sp == 0x800 - 256 * 2 and a0 == 2, (hex(sp), a0)      # crt0's stack; hart_main keeps no frame
    h0 = count()
    await ClockCycles(dut.clk, 20000)
    h1 = count()
    log.info(f'hart 2 halted: counters {h0} -> {h1}')
    assert h1[2] == h0[2] and all(h1[h] - h0[h] == 20 for h in (0, 1, 3)), (h0, h1)
    snap['hart2_halted'] = [h0, h1]
    snap['hart2_sp_a0'] = [sp, a0]

    await dm.select(2, extra=RESUMEREQ)
    await dm.until(ALLRESUMEACK | ALLRUNNING, 'hart 2 did not resume')
    await ClockCycles(dut.clk, 20000)
    r = count()
    log.info(f'hart 2 resumed: counters {r}')
    assert r[2] > h1[2] and all(r[h] - h1[h] >= 20 for h in (0, 1, 3)), (h1, r)
    snap['resumed'] = r

    mem = sram(dut, 'dmem')
    snap['dmem'] = [int(mem[i].value) for i in range(512)]
    snap['gpio'] = int(dut.gpio.value)
    snap['sim_time_ns'] = get_sim_time('ns')
    out = os.path.join(SIM, f'debug_snapshot_{"gl" if GL else "rtl"}.json')
    with open(out, 'w') as fh:
        json.dump(snap, fh)
    log.info(f'snapshot written to {out}')


@cocotb.test(skip=os.environ.get('SPIKE_LIVE') == '1' or not LOAD)
async def debug_load(dut):
    """Silicon's start: empty SRAMs and every hart halted. The firmware goes in
    through hart 0's program buffer (dm_driver.load, one DMI scan a word, into
    both SRAMs), the SRAMs are compared with the image, and the four harts are
    resumed together and must count."""
    from dm_driver import ALLHALTED, ALLRESUMEACK, ALLRUNNING, RESUMEREQ, DebugModule, elf_segments
    log = dut._log
    await start(dut, own_clock=True)
    dm = DebugModule(dut)
    await dm.start()
    await dm.select(mask=0xf)
    await dm.until(ALLHALTED, 'not all halted at boot')
    await dm.select(0)
    segs = elf_segments(os.path.join(FW, 'fw.elf'))
    t0, w0 = get_sim_time('ns'), time.perf_counter()
    n = await dm.load(segs)
    t1, w1 = get_sim_time('ns'), time.perf_counter()
    log.info(f'loaded {n} words in {(t1 - t0) / 1e3:.1f} us of chip time ({w1 - w0:.1f} s wall)')

    for addr, seg in segs:
        for k in range(len(seg) // 4):
            want = int.from_bytes(seg[4 * k:4 * k + 4], 'little')
            a = addr + 4 * k
            if a >= 0x10000:
                i = (a - 0x10000) >> 2
                got = int(sram(dut, 'imem_even')[i].value) | int(sram(dut, 'imem_odd')[i].value) << 16
            else:
                got = int(sram(dut, 'dmem')[a >> 2].value)
            assert got == want, f'{a:#x}: {got:#010x}, image {want:#010x}'

    counters = symbol('counters')
    await dm.select(mask=0xf, extra=RESUMEREQ)
    await dm.until(ALLRESUMEACK | ALLRUNNING, 'not all resumed')
    await ClockCycles(dut.clk, 3000)
    c0 = [dmem_word(dut, counters + 4 * h) for h in range(4)]
    await ClockCycles(dut.clk, 20000)
    c1 = [dmem_word(dut, counters + 4 * h) for h in range(4)]
    log.info(f'after load: counters {c0} -> {c1}, gpio {int(dut.gpio.value)}')
    assert all(b - a == 20 for a, b in zip(c0, c1)), (c0, c1)
    assert int(dut.gpio.value) == c1[0] & 0x7f


@cocotb.test(skip=os.environ.get('SPIKE_PROBE') != '1')
async def raw_speed(dut):
    import time
    from cocotb.triggers import Timer
    await start(dut, own_clock=True)
    w0 = time.perf_counter()
    await Timer(5, unit='ms')
    w = time.perf_counter() - w0
    dut._log.info(f'5 ms of simulated time in {w:.2f} s: {300000 / w / 1e3:.0f} k cycles/s')
