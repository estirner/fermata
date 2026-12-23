"""LIN, the single wire bus of cars (LIN specification 2.2A, 19.2 kbit/s): the commander. The bench is the transceiver and a responder that
answers one identifier; the judge listens on the bus.
"""
MS, SPAN_US, STEP_NS, HOLD_US, firmware = 58, 6000, 2000, (500, 8000), ('frames', 'bad')
JUDGE = {'x': ({'B': 'ui3'}, 'uart:rx=B:baudrate=19200,lin|lin')}
BIT = 60e6 / 19200


def pid(i):
    v = [i >> k & 1 for k in range(6)]
    return i | (v[0] ^ v[1] ^ v[2] ^ v[4]) << 6 | (1 ^ v[1] ^ v[3] ^ v[4] ^ v[5]) << 7


def checksum(p, d):
    s = p
    for x in d:
        s += x
        s = s - 255 if s > 255 else s
    return 255 - s


def peers_(b, D):
    s = dict(resp=1)
    b.ui('ui3', 1)
    b.result['t0'] = 6000
    b.result['answers'] = 0

    def wire():                                         # the transceiver: either side pulls the bus low
        while True:
            yield b.wait(60)
            b.ui('ui3', b.get('uo0') & s['resp'])
            yield b.edge('uo0', t=600)

    def responder():
        def byte():
            while b.get('ui3'):
                yield b.edge('ui3')
            t, v = b.now, 0
            for i in range(9):
                yield b.at(t + (i + 1.5) * BIT)
                v |= b.get('ui3') << i
            return v & 0xff if v >> 8 else None
        yield b.wait(6000)
        while True:
            while b.get('ui3'):
                yield b.edge('ui3')
            t = b.now
            while not b.get('ui3'):
                yield b.edge('ui3')
            if b.now - t < 12.5 * BIT:
                continue
            assert (yield from byte()) == 0x55, 'no sync byte'
            p = yield from byte()
            if p != pid(0x20):
                continue
            d = bytes(v ^ 0xff for v in D[:8])
            t = b.now + 2 * BIT
            for v in d + bytes([checksum(p, d)]):
                for x in [0] + [v >> i & 1 for i in range(8)] + [1]:
                    yield b.at(t)
                    s['resp'] = x
                    b.ui('ui3', b.get('uo0') & x)
                    t += BIT
            b.result['answers'] += 1
    return [wire(), responder()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    want = []
    for i, d in ((0x10, D[:8]), (0x11, D[8:]), (0x20, bytes(v ^ 0xff for v in D[:8]))):
        p = pid(i)
        want.append(['Break condition', 'Sync', f'ID: {i:02X} Parity: {p >> 6} (ok)'] + [f'Data: 0x{v:02X}' for v in d] +
                    [f'Checksum: 0x{checksum(p, d):02X}'])
    m = []
    for y in x:
        if y == 'Break condition':
            m.append([])
        m[-1].append(y)
    if len(m[-1]) < len(want[0]):
        m.pop()
    assert len(m) >= 3, m
    for i, y in enumerate(m):
        assert y == want[i % 3], (i, y, want[i % 3])
    f = res['fw']
    assert not f['bad'] and f['frames'] == res['answers'] >= 1, f
    return len(m)
