"""fermata_lane on its own (sim/tb_lane.v), configured as docs/blocks/lane.md
section 10 says: lane 0 as a low-speed USB device answering the harness's own
host model (usb_host.py, the model Linux's sessions were checked against),
lane 1 as a 10BASE-T port whose frames the harness's Manchester decoder reads.

usb_*: automatic NAK with the reply's timing checked against USB 2.0's 2 to
6.5 bit times; no reply to another address or a damaged token; an armed IN
packet; SETUP into the mailbox with ACK; OUT data into the RX FIFO with ACK;
the same while parked (NAK, but SETUP still ACKed); bus reset; at_safe.
eth_*: a frame sent and decoded with its FCS; a frame received with CRC-32
checked; link pulses.
"""
import os
import random
import sys

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge, First, RisingEdge, Timer, ValueChange
from cocotb.utils import get_sim_time

import usb_wire as W
import eth10 as E
from usb_host import UsbHost

CLK_NS = 1e3 / 60
A = dict(CFG=0x00, RATE=0x01, HUNT=0x02, TAIL=0x03, TIMES=0x04, WIN=0x05, PULSE=0x06, CRCCFG=0x07, CRCAP=0x08,
         CRCAR=0x09, CRCB=0x0a, MATCH0=0x0b, CARE0=0x0c, MATCH1=0x0d, CARE1=0x0e, REPLY=0x0f, ACT=0x10, TXD=0x18,
         TXGO=0x19, RXD=0x1a, STAT=0x1b, TSTAMP=0x1c, UNIT=0x1d, MBOX0=0x1e, MBOX1=0x1f)
ADDR, EP = 5, 1
DELAY = 200
SE0LEN = 16


class Bus:
    """The core's bus as seen by one lane: X read address, then W strobes."""

    def __init__(self, dut):
        self.dut = dut
        dut.we.value = 0
        dut.re.value = 0
        dut.raddr.value = 0
        dut.addr.value = 0
        dut.wdata.value = 0
        dut.bus_lane.value = 0

    async def write(self, lane, a, d):
        dut = self.dut
        await FallingEdge(dut.clk_out)
        dut.bus_lane.value = lane
        dut.addr.value = a
        dut.wdata.value = d & 0xffffffff
        dut.we.value = 1
        await FallingEdge(dut.clk_out)
        dut.we.value = 0

    async def read(self, lane, a, pop=False):
        dut = self.dut
        await FallingEdge(dut.clk_out)
        dut.bus_lane.value = lane
        dut.raddr.value = a
        await FallingEdge(dut.clk_out)                  # X's edge has passed: rdata holds the value
        v = int(dut.rdata.value)
        if pop:
            dut.addr.value = a
            dut.re.value = 1
            await FallingEdge(dut.clk_out)
            dut.re.value = 0
        return v


def entry(run=0, rrun=0, park=0, rpark=0, pat=0, crcb=0, needcrc=0, quiet=0, trig=0):
    return run | rrun << 2 | park << 3 | rpark << 5 | pat << 6 | crcb << 7 | needcrc << 8 | quiet << 9 | trig << 10


USB_ACT = {9: entry(run=1, park=1, pat=1, needcrc=1, quiet=1),                         # IN
           1: entry(run=2, rrun=1, park=2, rpark=0, pat=1, needcrc=1),                 # OUT
           13: entry(run=3, rrun=1, park=3, rpark=1, pat=1, needcrc=1, quiet=1, trig=1),  # SETUP
           3: entry(crcb=1, needcrc=1), 11: entry(crcb=1, needcrc=1)}                  # DATA0, DATA1


async def config_usb(bus, lane=0):
    regs = dict(
        CFG=2 | 6 << 2 | 1 << 7 | 0 << 8 | 1 << 9 | 1 << 10 | 1 << 11 | 1 << 13 | 1 << 14,
        RATE=(1 << 24) // 40,
        HUNT=0x80 | 7 << 8 | 8 << 12 | 0 << 16 | 15 << 20 | 15 << 24,
        TAIL=3 << 16 | 0b10 << 4,                      # SE0, SE0, J = (0,1): a=0 at bit 4, b=1 at bit 5
        TIMES=38 << 8 | DELAY << 16 | SE0LEN << 26,
        WIN=720 | 87 << 16,
        CRCCFG=4 | 1 << 5 | 15 << 8 | 1 << 12 | 8 << 16,
        CRCAP=0x14, CRCAR=0x06, CRCB=0xB001 << 16 | 0xA001,
        MATCH0=ADDR << 8, CARE0=0x007f00, MATCH1=EP << 15 | ADDR << 8, CARE1=0x07ff00,
        REPLY=0xd280 << 16 | 0x5a80)
    for k, v in regs.items():                          # RXEN last: a lane half configured may hunt
        await bus.write(lane, A[k], v & ~(1 << 10) if k == 'CFG' else v)
    for k in range(8):
        await bus.write(lane, A['ACT'] + k, USB_ACT.get(2 * k, 0) | USB_ACT.get(2 * k + 1, 0) << 16)
    await bus.write(lane, A['CFG'], regs['CFG'])


