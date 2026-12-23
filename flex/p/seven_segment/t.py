"""Seven-segment display, common cathode, 1 ms a digit (a display's usual refresh; it has no standard): the driver.
"""
MS, SPAN_US, STEP_NS, PAUSE_FACTOR = 37, 900, 1000, 1
JUDGE = {'x': (dict(zip('ABCDEFG', ('uo0', 'uo1', 'uo2', 'uo3', 'uo4', 'uio5', 'uio6'))),
               'seven_segment:' + ':'.join(f'{c.lower()}={c}' for c in 'ABCDEFG'))}


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    d = ''.join(y for y in x if y.strip())
    assert x[0].strip() == '' and len(d) >= 32 and d == (D.hex().upper() * (len(d) // 32 + 1))[:len(d)], d
    return len(d)
