"""The lanes against real line conditions (sim/tb_lane.v): every other test
drives perfect edges, which hide what a cable does.

usb_*    Low-speed USB as USB 2.0 allows it on the wire: at each J/K change
         both lines read 0 for up to 210 ns (TLST, section 7.1.4: "Logic in
         the receiver must ensure that that this is not interpreted as an
         SE0"), edges move by up to 75 ns (TDJR1), the host's clock is off by
         up to 1.5 percent, and the EOP's SE0 may be as short as 670 ns
         (TLEOPR). Every SETUP must be acknowledged and stored, every IN NAKed.
eth_phy  10BASE-T with every edge moved by up to 13.5 ns (IEEE 802.3
         14.3.1.3.1), a random phase and a clock 100 ppm off. Every frame must
         arrive with its CRC-32 good up to 12 ns; the count at 13.5 is printed.

Each sweep prints a table. The USB assertions are at the standard's limits.
PHY_N scales the number of transactions (default 40 a point).
"""
import os
import random

import cocotb
from cocotb.triggers import First, RisingEdge, Timer
from cocotb.utils import get_sim_time

import eth10 as E
import usb_wire as W
from test_lane import A, ADDR, EP, config_eth, config_usb, rx_entries, start, unit_bytes

N = int(os.environ.get('PHY_N', 40))
LS_BIT = 666_667                                       # ps


async def usb_send(dut, pkt, rnd, low_ns, jitter_ns, offset, se0_ns=1333, stretch_ns=0):
    """One packet on D+/D- as single-ended receivers see it: at a J/K change the
    falling line crosses the threshold low_ns / 2 before the crossover and the
    rising one low_ns / 2 after it, so both read 0 for low_ns."""
    bit = LS_BIT * (1 + offset)
    states = W.encode(pkt)[:-3]
    ev = []                                            # (ps, dp or None, dm or None)
    prev, half = W.J, low_ns * 500
    t0 = bit
    for k, s in enumerate(states):
        if s != prev:
            t = t0 + k * bit + rnd.uniform(-jitter_ns, jitter_ns) * 1e3
            fall, rise = (0 if prev[0] else 1), (0 if s[0] else 1)   # low_ns < 0: both read 1 instead
            ev += [(t - half, fall, 0), (t + half, rise, 1)]
        prev = s
    t = t0 + len(states) * bit + stretch_ns * 1e3        # hubs can stretch the last bit (7.1.9.1)
    ev += [(t, 0, 0), (t, 1, 0), (t + se0_ns * 1e3, 1, 1), (t + se0_ns * 1e3 + bit, None, None)]
    ev.sort(key=lambda e: e[0])
    dut.host_dp.value, dut.host_dm.value = W.J
    dut.host_oe.value = 1
    now = 0
    for t, line, v in ev:
        if round(t) > now:
            await Timer(round(t) - now, unit='ps')
            now = round(t)
        if line is None:
            dut.host_oe.value = 0
        elif line == 0:
            dut.host_dp.value = v
        else:
            dut.host_dm.value = v


