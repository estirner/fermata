"""DSI, the Digital Serial Interface of lighting ballasts (Tridonic; 1200 baud Manchester, as sigrok's decoder times it): the controller.
"""
MS, SPAN_US, STEP_NS, PAUSE_FACTOR, LIMIT_MS = 365, 15000, 5000, 1, 1000
JUDGE = {'x': ({'D': 'uo0'}, 'dsi:dsi=D|dsi=raw')}


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    got = bytes(int(y[6:], 16) for y in x if y.startswith('Data: '))
    assert len(got) >= 15 and x.count('Startbit: 0') == len(got), (len(got), x[:4])
    assert got == (D * (len(got) // 16 + 1))[:len(got)], got.hex()
    return len(got)
