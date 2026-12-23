"""Aosong AM2302 (DHT22) humidity and temperature sensor, single-wire bus (its datasheet): the sensor. The bench is the
host, which asks for a reading with a 2 ms start pulse.

The payload is the raw reading, so its numbers can lie outside what a real sensor measures. The bench asks every 9 ms;
the 2 s between readings that the datasheet wants is the sensing element's, not the wire's. A halted sensor does not
see a start pulse until it runs again: the halts here are shorter than the pulse, and a reading then still comes.
"""
MS, SPAN_US, STEP_NS, UNTIL_PEERS, PAUSE_FACTOR = 36, 4500, 1000, True, 1
JUDGE = {'x': ({'SDA': 'uio3'}, 'am230x:sda=SDA')}


def peers_(b, D):
    def host():
        n = 0
        yield b.wait(60 * 500)
        while b.more or n < 4 or n % 4:
            b.od('uio3', 0)
            yield b.wait(60 * 2000)
            b.od('uio3', 1)
            yield b.wait(60 * 7000)
            n += 1
        b.result['n'] = n
    return [host()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    got = bytes(int(y[6:], 16) for y in x if y.startswith('Byte: '))
    n = len(got) // 5
    assert n == res['n'] == x.count('Checksum: OK') == x.count('End') and 'Checksum: not OK' not in x, (n, res['n'])
    for i in range(n):
        assert got[5 * i:5 * i + 4] == D[4 * (i % 4):][:4], (i, got[5 * i:][:5].hex())
    return n
