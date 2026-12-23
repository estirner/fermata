"""Analog Devices ADE7758 three-phase energy meter over SPI (its datasheet: mode 1, up to 10 MHz, 0.9 us between written bytes and 4 us
before a read): the controller, at 10 MHz. The bench is the meter chip.
"""
import peers
import bench as B

MS, SPAN_US, STEP_NS, firmware = 1.5, 8, 5, ('differ', 'rounds', 'sum')
FASTEST = {'uio5': 10e6}
JUDGE = {'x': ({'C': 'uio5', 'S': 'uio6', 'O': 'uo3', 'I': 'ui7'}, 'spi:clk=C:cs=S:mosi=O:miso=I:cpha=1,ade77xx|ade77xx')}
METER = {0x01: 0x1234, 0x07: 0x2345, 0x0a: 0x1c4a30, 0x0d: 0x123c21, 0x10: 0x07d2, 0x11: 0x1b}
W = [('SAGCYC', 0x1d, 1), ('SAGLVL', 0x1e, 1), ('VPINTLVL', 0x1f, 1), ('IPINTLVL', 0x20, 1), ('ZXTOUT', 0x1b, 2), ('LINECYC', 0x1c, 2),
     ('Mask', 0x18, 3), ('AWG', 0x2a, 2), ('BWG', 0x2b, 2), ('CWG', 0x2c, 2), ('AVARG', 0x2d, 2)]
M = [('AWATTHR', 1), ('AVAHR', 7), ('AIRMS', 0x0a), ('AVRMS', 0x0d), ('FREQ', 0x10), ('TEMP', 0x11)]


def peers_(b, D):
    mem, size = dict(METER), {r: n for _, r, n in W} | {1: 2, 7: 2, 0x0a: 3, 0x0d: 3, 0x10: 2, 0x11: 1}

    def answer(got):
        if not got or got[0] & 0x80 or len(got) > size.get(got[0], 0):
            return 0xff
        return mem.get(got[0], 0) >> 8 * (size[got[0]] - len(got)) & 0xff

    def done(got):
        if got and got[0] & 0x80:
            assert len(got) == size[got[0] & 0x7f] + 1, got
            mem[got[0] & 0x7f] = int.from_bytes(bytes(got[1:]), 'big')
    d = b.result['spi'] = peers.SpiDevice(b, answer, mode=1, done=done)
    return [d.run()]


def windows(log, res):
    e = B.edges(log, 'uio5')
    gaps = [y[0] - x[0] for x, y in zip(e, e[1:]) if y[0] - x[0] > 6]
    res['gap'] = min(gaps) / 60
    return [(0, None)]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    n = int.from_bytes(D[11:], 'big') << 8
    v = [D[0], D[1], D[2], D[3], D[4] << 8 | D[5], D[6] << 8 | D[7], int.from_bytes(D[8:11], 'big')] + [n >> s & 0xfff for s in (36, 24, 12, 0)]
    want = [f'{w[0]}: {a:#x}' for w, a in zip(W, v)] * 2 + [f'{m}: {METER[r]:#x}' for m, r in M]
    k = len(x) // len(want)
    assert k >= 2 and x[:k * len(want)] == want * k, x[:len(want)]
    assert res['fw']['differ'] == 0 and res['fw']['sum'] == sum(METER.values()) and 9.9e6 < res['spi'].fmax <= 10.1e6, (res['fw'], res['spi'].fmax)
    assert res['gap'] >= 0.9, res['gap']
    return len(x)
