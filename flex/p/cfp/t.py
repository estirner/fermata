"""The management interface of CFP modules, 100 Gigabit transceivers (CFP MSA management interface: MDIO clause 45, up to 4 MHz): the host,
at 3.75 MHz. The bench is the module.

The decoder names the registers but not their contents, so the MDIO decoder below it reads the payload.
"""
MS, SPAN_US, STEP_NS, firmware = 3, 15, 10, ('differ', 'rounds', 'id')
FASTEST = {'uio5': 4e6}
C = {'C': 'uio5', 'D': 'uio4'}
JUDGE = {'x': (C, 'mdio:mdc=C:mdio=D,cfp|cfp'), 'm': (C, 'mdio:mdc=C:mdio=D|mdio=decode:frame-error')}


def peers_(b, D):
    reg = {0x8000: 0x0e}

    def rise():
        while True:
            yield b.edge('uio5')
            if b.get('uio5'):
                return b.get('uio4')

    def module():
        ones = addr = 0
        while True:
            x = yield from rise()
            if x:
                ones += 1
                continue
            if ones < 32:
                ones = 0
                continue
            ones, w = 0, (yield from rise())
            for _ in range(12):
                w = w << 1 | (yield from rise())
            op = w >> 10
            assert w & 0x13ff == 1, hex(w)
            if op >= 2:
                v = reg.get(addr, 0)
                yield from rise()
                for i in range(17):
                    yield b.wait(8)                         # 133 ns after MDC rises
                    b.drive('uio4', v >> 16 - i & 1)
                    yield from rise()
                yield b.wait(3)
                b.release('uio4')
                addr += op == 2
            else:
                v = 0
                for _ in range(18):
                    v = v << 1 | (yield from rise())
                if op:
                    reg[addr] = v & 0xffff
                else:
                    addr = v & 0xffff
    return [module()]


def check(text, D, res):
    x, m = ([y.split(': ', 1)[1] for y in text[k]] for k in 'xm')
    round_ = ['CFP NVR 1: Basic ID register', 'Module identifier: CFP'] + ['User NVR 1: User data register'] * 16
    n = res['fw']['rounds']
    assert n >= 2 and x[:18 * n] == round_ * n, (n, x[:20])
    want = ['ADDR: 8000 READ:  000E PRTAD: 00 DEVAD: 01'] + [f'ADDR: {0x8800 + i:04X} WRITE: {v:04X} PRTAD: 00 DEVAD: 01' for i, v in enumerate(D)] + \
        [f'ADDR: {0x8800 + i:04X} READ:  {v:04X} PRTAD: 00 DEVAD: 01' for i, v in enumerate(D)]
    m = [y for y in m if 'ADDR: ' in y and ('READ' in y or 'WRITE' in y)]
    assert m[:33 * n] == want * n, [(a, b) for a, b in zip(m, want) if a != b][:3] or m[:4]
    assert res['fw']['differ'] == 0 and res['fw']['id'] == 0x0e, res['fw']
    return len(m)
