"""MDIO, the management interface of Ethernet PHYs (IEEE 802.3 clauses 22 and 45; MDC at 2.5 MHz, its limit): the station (MAC) side.
The bench is the PHY.
"""
MS, SPAN_US, STEP_NS, firmware = 1.4, 20, 20, ('differ', 'rounds', 'id')
FASTEST = {'uio5': 2.5e6}
JUDGE = {'x': ({'C': 'uio5', 'D': 'uio4'}, 'mdio:mdc=C:mdio=D|mdio=decode:frame-error')}


def peers_(b, D):
    reg = b.result['reg'] = {}
    late = b.result['late'] = []

    def rise():
        while True:
            yield b.edge('uio5')
            if b.get('uio5'):
                return b.get('uio4')

    def phy():
        ones, addr = 0, 0
        while True:
            x = yield from rise()
            if x:
                ones += 1
                continue
            if ones < 32:
                ones = 0
                continue
            ones = 0
            st, w = (yield from rise()), 0
            for _ in range(12):
                w = w << 1 | (yield from rise())
            op, p, r = w >> 10, w >> 5 & 31, w & 31
            read = op == 2 if st else op == 3
            if read and p == 5:
                v = reg.get(r, 0) if st else {(1, 2): 0x0141}.get((r, addr), 0xffff)
                yield from rise()                           # the first turnaround bit: nobody drives
                for i in range(17):
                    yield b.wait(12)                        # 200 ns after MDC rises (the limit is 300)
                    b.drive('uio4', v >> 16 - i & 1)        # the second turnaround bit, 0, then the data
                    yield from rise()
                yield b.wait(3)
                b.release('uio4')
            else:
                v = 0
                for _ in range(18):
                    v = v << 1 | (yield from rise())
                v &= 0xffff
                if p == 5 and st:
                    reg[r] = v
                elif p == 5:
                    addr = v
    return [phy()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    w = [D[2 * i:2 * i + 2].hex().upper() for i in range(8)]
    want = [f'WRITE: {w[i]} PHYAD: 05 REGAD: {16 + i}' for i in range(8)] + \
        [f'READ:  {w[i]} PHYAD: 05 REGAD: {16 + i}' for i in range(8)] + ['ADDR: 0002 READ:  0141 PRTAD: 05 DEVAD: 01']
    assert len(x) >= 2 * len(want), x
    for i, y in enumerate(x):
        assert y == want[i % 17], (i, y, want[i % 17])
    assert res['fw']['differ'] == 0 and res['fw']['id'] == 0x0141, res['fw']
    return len(x)