async def start(dut):
    dut.rst_n.value = 1
    dut.parked.value = 0
    dut.eth_rx.value = 0
    dut.sync_on.value = 0
    dut.sck.value = 0
    dut.sdi.value = 0
    dut.cs_n.value = 1
    dut.m_cs_n.value = 1
    bus = Bus(dut)
    host = UsbHost(dut)
    await Timer(1, unit='ns')
    dut.rst_n.value = 0
    await Timer(100, unit='ns')
    dut.rst_n.value = 1
    await Timer(100, unit='ns')
    return bus, host


async def rx_entries(bus, lane=0):
    out = []
    while True:
        v = await bus.read(lane, A['RXD'], pop=True)
        if not v >> 31:
            return out
        out.append(v & 0x1ffffff)


def unit_bytes(entries):
    """Bytes of the RX FIFO entries of one unit (LSB-first words)."""
    bits = []
    for e in entries:
        n = ((e >> 16) & 0xf) + 1
        bits += [(e >> i) & 1 for i in range(n)]
    return bytes(sum(bits[8 * k + j] << j for j in range(8)) for k in range(len(bits) // 8))


async def arm(bus, pkt, lane=0):
    """Queue SYNC + packet as 16-bit words (a trailing byte as an 8-bit word) and arm it."""
    data = bytes([W.SYNC]) + bytes(pkt)
    for k in range(0, len(data), 2):
        if k + 1 < len(data):
            await bus.write(lane, A['TXD'], 15 << 16 | data[k + 1] << 8 | data[k])
        else:
            await bus.write(lane, A['TXD'], 7 << 16 | data[k])
    await bus.write(lane, A['TXGO'], 1 << 17)


async def reply_after(host, pkt):
    """Send pkt; return (the device's reply or None, its delay after the EOP in bit times)."""
    await host.send(pkt)
    t_eop_end = get_sim_time('ns') - host.bit / 1e3          # send() returns one J bit after EOP
    t = Timer(18 * host.bit, unit='ps')
    dut = host.tb
    if await First(RisingEdge(dut.line_dp), t) is t:
        return None, None
    delay_bits = (get_sim_time('ns') - t_eop_end) / (host.bit / 1e3)
    # receive() expects to start waiting before the first K: rewind by sampling ourselves
    await Timer(host.bit // 2, unit='ps')
    states = []
    for _ in range(8 * 16):
        s = (int(dut.line_dp.value), int(dut.line_dm.value))
        states.append(s)
        await host.idle(1)
        if s == W.SE0:
            break
    await host.idle(2)
    try:
        return W.parse(W.decode(states)), delay_bits
    except ValueError:
        return ('BAD', {}), delay_bits


@cocotb.test()
async def usb_replies(dut):
    log = dut._log
    bus, host = await start(dut)
    await config_usb(bus)
    await host.idle(4)

    # IN, nothing armed: the lane NAKs in time
    r, d = await reply_after(host, W.token('IN', ADDR, EP))
    log.info(f'IN, unarmed: {r} after {d:.2f} bit times')
    assert r and r[0] == 'NAK', r
    assert 2.0 <= d <= 6.5, d
    assert dut.contention.value == 0

    # Another address, and a token with a broken CRC5: silence
    await host.idle(8)
    r, _ = await reply_after(host, W.token('IN', ADDR + 1, EP))
    assert r is None, r
    bad = bytearray(W.token('IN', ADDR, EP))
    bad[2] ^= 0x80
    await host.idle(8)
    r, _ = await reply_after(host, bytes(bad))
    assert r is None, r

    # An armed DATA1 packet goes out on the IN for its endpoint, not another
    payload = bytes(random.randrange(256) for _ in range(8))
    await arm(bus, W.data_packet('DATA1', payload))
    await host.idle(8)
    r, _ = await reply_after(host, W.token('IN', ADDR, EP + 1))
    assert r and r[0] == 'NAK', f'armed packet sent to the wrong endpoint: {r}'
    await host.idle(8)
    st, data, name = await host.in_(ADDR, EP, 1)
    log.info(f'armed IN: status {st}, {name}, {data.hex()}')
    assert st == 0 and name == 'DATA1' and data == payload, (st, name, data)
    await host.idle(30)
    ents = await rx_entries(bus)
    log.info(f'RX FIFO after the IN: {[hex(e) for e in ents]}')
    assert unit_bytes(ents) == W.handshake('ACK'), ents          # the host's ACK reached firmware
    r, _ = await reply_after(host, W.token('IN', ADDR, EP))
    assert r and r[0] == 'NAK', 'the arm must be used up'

    # SETUP: ACK, the 8 bytes in the mailbox, nothing in the RX FIFO
    setup8 = bytes([0x80, 6, 0, 1, 0, 0, 18, 0])
    await host.idle(8)
    assert await host.setup(ADDR, setup8) == 0
    stat = await bus.read(0, A['STAT'])
    mb = (await bus.read(0, A['MBOX0'])) | (await bus.read(0, A['MBOX1'])) << 32
    log.info(f'SETUP: STAT {stat:#x}, mailbox {mb.to_bytes(8, "little").hex()}')
    assert stat & (1 << 8) and mb.to_bytes(8, 'little') == setup8
    assert (await rx_entries(bus)) == []
    await bus.write(0, A['MBOX1'], 0)
    assert not (await bus.read(0, A['STAT'])) & (1 << 8)

    # OUT + DATA0: ACK, both units in the RX FIFO with their checks
    await host.idle(8)
    out_data = bytes(range(1, 9))
    await host.send(W.token('OUT', ADDR, EP))
    await host.idle(2)
    r, d = await reply_after(host, W.data_packet('DATA0', out_data))
    log.info(f'OUT: {r} after {d:.2f} bit times')
    assert r and r[0] == 'ACK', r
    ents = await rx_entries(bus)
    lasts = [i for i, e in enumerate(ents) if e >> 20 & 1]
    assert len(lasts) == 2, [hex(e) for e in ents]
    tok, dat = ents[:lasts[0] + 1], ents[lasts[0] + 1:]
    assert unit_bytes(tok) == W.token('OUT', ADDR, EP) and tok[-1] >> 21 & 0b11 == 0b11, [hex(e) for e in tok]
    assert unit_bytes(dat) == W.data_packet('DATA0', out_data) and dat[-1] >> 23 & 1, [hex(e) for e in dat]

    # Parked: NAK even with a packet armed; OUT data NAKed; SETUP still ACKed
    await arm(bus, W.data_packet('DATA0', payload))
    dut.parked.value = 1
    await host.idle(8)
    r, _ = await reply_after(host, W.token('IN', ADDR, EP))
    assert r and r[0] == 'NAK', f'parked IN: {r}'
    await host.idle(8)
    await host.send(W.token('OUT', ADDR, EP))
    await host.idle(2)
    r, _ = await reply_after(host, W.data_packet('DATA1', out_data))
    assert r and r[0] == 'NAK', f'parked OUT: {r}'
    await host.idle(8)
    setup2 = bytes([0x21, 9, 0, 2, 0, 0, 8, 0])
    assert await host.setup(ADDR, setup2) == 0
    mb = (await bus.read(0, A['MBOX0'])) | (await bus.read(0, A['MBOX1'])) << 32
    assert mb.to_bytes(8, 'little') == setup2
    assert (await rx_entries(bus)) == [], 'a parked lane keeps units out of the RX FIFO'
    dut.parked.value = 0
    await host.idle(8)
    st, data, name = await host.in_(ADDR, EP, 0)
    assert st == 0 and name == 'DATA0' and data == payload, 'the arm survives a park'

    # Bus reset
    await host.bus_reset(ms=0.01)
    assert (await bus.read(0, A['STAT'])) & (1 << 6)
    log.info('USB lane: all checks pass')


@cocotb.test()
async def usb_at_safe(dut):
    """at_safe drops while a unit arrives and while a reply is owed or sent."""
    bus, host = await start(dut)
    await config_usb(bus)
    await host.idle(4)
    seen = []

    async def watch():
        prev = 1
        while True:
            await RisingEdge(dut.clk_out)
            v = int(dut.at_safe.value) & 1
            if v != prev:
                seen.append((get_sim_time('ns'), v))
                prev = v

    w = cocotb.start_soon(watch())
    t0 = get_sim_time('ns')
    r, _ = await reply_after(host, W.token('IN', ADDR, EP))
    await host.idle(4)
    w.cancel()
    assert r and r[0] == 'NAK'
    assert int(dut.at_safe.value) & 1, 'back at a safepoint after the transaction'
    drops = [t for t, v in seen if v == 0]
    ups = [t for t, v in seen if v == 1]
    dut._log.info(f'at_safe edges (ns after the token started): {[(round(t - t0), v) for t, v in seen]}')
    assert len(drops) == 1 and len(ups) == 1, seen      # one span: token, owed reply, NAK


# ---------------------------------------------------------------------------
# 10BASE-T

QUIET_ETH = 4
RSPH_ETH = 13                                          # the tick on the middle clock of each half-bit


async def config_eth(bus, lane=1, pper=59999):
    regs = dict(
        CFG=3 | 1 << 10 | 2 << 11 | 1 << 15,
        RATE=(1 << 24) // 3 + 1,
        HUNT=0xd5 | 7 << 8 | RSPH_ETH << 12 | 0 << 16 | 15 << 20 | 15 << 24 | 1 << 28,
        TAIL=6 << 16 | 0x555,
        TIMES=QUIET_ETH,
        PULSE=pper | 5 << 16 | 0b01 << 20 | 1 << 22,
        CRCCFG=31 | 1 << 5,
        CRCAP=0xEDB88320, CRCAR=0xDEBB20E3)
    for k, v in regs.items():
        await bus.write(lane, A[k], v & ~(1 << 10) if k == 'CFG' else v)
    await bus.write(lane, A['CFG'], regs['CFG'])


def preamble_frame(frame):
    return bytes([0x55] * 7 + [0xd5]) + E.with_fcs(frame)


async def burst_on(dut, quiet_ns=400):
    await RisingEdge(dut.td_p)
    edges = [(get_sim_time('ns'), 1)]
    while True:
        t = Timer(quiet_ns, unit='ns')
        if await First(ValueChange(dut.td_p), t) is t:
            return edges, edges[-1][0] + 1
        edges.append((get_sim_time('ns'), int(dut.td_p.value)))


@cocotb.test()
async def eth_tx_frame(dut):
    bus, _ = await start(dut)
    await config_eth(bus)
    frame = E.echo_request()
    data = preamble_frame(frame)
    words = [data[k] | data[k + 1] << 8 if k + 1 < len(data) else data[k] for k in range(0, len(data), 2)]
    lens = [15 if k + 1 < len(data) else 7 for k in range(0, len(data), 2)]
    cap = cocotb.start_soon(burst_on(dut))
    await bus.write(1, A['TXD'], lens[0] << 16 | words[0])
    await bus.write(1, A['TXD'], lens[1] << 16 | words[1])
    await bus.write(1, A['TXGO'], 0)
    for w, n in zip(words[2:], lens[2:]):
        while (await bus.read(1, A['TXD'])) == 0:          # free entries
            pass
        await bus.write(1, A['TXD'], n << 16 | w)
    edges, t_end = await cap
    got = E.frame_from_bits(E.manchester_decode(edges, t_end))
    dut._log.info(f'sent {len(frame)} bytes + FCS; decoded {len(got) if got else None} bytes')
    assert got is not None and got[:len(frame) + 4] == E.with_fcs(frame), (got.hex() if got else None)
    assert E.crc32(got[:len(frame)]) == int.from_bytes(got[len(frame):len(frame) + 4], 'little')


@cocotb.test()
async def eth_rx_frame(dut):
    bus, _ = await start(dut)
    await config_eth(bus)
    frame = E.echo_request()
    data = preamble_frame(frame)
    halves = []
    for byte in data:
        for i in range(8):
            b = byte >> i & 1
            halves += [1 - b, b]

    async def inject():
        await Timer(1000, unit='ns')
        for h in halves:
            dut.eth_rx.value = h
            await Timer(50, unit='ns')
        dut.eth_rx.value = 1                                 # TP_IDL
        await Timer(300, unit='ns')
        dut.eth_rx.value = 0

    cocotb.start_soon(inject())
    ents = []
    t_end = get_sim_time('ns') + 20000 + len(halves) * 50
    while get_sim_time('ns') < t_end:
        v = await bus.read(1, A['RXD'], pop=True)
        if v >> 31:
            ents.append(v & 0x1ffffff)
            if v >> 20 & 1:
                break
    got = unit_bytes(ents)
    stat = await bus.read(1, A['STAT'])
    dut._log.info(f'received {len(got)} bytes, last entry {ents[-1]:#x}, STAT {stat:#x}')
    assert got == E.with_fcs(frame), got.hex()
    assert ents[-1] >> 22 & 1, 'CRC-32 must check'
    assert not stat & 0x10, 'no overrun'


@cocotb.test()
async def eth_link_pulses(dut):
    bus, _ = await start(dut)
    await config_eth(bus, pper=10)                           # every 176 clocks, for the test
    rises = []
    for _ in range(4):
        await RisingEdge(dut.td_p)
        t = get_sim_time('ns')
        await FallingEdge(dut.td_p)
        rises.append((t, get_sim_time('ns') - t))
    periods = [round((b[0] - a[0]) / CLK_NS) for a, b in zip(rises, rises[1:])]
    widths = [round(w / CLK_NS) for _, w in rises]
    dut._log.info(f'pulse periods {periods} clocks, widths {widths} clocks')
    assert all(p == 176 for p in periods) and all(w == 6 for w in widths), (periods, widths)


@cocotb.test(skip=os.environ.get('LANE_DEBUG') != '1')
async def usb_debug(dut):
    bus, host = await start(dut)
    await config_usb(bus)
    await host.idle(4)
    await host.send(W.token('IN', ADDR, EP))
    await host.idle(10)
    stat = await bus.read(0, A['STAT'])
    unit = await bus.read(0, A['UNIT'])
    ts = await bus.read(0, A['TSTAMP'])
    cfg = await bus.read(0, A['CFG'])
    act4 = await bus.read(0, A['ACT'] + 4)
    dut._log.info(f'STAT {stat:#x} UNIT {unit:#x} (len {unit & 0xfff}, type {unit >> 12 & 15}, pat {unit >> 16 & 1}, '
                  f'crca {unit >> 17 & 1}, crcb {unit >> 18 & 1}, err {unit >> 20 & 1}) TSTAMP {ts:#x} CFG {cfg:#x} ACT4 {act4:#x}')


def stuff_ref(bits, count, any_level):
    out, run, run_val = [], 0, 0
    for b in bits:
        run = run + 1 if ((b == run_val) if any_level else b) else (1 if any_level else 0)
        run_val = b
        out.append(b)
        if run == count:
            sb = (0 if run_val else 1) if any_level else 0
            out.append(sb)
            run, run_val = (1 if any_level else 0), sb
    return out


@cocotb.test()
async def alien_can_tx(dut):
    """A setting the chip was not designed for: CAN-like NRZ with any-level
    stuffing (STUFF 5), recessive idle (1), 40 clocks a bit, on lane 1 (two-entry
    FIFO, streamed as firmware would: a word whenever there is room). The wire
    must carry exactly the reference stuffing of the bits written."""
    bus, _ = await start(dut)
    await bus.write(1, A['RATE'], (1 << 24) // 40)
    await bus.write(1, A['CFG'], 1 | 5 << 2 | 1 << 5 | 1 << 8 | 1 << 9)
    rnd = random.Random(7)
    bits = [1, 0, 1, 0, 0, 1, 0, 1, 0] + [rnd.randrange(2) for _ in range(71)]
    words = [bits[k:k + 16] for k in range(0, len(bits), 16)]
    ent = [((len(w) - 1) << 16) | sum(b << i for i, b in enumerate(w)) for w in words]
    want = stuff_ref(bits, 5, True)
    got = []

    async def sample(n):
        await ClockCycles(dut.clk_out, 20)                  # the middle of the first symbol
        for _ in range(n):
            got.append(int(dut.td_p.value))
            await ClockCycles(dut.clk_out, 40)

    await bus.write(1, A['TXD'], ent[0])
    await bus.write(1, A['TXD'], ent[1])
    await bus.write(1, A['TXGO'], 0)
    cap = cocotb.start_soon(sample(len(want)))
    for e in ent[2:]:
        while (await bus.read(1, A['TXD'])) == 0:
            pass
        await bus.write(1, A['TXD'], e)
    await cap
    stat = await bus.read(1, A['STAT'])
    first_diff = next((k for k, (a, b) in enumerate(zip(got, want)) if a != b), None)
    dut._log.info(f'{len(want)} symbols; first difference at {first_diff}; STAT {stat:#x}')
    assert got == want and not stat & 0x20, (first_diff, got, want)
