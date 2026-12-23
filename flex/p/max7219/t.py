"""Maxim MAX7219 LED display driver (its datasheet: 16-bit words, up to 10 MHz): the controller, at 10 MHz. The bench is the driver; what it
passes on to the next chip in a chain comes back to the controller.
"""
import peers

MS, SPAN_US, STEP_NS, firmware = 1.5, 25, 10, ('differ', 'pictures')
FASTEST = {'uio5': 10e6}
JUDGE = {'x': ({'C': 'uio5', 'D': 'uo3', 'L': 'uio6'}, 'spi:clk=C:mosi=D:cs=L,max7219|max7219')}


def peers_(b, D):
    reg, seen = {}, b.result.setdefault('seen', [])
    last = [0]

    def done(got):
        last[0] = got[0]
        reg[got[0] >> 8 & 15] = got[0] & 0xff
        if got[0] >> 8 == 8:
            seen.append((bytes(reg.get(i, 0) for i in range(1, 9)), reg.get(10), reg.get(12)))
    return [peers.SpiDevice(b, lambda got: last[0], bits=16, done=done).run()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    assert x[:4] == ['Display test: off', 'Decode: 0b00000000', 'Scan limit: 8', 'Shutdown: off'], x[:4]
    x = x[4:]
    want = ['Intensity: 4'] + [f'Digit {i + 1}: {D[i]:02X}' for i in range(8)] + \
        ['Intensity: max'] + [f'Digit {i + 1}: {D[i + 8]:02X}' for i in range(8)]
    assert len(x) >= 2 * len(want), len(x)
    for i, y in enumerate(x):
        assert y == want[i % len(want)], (i, y, want[i % len(want)])
    s = res['seen']
    assert all(v == ((D[8:], 15, 1) if i & 1 else (D[:8], 4, 1)) for i, v in enumerate(s)), s[:2]
    assert res['fw']['differ'] == 0 and res['fw']['pictures'] >= len(s) - 1, res['fw']
    return len(s)
