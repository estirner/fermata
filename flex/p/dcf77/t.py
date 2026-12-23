"""DCF77, the German time signal (PTB's code: one bit a second, 100 or 200 ms), as a receiver's output gives it: the sender. The chip runs
at 1 MHz here: a minute of signal at 60 MHz is 3.6 billion clocks to simulate.
"""
MHZ, MS, SPAN_US, STEP_NS, PAUSE_FACTOR, LIMIT_MS, HOLD_US = 1, 63500, 90000, 100000, 1, 60000, (50000, 600000)
JUDGE = {'x': ({'D': 'uo0'}, 'dcf77:data=D|dcf77=fields:warnings')}


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    n = x.count('Date parity: OK')
    assert n >= 1 and len(x) >= n * 17, x
    for i in range(n):
        w = D[2 * i] | (D[2 * i + 1] & 63) << 8
        want = ['Start of minute (always 0)', f'Special bits: {w:014b}', 'Call bit: not set', 'Summer time announcement: not active',
                'CEST: not in effect', 'CET: in effect', 'Leap second announcement: not active', 'Start of encoded time (always 1)',
                f'Minutes: {24 + i}', 'Minute parity: OK', 'Hours: 11', 'Hour parity: OK', 'Day: 24', 'Day of week: 4 (Thursday)',
                'Month: 12 (December)', 'Year: 26', 'Date parity: OK']
        assert x[17 * i:17 * i + 17] == want, x[17 * i:17 * i + 17]
    assert not [y for y in x if 'INVALID' in y or 'Invalid' in y or '!=' in y], x
    return n * 59
