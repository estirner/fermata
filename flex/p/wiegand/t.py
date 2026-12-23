"""Wiegand, the wiring of access-control readers (26-bit format; pulses of 40 us, a bit every 1 ms, inside the usual 20 to 100 us and 0.2 to
20 ms): the card reader.
"""
import bench as B

MS, SPAN_US, STEP_NS, PAUSE_FACTOR, LIMIT_MS, HOLD_US = 185, 20000, 5000, 1, 900, (500, 3000)
JUDGE = {'x': ({'A': 'uo0', 'B': 'uo1'}, 'wiegand:d0=A:d1=B:bitwidth_ms=2|wiegand=state')}


def windows(log, res):
    return [(max(next(t for t, v in B.edges(log, p) if v) for p in ('uo0', 'uo1')) + 600, None)]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    data = D + b'\xa5\x3c'
    want = []
    for i in range(0, 18, 3):
        w = f"{int.from_bytes(data[i:i + 3], 'big'):024b}"
        want.append('26 bits ' + str(w[:12].count('1') & 1) + w + str(1 - (w[12:].count('1') & 1)))
    assert len(x) >= 6 and x == (want * (len(x) // 6 + 1))[:len(x)], x
    return len(x)
