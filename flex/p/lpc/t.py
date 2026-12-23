"""The low pin count bus of PC mainboards (Intel's LPC specification 1.1; its clock is PCI's, which may be anything up to 33 MHz): the host,
at 0.6 to 0.9 MHz. The bench is a flash chip and a port 0x80 display. sigrok's decoder reads every cycle as if it were a read, so it
judges the memory reads and the bench judges the writes.

The decoder takes every change of a pin while LCLK is high for another clock, so it misreads chipsets, which change LAD[3:0] just after
the rise (sigrok's own captures of an Intel H55 and of a POWER9 show it). Here LAD changes with the fall.
"""
MS, SPAN_US, STEP_NS, firmware = 3.2, 18, 25, ('rounds', 'wrong', 'late')
FASTEST = {'uo1': 33e6}
JUDGE = {'x': ({'F': 'uo0', 'C': 'uo1', 'A': 'uio0', 'B': 'uio1', 'D': 'uio2', 'E': 'uio3'}, 'lpc:lframe=F:lclk=C:lad0=A:lad1=B:lad2=D:lad3=E|lpc')}


def peers_(b, D):
    s = b.result['s'] = dict(reads=[], port=[], t=[])

    def lad(v):
        for i in range(4):
            b.drive(f'uio{i}', v >> i & 1)

    def target():
        def rise(level=1):
            while True:
                yield b.edge('uo1')
                if b.get('uo1') == level:
                    return b.pads >> 8 & 15, b.get('uo0')

        def answer(nibbles):
            yield from rise()                           # the host has driven 1111
            yield from rise()                           # nobody drives
            for v in nibbles + [15]:
                yield from rise(0)
                lad(v)
                yield from rise()
            yield from rise(0)
            for i in range(4):
                b.release(f'uio{i}')
        while True:
            v, frame = yield from rise()
            if frame or v:
                continue
            t0 = b.now
            while not frame:
                start = v
                v, frame = yield from rise()
            assert start == 0 and b.get('uo2'), start
            kind, a = v, 0
            for _ in range(8 if kind == 4 else 4):
                a = a << 4 | (yield from rise())[0]
            if kind == 4:
                r = a >> 24 ^ a >> 16 & 255 ^ a >> 8 & 255 ^ a & 255
                s['reads'].append(a)
                s['t'].append(t0)
                yield from answer([0, r & 15, r >> 4])
            else:
                assert (kind, a) == (2, 0x80), (kind, a)
                v = (yield from rise())[0]
                s['port'].append(v | (yield from rise())[0] << 4)
                yield from answer([0])
    return [target()]


def windows(log, res):
    t = res['s']['t']
    return [(a - 90, a + 32 * 60) for a in t[:len(t) // 4 * 4]]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    s, f = res['s'], res['fw']
    n = f['rounds']
    assert n >= 1 and not f['wrong'] and not f['late'], f
    want = []
    for k in range(4):
        a = D[4 * k:4 * k + 4]
        want += ['Start of cycle for a target', 'Cycle type: Memory read', f'Address: 0x{a.hex()}', 'TAR, cycle 0: 1111', 'TAR, cycle 1: 1111',
                 'SYNC, cycle 0: 0000', f'DATA: 0x{a[0] ^ a[1] ^ a[2] ^ a[3]:02x}', 'TAR, cycle 0: 1111', 'TAR, cycle 1: 1111']
    k = len(s['reads']) // 4
    assert k >= n and x == want * k, (k, x[:12], [z for z in zip(x, want * k) if z[0] != z[1]][:3])
    assert bytes(s['port'][:16 * n]) == D * n, s['port']
    return 20 * n
