"""Act 3's halt map (docs/architecture.md section 4.2) on the RTL: the HID
image (fw/hid) on hart 0, one interrupt IN transaction repeated, and in each
run the debugger's halt request (a DMI write of dmcontrol.haltreq) lands at a
different moment of it. For every run: when the request reached the hart,
when the hart halted (it waits for lane 0's next safepoint), and whether the
host's view is intact: every transaction completes, the reports count up by
one with none lost or repeated, and only the number of NAKs and the timing
differ from the run without a halt. Writes sim/haltmap.json.
"""
import json
import os

import cocotb
from cocotb.triggers import ClockCycles, RisingEdge, Timer, First
from cocotb.utils import get_sim_time

from test_hid import attached
from test_usb_dut import start
from usb_host import setup_packet as sp

SIM = os.path.dirname(os.path.abspath(__file__))
CLK_NS = 1e3 / 60
RUNS = int(os.environ.get('HALTMAP_RUNS', 60))
STEP_CLK = int(os.environ.get('HALTMAP_STEP', 40))      # one low-speed bit


async def edge_time(sig, value, limit_ns):
    """Sim time (ns) when sig next equals value, or None within limit_ns."""
    t_end = get_sim_time('ns') + limit_ns
    while get_sim_time('ns') < t_end:
        if int(sig.value) == value:
            return get_sim_time('ns')
        await Timer(100, unit='ns')
    return None


@cocotb.test()
async def haltmap(dut):
    from dm_driver import DebugModule, DMACTIVE, HALTREQ, RESUMEREQ, DMCONTROL
    log = dut._log
    host = await start(dut, own_clock=True)
    dut.eth_rx.value = 0
    dm = DebugModule(dut)
    await dm.start()
    assert await attached(dut)
    await host.bus_reset(10.0)
    assert (await host.control(0, sp(0x80, 6, 0x0100, 0, 18)))[0] == 0
    assert (await host.control(0, sp(0x00, 5, 1)))[0] == 0
    assert (await host.control(1, sp(0x00, 9, 1)))[0] == 0
    toggle = 0
    st, d, _ = await host.in_(1, 1, toggle)
    assert st == 0
    count = int.from_bytes(d[:4], 'little')
    toggle ^= 1

    # the reference: a transaction's span on the bus, with no halt
    n0 = len(host.log)
    t0 = get_sim_time('ns')
    st, d, _ = await host.in_(1, 1, toggle)
    t1 = get_sim_time('ns')
    assert st == 0 and int.from_bytes(d[:4], 'little') == count + 1
    count += 1
    toggle ^= 1
    span_ns = t1 - t0
    log.info(f'reference transaction: {span_ns / 1e3:.1f} us, {len(host.log) - n0} packets')

    runs = []
    lat_bits = None                                         # DMI write to req_halt, measured on the first run
    targets = [-10 + i * STEP_CLK / 40 for i in range(RUNS)]
    for k, target in enumerate(targets):
        await host.idle(30)
        lead_bits = (lat_bits if lat_bits is not None else 23.0) - target   # > 0: the write goes first
        tx_start = {}

        async def transaction(delay_ns):
            await Timer(int(delay_ns) + 1, unit='ns')
            tx_start['t'] = get_sim_time('ns')
            n = len(host.log)
            r = await host.in_(1, 1, toggle, nak_limit_ms=200.0)
            tx_start['end'] = get_sim_time('ns')
            tx_start['naks'] = sum(1 for _, dd, p in host.log[n:] if dd == 'd2h' and p == b'\x5a')
            return r

        if lead_bits >= 0:
            tx = cocotb.start_soon(transaction(lead_bits * 40 * CLK_NS))
            t_w = get_sim_time('ns')
        else:
            tx = cocotb.start_soon(transaction(0))
            await Timer(int(-lead_bits * 40 * CLK_NS) + 1, unit='ns')
            t_w = get_sim_time('ns')
        await dm.write(DMCONTROL, DMACTIVE | HALTREQ)
        t_req = await edge_time(dut.req_halt0, 1, 200000)
        if lat_bits is None and t_req is not None:
            lat_bits = (t_req - t_w) / (CLK_NS * 40)
        t_halt = await edge_time(dut.halted0, 1, 5000000)
        await dm.write(DMCONTROL, DMACTIVE)
        await Timer(20, unit='us')
        await dm.write(DMCONTROL, DMACTIVE | RESUMEREQ)
        await edge_time(dut.halted0, 0, 1000000)
        await dm.write(DMCONTROL, DMACTIVE)
        st, d, pid = await tx
        got = int.from_bytes(d[:4], 'little') if st == 0 else None
        ok = st == 0 and got == count + 1 and pid == ('DATA1' if toggle else 'DATA0')
        if ok:
            count += 1
            toggle ^= 1
        offset_bits = (t_req - tx_start['t']) / (CLK_NS * 40) if t_req is not None else None
        wait_clk = (t_halt - t_req) / CLK_NS if t_halt is not None and t_req is not None else None
        runs.append(dict(run=k, target_bits=round(target, 2), offset_bits=round(offset_bits, 2) if offset_bits is not None else None,
                         wait_clocks=round(wait_clk) if wait_clk is not None else None,
                         naks=tx_start['naks'], ok=ok, status=st, count=got))
        log.info(f'run {k:3d}: request at {offset_bits:7.2f} bits into the transaction, halted after '
                 f'{wait_clk:6.0f} clocks, {tx_start["naks"]} NAKs, {"ok" if ok else "BROKEN"}')
    json.dump(dict(span_bits=span_ns / (CLK_NS * 40), runs=runs), open(os.path.join(SIM, 'haltmap.json'), 'w'),
              indent=1)
    broken = [r for r in runs if not r['ok']]
    assert not broken, broken
    log.info(f'halt map: {len(runs)} runs, every transaction intact')
