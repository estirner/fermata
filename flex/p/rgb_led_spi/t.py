"""WS2801 RGB LED string (World Semi datasheet: clock up to 25 MHz, 500 us of low clock latches): the controller, at 7.5 MHz.

A halt in the middle of a string would latch half of it; it waits for the string's end.
"""
MS, SPAN_US, STEP_NS = 3, 25, 5
FASTEST = {'uio5': 25e6}
JUDGE = {'x': ({'C': 'uio5', 'D': 'uo3'}, 'spi:clk=C:mosi=D,rgb_led_spi|rgb_led_spi')}


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    D = D + bytes(2)
    assert len(x) >= 24 and len(x) % 6 == 0, len(x)
    for i, y in enumerate(x):
        assert y == '#' + D[3 * (i % 6):][:3].hex(), (i, y)
    return len(x) // 6
