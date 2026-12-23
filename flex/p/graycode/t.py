"""A rotary encoder: two-bit Gray code in quadrature (no standard; 50,000 steps a second, a fast optical encoder): the encoder.
"""
MS, SPAN_US, PAUSE_FACTOR = 26, 1000, 1
JUDGE = {'n': ({'A': 'uo0', 'B': 'uo1'}, 'graycode:d0=A:d1=B|graycode=count'),
         'd': ({'A': 'uo0', 'B': 'uo1'}, 'graycode:d0=A:d1=B|graycode=increment')}


def check(text, D, res):
    n = [int(y.split(': ')[1]) for y in text['n']]
    want, p, ends = [0], 0, []
    while len(want) < len(n):
        for v in D:
            v = v - 256 if v > 127 else v
            for _ in range(abs(v)):
                p += 1 if v > 0 else -1
                want.append(p)
            ends.append(len(want))
    total = sum(min(v, 256 - v) for v in D)
    assert len(n) >= total and n == want[:len(n)], (len(n), total)
    assert {y.split(': ')[1] for y in text['d']} <= {'0', '+1', '-1'}, 'a skipped step'
    return sum(e <= len(n) for e in ends)
