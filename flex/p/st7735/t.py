"""Sitronix ST7735 colour display over its 4-wire SPI (its datasheet: up to 15 MHz, 120 ms after a reset and after waking): the host, at
10 MHz.
"""
MS, SPAN_US, STEP_NS, SETTLE_US, PAUSE_FACTOR, LIMIT_MS = 241, 10, 10, 240100, 1.01, 400
FASTEST = {'uio5': 15e6}
JUDGE = {'x': ({'S': 'uio6', 'C': 'uio5', 'O': 'uo3', 'D': 'uo0'}, 'st7735:cs=S:clk=C:mosi=O:dc=D|st7735=command:data:description')}
NAME = {0x01: 'SWRESET: Software reset', 0x11: 'SLPOUT: Sleep out & booster on', 0x3a: 'COLMOD: Interface pixel format',
        0x36: 'MADCTL: Memory data address control', 0x2a: 'CASET: Column address set', 0x29: 'DISPON: Display on',
        0x2b: 'RASET: Row address set', 0x2c: 'RAMWR: Memory write'}


def windows(log, res):
    import bench as B
    e = [t for t, v in B.edges(log, 'uio6')]
    return [(1000, e[-1] if len(e) % 2 else e[-2])]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    want, last = [], None

    def command(c, *d):
        nonlocal last
        want.append(f'{c:02X}')
        if last is not None:
            want.append(NAME[last])
        want.extend(f'{v:02X}' for v in d)
        last = c
    for c in ((1,), (0x11,), (0x3a, 5), (0x36, 0xc8), (0x2a, 0, 0, 0, 7), (0x29,)):
        command(*c)
    n = 0
    while len(want) < len(x):
        command(0x2b, 0, n % 160, 0, n % 160)
        command(0x2c, *D)
        n += 1
    assert n >= 16, n
    # the description of a command comes with the next one, in the order of their times
    assert sorted(x) == sorted(want[:len(x)]) and [y for y in x if ':' not in y] == [y for y in want[:len(x)] if ':' not in y] and \
        [y for y in x if ':' in y] == [y for y in want[:len(x)] if ':' in y], next(z for z in zip(x, want) if z[0] != z[1])
    return n
