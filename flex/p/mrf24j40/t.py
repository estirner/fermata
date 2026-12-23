"""Microchip MRF24J40 IEEE 802.15.4 radio over SPI (its datasheet: mode 0, up to 10 MHz): the host, at 10 MHz. The bench is the
radio; what it sends comes back.
"""
import peers

MS, SPAN_US, STEP_NS, firmware = 2, 3, 5, ('differ', 'rounds')
FASTEST = {'uio5': 10e6}
JUDGE = {'x': ({'C': 'uio5', 'S': 'uio6', 'O': 'uo3', 'I': 'ui7'}, 'spi:clk=C:cs=S:mosi=O:miso=I,mrf24j40|mrf24j40=tx-frame:rx-frame:'
              'warning'),
         'a': ({'C': 'uio5', 'S': 'uio6', 'O': 'uo3', 'I': 'ui7'}, 'spi:clk=C:cs=S:mosi=O:miso=I,mrf24j40|mrf24j40=sread:swrite')}
HEADER = bytes.fromhex('418801cdabffff0100')


def peers_(b, D):
    mem, st = bytearray(1024), dict(at=0, sent=0)
    b.result['radio'] = st

    def answer(got):
        if len(got) == 1 and got[0] == 0x31 << 1:
            v = 8 if st['at'] and b.now >= st['at'] else 0
            if v:
                st['at'] = 0                                # reading it clears it
            return v
        if len(got) == 2 and got[0] & 0x80 and not got[1] & 0x10:
            return mem[(got[0] & 0x7f) << 3 | got[1] >> 5]
        return 0

    def done(got):
        if got[0] & 0x80 and got[1] & 0x10:
            mem[(got[0] & 0x7f) << 3 | got[1] >> 5] = got[2]
        elif got[:2] == [0x1b << 1 | 1, 1]:
            n = mem[1]
            mem[0x300:0x301 + n] = bytes([n + 2]) + mem[2:2 + n]
            st['at'] = b.now + 6000
            st['sent'] += 1
    d = b.result['spi'] = peers.SpiDevice(b, answer, done=done)
    return [d.run()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    f = HEADER + D
    want = ['TX frame: ' + (bytes([9, 25]) + f).hex(' ').upper(), 'RX frame: ' + (bytes([27]) + f).hex(' ').upper()]
    assert len(x) >= 6 and len(x) - 2 * res['fw']['rounds'] in (0, 1, 2), (len(x), res['fw'])
    for i, y in enumerate(x):
        assert y == want[i % 2], (i, y)
    a = {y.split(': ')[1] for y in text['a']}
    assert a == {'TXNCON', 'INTSTAT', 'BBREG1', 'RXFLUSH'}, a
    assert res['fw']['differ'] == 0 and 9.9e6 < res['spi'].fmax <= 10.1e6, (res['fw'], res['spi'].fmax)
    return len(x)
