"""TDM audio, eight channels of 16 bits at 48 kHz (6.144 MHz bit clock, data one bit after the frame sync, as audio codecs take it): the
source of the samples. The bench is the codec and makes both clocks.
"""
import bench as B

MS, SPAN_US, STEP_NS, HOLD_US, firmware = 2, 300, 5, (30, 200), ('late',)
JUDGE = {'x': ({'C': 'ui4', 'F': 'ui3', 'D': 'uo0'}, 'tdm_audio:clock=C:frame=F:data=D')}
BIT = 60e6 / 6.144e6


def peers_(b, D):
    def codec():
        t, k = b.now + 100.3, 0
        while True:
            yield b.at(t)
            b.ui('ui4', 0)
            if k in (0, 1):                                 # the sync changes on the clock's fall, one bit long
                b.ui('ui3', 1 - k)
            yield b.at(t + BIT / 2)
            b.ui('ui4', 1)
            t, k = t + BIT, (k + 1) % 128
    b.spawn(codec())
    return []


def windows(log, res):
    return [(next(t for t, v in B.edges(log, 'uo5') if v) - 3000, None)]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    first = next(i for i, y in enumerate(x) if y.startswith('Channel 1: '))
    x = x[first:]
    n = len(x) // 8
    frames = [[y.split(': ')[1] for y in x[8 * i:8 * i + 8]] for i in range(n)]
    assert all(x[8 * i + k].startswith(f'Channel {k + 1}: ') for i in range(n) for k in range(8))
    want, zero = [D[i:i + 2].hex() for i in range(0, 16, 2)], ['0000'] * 8
    odd = [f for f in frames if f not in (want, zero)]
    assert not odd, odd[:3]
    runs = ''.join('x' if f == want else '.' for f in frames).strip('.').split('.')
    runs = [len(r) for r in runs if r]
    assert len(runs) >= 3 and all(r == 16 for r in runs[:-1]) and res['fw']['late'] == 0, (runs, res['fw'])
    return sum(runs)
