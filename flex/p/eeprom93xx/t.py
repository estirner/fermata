"""93C66 EEPROM over Microwire (Microchip 93LC66: 1 MHz at 3.3 V): the host, at about 400 kHz. The bench is the EEPROM; it takes 100 us to
program a word (a real one takes milliseconds).
"""
MS, SPAN_US, firmware = 4, 150, ('differ', 'rounds', 'polls')
FASTEST = {'uo1': 1e6}
JUDGE = {'x': ({'CS': 'uo0', 'SK': 'uo1', 'DI': 'uo2', 'DO': 'ui3'}, 'microwire:cs=CS:sk=SK:si=DI:so=DO,eeprom93xx|eeprom93xx'),
         'm': ({'CS': 'uo0', 'SK': 'uo1', 'DI': 'uo2', 'DO': 'ui3'}, 'microwire:cs=CS:sk=SK:si=DI:so=DO|microwire=status:warnings')}


def peers_(b, D):
    mem = b.result['mem'] = {}

    def chip():
        enabled, ready = False, 0
        b.ui('ui3', 1)
        while True:
            while not b.get('uo0'):
                yield b.edge('uo0')
            b.ui('ui3', int(b.now >= ready))
            bits, out, a = [], [], 0
            while b.get('uo0'):
                yield b.edge('uo0', 'uo1', t=max(1, ready - b.now) if b.now < ready else None)
                if not bits and not b.get('uo1'):
                    b.ui('ui3', int(b.now >= ready))
                    continue
                if not b.get('uo0') or not b.get('uo1'):
                    continue
                if not bits and not b.get('uo2'):
                    continue                                        # no start bit yet
                bits.append(b.get('uo2'))
                if len(bits) == 11 and bits[1:3] == [1, 0]:
                    a = int(''.join(map(str, bits[3:])), 2)
                    out = [0]                                       # a dummy 0, then the words
                if len(bits) >= 11 and bits[1:3] == [1, 0]:
                    if not out:
                        w = mem.get(a, 0xffff)
                        out, a = [w >> i & 1 for i in range(15, -1, -1)], a + 1 & 255
                    b.ui('ui3', out.pop(0))
            v = int(''.join(map(str, bits)) or '0', 2)
            if len(bits) == 27 and bits[1:3] == [0, 1] and enabled:
                mem[v >> 16 & 255] = v & 0xffff
                ready = b.now + 6000
            elif len(bits) == 11 and bits[1:3] == [0, 0]:
                enabled = bits[3:5] == [1, 1]
    return [chip()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    w = [f'Data: 0x{D[2 * i]:02x}{D[2 * i + 1]:02x}' for i in range(8)]
    want = ['Write enable'] + sum((['Write word', f'Address: 0x{i:04x}', w[i]] for i in range(8)), []) + \
        ['Read word', 'Address: 0x0000'] + w + ['Write disable']
    x = [y for y in x if y != 'Not enough packet bits']
    assert len(x) >= 2 * len(want), len(x)
    for i, y in enumerate(x):
        assert y == want[i % len(want)], (i, y, want[i % len(want)])
    m = [y.split(': ', 1)[1] for y in text['m']]
    assert m.count('Ready') >= 16 and 'Busy' in m and not set(m) - {'Ready', 'Busy'}, set(m)
    assert res['fw']['differ'] == 0 and res['fw']['polls'] > 0, res['fw']
    return len(x) // len(want) * 11
