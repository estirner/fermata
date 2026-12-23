"""SWIM, the STM8's single-wire debug port (ST UM0470, low speed: 22 clocks of 8 MHz a bit): the programmer. The bench is
an STM8 with 16 bytes of RAM at address 0.
"""
MS, SPAN_US, firmware = 14, 350, ('differ', 'faults', 'rounds')
JUDGE = {'x': ({'S': 'uio3'}, 'swim:swim=S|swim=protocol')}


def peers_(b, D):
    ram = b.result['ram'] = {}
    L = 'uio3'

    def fall():
        while not b.get(L):
            yield b.edge(L)
        while b.get(L):
            yield b.edge(L)

    def rx():
        yield from fall()
        t0 = b.now
        while not b.get(L):
            yield b.edge(L)
        return int(b.now - t0 < 82)

    def tx(v):
        b.od(L, 0)
        yield b.wait(16 if v else 148)
        b.od(L, 1)
        yield b.wait(148 if v else 16)

    def byte(n=8):
        assert (yield from rx()) == 0, 'start bit'
        v = 0
        for _ in range(n):
            v = v << 1 | (yield from rx())
        p = yield from rx()
        assert p == bin(v).count('1') % 2, 'parity'
        yield b.wait(164 + 40)
        yield from tx(1)
        return v

    def target():
        edges = 0
        while edges < 9:
            yield from fall()
            edges += 1
        while not b.get(L):
            yield b.edge(L)
        yield b.wait(60 * 12)
        b.od(L, 0)
        yield b.wait(960)                                           # the synchronisation frame: 128 clocks of 8 MHz
        b.od(L, 1)
        while True:
            c = yield from byte(3)
            n = yield from byte()
            a = (yield from byte()) << 16 | (yield from byte()) << 8 | (yield from byte())
            for k in range(n):
                if c == 2:
                    ram[a + k] = yield from byte()
                else:
                    yield b.wait(60)
                    v = ram[a + k]
                    for x in [1] + [v >> i & 1 for i in range(7, -1, -1)] + [bin(v).count('1') % 2]:
                        yield from tx(x)
                    assert (yield from rx()) == 1, 'no acknowledge from the host'
                    yield b.wait(100)
    return [target()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    want = []
    for i in (0, 8):
        for c in ('write on-the-fly', 'read on-the-fly'):
            want += [c, 'byte count 0x08', f'address 0x{i:06x}'] + [f'0x{v:02x}' for v in D[i:i + 8]]
    x = x[1:] if x[0] == 'synchronization frame' else x             # the entry sequence begins with 16 us low, as long as one
    assert x[:6] == ['enter sequence', 'synchronization frame', 'write on-the-fly', 'byte count 0x01', 'address 0x007f80', '0xa0'], x[:8]
    x = x[6:]
    assert len(x) >= len(want), (len(x), x[-5:])
    for i, y in enumerate(x):
        assert y == want[i % len(want)], (i, y, want[i % len(want)])
    assert res['fw']['differ'] == 0 and res['fw']['faults'] == 0, res['fw']
    return 1 + x.count('address 0x000000') + x.count('address 0x000008')
