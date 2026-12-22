"""Act 1's image (fw/act1) on the whole chip (sim/tb_chip.v): the USB HID
device on hart 0 enumerates as in sim/test_hid.py, and hart 1's 10BASE-T port
answers an ARP request and an ICMP echo request injected as Manchester on
ui[3], replies decoded from uo[0] and checked with the harness's own
checksums and FCS. Then the safepoint claim on the wire: with the USB hart
halted, ping is still answered; with the Ethernet hart halted, USB reports
still come.
"""
import os

import cocotb
from cocotb.triggers import First, RisingEdge, Timer, ValueChange
from cocotb.utils import get_sim_time

import eth10 as E
import usb_wire as W
from test_hid import attached
from test_usb_dut import start
from usb_host import setup_packet as sp


async def inject(dut, frame):
    """Drive one frame (FCS added) on eth_rx as Manchester, then TP_IDL."""
    for h in E.manchester_halves(E.with_fcs(frame)):
        dut.eth_rx.value = h
        await Timer(50, unit='ns')
    dut.eth_rx.value = 1
    await Timer(300, unit='ns')
    dut.eth_rx.value = 0


async def next_frame(dut, timeout_us=400, quiet_ns=400):
    """The next frame on td_p (link pulses skipped), decoded, with its FCS, or None."""
    t_end = get_sim_time('ns') + timeout_us * 1000
    while get_sim_time('ns') < t_end:
        t = Timer(int(t_end - get_sim_time('ns')) + 1, unit='ns')
        if await First(RisingEdge(dut.td_p), t) is t:
            return None
        edges = [(get_sim_time('ns'), 1)]
        while True:
            q = Timer(quiet_ns, unit='ns')
            if await First(ValueChange(dut.td_p), q) is q:
                break
            edges.append((get_sim_time('ns'), int(dut.td_p.value)))
        if len(edges) > 100:                                      # not a link pulse
            return E.frame_from_bits(E.manchester_decode(edges, edges[-1][0] + 1))
    return None


def fcs_ok(f):
    return f is not None and len(f) >= 64 and E.crc32(f[:-4]) == int.from_bytes(f[-4:], 'little')


async def ping(dut, seq):
    req = E.echo_request(seq=seq, payload=b'fermata act 1 ping %d' % seq, src=(E.TAP_MAC, E.TAP_IP),
                         dst=(E.DUT_MAC, E.DUT_IP))
    cap = cocotb.start_soon(next_frame(dut))
    await Timer(2, unit='us')
    await inject(dut, req)
    f = await cap
    p = E.parse_ipv4_icmp(f[:-4]) if fcs_ok(f) else None
    return f, p


@cocotb.test()
async def act1(dut):
    log = dut._log
    host = await start(dut, own_clock=True)
    dut.eth_rx.value = 0
    from dm_driver import DebugModule
    dm = DebugModule(dut)
    await dm.start()
    for h in range(4):
        if await dm.halted(h):
            await dm.resume(h)
    assert await attached(dut)

    # USB, as in test_hid
    await host.bus_reset(10.0)
    st, d = await host.control(0, sp(0x80, 6, 0x0100, 0, 64))
    assert st == 0 and len(d) == 18
    assert (await host.control(0, sp(0x00, 5, 1)))[0] == 0
    assert (await host.control(1, sp(0x00, 9, 1)))[0] == 0
    st, d, pid = await host.in_(1, 1, 0)
    assert st == 0 and d[4:] == b'PE!\n', (st, d)
    log.info(f'USB: enumerated, first report {d.hex()}')

    # Ethernet: ARP, then ping
    cap = cocotb.start_soon(next_frame(dut))
    await Timer(2, unit='us')
    await inject(dut, E.arp_request())
    f = await cap
    assert fcs_ok(f), f.hex() if f else None
    assert f[12:14] == b'\x08\x06' and f[20:22] == b'\x00\x02' and f[22:28] == E.DUT_MAC and f[28:32] == E.DUT_IP \
        and f[32:38] == E.TAP_MAC and f[0:6] == E.TAP_MAC, f.hex()
    log.info('ARP: who-has 10.77.0.2 answered with 02:00:00:00:00:01')
    f, p = await ping(dut, 1)
    log.info(f'ping 1: {p}')
    assert p and p[0] == E.DUT_IP and p[1] == E.TAP_IP and p[2] == 0 and p[4] == 1 and p[5] == b'fermata act 1 ping 1'

    # The USB hart halted: its lane NAKs, and ping is still answered
    await dm.halt(0)
    r = None
    await host.send(W.token('IN', 1, 1))
    r = await host.receive()
    assert r and r[0] == 'NAK', r
    f, p = await ping(dut, 2)
    assert p and p[2] == 0 and p[4] == 2, p
    log.info('USB hart halted: IN answered with NAK by the lane, ping 2 answered by hart 1')
    await dm.resume(0)
    await host.idle(20)
    st, d, pid = await host.in_(1, 1, 1)
    assert st == 0 and d[4:] == b'PE!\n', (st, d)

    # The Ethernet hart halted: frames go unanswered (dropped), USB carries on
    await dm.halt(1)
    f, p = await ping(dut, 3)
    assert p is None, 'a halted Ethernet hart answered'
    st, d, pid = await host.in_(1, 1, 0)
    assert st == 0 and d[4:] == b'PE!\n', (st, d)
    await dm.resume(1)
    await Timer(20, unit='us')
    f, p = await ping(dut, 4)
    assert p and p[4] == 4, p
    log.info('Ethernet hart halted: ping 3 dropped, USB report delivered; resumed, ping 4 answered')


