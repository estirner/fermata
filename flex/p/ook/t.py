"""On-off keying with Manchester code, as the keying input of a 433 MHz transmitter sees it (no standard fixes a rate; 4 kbit/s): the
transmitter.
"""
MS, SPAN_US, STEP_NS, PAUSE_FACTOR, LIMIT_MS, HOLD_US = 80, 30000, 2000, 1, 900, (500, 3000)
JUDGE = {'x': ({'D': 'uo0'}, 'ook:data=D:decodeas=Manchester:preamble=1111|ook=1111:info')}


def check(text, D, res):
    x = ''.join(y.split(': ', 1)[1] for y in text['x'])
    want = '1' * 16 + '0' + f"{int.from_bytes(D, 'big'):0128b}" + '1'
    assert set(x) <= set('01'), x
    n = len(x) // len(want)
    assert n >= 2 and x[:n * len(want)] == want * n and want.startswith(x[n * len(want):]), x[:200]
    return n
