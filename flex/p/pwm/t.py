"""Pulse-width modulation (no standard; 25 kHz, as four-wire fans take it): the source, one payload byte a period.
"""
MS, SPAN_US, STEP_NS = 3, 650, 5
JUDGE = {'x': ({'P': 'uo0'}, 'pwm:data=P')}


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    duty = [float(y[:-1]) for y in x if y.endswith('%')]
    period = [y for y in x if not y.endswith('%')]
    want = [(176 + 8 * v) / 24 for v in D] + [50]
    assert len(duty) == len(period) >= 51, (len(duty), len(period))
    for i, (d, p) in enumerate(zip(duty, period)):
        if i % 17 == 16:                                    # the last period of a frame also holds the rest after it
            assert d <= 50.1, (i, d, p)
        else:
            assert p == '40.0 μs' and abs(d - want[i % 17]) < 0.05, (i, d, p, want[i % 17])
    return len(duty) // 17 * 16
