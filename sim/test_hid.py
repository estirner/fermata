"""The chip's own USB: fw/hid on lane 0 against the harness's host model, the
same enumeration the reference RTL device passes (sim/test_usb_dut.py): the
descriptors byte for byte (harness/descriptors.py is the one source), SET_ADDRESS,
a STALL for the device qualifier, SET_CONFIGURATION, SET_IDLE, the report
descriptor, and interrupt reports that count with DATA0/DATA1 alternating.
"""
import os

import cocotb
from cocotb.triggers import RisingEdge, Timer

import descriptors as D
from test_usb_dut import Stopwatch, start
from usb_host import EPIPE, setup_packet as sp


async def attached(dut, limit_us=2000):
    for _ in range(limit_us):
        if int(dut.attached.value):
            return True
        await Timer(1, unit='us')
    return False


@cocotb.test(skip=os.environ.get('HID_LIVE') == '1')
async def enumerate_chip(dut):
    host = await start(dut, own_clock=True)
    dut.eth_rx.value = 0
    log = dut._log
    if os.environ.get('GL_TEST') == '1' or os.environ.get('SPIKE_HALTED') == '1':
        from dm_driver import DebugModule
        dm = DebugModule(dut)
        await dm.start()
        for h in range(4):
            await dm.resume(h)
    assert await attached(dut), 'the firmware never drove the pull-up'
    sw = Stopwatch()
    await sw.run('bus reset (10 ms)', host.bus_reset(10.0))
    st, d = await sw.run('GET_DESCRIPTOR device (64) @0', host.control(0, sp(0x80, 6, 0x0100, 0, 64)))
    assert st == 0 and d == D.DEVICE, (st, d.hex())
    st, _ = await sw.run('SET_ADDRESS 1', host.control(0, sp(0x00, 5, 1)))
    assert st == 0
    st, d = await sw.run('GET_DESCRIPTOR device (18)', host.control(1, sp(0x80, 6, 0x0100, 0, 18)))
    assert st == 0 and d == D.DEVICE, (st, d.hex())
    st, d = await sw.run('GET_DESCRIPTOR config (9)', host.control(1, sp(0x80, 6, 0x0200, 0, 9)))
    assert st == 0 and d == D.CONFIG[:9]
    st, d = await sw.run('GET_DESCRIPTOR config (34)', host.control(1, sp(0x80, 6, 0x0200, 0, len(D.CONFIG))))
    assert st == 0 and d == D.CONFIG
    st, d = await sw.run('GET_DESCRIPTOR string 0 (255)', host.control(1, sp(0x80, 6, 0x0300, 0, 255)))
    assert st == 0 and d == D.STRINGS[0]
    st, d = await sw.run('GET_DESCRIPTOR string 2 (255)', host.control(1, sp(0x80, 6, 0x0302, 0x0409, 255)))
    assert st == 0 and d == D.STRINGS[2] and d[2:].decode('utf-16-le') == 'pe-harness'
    st, d = await sw.run('GET_DESCRIPTOR qualifier (stall)', host.control(1, sp(0x80, 6, 0x0600, 0, 10)))
    assert st == EPIPE, st
    st, _ = await sw.run('SET_CONFIGURATION 1', host.control(1, sp(0x00, 9, 1)))
    assert st == 0
    st, d = await sw.run('GET_CONFIGURATION', host.control(1, sp(0x80, 8, 0, 0, 1)))
    assert st == 0 and d == b'\x01'
    st, _ = await sw.run('SET_IDLE (HID)', host.control(1, sp(0x21, 0x0A, 0, 0)))
    assert st == 0
    st, d = await sw.run('GET_DESCRIPTOR report (HID)', host.control(1, sp(0x81, 6, 0x2200, 0, len(D.REPORT) + 64)))
    assert st == 0 and d == D.REPORT
    pids = []
    for i in range(4):
        st, d, pid = await sw.run(f'interrupt IN #{i}', host.in_(1, 1, i & 1))
        assert st == 0 and d == i.to_bytes(4, 'little') + b'PE!\n', (st, d)
        pids.append(pid)
        await host.idle(20)
    assert pids == ['DATA0', 'DATA1', 'DATA0', 'DATA1'], pids
    assert dut.contention.value == 0
    sw.report(log)
    log.info(f'the chip enumerated: {len(host.log)} packets on the bus')


@cocotb.test(skip=os.environ.get('HID_LIVE') != '1')
async def chip_live(dut):
    """The chip's firmware USB device in the Linux kernel over USB/IP, OpenOCD
    on remote_bitbang at 127.0.0.1:44853, and (TAP=tap0) its Ethernet; the
    simulation advances while a URB waits, the debugger has bytes, or Ethernet
    is on. Ends when the device is detached or after LIVE_IDLE_S idle seconds.
    Writes sim/hid_session.json."""
    import json
    import jtag_bitbang
    from usbip_live import LiveUsb, probe
    from usbip_server import UsbipServer
    log = dut._log
    host = await start(dut, own_clock=True)
    dut.eth_rx.value = 0
    jtag = jtag_bitbang.start(dut, port=int(os.environ.get('JTAG_PORT', 44853)), log=log.info)
    assert await attached(dut), 'the firmware never drove the pull-up'
    device, interfaces, endpoints = await probe(host, log.info)
    server = UsbipServer(device, interfaces, port=int(os.environ.get('USBIP_PORT', 3240)), log=log.info)
    server.start()
    server.ready.wait(5)
    log.info('READY: remote_bitbang on 127.0.0.1:44853, USB/IP on 127.0.0.1:3240')

    async def idle():
        if jtag.pending(0.05):
            await Timer(8, unit='us')
            return True
        return False

    live = LiveUsb(host, server, endpoints, log.info)
    await live.run(idle_limit=float(os.environ.get('LIVE_IDLE_S', 900)), idle=idle)
    server.close()
    jtag.close()
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'hid_session.json')
    with open(out, 'w') as fh:
        json.dump(dict(urbs=live.record, packets=[(t, d, p.hex()) for t, d, p in host.log],
                       jtag_batches=jtag.batches), fh, indent=1)
    log.info(f'session: {dict(live.counts)}; {len(host.log)} packets; {jtag.batches} JTAG batches; written to {out}')
    assert any(r.get('status') == 0 for r in live.record), 'the kernel submitted no successful URB'
