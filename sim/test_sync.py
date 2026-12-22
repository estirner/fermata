"""Clocked lanes against an SPI peer written here (sim/tb_lane.v, sync_on).

target_modes   lane 0 as an SPI target in modes 0-3, MSB and LSB first, with the
               master's clock at 1, 3 and 5 MHz and at no fixed phase to ours:
               the armed answer to a matched command starts on the next bit, an
               unmatched command gets none, every byte reaches the FIFO, and MISO
               lets go when chip select rises.
target_once    a read longer than the answer: the action table is asked once per
               chip select, so one trigger, one answer, then MISO lets go.
target_reword  the firmware changes the word length after the command byte (8-bit
               command, 16-bit data): still one trigger and one answer.
target_park    halted, the same command gets the prepared word instead.
target_duplex  words queued before chip select go out from the first bit while
               the lane receives.
master_modes   lane 1 making the clock at 15, 7.5 and 1 MHz in modes 0-3: the
               peer samples what was sent, and the lane what the peer sent.
"""
import random

import cocotb
from cocotb.triggers import Edge, FallingEdge, First, Timer
from cocotb.utils import get_sim_time

from test_lane import A, entry, start

DUPLEX, CLKIN, CLKPOL, CLKOUT = 1 << 28, 1 << 29, 1 << 30, 1 << 31
MODES = {0: (0, 0), 1: (0, 1), 2: (1, 0), 3: (1, 1)}               # mode: CPOL, CPHA


def ckpol(mode):
    """1 when the peer samples on the falling edge (modes 1 and 2)."""
    return int(mode in (1, 2))


def bits(v, n, msb):
    return [v >> (n - 1 - k if msb else k) & 1 for k in range(n)]


def value(bs, msb):
    return sum(b << (len(bs) - 1 - k if msb else k) for k, b in enumerate(bs))


async def spi_xfer(dut, tx, nbytes, mode, half_ps, msb=True, tail_ps=None):
    """The master: tx bytes, then zeros up to nbytes. Returns the bytes on MISO
    and whether MISO was driven at each sample."""
    cpol, cpha = MODES[mode]
    out = [b for x in tx + bytes(nbytes - len(tx)) for b in bits(x, 8, msb)]
    got, oe = [], []
    dut.sck.value = cpol
    await Timer(half_ps, unit='ps')
    dut.cs_n.value = 0
    if not cpha:
        dut.sdi.value = out[0]
    await Timer(half_ps, unit='ps')
    for k, b in enumerate(out):
        if cpha:
            dut.sck.value = 1 - cpol
            dut.sdi.value = b
            await Timer(half_ps, unit='ps')
        got.append(int(dut.sdo.value)); oe.append(int(dut.sdo_oe.value))
        dut.sck.value = cpol if cpha else 1 - cpol                 # the sampling edge
        await Timer(half_ps, unit='ps')
        if not cpha:
            dut.sck.value = cpol
            if k + 1 < len(out):
                dut.sdi.value = out[k + 1]
            await Timer(half_ps, unit='ps')
    dut.cs_n.value = 1
    await Timer(tail_ps or 200_000, unit='ps')
    assert int(dut.sdo_oe.value) == 0, 'MISO still driven after chip select rose'
    return bytes(value(got[k:k + 8], msb) for k in range(0, len(got), 8)), \
        [all(oe[k:k + 8]) for k in range(0, len(oe), 8)]


def m_of(cmd, msb, n=8):
    """A command as the matcher holds it: m[0] is the first bit on the wire."""
    return value(bits(cmd, n, msb), False)


