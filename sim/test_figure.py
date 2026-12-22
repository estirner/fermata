"""The data behind docs/pause.svg: act 1's image (fw/act1) on the whole chip.
The host asks the USB device for a report every millisecond and the network
pings the Ethernet port every millisecond. In the middle of a USB packet the
debugger asks hart 0 to halt, leaves it halted for four milliseconds and
resumes it. Writes docs/data/pause.json: every packet with its time, the
pings and their replies, and when the hart was asked to halt, halted and ran
again. Asserts what the figure shows.
"""
import json
import os

import cocotb
from cocotb.triggers import Timer
from cocotb.utils import get_sim_time

import eth10 as E
import usb_wire as W
from test_act1 import ping
from test_haltmap import edge_time
from test_hid import attached
from test_usb_dut import start
from usb_host import setup_packet as sp

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'docs', 'data', 'pause.json')
MS = 1e6
POLLS = 12
HALT_AT, RESUME_AT = 4, 8            # ms: during poll 4, and between polls 7 and 8


@cocotb.test()
async def figure(dut):
    from dm_driver import DebugModule, DMACTIVE, HALTREQ, DMCONTROL
    host = await start(dut, own_clock=True)
    dut.eth_rx.value = 0
    dm = DebugModule(dut)
    await dm.start()
    for h in range(4):
        if await dm.halted(h):
            await dm.resume(h)
    assert await attached(dut)
    await host.bus_reset(10.0)
    assert (await host.control(0, sp(0x80, 6, 0x0100, 0, 18)))[0] == 0
    assert (await host.control(0, sp(0x00, 5, 1)))[0] == 0
    assert (await host.control(1, sp(0x00, 9, 1)))[0] == 0

    t0 = get_sim_time('ns') + 0.5 * MS
    now = lambda: get_sim_time('ns') - t0
    until = lambda t: Timer(max(1, int(t - now())), unit='ns')
    polls, pings, halt = [], [], {}

    async def usb():
        toggle = 0
        for k in range(POLLS):
            await until(k * MS)
            n = len(host.log)
            await host.send(W.token('IN', 1, 1))
            name, f = await host.receive()
            if name != 'NAK':
                assert name == ('DATA1' if toggle else 'DATA0'), (name, toggle)
                toggle ^= 1
                await host.idle(3)
                await host.send(W.handshake('ACK'))
            polls.append(dict(t=k * MS, answer='NAK' if name == 'NAK' else 'report',
                              count=None if name == 'NAK' else int.from_bytes(f['data'][:4], 'little'),
                              packets=[[t - t0, d, p.hex()] for t, d, p in host.log[n:]]))

    async def eth():
        for k in range(POLLS):
            await until((k + 0.45) * MS)
            t = now()
            f, p = await ping(dut, k + 1)
            pings.append(dict(t=t, ok=bool(p and p[2] == 0 and p[4] == k + 1), end=now()))

    async def debugger():
        await until(HALT_AT * MS + 60e3)              # inside poll 4's data packet
        await dm.write(DMCONTROL, DMACTIVE | HALTREQ)
        halt['request'] = (await edge_time(dut.req_halt0, 1, 200000)) - t0
        halt['halted'] = (await edge_time(dut.halted0, 1, 5000000)) - t0
        await dm.write(DMCONTROL, DMACTIVE)
        await until((RESUME_AT - 0.3) * MS)
        await dm.resume(0)
        halt['running'] = now()

    tasks = [cocotb.start_soon(c) for c in (usb(), eth(), debugger())]
    for t in tasks:
        await t
    json.dump(dict(polls=polls, pings=pings, halt=halt), open(OUT, 'w'), indent=1)
    dut._log.info(f'halt asked at {halt["request"] / 1e3:.1f} us, taken at {halt["halted"] / 1e3:.1f} us, '
                  f'running at {halt["running"] / 1e3:.1f} us')
    dut._log.info('USB: ' + ' '.join(p['answer'] + (str(p['count']) if p['count'] is not None else '') for p in polls))
    got = [p['count'] for p in polls if p['answer'] == 'report']
    assert got == list(range(got[0], got[0] + len(got))), got                    # no report lost or repeated
    assert [p['answer'] for p in polls].count('NAK') == RESUME_AT - HALT_AT - 1
    assert all(p['ok'] for p in pings), pings
