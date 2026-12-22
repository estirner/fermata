"""The reference 10BASE-T transmitter, checked by the testbench and by the kernel.

Each burst on td_p/td_n is decoded from its transitions. A frame must carry
the preamble, the SFD and a correct CRC32, and equal the frame
harness/eth10.py built. With TAP=tap0 (set up once as root, see
BUILD.md) the frame, FCS stripped, goes into the TAP
device, and the kernel must answer the echo request with an echo reply that
carries the same identifier, sequence number and payload.
"""
import os
import time

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import First, RisingEdge, Timer, ValueChange
from cocotb.utils import get_sim_time

try:
    from cocotb.triggers import ValueChange as Change
except ImportError:                       # older cocotb
    from cocotb.triggers import Edge as Change

import eth10 as E

CLK_HZ = float(os.environ.get('CLK_HZ', 60e6))
COUNT = 3


async def burst(dut, quiet_ns=400):
    """Transitions of td_p from the next rising edge until it stays quiet for quiet_ns."""
    await RisingEdge(dut.td_p)
    edges = [(get_sim_time('ns'), 1)]
    while True:
        t = Timer(quiet_ns, unit='ns')
        if await First(ValueChange(dut.td_p), t) is t:
            return edges, edges[-1][0] + 1
        edges.append((get_sim_time('ns'), int(dut.td_p.value)))


def kernel_reply(tap, wall_s=2.0):
    t_end = time.monotonic() + wall_s
    while time.monotonic() < t_end:
        f = tap.read()
        if f is None:
            time.sleep(0.01)
            continue
        p = E.parse_ipv4_icmp(f)
        if p and p[2] == 0 and p[0] == E.TAP_IP and p[1] == E.DUT_IP:
            return f, p
    return None, None


@cocotb.test()
async def ping_through_tap(dut):
    period_ps = 2 * round(1e12 / CLK_HZ / 2)
    Clock(dut.clk, period_ps, unit='ps').start()
    dut.rst_n.value = 0
    await Timer(1, unit='us')
    dut.rst_n.value = 1
    tap_name = os.environ.get('TAP')
    tap = E.Tap(tap_name) if tap_name else None
    want = E.echo_request()
    frames = replies = nlps = 0
    while frames < COUNT:
        edges, t_end = await burst(dut)
        frame = E.frame_from_bits(E.manchester_decode(edges, t_end))
        if frame is None:
            nlps += 1
            continue
        frames += 1
        body, fcs = frame[:len(want)], frame[len(want):len(want) + 4]
        assert E.crc32(body) == int.from_bytes(fcs, 'little'), f'frame {frames}: bad FCS'
        assert body == want, f'frame {frames}: {body.hex()}'
        dut._log.info(f'frame {frames}: {len(body)} bytes + FCS ok at {edges[0][0] / 1e3:.1f} us')
        if tap:
            tap.write(body)
            f, p = kernel_reply(tap)
            assert f is not None, 'no echo reply from the kernel'
            assert (p[3], p[4], p[5]) == (E.ICMP_ID, E.ICMP_SEQ, E.PAYLOAD), p
            replies += 1
            dut._log.info(f'kernel echo reply {replies}: {len(f)} bytes from {".".join(map(str, p[0]))}')
    if tap:
        tap.close()
        assert replies == COUNT
    dut._log.info(f'{frames} frames decoded, {replies} kernel replies, {nlps} other bursts')
