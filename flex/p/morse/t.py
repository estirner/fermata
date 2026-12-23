"""International Morse code (ITU-R M.1677-1) at 30 words a minute, a dot of 40 ms: the sender. The chip runs at 1 MHz here: the payload's 32
characters take 21 s.
"""
# 10 us a sample: the decoder drops an edge that falls on the very sample of its timeout of five units
MHZ, MS, SPAN_US, STEP_NS, PAUSE_FACTOR, LIMIT_MS, HOLD_US, SETTLE_US = 1, 23500, 500000, 10000, 1, 60000, (50000, 600000), 1000
JUDGE = {k: ({'KEY': 'uo0'}, f'morse:data=KEY:timeunit=0.04|morse={k}') for k in ('letter', 'word')}


def check(text, D, res):
    x = ''.join(y.split(': ', 1)[1] for y in text['letter'])
    assert len(x) >= 32 and x == (D.hex() * 9)[:len(x)], x
    if not res['halts']:                                # a halt between two letters makes them two words
        w = [y.split(': ', 1)[1] for y in text['word']]
        assert w[:8] == [D.hex()[i:i + 4] for i in range(0, 32, 4)], w
    return len(x)
