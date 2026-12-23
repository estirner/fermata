"""NFC, ISO/IEC 14443-3 type A at 106 kbit/s (modified Miller code; NXP's NTAG/Ultralight commands): the reader. The bench is the card: a
seven-byte number, pages of memory, answers 91.2 or 86.4 us after the last pause, as the standard demands.
"""
MS, SPAN_US, STEP_NS, HOLD_US, PAUSE_FACTOR, LIMIT_MS, firmware = 24, 900, 100, (50, 800), 1.3, 200, ('rounds', 'bad', 'differ', 'card')
JUDGE = {'x': ({'F': 'uo0'}, 'miller:data=F|miller=bitstring')}
UID = bytes.fromhex('04a37c12f05b80')
T = 60 * 128 / 13.56


def crc_a(d):
    c = 0x6363
    for x in d:
        c ^= x
        for _ in range(8):
            c = c >> 1 ^ (0x8408 if c & 1 else 0)
    return bytes(d) + c.to_bytes(2, 'little')


def bits(d):
    return [v for x in d for v in [x >> i & 1 for i in range(8)] + [1 ^ bin(x).count('1') & 1]]


def level(n):
    p = b'\x88' + UID[:3] if n == 0x93 else UID[3:]
    return p + bytes([p[0] ^ p[1] ^ p[2] ^ p[3]])


def peers_(b, D):
    r = b.result
    r.update(frames=[], pages={}, odd=[])
    s = dict(st='idle')

    def frame():
        """The bits of the reader's next frame, and when its last pause ended."""
        while not b.get('uo0'):
            yield b.edge('uo0')
        while b.get('uo0'):
            yield b.edge('uo0')
        t0, at = b.now, [0]
        while True:
            while not b.get('uo0'):
                yield b.edge('uo0')
            end = b.now
            if not 2.0 * 60 <= end - t0 - at[-1] * T / 2 <= 3.0 * 60:
                r['odd'].append(end - t0 - at[-1] * T / 2)
            while b.get('uo0'):
                yield b.edge('uo0', t=end + 2.2 * T - b.now)
                if b.now >= end + 2.1 * T:
                    ones = {k // 2 for k in at if k & 1}
                    last = max(at) // 2 + (max(at) & 1)         # the closing 0: after a 1 it has no pause of its own
                    return [int(i in ones) for i in range(1, last)], end
            k = (b.now - t0) / (T / 2)
            if abs(k - round(k)) > 0.05:
                r['odd'].append(k)
            at.append(round(k))

    def send(out, end, last):
        """Manchester code, the subcarrier's envelope: start bit, then the bits."""
        t = end + (1236 if last else 1172) / 13.56 * 60
        for v in [1] + out:
            yield b.at(t)
            b.ui('ui3', v)
            yield b.at(t + T / 2)
            b.ui('ui3', 1 - v)
            t += T
        yield b.at(t)
        b.ui('ui3', 0)

    def act(x):
        if len(x) == 7:
            v = sum(q << i for i, q in enumerate(x))
            if v == 0x52 or v == 0x26 and s['st'] == 'idle':
                s['st'] = 'ready'
                return bits(b'\x44\x00')
            return None
        d = bytes(sum(x[i + k] << k for k in range(8)) for i in range(0, len(x) - 8, 9))
        assert len(x) % 9 == 0 and bits(d) == x, ('parity', x)
        n = {'ready': 0x93, 'ready2': 0x95}.get(s['st'])
        if n and d == bytes([n, 0x20]):
            return bits(level(n))
        assert crc_a(d[:-2]) == d, d.hex()
        d = d[:-2]
        if n and d == bytes([n, 0x70]) + level(n):
            s['st'] = 'ready2' if n == 0x93 else 'active'
            return bits(crc_a(b'\x04' if n == 0x93 else b'\x00'))
        if s['st'] == 'active' and d[0] == 0xa2:
            r['pages'][d[1]] = d[2:]
            return [0, 1, 0, 1]
        if s['st'] == 'active' and d[0] == 0x30:
            return bits(crc_a(b''.join(r['pages'].get(d[1] + i, bytes(4)) for i in range(4))))
        if s['st'] == 'active' and d == b'\x50\x00':
            s['st'] = 'halt'
            return None
        raise AssertionError(d.hex())

    def tag():
        b.ui('ui3', 0)
        while True:
            x, end = yield from frame()
            r['frames'].append(x)
            a = act(x)
            if a:
                yield from send(a, end, x[-1])
    return [tag()]


def check(text, D, res):
    x = [y.split(': ', 1)[1].replace(' ', '') for y in text['x']]
    short = lambda v: [v >> i & 1 for i in range(7)]  # noqa: E731
    rest = [bits(b'\x93\x20'), bits(crc_a(b'\x93\x70' + level(0x93))), bits(b'\x95\x20'), bits(crc_a(b'\x95\x70' + level(0x95)))]
    rest += [bits(crc_a(bytes([0xa2, 4 + i]) + D[4 * i:4 * i + 4])) for i in range(4)] + [bits(crc_a(b'\x30\x04')), bits(crc_a(b'\x50\x00'))]
    one = [short(0x52)] + rest
    n = len(x) // len(one)
    say = [short(0x26)] + (one * (n + 1))[1:]
    say = ['0' + ''.join(map(str, v)) + '0' for v in say]
    assert n >= 2 and x == say[:len(x)], next((p for p in zip(x, say) if p[0] != p[1]), (len(x), n))
    f = res['fw']
    assert not res['odd'] and f['bad'] == 0 and f['differ'] == 0 and f['rounds'] >= 2, (res['odd'][:4], f)
    assert f['card'].to_bytes(4, 'little') == UID[:4] and b''.join(res['pages'][4 + i] for i in range(4)) == D, (f, res['pages'])
    return len(x)
