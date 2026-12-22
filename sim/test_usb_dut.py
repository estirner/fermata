"""Kernel-free checks of the reference low-speed HID device, and the harness's speed.

The host model enumerates the device the way Linux does (descriptor reads,
SET_ADDRESS, SET_CONFIGURATION, a HID class request), polls the interrupt
endpoint, and checks every answer against harness/descriptors.py. It prints
the wall-clock time per control transfer and per simulated millisecond: the
live USB/IP bridge needs each control transfer well inside usbcore's 5-s
timeout.
"""
import os
import time

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, Timer
from cocotb.utils import get_sim_time

import descriptors as D
from usb_host import EPIPE, UsbHost, setup_packet as sp

CLK_HZ = float(os.environ.get('CLK_HZ', 60e6))


async def watch_contention(dut):
    while True:
        await RisingEdge(dut.contention)
        raise AssertionError(f'host and device drove the bus together at {get_sim_time("ns"):.0f} ns')


async def start(dut, own_clock=False, eth_rx=0):
    """Clock (unless the testbench runs its own), reset, and a host model.
    eth_rx is the Ethernet input's level through reset."""
    if not own_clock:
        period_ps = 2 * round(1e12 / CLK_HZ / 2)
        Clock(dut.clk, period_ps, unit='ps').start()
    if hasattr(dut, 'ui_hi'):
        dut.ui_hi.value = 0
    if hasattr(dut, 'od_ext'):          # tb_chip's own pulls on the open-drain pins: none (Icarus leaves it Z)
        dut.od_ext.value = 0
    if hasattr(dut, 'eth_rx'):
        dut.eth_rx.value = eth_rx
    cocotb.start_soon(watch_contention(dut))
    # A real falling edge: flops clocked by an idle TCK see no clock during
    # reset, and a reset that starts at 0 gives Verilator no negedge.
    dut.rst_n.value = 1
    await Timer(1, unit='ns')
    dut.rst_n.value = 0
    host = UsbHost(dut)
    await Timer(1, unit='us')
    # A floating input is unknown (x) in simulation. The RTL may shrug it off
    # where the netlist's gates carry it into a counter that then never
    # becomes known; on a chip the pin is 0 or 1. (Verilator has no x and
    # does not show these nets.)
    for name in ('ui_pads', 'uio_in'):
        pads = getattr(dut, name, None)
        if pads is not None and not pads.value.is_resolvable:
            raise AssertionError(f'chip input {name} floats at the end of reset: {pads.value}')
    dut.rst_n.value = 1
    await Timer(1, unit='us')
    return host


class Stopwatch:
    def __init__(self):
        self.rows = []

    async def run(self, name, coro):
        w0, s0 = time.perf_counter(), get_sim_time('ns')
        r = await coro
        self.rows.append((name, time.perf_counter() - w0, (get_sim_time('ns') - s0) / 1e6))
        return r

    def report(self, log):
        for name, w, s in self.rows:
            log.info(f'{name:34s} wall {w * 1e3:8.1f} ms   sim {s:7.3f} ms   wall/sim {w / max(s, 1e-9):6.2f} s/ms')


@cocotb.test()
async def enumerate_reference_device(dut):
    host = await start(dut)
    sw = Stopwatch()
    await sw.run('bus reset (10 ms)', host.bus_reset(10.0))

    st, d = await sw.run('GET_DESCRIPTOR device (64) @0', host.control(0, sp(0x80, 6, 0x0100, 0, 64)))
    assert st == 0 and d == D.DEVICE, (st, d.hex())
    st, _ = await sw.run('SET_ADDRESS 1', host.control(0, sp(0x00, 5, 1)))
    assert st == 0 and int(dut.address.value) == 1
    st, d = await sw.run('GET_DESCRIPTOR device (18)', host.control(1, sp(0x80, 6, 0x0100, 0, 18)))
    assert st == 0 and d == D.DEVICE
    st, d = await sw.run('GET_DESCRIPTOR config (9)', host.control(1, sp(0x80, 6, 0x0200, 0, 9)))
    assert st == 0 and d == D.CONFIG[:9]
    st, d = await sw.run('GET_DESCRIPTOR config (34)', host.control(1, sp(0x80, 6, 0x0200, 0, len(D.CONFIG))))
    assert st == 0 and d == D.CONFIG
    st, d = await sw.run('GET_DESCRIPTOR string 0 (255)', host.control(1, sp(0x80, 6, 0x0300, 0, 255)))
    assert st == 0 and d == D.STRINGS[0]
    st, d = await sw.run('GET_DESCRIPTOR string 2 (255)', host.control(1, sp(0x80, 6, 0x0302, 0x0409, 255)))
    assert st == 0 and d == D.STRINGS[2] and d[2:].decode('utf-16-le') == 'pe-harness'
    st, d = await sw.run('GET_DESCRIPTOR qualifier (stall)', host.control(1, sp(0x80, 6, 0x0600, 0, 10)))
    assert st == EPIPE
    st, _ = await sw.run('SET_CONFIGURATION 1', host.control(1, sp(0x00, 9, 1)))
    assert st == 0 and int(dut.configured.value) == 1
    st, d = await sw.run('GET_CONFIGURATION', host.control(1, sp(0x80, 8, 0, 0, 1)))
    assert st == 0 and d == b'\x01'
    st, _ = await sw.run('SET_IDLE (HID)', host.control(1, sp(0x21, 0x0A, 0, 0)))
    assert st == 0
    st, d = await sw.run('GET_DESCRIPTOR report (HID)', host.control(1, sp(0x81, 6, 0x2200, 0, len(D.REPORT) + 64)))
    assert st == 0 and d == D.REPORT

    # interrupt endpoint: reports count up and DATA0/DATA1 alternate
    pids = []
    for i in range(4):
        st, d, pid = await sw.run(f'interrupt IN #{i}', host.in_(1, 1, i & 1))
        assert st == 0 and d == i.to_bytes(4, 'little') + b'PE!\n', (st, d)
        pids.append(pid)
        await host.idle(20)
    assert pids == ['DATA0', 'DATA1', 'DATA0', 'DATA1']

    sw.report(dut._log)
    total_w = sum(r[1] for r in sw.rows[1:])
    total_s = sum(r[2] for r in sw.rows[1:])
    dut._log.info(f'all transfers: wall {total_w:.2f} s for {total_s:.2f} ms simulated '
                  f'({total_w / total_s:.2f} s per simulated ms); {len(host.log)} packets on the bus')
