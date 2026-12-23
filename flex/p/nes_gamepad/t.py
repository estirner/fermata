"""The controller of a Nintendo Entertainment System (a 4021 shift register): the controller. The bench is the console, with the timing
of the usual reading loop on its 1.79 MHz processor and one reading a frame, 60 a second.
"""
MS, SPAN_US, UNTIL_PEERS, LIMIT_MS, STEP_NS, HOLD_US = 300, 60, True, 1500, 50, (500, 9000)
JUDGE = {'x': ({'C': 'ui4', 'D': 'uo0'}, 'spi:clk=C:miso=D:cpol=1:cpha=0,nes_gamepad|nes_gamepad')}
CYCLE = 60 / 1.789773
NAMES = ['A', 'B', 'Select', 'Start', 'North', 'South', 'West', 'East']


def peers_(b, D):
    b.ui('ui4', 1)
    got = b.result['got'] = []

    def console():
        yield b.wait(60000)
        t = b.now
        while b.more or len(got) < 16 or len(got) % 16:
            b.ui('ui3', 1)                              # sta $4016
            yield b.wait(9 * CYCLE)
            b.ui('ui3', 0)
            yield b.wait(3.4 * CYCLE)
            v = 0
            for _ in range(8):                          # lda $4016, lsr, rol, bcc
                b.ui('ui4', 0)
                yield b.wait(0.6 * CYCLE)
                v = v << 1 | b.get('uo0')
                b.ui('ui4', 1)
                yield b.wait(13.4 * CYCLE)
            got.append(v)
            t += 29780.5 * CYCLE
            yield b.at(t)
    return [console()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    n = len(res['got'])
    say = {0xff: 'No button is pressed', 0: 'Gamepad is not connected'}
    want = [say.get(v) or ' + '.join(NAMES[i] for i in range(8) if not v >> (7 - i) & 1) for v in D]
    assert n >= 16 and n % 16 == 0 and len(x) == n, (n, len(x))
    assert x == want * (n // 16), next(z for z in zip(x, want * (n // 16)) if z[0] != z[1])
    assert res['got'] == list(D) * (n // 16)
    return n
