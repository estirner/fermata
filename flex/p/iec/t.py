"""Commodore's serial IEEE-488 bus (IEC; timing from the "Commodore 64 Programmer's Reference Guide", serial bus timing): the
computer, as talker and as listener. The bench is disk drive 8, which keeps what channel 2 gets and gives it back.
"""
MS, SPAN_US, STEP_NS, PAUSE_FACTOR, HOLD_US, LIMIT_MS, firmware = 66, 1000, 1000, 1, (50, 3000), 200, ('differ', 'rounds', 'lost')
JUDGE = {'x': ({'D': 'uio0', 'C': 'uio1', 'A': 'uio2'}, 'iec:data=D:clk=C:atn=A|iec=items:eoi')}
US = 60


def peers_(b, D):
    D_, C, A = 'uio0', 'uio1', 'uio2'
    got = b.result['got'] = []

    def level(pin, v, atn=None):
        """Waits for a level; False when ATN leaves the level atn first."""
        while b.get(pin) != v:
            yield b.edge(pin, A)
            if atn is not None and b.get(A) != atn:
                return False
        return True

    def listen(atn):
        """A byte and its EOI, or None when ATN changes between bytes."""
        if not (yield from level(C, 1, atn)):
            return None
        yield b.wait(30 * US)
        b.od(D_, 1)
        t0, eoi = b.now, False
        while b.get(C):
            yield b.edge(C, t=max(1, t0 + 200 * US - b.now) if not eoi else None)
            if b.get(C) and not eoi and b.now >= t0 + 200 * US:
                eoi = True
                b.od(D_, 0)
                yield b.wait(60 * US)
                b.od(D_, 1)
        v = 0
        for i in range(8):
            yield from level(C, 1)
            yield b.wait(2)
            v |= b.get(D_) << i
            yield from level(C, 0)
        yield b.wait(20 * US)
        b.od(D_, 0)
        return v, eoi

    def talk(v, eoi):
        b.od(C, 1)
        yield from level(D_, 1)
        if eoi:
            yield from level(D_, 0)
            yield from level(D_, 1)
        yield b.wait(40 * US)
        b.od(C, 0)
        for i in range(8):
            b.od(D_, v >> i & 1)
            yield b.wait(70 * US)
            b.od(C, 1)
            yield b.wait(60 * US)
            b.od(C, 0)
            b.od(D_, 1)
        yield from level(D_, 0)
        yield b.wait(100 * US)

    def drive():
        role, store = None, []
        while True:
            yield from level(A, 0)
            b.od(C, 1)
            b.od(D_, 0)
            yield from level(C, 0)
            while not b.get(A):
                r = yield from listen(0)
                if r is None:
                    break
                v = r[0]
                role = {0x28: 'listen', 0x48: 'talk', 0x3f: None, 0x5f: None}.get(v, role)
            if role == 'listen':
                store = []
                while True:
                    r = yield from listen(1)
                    if r is None:
                        break
                    store.append(r[0])
                    if r[1]:
                        got.append(bytes(store))
            elif role == 'talk':
                yield from level(C, 1)
                b.od(C, 0)
                b.od(D_, 1)
                yield b.wait(80 * US)
                for i, v in enumerate(store):
                    yield from talk(v, i == len(store) - 1)
                b.od(C, 1)
            else:
                b.od(D_, 1)
    return [drive()]


def check(text, D, res):
    x = [y.split(': ', 1)[1].strip() if ': ' in y else '' for y in text['x']]
    d = [f'{v:02X}' for v in D]
    byte = lambda s, eoi='': [s, eoi]
    want = sum([byte(s) for s in ['28', '62'] + d[:15]], []) + byte(d[15], 'EOI') + byte('3F') + \
        sum([byte(s) for s in ['48', '62'] + d[:15]], []) + byte(d[15], 'EOI') + byte('5F')
    assert len(x) >= len(want), (len(x), len(want), x[:12])
    for i, y in enumerate(x):
        assert y == want[i % len(want)], (i, y, want[i % len(want)])
    assert res['got'] and set(res['got']) == {D} and res['fw']['differ'] == 0 and res['fw']['lost'] == 0 and res['fw']['rounds'], res['fw']
    return len(x) // 2
