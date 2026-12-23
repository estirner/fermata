"""Melexis MLX90614 infrared thermometer (its datasheet; SMBus word read with a check byte, 100 kHz): the sensor. The bench is the
host. sigrok's MLX90614 decoder reads a temperature only when the host sends address byte 0x00 again before the data, as in sigrok's
own capture of a real sensor; the datasheet's read (0xB5) is judged by its I2C decoder.

The capture is sigrok-dumps' i2c/melexis_mlx90614. The bench does nine or more reads the first way, then nine the second.
"""
import peers

MS, SPAN_US, UNTIL_PEERS, firmware = 14, 350, True, ('reads',)
W = {'SCL': 'uio4', 'SDA': 'uio3'}
JUDGE = {'x': (W, 'i2c:scl=SCL:sda=SDA,mlx90614|mlx90614=celsius'), 'i': (W, 'i2c:scl=SCL:sda=SDA|i2c=data-read:address-read')}


def pec(data):
    c = 0
    for x in data:
        c ^= x
        for _ in range(8):
            c = c << 1 ^ (0x107 if c & 0x80 else 0)
    return c


def peers_(b, D):
    h = b.result['host'] = peers.I2cHost(b)
    st = b.result['st'] = dict(zero=0, plain=0, t=0)

    def host():
        yield b.wait(6000)
        while b.more and st['zero'] < 200 or st['zero'] % 9 or not st['zero']:
            yield from h.write(0, [7], stop=False)
            x = yield from h.read(0, 3, first=0)
            assert x[2] == pec([0, 7, 0, x[0], x[1]]), x.hex()
            st['zero'] += 1
            yield b.wait(3000)
        st['t'] = b.now
        for _ in range(9):
            yield b.wait(3000)
            yield from h.write(0x5a, [7], stop=False)
            x = yield from h.read(0x5a, 3)
            assert x[2] == pec([0xb4, 7, 0xb5, x[0], x[1]]), x.hex()
            st['plain'] += 1
    return [host()]


def windows(log, res):
    t = res['st']['t']
    return dict(x=[(0, t)], i=[(t, None)])


def check(text, D, res):
    bits = int.from_bytes(D, 'big') << 7
    word = [bits >> 120 - 15 * i & 0x7fff for i in range(9)]
    x = [y.split(': ', 1)[1] for y in text['x']]
    n = res['st']['zero']
    assert len(x) == n >= 9, (len(x), n)
    for i, y in enumerate(x):
        assert y == f'Temperature: {word[i % 9] * 0.02 - 273.15:3.2f} °C', (i, y, word[i % 9])
    d = [int(y.split(': ')[2], 16) for y in text['i'] if y.count(': ') == 2]
    assert len(d) == 36 and d[::4] == [0x5a] * 9, d
    assert [d[4 * i + 1] | d[4 * i + 2] << 8 for i in range(9)] == word, d
    assert res['fw']['reads'] == n + 9, res['fw']
    return n + 9