async def config_target(bus, mode, msb, cmd, lane=0, rxlen=7):
    typ = m_of(cmd, msb) & 15
    await bus.write(lane, A['CFG'], 0)
    regs = dict(HUNT=rxlen << 24, TAIL=0, TIMES=0, WIN=DUPLEX | CLKIN | (CLKPOL if ckpol(mode) else 0),
                MATCH0=m_of(cmd, msb), CARE0=0xff, MATCH1=m_of(cmd, msb), CARE1=0xff,
                REPLY=0xaaaa << 16 | 0x0180)
    for k, v in regs.items():
        await bus.write(lane, A[k], v)
    for k in range(8):
        await bus.write(lane, A['ACT'] + k, 0)
    e = entry(run=1, rrun=0, park=1, rpark=0, pat=1, trig=1)
    await bus.write(lane, A['ACT'] + typ // 2, e << 16 * (typ & 1))
    await bus.write(lane, A['CFG'], 1 | msb << 6 | 1 << 10 | 3 << 11 | ckpol(mode) << 9)


async def drain(bus, lane=0):
    out = []
    while (v := await bus.read(lane, A['RXD'], pop=True)) >> 31:
        out.append(v & 0x1ffffff)
    return out


async def sync_start(dut):
    r = await start(dut)
    dut.sync_on.value = 1
    return r[0]


ID = bytes([0xef, 0x40, 0x18])


async def arm_id(bus, msb, lane=0):
    await bus.write(lane, A['TXGO'], 3 << 18)
    first = (ID[0] << 8 | ID[1]) if msb else (ID[1] << 8 | ID[0])
    await bus.write(lane, A['TXD'], 15 << 16 | first)
    await bus.write(lane, A['TXD'], 7 << 16 | ID[2])
    await bus.write(lane, A['TXGO'], 1 << 17)


@cocotb.test()
async def target_modes(dut):
    bus = await sync_start(dut)
    rnd = random.Random(5)
    for mode in range(4):
        for msb in (1, 0):
            await config_target(bus, mode, msb, 0x9f)
            for mhz in (1, 3, 5):
                half = round(500_000 / mhz)
                for cmd in (0x9f, 0x03, 0x9e, 0x9f):
                    await Timer(rnd.randrange(16667), unit='ps')
                    await arm_id(bus, msb)
                    dut.sck.value = MODES[mode][0]
                    await Timer(200_000, unit='ps')
                    assert int(dut.at_safe.value) & 1
                    args = bytes([cmd]) + (rnd.randbytes(3) if cmd == 3 else b'')
                    got, oe = await spi_xfer(dut, args, 4, mode, half, msb)
                    where = f'mode {mode} msb {msb} {mhz} MHz command {cmd:02x}'
                    if cmd == 0x9f:
                        assert got[1:] == ID and oe == [False, True, True, True], f'{where}: {got.hex()} {oe}'
                    else:
                        assert not any(oe), f'{where}: answered {got.hex()}'
                    rx = await drain(bus)
                    data = bytes(e & 0xff for e in rx)
                    assert data == args + bytes(4 - len(args)), f'{where}: received {data.hex()}, sent {args.hex()}'
                    st = await bus.read(0, A['STAT'])
                    assert st >> 9 & 1 and not st >> 4 & 3, f'{where}: STAT {st:x}'
                    await bus.write(0, A['STAT'], 1 << 9)


@cocotb.test()
async def target_once(dut):
    bus = await sync_start(dut)
    await config_target(bus, 0, 1, 0x9f)
    pulses = []

    async def count():
        while True:
            await Edge(dut.trig)
            if int(dut.trig.value) & 1:
                pulses.append(get_sim_time('ns'))
    counter = cocotb.start_soon(count())
    for armed in (1, 0, 1):
        await bus.write(0, A['TXGO'], 3 << 18)
        if armed:
            await arm_id(bus, 1)
        pulses.clear()
        got, oe = await spi_xfer(dut, b'\x9f', 8, 0, 250_000)
        want = ID if armed else b'\x01\x80'
        assert got[1:1 + len(want)] == want, got.hex()
        assert oe == [False] + [True] * len(want) + [False] * (7 - len(want)), f'answered again: {got.hex()} {oe}'
        assert len(pulses) == 1, f'{len(pulses)} triggers in one chip select'
        await drain(bus)
    counter.cancel()


@cocotb.test()
async def target_reword(dut):
    bus = await sync_start(dut)
    rnd = random.Random(9)
    pulses = []

    async def count():
        while True:
            await Edge(dut.trig)
            if int(dut.trig.value) & 1:
                pulses.append(get_sim_time('ns'))

    async def reword(bit):
        await FallingEdge(dut.cs_n)
        await Timer(500_000 * bit + 120_000, unit='ps')
        await bus.write(0, A['HUNT'], 15 << 24)
    counter = cocotb.start_soon(count())
    for bit in (9, 11, 14):                                        # inside the second byte
        await config_target(bus, 0, 1, 0x9f)
        await arm_id(bus, 1)
        pulses.clear()
        task = cocotb.start_soon(reword(bit))
        args = b'\x9f' + rnd.randbytes(6)
        got, oe = await spi_xfer(dut, args, 9, 0, 250_000)
        await task
        assert got[1:4] == ID and oe == [False] + [True] * 3 + [False] * 5, f'answered again: {got.hex()} {oe}'
        assert len(pulses) == 1, f'{len(pulses)} triggers in one chip select'
        words = [(e >> 16 & 15, e & 0xffff) for e in await drain(bus)]
        data = args + bytes(2)
        assert words == [(7, 0x9f)] + [(15, data[k] << 8 | data[k + 1]) for k in (1, 3, 5, 7)], words
    counter.cancel()


@cocotb.test()
async def target_park(dut):
    bus = await sync_start(dut)
    await config_target(bus, 0, 1, 0x05)
    await arm_id(bus, 1)
    dut.parked.value = 1
    for _ in range(3):                                             # the armed packet stays armed
        got, oe = await spi_xfer(dut, b'\x05', 3, 0, 250_000)
        assert got[1:] == b'\x01\x80' and oe == [False, True, True], (got.hex(), oe)
        assert not await drain(bus), 'a parked lane filled its FIFO'
    dut.parked.value = 0
    got, oe = await spi_xfer(dut, b'\x05', 4, 0, 250_000)
    assert got[1:] == ID and oe[1:] == [True] * 3


@cocotb.test()
async def target_duplex(dut):
    bus = await sync_start(dut)
    rnd = random.Random(6)
    for mode in range(4):
        await config_target(bus, mode, 1, 0x9f, rxlen=15)
        for n in range(6):
            tx, rx = rnd.randbytes(12), rnd.randbytes(12)
            for k in range(0, 12, 2):
                await bus.write(0, A['TXD'], 15 << 16 | tx[k] << 8 | tx[k + 1])
            await bus.write(0, A['TXGO'], 0)                       # waits for chip select
            dut.sck.value = MODES[mode][0]
            await Timer(300_000 + rnd.randrange(16667), unit='ps')
            assert int(dut.sdo_oe.value) == 0
            cut = 12 if n % 2 == 0 else 5                          # a master may stop early
            got, oe = await spi_xfer(dut, rx[:cut], cut, mode, 100_000)
            assert got == tx[:cut] and all(oe), f'mode {mode}: sent {tx.hex()}, read {got.hex()} {oe}'
            ents = await drain(bus)
            data = b''.join((e & 0xffff).to_bytes(2, 'big') if (e >> 16 & 15) == 15 else bytes([e & 0xff]) for e in ents)
            assert data == rx[:cut], f'mode {mode}: received {data.hex()}, sent {rx[:cut].hex()}'
            free = await bus.read(0, A['TXD'])
            assert free == 6, f'{6 - free} words of a cut transfer left in the FIFO'


async def spi_peer(dut, tx, mode, got, clocks):
    """An SPI target on lane 1's pins: samples MOSI (td_p) on SCK (td_n), answers
    on eth_rx 15 ns after the launch edge."""
    cpol, cpha = MODES[mode]
    out = [b for x in tx for b in bits(x, 8, 1)]
    k = 0
    if not cpha:
        dut.eth_rx.value = out[0]
        k = 1
    while True:
        await Edge(dut.td_n)
        lead = int(dut.td_n.value) != cpol
        clocks.append(get_sim_time('ps'))
        if lead != bool(cpha):                                     # the sampling edge
            got.append(int(dut.td_p.value))
        elif k < len(out):
            await Timer(15_000, unit='ps')
            dut.eth_rx.value = out[k]
            k += 1


@cocotb.test()
async def master_modes(dut):
    bus = await sync_start(dut)
    rnd = random.Random(7)
    for mode in range(4):
        for rate, half_clk in ((1 << 23, 2), (1 << 22, 4), ((1 << 24) // 30 + 1, 30)):
            await bus.write(1, A['CFG'], 0)
            for k, v in dict(HUNT=15 << 24, TAIL=0, TIMES=0, RATE=rate,
                             WIN=DUPLEX | CLKIN | CLKOUT | (CLKPOL if ckpol(mode) else 0)).items():
                await bus.write(1, A[k], v)
            await bus.write(1, A['CFG'], 1 | 1 << 6 | 1 << 10 | 3 << 11 | MODES[mode][0] << 9)
            await Timer(300_000, unit='ps')
            tx, rx = rnd.randbytes(16), rnd.randbytes(16)
            dut.m_cs_n.value = 0
            got, clocks, ents = [], [], []
            peer = cocotb.start_soon(spi_peer(dut, rx, mode, got, clocks))
            await Timer(100_000, unit='ps')
            words = [tx[k] << 8 | tx[k + 1] for k in range(0, 16, 2)]
            await bus.write(1, A['TXD'], 15 << 16 | words.pop(0))
            await bus.write(1, A['TXD'], 15 << 16 | words.pop(0))
            await bus.write(1, A['TXGO'], 0)
            while words or (await bus.read(1, A['TXGO'])) & 1:
                if words and (await bus.read(1, A['TXD'])) & 15:
                    await bus.write(1, A['TXD'], 15 << 16 | words.pop(0))
                ents += await drain(bus, 1)
            await Timer(200_000, unit='ps')
            dut.m_cs_n.value = 1
            await Timer(200_000, unit='ps')
            ents += await drain(bus, 1)
            peer.cancel()
            where = f'mode {mode}, half period {half_clk} clocks'
            assert int(dut.td_n.value) == MODES[mode][0], f'{where}: SCK idles at the wrong level'
            assert len(clocks) == 256, f'{where}: {len(clocks)} clock edges'
            gaps = {round((b - a) / 16_666) for a, b in zip(clocks, clocks[1:])}
            assert gaps <= {half_clk - 1, half_clk, half_clk + 1}, f'{where}: gaps {gaps}'
            sent = bytes(value(got[k:k + 8], 1) for k in range(0, len(got), 8))
            assert sent == tx, f'{where}: the peer read {sent.hex()}, sent {tx.hex()}'
            recv = b''.join((e & 0xffff).to_bytes(2, 'big') for e in ents)
            assert recv == rx, f'{where}: received {recv.hex()}, the peer sent {rx.hex()}'
