"""USB Power Delivery 2.0 on the CC wire of USB-C (biphase mark code, 300 kbit/s): the charger. The bench is the device it charges, which asks
for 9 V and confirms every message.
"""
import zlib

MS, SPAN_US, STEP_NS, PAUSE_FACTOR, LIMIT_MS = 48, 1000, 50, 1.2, 400
firmware = ('sent', 'resent', 'lost', 'chosen')
JUDGE = {'x': ({'CC': 'uio0'}, 'usb_power_delivery:cc1=CC|usb_power_delivery=sop:src:snk:payload:eop:warnings')}
CODE = [0x1e, 9, 0x14, 0x15, 0xa, 0xb, 0xe, 0xf, 0x12, 0x13, 0x16, 0x17, 0x1a, 0x1b, 0x1c, 0x1d]
OFFER = (1 << 27 | 100 << 10 | 300, 180 << 10 | 300, 300 << 10 | 200)
WANT = 2 << 28 | 1 << 24 | 200 << 10 | 200


def message(head, objects=()):
    m = head.to_bytes(2, 'little') + b''.join(x.to_bytes(4, 'little') for x in objects)
    return m + zlib.crc32(m).to_bytes(4, 'little')


def peers_(b, D):
    r = b.result
    r.update(got=[], slow=[], reply=[])
    b.pulldown('uio0')
    H = 100

    def hear(before=None):
        """The next message: its bytes, checked."""
        out, half = [], False
        while True:
            yield b.edge('uio0', t=None if before is None else 5 * H)
            d = b.now - before if before is not None else None
            if d is not None and d >= 5 * H and not out:        # the pull-down at the start
                before = None
                continue
            if d is not None and d >= 5 * H:
                s = ''.join(map(str, out))
                k = s.index('00011' * 3 + '10001')              # Sync-1 three times, Sync-2, lowest bit first
                assert k == 64 and s[:64] == '01' * 32, s[:70]
                y = [int(s[i:i + 5][::-1], 2) for i in range(k + 20, len(s) - 4, 5)]
                y = [CODE.index(v) for v in y[:y.index(0x0d)]]
                m = bytes(y[i] | y[i + 1] << 4 for i in range(0, len(y), 2))
                assert message(int.from_bytes(m[:2], 'little'),
                               [int.from_bytes(m[i:i + 4], 'little') for i in range(2, len(m) - 4, 4)]) == m, m.hex()
                return m
            before = b.now
            if d is None:
                continue
            if abs(d - H) > 12 and abs(d - 2 * H) > 12:
                r['slow'].append(d)
            if d > 1.5 * H:
                assert not half
                out.append(0)
            else:
                half = not half
                if not half:
                    out.append(1)

    def say(m):
        s = [0, 1] * 32
        for v in [0x18, 0x18, 0x18, 0x11] + [CODE[n] for x in m for n in (x & 15, x >> 4)] + [0x0d]:
            s += [v >> i & 1 for i in range(5)]
        lv, t = 0, b.now + 1
        b.drive('uio0', 0)
        for v in s:
            yield b.at(t)
            lv ^= 1
            b.drive('uio0', lv)
            if v:
                yield b.at(t + H)
                lv ^= 1
                b.drive('uio0', lv)
            t += 2 * H
        yield b.at(t)
        lv ^= 1
        b.drive('uio0', lv)
        if lv:
            yield b.wait(2 * H)
            b.drive('uio0', 0)
        yield b.wait(120)
        b.release('uio0')

    def device():
        first = None
        while True:
            m, first = (yield from hear(first)), None
            h = int.from_bytes(m[:2], 'little')
            assert h & 0x1e0 == 0x160, hex(h)                   # a source, a host, revision 2.0
            if h & 0x700f == 1:                                 # it confirms our request
                r['got'].append(('confirmed', h >> 9 & 7))
                continue
            r['got'].append(m)
            yield b.wait(60 * 30)
            yield from say(message(1 | 1 << 6 | h & 0xe00))     # GoodCRC
            if h & 0x701f == 0x3001:
                yield b.wait(60 * 400)
                yield from say(message(2 | 1 << 6 | 1 << 12, [WANT]))
                end = b.now
                yield b.edge('uio0')
                r['reply'].append((b.now - end) / 60)
                first = b.now
    return [device()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    w = [int.from_bytes(D[i:i + 4], 'little') for i in range(0, 16, 4)]
    g = res['got']

    def src(i, name, *more):
        return [f'(r2) SRC[{i % 8}]: {name}'] + list(more) + [f'(r2) SNK[{i % 8}]: GOOD CRC']
    say = src(0, 'SOURCE CAP', '[1] [Fixed] 5V 3A (15W) [unconstrained]', '[2] [Fixed] 9V 3A (27W)', '[3] [Fixed] 15V 2A (30W)')
    say += ['(r2) SNK[0]: REQUEST', '[1] (PDO #2: Fixed 9V) 2A (operating) / 2A (max) [no_suspend]', '(r2) SRC[0]: GOOD CRC']
    say += src(1, 'ACCEPT') + src(2, 'PS RDY')
    n = sum(m[0] & 15 == 15 for m in g if isinstance(m, bytes))
    for i in range(n):
        say += src(3 + i, 'VDM', '[1] unstruct [0001] SVID:1209', *(f'[{k + 2}] VDO:{v:08x}' for k, v in enumerate(w)))
    y = [v for v in x if v not in ('SOP', 'EOP')]
    assert n >= 5 and y[:len(say) - 1] == say[:-1] and len(y) <= len(say), next((p for p in zip(y, say) if p[0] != p[1]), (len(y), len(say)))
    assert x.count('SOP') == x.count('EOP') and not res['slow'], res['slow'][:5]
    assert res['reply'] and max(res['reply']) < 185, res['reply']       # its GoodCRC begins within 195 us of the last bit
    assert ('confirmed', 0) in g and res['fw'] == dict(sent=res['fw']['sent'], resent=0, lost=0, chosen=2), res['fw']
    return x.count('SOP')
