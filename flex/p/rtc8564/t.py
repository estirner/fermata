"""Epson RTC-8564 real-time clock (its manual; 100 kHz I2C): the host, at 88 kHz. The bench is the clock chip; the payload goes through its
timer register, a byte in each round.
"""
import peers

MS, SPAN_US, STEP_NS, firmware = 72, 1500, 100, ('differ', 'rounds', 'i2c_nacks')
FASTEST = {'uio4': 100e3}
JUDGE = {'x': ({'SCL': 'uio4', 'SDA': 'uio3'}, 'i2c:scl=SCL:sda=SDA,rtc8564|rtc8564=regs:date-time')}


def peers_(b, D):
    reg, st = bytearray(16), dict(p=0)

    def put(n, v):
        if n:
            reg[st['p']] = v
        st['p'] = (st['p'] + 1) % 16 if n else v
        return True

    def get(n):
        st['p'] = (st['p'] + 1) % 16
        return reg[st['p'] - 1]
    return [peers.I2cDevice(b, lambda a: a >> 1 == 0x51, put, get).run()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    at = [i for i, y in enumerate(x) if y.startswith('Write date/time')]
    n = min(len(at), res['fw']['rounds'])
    assert n >= 16 and res['fw']['differ'] == res['fw']['i2c_nacks'] == 0, (n, res['fw'])
    fixed = [0x00, 0x11, 0x00, 0x23, 0x10, 0x23, 0x03, 0x12, 0x26, 0x80, 0x80, 0x80, 0x80, 0x00, 0x81]
    for k in range(n):
        regs = fixed + [D[k % 16]]
        want = [f'Write register {i:02X}: {v:02X}' for i, v in enumerate(regs)] + ['Write date/time: 23.12.26 10:23:00'] + \
            [f'Read register {i:02X}: {v:02X}' for i, v in enumerate(regs)] + ['Read date/time: 23.12.26 10:23:00']
        assert x[34 * k:34 * k + 34] == want, (k, x[34 * k:34 * k + 34])
    return n
