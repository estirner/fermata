"""Microchip ENC28J60 Ethernet controller over SPI (its datasheet: mode 0, up to 20 MHz; the errata want at least 8): the host, at 10 MHz.
The bench is the controller.
"""
import peers

MS, SPAN_US, STEP_NS, firmware = 1.5, 8, 5, ('differ', 'rounds', 'revision')
FASTEST = {'uio5': 20e6}
JUDGE = {'x': ({'C': 'uio5', 'S': 'uio6', 'O': 'uo3', 'I': 'ui7'}, 'spi:clk=C:cs=S:mosi=O:miso=I,enc28j60|enc28j60')}


def peers_(b, D):
    mem, reg = bytearray(8192), [bytearray(32) for _ in range(4)]
    reg[3][0x12] = 6
    ptr = lambda k: reg[0][k] | reg[0][k + 1] << 8

    def r(a):
        return reg[0 if a >= 0x1b else reg[0][0x1f] & 3], a

    def answer(got):
        if got and got[0] == 0x3a:
            return mem[ptr(0) + len(got) - 1 & 8191]
        if got and got[0] < 0x20:
            q, a = r(got[0])
            return q[a]
        return 0

    def done(got):
        op, a = got[0] >> 5, got[0] & 31
        if got[0] == 0x7a:
            for i, x in enumerate(got[1:]):
                mem[ptr(2) + i & 8191] = x
        elif op in (2, 4, 5):
            q, a = r(a)
            q[a] = {2: got[1], 4: q[a] | got[1], 5: q[a] & ~got[1]}[op]
    d = b.result['spi'] = peers.SpiDevice(b, answer, done=done)
    return [d.run()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    assert not [y for y in x if 'Warning' in y], x
    d = [f'Data 0x{v:02X}' for v in D]
    wcr = lambda reg, v: ['Write Control Register', f'Reg {reg}', f'Data 0x{v:02X}']
    head = ['System Reset Command', 'Bit Field Set', 'Reg ECON2', 'Data 0b10000000']
    want = wcr('EWRPTL', 0) + wcr('EWRPTH', 6) + ['Write Buffer Memory: Length 16'] + d + wcr('ERDPTL', 0) + wcr('ERDPTH', 6) + \
        ['Read Buffer Memory: Length 16'] + d + ['Bit Field Set', 'Reg ECON1', 'Data 0b00000011', 'Read Control Register', 'Reg EREVID',
                                                'Data 0x06', 'Bit Field Clear', 'Reg ECON1', 'Data 0b00000011']
    assert x[:4] == head and len(x) > 4 + 2 * len(want), x[:8]
    for i, y in enumerate(x[4:]):
        assert y == want[i % len(want)], (i, y, want[i % len(want)])
    assert res['fw']['differ'] == 0 and res['fw']['revision'] == 6 and 8e6 < res['spi'].fmax <= 20e6, (res['fw'], res['spi'].fmax)
    return (len(x) - 4) // len(want) * 9
