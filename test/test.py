# SPDX-License-Identifier: Apache-2.0
"""Fermata's claim in one short test, the same on the RTL and on the netlist:
load a program over JTAG into a chip that boots empty, let it talk, stop the
talking hart in the middle of a character, and see that the character still
arrives whole, that the other hart does not miss a clock, and that the text
goes on where it stopped.

The larger suites (Linux, flashrom and sigrok as judges, the proofs, the
architecture tests) are in ../sim and ../formal; see ../BUILD.md.
"""
import os
import sys

import cocotb
from cocotb.triggers import Timer, ValueChange
from cocotb.utils import get_sim_time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'harness'))
from dm_driver import DebugModule  # noqa: E402

CLOCK = 16.666                                      # ns, as tb.v makes it
BIT = 60 * CLOCK


def bit(dut, k):
    return str(dut.uo_out.value)[7 - k]             # a string: the netlist starts at x


class Uart:
    """An independent 8N1 receiver on uo[2]: characters with their start and end times."""

    def __init__(self, dut):
        self.dut, self.chars, self.bad = dut, [], 0
        cocotb.start_soon(self.run())

    async def run(self):
        while bit(self.dut, 2) != '1':              # low until the firmware sets the line idle
            await ValueChange(self.dut.uo_out)
        while True:
            while bit(self.dut, 2) != '0':
                await ValueChange(self.dut.uo_out)
            t = get_sim_time('ns')
            await Timer(round(1.5 * BIT), 'ns')
            v = 0
            for i in range(8):
                v |= (bit(self.dut, 2) == '1') << i
                await Timer(round(BIT), 'ns')
            self.bad += bit(self.dut, 2) != '1'     # the stop bit
            self.chars.append((t, get_sim_time('ns'), chr(v)))
            await Timer(round(0.25 * BIT), 'ns')

    def text(self):
        return ''.join(c for _, _, c in self.chars)


async def edges(dut, k, out):
    last = bit(dut, k)
    while True:
        await ValueChange(dut.uo_out)
        now = bit(dut, k)
        if now != last:
            out.append(get_sim_time('ns'))
            last = now


@cocotb.test()
async def test_project(dut):
    log = dut._log
    dut.rst_n.value = 1
    await Timer(10, 'ns')
    dut.rst_n.value = 0                             # a real falling edge
    await Timer(1, 'us')
    dut.rst_n.value = 1
    await Timer(int(os.environ.get('RESET_US', 1)), 'us')   # longer behind an FPGA board's reset (../fpga)

    dm = DebugModule(dut)
    await dm.start()
    for h in range(4):
        assert await dm.halted(h), f'hart {h} should wait for a debugger after reset'
    log.info('out of reset: four harts, all halted')

    # Load, and read some of it back
    with open(os.path.join(HERE, 'program.txt')) as f:
        words = [tuple(int(x, 16) for x in line.split()) for line in f]
    segs = []
    for a, v in words:
        if segs and segs[-1][0] + len(segs[-1][1]) == a:
            segs[-1][1].extend(v.to_bytes(4, 'little'))
        else:
            segs.append((a, bytearray(v.to_bytes(4, 'little'))))
    await dm.select(0)
    t0 = get_sim_time('us')
    n = await dm.load([(a, bytes(s)) for a, s in segs])
    log.info(f'loaded {n} words over JTAG in {(get_sim_time("us") - t0) / 1000:.2f} ms')
    data = [w for w in words if w[0] < 0x10000]     # a hart cannot read the instruction memory
    for a, v in data[:2]:
        assert await dm.mem_read(a) == v, f'{a:#x} reads back wrong'

    uart, wave = Uart(dut), []
    cocotb.start_soon(edges(dut, 6, wave))
    for h in range(4):
        await dm.select(h)
        await dm.resume(h)
    await Timer(250, 'us')

    # Stop hart 0 in the middle of a character
    before = len(uart.chars)
    await dm.halt(0)
    halted_at = get_sim_time('ns')
    await Timer(40, 'us')
    stopped = uart.chars[-1]
    silent = get_sim_time('ns') - stopped[1]
    assert silent > 25 * BIT, 'the line should be idle while its hart is halted'
    assert bit(dut, 2) == '1', 'an idle UART line is high'
    log.info(f'hart 0 halted; the line finished "{uart.text()[-9:]!r}" and has been idle for {silent / 1000:.0f} us')
    count = len(uart.chars)
    await dm.resume(0)
    await Timer(150, 'us')
    text = uart.text()
    want = ''.join(f'Fermata {i % 10}\n' for i in range(len(text) // 10 + 1))
    assert text == want[:len(text)] and uart.bad == 0, f'{uart.bad} framing errors, text {text!r}'
    assert len(uart.chars) > count + 10 > before, 'the text should go on after the resume'
    log.info(f'{len(text)} characters, none damaged or lost across the halt')

    gaps = [b - a for a, b in zip(wave, wave[1:])]
    assert len(gaps) > 100 and all(abs(g - 100 * CLOCK) < 1 for g in gaps), (len(gaps), min(gaps), max(gaps))
    log.info(f'hart 1: {len(gaps)} edges, every one 100 clocks after the last, halt included '
             f'(hart 0 stopped at {halted_at / 1e6:.3f} ms)')
