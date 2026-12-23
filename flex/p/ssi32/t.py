"""SSI32, 64-byte messages between two processors over SPI (no public specification: the fields are those sigrok's decoder names, the check
byte here is a CRC-8 with polynomial 0x07): the SPI host, at 10 MHz. The bench is the other processor; it sends each message back.
"""
import peers

MS, SPAN_US, STEP_NS, firmware = 1.5, 40, 5, ('differ', 'rounds')
JUDGE = {'x': ({'C': 'uio5', 'S': 'uio6', 'O': 'uo3', 'I': 'ui7'}, 'spi:clk=C:cs=S:mosi=O:miso=I,ssi32|ssi32')}


def crc8(d):
    c = 0
    for v in d:
        c ^= v
        for _ in range(8):
            c = c << 1 & 0xff ^ (7 if c & 0x80 else 0)
    return c


def peers_(b, D):
    s = dict(last=bytes(64), ack=False)

    def answer(got):
        if s['ack']:
            return bytes([0x81, 0, 0, 0, 0])[min(len(got), 4)]
        return s['last'][len(got)] if len(got) < 64 else 0

    def done(got):
        if not s['ack']:
            s['last'] = bytes(got)
        s['ack'] = not s['ack']
    d = b.result['spi'] = peers.SpiDevice(b, answer, done=done)
    return [d.run()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    msg = f'CTRL:0x01, LUN:0x02, SIZE:0x10, CRC:0x{crc8(D):02x}, DATA:0x{D.hex()}'
    want = [f'> {msg}', f'< {msg}', '> ACK:0x81', '< ACK:0x81']
    n = res['fw']['rounds']
    assert n >= 5 and x[0] == want[0] and x[1].startswith('< CTRL:0x00') and x[2:4] == want[2:], x[:4]
    assert x[4:4 * n] == want * (n - 1), next(p for p in zip(x[4:], want * n) if p[0] != p[1])
    assert res['fw']['differ'] == 0 and 9.9e6 < res['spi'].fmax <= 10.1e6, (res['fw'], res['spi'].fmax)
    return 4 * n
