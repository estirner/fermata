"""EDID over DDC2B, how a monitor names itself (VESA E-EDID standard 1.3; I2C at 100 kHz): the monitor. The bench is the graphics card.
"""
import peers

MS, SPAN_US, STEP_NS, UNTIL_PEERS, LIMIT_MS, firmware = 30, 9000, 100, True, 500, ()
JUDGE = {'x': ({'SCL': 'uio4', 'SDA': 'uio3'}, 'i2c:scl=SCL:sda=SDA,edid|edid=fields')}


def peers_(b, D):
    h, b.result['reads'] = peers.I2cHost(b), []

    def card():
        yield b.wait(9000)
        while b.more or len(b.result['reads']) < 2:
            t0 = b.now
            raw = yield from h.get(0x50, 0, 128)
            b.result['reads'].append((t0 - 300, b.now + 300, raw))
            yield b.wait(9000)
    return [card()]


def windows(log, res):
    return [r[:2] for r in res['reads']]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    n, h = len(res['reads']), D.hex().upper()
    assert n >= 2 and len(x) % n == 0 and x == x[:len(x) // n] * n, (n, len(x))
    serial = bytes(D[3::-1])
    number = serial.decode('latin-1') if all(chr(v).isalnum() for v in serial) else str(int.from_bytes(D[:4], 'little'))
    want = ['Header pattern', 'FRM', 'Product 0x0a27', 'Serial ' + number, 'Manufactured week 52, 2026', 'Version 1', 'Revision 3',
            'Tag: FC', 'FERMATA', 'Tag: FF', h[8:20], 'Tag: FE', h[20:32]]      # monitor name, serial number, free text
    miss = [w for w in want if w not in x]
    assert not miss and [y for y in x if y.startswith('Checksum: ') and y.endswith('(OK)')], (miss, x[:len(x) // n])
    assert all(sum(r[2]) % 256 == 0 for r in res['reads'])
    return n