@cocotb.test()
@cocotb.parametrize(line=['low', 'high', 'toggling', 'rests_high'])
async def rx_pin_at_reset(dut, line):
    """Whatever the Ethernet input does while reset ends, the port answers.
    act1 holds it low; here it is high, or a 5 MHz square wave until 20 us
    after reset, or high whenever there is no frame, as a comparator with
    hysteresis leaves it after TP_IDL."""
    rest = int(line == 'rests_high')

    async def toggle():
        while True:
            dut.eth_rx.value = 0
            await Timer(100, unit='ns')
            dut.eth_rx.value = 1
            await Timer(100, unit='ns')
    noise = cocotb.start_soon(toggle()) if line == 'toggling' else None
    await start(dut, own_clock=True, eth_rx=int(line != 'low'))
    await Timer(20, unit='us')
    if noise:
        noise.cancel()
    dut.eth_rx.value = rest
    from dm_driver import DebugModule
    dm = DebugModule(dut)
    await dm.start()
    for h in range(4):                      # all: hart 1's start-up waits for hart 0 to clear .bss
        if await dm.halted(h):
            await dm.resume(h)
    await Timer(100, unit='us')
    for k in range(3):
        cap = cocotb.start_soon(next_frame(dut))
        await Timer(2, unit='us')
        await inject(dut, E.arp_request())
        dut.eth_rx.value = rest
        f = await cap
        assert fcs_ok(f) and f[20:22] == b'\x00\x02' and f[22:28] == E.DUT_MAC, (line, k, f and f.hex())
    dut._log.info(f'{line}: 3 ARP requests answered')


@cocotb.test(skip=os.environ.get('ETH_LIVE') != '1')
async def eth_live(dut):
    """The chip's 10BASE-T port against the Linux network stack through a TAP
    device (sim/live_eth.sh makes one in an unprivileged network namespace):
    each IPv4 or ARP frame the kernel sends to the chip goes in on ui[3] as
    Manchester, and each frame the chip sends back goes into the TAP device.
    `ping 10.77.0.2` in that namespace is the judge. Ends after LIVE_IDLE_S
    seconds without a frame."""
    import time
    log = dut._log
    await start(dut, own_clock=True)
    dut.eth_rx.value = 0
    tap = E.Tap(os.environ.get('TAP', 'tap0'))
    log.info('READY: frames from the TAP device go to the chip')
    idle_limit = float(os.environ.get('LIVE_IDLE_S', 60))
    last = time.monotonic()
    stats = dict(to_chip=0, from_chip=0, ignored=0, no_reply=0)
    while time.monotonic() - last < idle_limit:
        f = tap.read()
        if f is None:
            await Timer(20, unit='us')
            continue
        last = time.monotonic()
        if f[12:14] not in (b'\x08\x00', b'\x08\x06') or f[0:6] not in (E.DUT_MAC, b'\xff' * 6):
            stats['ignored'] += 1
            continue
        f = f + b'\0' * max(0, 60 - len(f))
        cap = cocotb.start_soon(next_frame(dut))
        await Timer(2, unit='us')
        await inject(dut, f)
        stats['to_chip'] += 1
        r = await cap
        if not fcs_ok(r):
            stats['no_reply'] += 1
            continue
        tap.write(r[:-4])
        stats['from_chip'] += 1
        log.info(f'frame {stats["to_chip"]}: {len(f)} bytes in, {len(r) - 4} bytes back')
    tap.close()
    log.info(f'session: {stats}')
    assert stats['from_chip'] > 0, stats
