"""EM4305 RFID tags at 125 kHz (EM Microelectronic's datasheet 4205-4305-DS-01: 32 field clocks a bit, 55 for the first field stop): the
reader. The bench is the tag, with the datasheet's 10.8 ms to write a word. Hart 1 makes the field and hart 0 keys it, so the tag keeps
its power while a debugger holds hart 0.
"""
MS, SPAN_US, STEP_NS, HOLD_US, LIMIT_MS, PAUSE_FACTOR, firmware = 250, 15000, 1000, (500, 5000), 900, 1.2, ('differ', 'refused', 'rounds')
JUDGE = {'x': ({'F': 'uo0'}, 'em4305:data=F:em4100_decode=off|em4305=fields:decode')}
FC = 480


def peers_(b, D):
    s = b.result['tag'] = dict(words={}, errors=[], stops=set(), login=False, read=0)

    def stop_before(limit):
        """True when the field stops (10 field clocks without an edge) before the limit; then waits for its return."""
        last = b.now
        while b.now < limit:
            v = b.get('uo0')
            yield b.edge('uo0', t=min(last + 10 * FC, limit) - b.now)
            if b.get('uo0') != v:
                last = b.now
            elif b.now >= last + 10 * FC:
                while not b.get('uo0'):
                    yield b.edge('uo0')
                s['stops'].add(round((b.now - last) / FC, 1))
                return True
        return False

    def quiet(us):
        if (yield from stop_before(b.now + us * 60)):
            s['errors'].append('the field stopped while the tag was at work')

    def send(bits):
        v = b.pads >> 20 & 1
        t = b.now + 1
        for x in bits:
            yield b.at(t)
            v ^= 1
            b.ui('ui4', v)
            if not x:
                yield b.at(t + 16 * FC)
                v ^= 1
                b.ui('ui4', v)
            t += 32 * FC
        yield b.at(t)

    def rows(bits):
        ok = all(sum(bits[9 * i:9 * i + 9]) % 2 == 0 for i in range(4)) and bits[44] == 0
        return ok and all((sum(bits[9 * i + k] for i in range(4)) + bits[36 + k]) % 2 == 0 for k in range(8))

    def encode(w):
        out = []
        for i in range(4):
            out += w[8 * i:8 * i + 8] + [sum(w[8 * i:8 * i + 8]) % 2]
        return out + [sum(w[8 * i + k] for i in range(4)) % 2 for k in range(8)] + [0]

    def tag():
        ok, bad = [0, 0, 0, 0, 1, 0, 1, 0], [0] * 7 + [1]
        yield b.edge('uo0')
        yield b.wait(3300 * 60)                         # its supply rises
        while True:
            while not (yield from stop_before(b.now + 10**9)):
                pass
            bits, need = [], 5
            start = b.now
            while len(bits) < need:
                if (yield from stop_before(start + 32 * FC)):
                    bits.append(0)
                    start = b.now
                else:
                    bits.append(1)
                    start += 32 * FC
                if len(bits) == 5:
                    if bits[0] or sum(bits[1:]) % 2:
                        s['errors'].append(('command', bits))
                        break
                    kind = tuple(bits[1:4])
                    need = {(0, 0, 1): 50, (0, 1, 0): 57, (1, 0, 0): 12}[kind]
            else:
                if kind == (0, 0, 1):
                    s['login'] = rows(bits[5:]) and not any(bits[5:])
                    yield from quiet(586)
                    yield from send(ok if s['login'] else bad)
                    continue
                a = sum(v << i for i, v in enumerate(bits[5:9]))
                good = sum(bits[5:12]) % 2 == 0 and not any(bits[9:11])
                if kind == (1, 0, 0):
                    yield from quiet(586)
                    s['read'] += good
                    yield from send(ok + encode(s['words'].get(a, [0] * 32)) if good else bad)
                else:
                    good = good and rows(bits[12:]) and s['login']
                    yield from quiet(1480 + 9340)
                    if good:
                        s['words'][a] = sum((bits[12 + 9 * i:20 + 9 * i] for i in range(4)), [])
                    yield from send(ok if good else bad)
    return [tag()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    x = [y for y in x if y not in ('Row parity OK', 'Column parity OK', 'Stop bit', 'Zero bits')]
    want = ['Login'] + ['Data: 0'] * 4 + ['Login password: 0']
    one = sum((['Write word', f'Addr: {7 + i}'] + [f'Data: {v:X}' for v in D[4 * i:4 * i + 4]] for i in range(4)), [])
    n = res['fw']['rounds']
    assert n >= 1 and x[:6 + 24 * n] == want + one * n, [p for p in zip(x, want + one * n) if p[0] != p[1]][:4] or (n, len(x))
    assert not [y for y in x if 'failed' in y or 'error' in y.lower()]
    s = res['tag']
    assert not s['errors'] and s['stops'] <= {23.5, 55.5} and res['fw'] == dict(differ=0, refused=0, rounds=n), (res['fw'], s['errors'], s['stops'])
    return 1 + 4 * n + s['read']
