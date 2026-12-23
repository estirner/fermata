"""Step and direction for a stepper motor driver (TI DRV8825: pulses of 1.9 us or more, up to 250 kHz): the controller,
at 50,000 steps a second. A halt waits for the end of the move: a motor stopped dead between two steps loses its place.
"""
MS, SPAN_US, PAUSE_FACTOR = 24, 1000, 1
FASTEST = {'uo0': 250e3}
JUDGE = {'x': ({'S': 'uo0', 'D': 'uo1'}, 'stepper_motor:step=S:dir=D')}


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    pos = [int(y[:-6]) for y in x if y.endswith(' steps')]
    speed = [int(y[:-8]) for y in x if y.endswith(' steps/s')]
    want, starts, p = [], set(), 0
    while len(want) < len(pos):
        for v in D:
            v = v - 256 if v > 127 else v
            for _ in range(abs(v)):
                p += 1 if v > 0 else -1
                want.append(p)
            starts.add(len(want) - 1)
    total = sum(min(v, 256 - v) for v in D)
    assert len(pos) >= total and pos == want[:len(pos)], (len(pos), total)
    assert all(v == 50000 for i, v in enumerate(speed) if i not in starts), 'the speed'
    return sum(s < len(pos) for s in starts)
