"""Microwire (National Semiconductor's three-wire bus; the commands of the 93C46 EEPROM): the EEPROM, on a bus clocked at 250 kHz. The bench
is the host: it reads the payload, writes two words, waits for each and reads them back.
"""
import re

MS, SPAN_US, UNTIL_PEERS, LIMIT_MS, HOLD_US = 9, 700, True, 200, (100, 800)
JUDGE = {'x': ({'CS': 'ui3', 'SK': 'ui4', 'DI': 'ui5', 'DO': 'uo0'}, 'microwire:cs=CS:sk=SK:si=DI:so=DO')}
H = 120


def peers_(b, D):
    r = b.result
    r.update(got=[], polls=0)

    def talk(bits, n=0):
        """Waits until the EEPROM is ready, clocks the bits, then n more to read; the bits DO gave for those."""
        b.ui('ui4', 0)
        while True:
            b.ui('ui3', 1)
            yield b.wait(H)
            if b.get('uo0'):
                break
            r['polls'] += 1
            b.ui('ui3', 0)
            yield b.wait(60 * 50)
        out = []
        for v in bits + '0' * n:
            b.ui('ui5', int(v))
            yield b.wait(H)
            b.ui('ui4', 1)
            yield b.wait(H)
            out.append(b.get('uo0'))
            b.ui('ui4', 0)
        yield b.wait(H)
        b.ui('ui3', 0)
        b.ui('ui5', 0)
        yield b.wait(H)
        return int(''.join(map(str, out[len(bits):])) or '0', 2)

    def host():
        yield b.wait(60 * 300)
        while b.more or len(r['got']) < 2:
            k = len(r['got'])
            v = [int.from_bytes(D[i:i + 2], 'little') ^ k for i in (4, 6)]
            a = yield from talk('110000000', 128)
            yield from talk('100110000')
            for i in (0, 1):
                yield from talk('101' + f'{40 + i:06b}{v[i]:016b}')
            c = yield from talk('110' + f'{40:06b}', 32)
            yield from talk('100000000')
            r['got'].append((a, c, v[0] << 16 | v[1]))
            yield b.wait(60 * 200)
    return [host()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    packets = re.findall(r'Start bit((?: S[IO] bit: \d)+)', ' '.join(x))
    want = []
    for a, c, v in res['got']:
        assert a == int.from_bytes(D, 'big') and c == v, (hex(a), hex(c), hex(v))
        w = [('10000000' + '0' * 128, 0, f'{a:0128b}'), ('00110000', None, '1' * 8)]
        w += [(f'01{40 + i:06b}{v >> 16 - 16 * i & 0xffff:016b}', None, '1' * 24) for i in (0, 1)]
        want += w + [(f'10{40:06b}' + '0' * 32, 0, f'{v:032b}'), ('00000000', None, '1' * 8)]
    assert len(packets) == len(want), (len(packets), len(want))
    for p, (si, so, bits) in zip(packets, want):
        assert ''.join(re.findall(r'SI bit: (\d)', p)) == si, (p, si)
        o = ''.join(re.findall(r'SO bit: (\d)', p))
        assert o == ('1' * 7 + '0' + bits if so == 0 else bits), (o, bits)
    busy = [y for y in x if y in ('Busy', 'Ready') or 'S' not in y]
    assert set(busy) <= {'Busy', 'Ready'} and busy.count('Busy') >= 2 * len(res['got']) and res['polls'] >= 2 * len(res['got']), busy[:9]
    return len(packets)