async def usb_reply(dut):
    """The device's packet within 18 bit times, or None."""
    t = Timer(18 * LS_BIT, unit='ps')
    t0 = get_sim_time('ns')
    if await First(RisingEdge(dut.line_dp), t) is t:
        return None, None
    delay = (get_sim_time('ns') - t0) / (LS_BIT / 1e3) + 1           # from the end of SE0
    await Timer(LS_BIT // 2, unit='ps')
    states = []
    for _ in range(8 * 16):
        states.append((int(dut.line_dp.value), int(dut.line_dm.value)))
        await Timer(LS_BIT, unit='ps')
        if states[-1] == W.SE0:
            break
    await Timer(3 * LS_BIT, unit='ps')
    try:
        return W.parse(W.decode(states))[0], delay
    except ValueError as e:
        return f'bad ({e})', delay


async def usb_point(dut, bus, rnd, **line):
    """N IN tokens and N SETUPs; (IN failures, SETUP failures, reply delays)."""
    bad_in = bad_setup = 0
    delays = []
    for k in range(N):
        await usb_send(dut, W.token('IN', ADDR, EP), rnd, **line)
        r, d = await usb_reply(dut)
        bad_in += r != 'NAK'
        if d:
            delays.append(d)
        data = bytes(rnd.randrange(256) for _ in range(8))
        await usb_send(dut, W.token('SETUP', ADDR, 0), rnd, **line)
        await Timer(2 * LS_BIT, unit='ps')
        await usb_send(dut, W.data_packet('DATA0', data), rnd, **line)
        r, d = await usb_reply(dut)
        mb = (await bus.read(0, A['MBOX0'])) | (await bus.read(0, A['MBOX1'])) << 32
        bad_setup += r != 'ACK' or mb.to_bytes(8, 'little') != data
        if d:
            delays.append(d)
        await rx_entries(bus)
    return bad_in, bad_setup, delays


async def usb_points(dut, points):
    bus, _ = await start(dut)
    await config_usb(bus)
    await Timer(4 * LS_BIT, unit='ps')
    rnd = random.Random(1)
    fails = []
    for p in points:
        bi, bs, d = await usb_point(dut, bus, rnd, **p)
        dut._log.info(f'USB {p}: {bi}/{N} INs and {bs}/{N} SETUPs failed; replies after '
                      + (f'{min(d):.2f}-{max(d):.2f} bit times' if d else 'never'))
        if bi or bs or not d or min(d) < 2 or max(d) > 6.5:
            fails.append(p)
    assert not fails, f'{len(fails)} of {len(points)} line conditions fail: {fails}'


@cocotb.test()
async def usb_skew(dut):
    """The crossover alone: both lines low for up to TLST, or both high."""
    await usb_points(dut, [dict(low_ns=n, jitter_ns=0, offset=0.0) for n in (0, 20, 60, 120, 210, -120, -210)])


@cocotb.test()
async def usb_worst(dut):
    """Skew, jitter and clock offset together, the shortest and longest EOP,
    and a last bit stretched by hubs."""
    j = dict(jitter_ns=75)
    await usb_points(dut, [dict(low_ns=0, offset=0.015, **j), dict(low_ns=210, offset=0.015, **j),
                           dict(low_ns=210, offset=-0.015, **j), dict(low_ns=-210, offset=0.015, **j),
                           dict(low_ns=-210, offset=-0.015, **j), dict(low_ns=210, offset=0.015, se0_ns=670, **j),
                           dict(low_ns=210, offset=-0.015, se0_ns=1500, **j),
                           dict(low_ns=210, offset=-0.015, stretch_ns=300, **j)])


async def eth_frames(dut, bus, rnd, jitter_ns, ppm, n):
    good = 0
    for k in range(n):
        frame = E.echo_request(seq=k)
        body = E.with_fcs(frame)
        halves = E.manchester_halves(body)
        half = 50e3 * (1 + ppm * 1e-6)
        await Timer(rnd.randrange(2_000_000, 2_016_667), unit='ps')

        async def inject():
            now, prev = 0, 0
            for i, h in enumerate(halves + [1] * 6 + [0]):
                if h != prev:
                    t = round(20e3 + i * half + rnd.uniform(-jitter_ns, jitter_ns) * 1e3)
                    await Timer(t - now, unit='ps')
                    now = t
                    dut.eth_rx.value = h
                    prev = h

        task = cocotb.start_soon(inject())
        ents = []
        t_end = get_sim_time('ns') + len(halves) * 50 + 4000
        while get_sim_time('ns') < t_end:
            v = await bus.read(1, A['RXD'], pop=True)
            if v >> 31:
                ents.append(v & 0x1ffffff)
        await task
        good += unit_bytes(ents) == body and bool(ents) and bool(ents[-1] >> 22 & 1)
    return good


@cocotb.test()
async def eth_phy(dut):
    bus, _ = await start(dut)
    await config_eth(bus)
    rnd = random.Random(2)
    n = max(4, N // 4)
    table = {}
    for j in (0, 4, 8, 10, 12, 13.5):
        table[j] = sum([await eth_frames(dut, bus, rnd, j, ppm, n) for ppm in (-100, 100)])
        dut._log.info(f'10BASE-T, edges moved by up to {j} ns: {table[j]} of {2 * n} frames good')
    # At 60 MHz a bit's eye at 13.5 ns is 23 ns wide on a 16.7 ns grid: some frames are lost
    assert all(g == 2 * n for j, g in table.items() if j <= 12), table
