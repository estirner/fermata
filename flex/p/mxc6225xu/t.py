"""MEMSIC MXC6225XU accelerometer (its datasheet; I2C at 100 kHz): the sensor. The bench is the host. sigrok's decoder prints the
acceleration without its sign.
"""
import peers

MS, SPAN_US, UNTIL_PEERS, STEP_NS, firmware = 12, 350, True, 50, ('reads', 'detection')
JUDGE = {'x': ({'SCL': 'uio4', 'SDA': 'uio3'}, 'i2c:scl=SCL:sda=SDA,mxc6225xu|mxc6225xu')}


def peers_(b, D):
    h, got = peers.I2cHost(b), []
    b.result['got'] = got

    def host():
        yield b.wait(6000)
        yield from h.write(0x15, [3, 0x26])
        x = yield from h.get(0x15, 2, 1)
        assert x == b'\x05', x
        while b.more or len(got) < 8 or len(got) % 8:
            yield b.wait(3000)
            got.append((yield from h.get(0x15, 0, 2)))
    return [host()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] if y.startswith('mxc6225xu') else y for y in text['x']]
    n = len(res['got'])
    head = ['SHM = 0: Set shake mode to 0', 'SHTH[1:0] = 10: Set shake threshold to 1.5g', 'SHC[1:0] = 1: Set shake count to 32 readings',
            'ORC[1:0] = 10: Set orientation count to 64 readings', 'INT = 0: Orientation unchanged and no shake event occurred',
            'SH[1:0] = 0: Shake event: none', 'TILT = 0: Orientation measurement is valid',
            'ORI[1:0] = 1: rotated 90 degrees clockwise', 'OR[1:0] = 1: rotated 90 degrees clockwise']
    i = next(i for i, y in enumerate(x) if y.startswith('XOUT'))
    assert x[:i] == head, x[:i]
    want = [f'{"XY"[i % 2]}OUT: {v}' for i, v in enumerate(D)]
    assert n >= 8 and x[i:] == want * (n // 8), x[i:]
    assert b''.join(res['got']) == D * (n // 8) and res['fw'] == dict(reads=n, detection=0x26), (res['got'], res['fw'])
    return n
