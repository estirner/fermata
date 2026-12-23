"""PDI, the Program and Debug Interface of Atmel's ATxmega (XMEGA AU manual, chapter 32): the programmer. The bench is the target. A clock
that stops for 100 us ends the session, so hart 1 makes it and goes on while a debugger holds hart 0.
"""
MS, SPAN_US, STEP_NS, firmware = 6, 150, 20, ('differ', 'bad', 'rounds', 'enabled')
FASTEST = {'uio5': 10e6}
JUDGE = {'x': ({'CK': 'uio5', 'DT': 'uio3'}, 'avr_pdi:reset=CK:data=DT|avr_pdi=pdi_cmds:parity-err:stop-err:break')}
KEY = 0x1289ab45cdd888ff


def peers_(b, D):
    mem = b.result['mem'] = {}
    st = b.result['st'] = dict(guard=128, key=False, bad=0, late=0)

    def clk(v):
        """The clock's next edge to v; a clock at rest for 100 us ends the session."""
        while True:
            t0 = b.now
            yield b.edge('uio5', t=6000)
            if b.now - t0 >= 6000:
                st['late'] += 1
            if b.get('uio5') == v:
                return b.get('uio3')

    def take():
        while (yield from clk(1)):
            pass
        v = 0
        for i in range(11):
            v |= (yield from clk(1)) << i
        if bin(v & 0x1ff).count('1') & 1 or v >> 9 != 3:
            st['bad'] += 1
        return v & 0xff

    def give(data):
        for i in range(st['guard']):
            yield from clk(0)
        for x in data:
            w = 0xc00 | (bin(x).count('1') & 1) << 9 | x << 1
            for i in range(12):
                yield from clk(0)
                yield b.wait(3)                     # 50 ns after the edge
                b.drive('uio3', w >> i & 1)
        yield from clk(0)
        b.release('uio3')

    def number(n):
        v = 0
        for i in range(n):
            v |= (yield from take()) << 8 * i
        return v

    def target():
        while b.get('uio5'):
            yield b.edge('uio5')
        t0 = b.now
        while not b.get('uio5'):
            assert b.get('uio3'), 'data must be high'
            yield b.edge('uio5', 'uio3')
        assert b.now - t0 > 60, 'data was not high long enough before the clock'
        for i in range(15):
            assert (yield from clk(1)), 'data must stay high for 16 clocks'
        ptr = rep = 0
        while True:
            op = yield from take()
            kind, a, n = op >> 5, (op >> 2 & 3) + 1, (op & 3) + 1
            count, rep = rep + 1, 0
            if kind == 7:
                st['key'] = (yield from number(8)) == KEY
            elif kind == 6:
                v = yield from take()
                if op & 15 == 2:
                    st['guard'] = [128, 64, 32, 16, 8, 4, 2, 2][v & 7]
            elif kind == 4:
                yield from give([2 if st['key'] else 0])
            elif kind == 5:
                rep = yield from number(n)
            elif kind in (0, 2):
                addr = yield from number(a)
                if kind == 0:
                    yield from give([mem.get(addr + i, 0xff) for i in range(n)])
                else:
                    for i in range(n):
                        mem[addr + i] = yield from take()
            elif a == 3:
                ptr = yield from number(n)
            else:
                assert a == 2
                if kind == 1:
                    yield from give([mem.get(ptr + i, 0xff) for i in range(n * count)])
                else:
                    for i in range(n * count):
                        mem[ptr + i] = yield from take()
                ptr += n * count
    return [target()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    first = ['STCS ctrl 0x05', f'KEY 0x{KEY:016x}', 'LDCS status 0x02']
    want = ['STS 0x01002000 0x' + D[3::-1].hex(), 'ST ptr 0x01002004', 'REPEAT 0x0b', 'ST *(ptr++) ' + ' '.join(f'0x{v:02x}' for v in D[4:]),
            'ST ptr 0x01002000', 'REPEAT 0x0f', 'LD *(ptr++) ' + ' '.join(f'0x{v:02x}' for v in D), f'LDS 0x0100200e 0x{D[15]:02x}{D[14]:02x}']
    n = res['fw']['rounds']
    assert n >= 2 and x[:3 + 8 * n] == first + want * n, next((p for p in zip(x, first + want * n) if p[0] != p[1]), (n, len(x)))
    assert len(x) - 3 - 8 * n < 9 and res['fw'] == dict(differ=0, bad=0, rounds=n, enabled=2) and not res['st']['bad'] and not res['st']['late'], res
    return 3 + 8 * n
