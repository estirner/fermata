"""AC'97, the link between a PC's sound controller and its codec (Intel's AC'97 2.3: 12.288 MHz, frames of 256 bits at 48 kHz): the
controller. The bench is the codec: it gives the clock, plays what it gets and answers when a register is read. The frames may not stop,
so hart 1 sends them and hart 0 fills them: while a debugger holds hart 0 the frames go on, marked empty.
"""
MS, SPAN_US, STEP_NS, HOLD_US, LIMIT_MS, PAUSE_FACTOR, SETTLE_US = 2.2, 120, 10, (50, 300), 60, 1, 250
firmware = ('rounds', 'maker', 'wrong')
WIRES = {'BIT_CLK': 'ui3', 'SYNC': 'uo2', 'SDO': 'uo0', 'SDI': 'ui4'}
JUDGE = {k: (WIRES, f'ac97:sync=SYNC:clk=BIT_CLK:out=SDO:in=SDI|ac97={v}:warning:error') for k, v in {
    'out': 'slot-out-tag:slot-out-cmd-addr:slot-out-cmd-data:slot-out-03:slot-out-04:slot-out-05',
    'in': 'slot-in-tag:slot-in-sts-addr:slot-in-sts-data'}.items()}
P = 60 / 12.288


def peers_(b, D):
    r = b.result
    r.update(regs={}, pcm=[], frames=0, late=0)

    def codec():
        b.ui('ui3', 0)
        b.ui('ui4', 0)
        while b.get('uo1'):
            yield b.edge('uo1')
        while not b.get('uo1'):
            yield b.edge('uo1')
        t = b.now + 60
        n, got, last, begin, ask, k, out = None, [], 0, False, None, 0, [0] * 256
        while True:
            yield b.at(t + k * P)
            b.ui('ui3', 1)
            if begin:
                begin = False
                if n is not None:                       # what the last frame said
                    assert n == 256, n
                    r['frames'] += 1
                    v = int(''.join(map(str, got)), 2)
                    tag, s = v >> 240, [v >> 240 - 20 * i & 0xfffff for i in range(1, 13)]
                    ask = None
                    if tag >> 15:
                        if tag >> 14 & 1:
                            a = s[0] >> 12 & 0x7f
                            if s[0] >> 19:
                                ask = a
                            else:
                                r['regs'][a] = s[1] >> 4
                        if tag >> 12 & 1:
                            r['pcm'].append((s[2] >> 4, s[3] >> 4))
                    else:
                        assert v == 0, hex(v)
                    out = [int(r['frames'] > 3)] + [0] * 255
                    if ask is not None:                 # the answer goes into the next frame
                        w = 0xe000 << 40 | ask << 32 | {0x7c: 0x4144}.get(ask, 0) << 4
                        out = [w >> 55 - i & 1 for i in range(56)] + [0] * 200
                n, got = 0, []
            if n is not None and n < 256:
                b.ui('ui4', out[n])
            yield b.at(t + (k + 0.5) * P)
            b.ui('ui3', 0)
            s = b.get('uo2')
            if n is not None:
                got.append(b.get('uo0'))
                n += 1
            begin = s and not last
            last = s
            k += 1
    return [codec()]


def check(text, D, res):
    x, y = ([z.split(': ', 1)[1] for z in text[k]] for k in ('out', 'in'))
    w = [int.from_bytes(D[i:i + 2], 'big') for i in range(0, 16, 2)]
    say = ['READY: 1', 'VALID: c00', 'CODEC: 0', 'WRITE', 'ADDR:  2', 'DATA:  808', 'READY: 1', 'VALID: 800', 'CODEC: 0', 'READ', 'ADDR: 7c']
    for i in range(4):
        say += ['READY: 1', 'VALID: 300', 'CODEC: 0', f'{w[2 * i] << 4:05x}', f'{w[2 * i + 1] << 4:05x}']
    none = ['ready: 0', 'VALID:   0', 'CODEC: 0']
    z, idle = [], 0
    while x:
        if x[:3] == none:
            x, idle = x[3:], idle + 1
        else:
            z.append(x.pop(0))
    n = len(z) // len(say)
    assert n >= 4 and z == (say * (n + 1))[:len(z)], next((p for p in zip(z, say * (n + 1)) if p[0] != p[1]), n)
    told = sum(y[i:i + 6] == ['READY: 1', 'VALID: c00', 'CODEC: 0', 'ADDR: 7c', 'REQ:   0', 'DATA: 4144'] for i in range(len(y)))
    assert told in (n, n + 1) and not [v for v in x + y if 'rror' in v], (told, n)
    p = [(w[2 * i], w[2 * i + 1]) for i in range(4)]
    assert res['pcm'] == (p * (n + 1))[:len(res['pcm'])] and res['regs'] == {2: 0x0808}, (res['pcm'][:5], res['regs'])
    f = res['fw']
    assert f['wrong'] == 0 and f['maker'] == 0x4144 and f['rounds'] >= n, f
    return 6 * n
