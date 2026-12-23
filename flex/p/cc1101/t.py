"""TI CC1101 sub-GHz radio over SPI (its datasheet: mode 0, up to 6.5 MHz in bursts): the host, at 6 MHz. The bench is the radio; the
packet it was given comes back.
"""
import peers

MS, SPAN_US, STEP_NS, firmware = 5, 8, 10, ('differ', 'rounds')
FASTEST = {'uio5': 6.5e6}
# the decoder numbers its classes one too high from the status read on: a warning of its own would be an error of sigrok-cli
JUDGE = {'x': ({'C': 'uio5', 'S': 'uio6', 'O': 'uo3', 'I': 'ui7'}, 'spi:clk=C:cs=S:mosi=O:miso=I,cc1101|'
               'cc1101=strobe:single_write:burst_write:burst_read')}


def peers_(b, D):
    s = b.result['radio'] = dict(reg={}, tx=b'', rx=b'', state=0, air=b'', sent=0)

    def answer(got):
        status = s['state'] << 4 | min(15, len(s['rx']) if got and got[0] & 0x80 else 64 - len(s['tx']))
        if not got:
            return status
        if got[0] == 0xfb:
            return len(s['rx'])
        if got[0] == 0xff:
            return (s['rx'] + bytes(99))[len(got) - 1]
        return status

    def done(got):
        c = got[0]
        if c == 0x7f:
            s['tx'] = bytes(got[1:])
        elif c < 0x40 and not 0x30 <= c < 0x3e:
            s['reg'][c] = got[1]
        elif 0x40 <= c < 0x7e:
            s['reg'].update({c - 0x40 + i: v for i, v in enumerate(got[1:])})
        elif c == 0xff:
            s['rx'] = s['rx'][len(got) - 1:]
        elif c in (0x34, 0x35):
            s['state'], s['until'] = 2 if c == 0x35 else 1, b.now + 300 * 60

    def air():
        while True:
            yield b.wait(600)
            if s['state'] and b.now > s['until']:
                if s['state'] == 2:
                    s['air'], s['tx'], s['sent'] = s['tx'], b'', s['sent'] + 1
                else:
                    s['rx'] = s['air']
                s['state'] = 0
    d = b.result['spi'] = peers.SpiDevice(b, answer, done=done)
    return [d.run(), air()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    h, n = D.hex(' ').upper(), res['fw']['rounds']
    assert x[:3] == ['Strobe SRES', 'Burst write: IOCFG2 (00) = 29 2E 06 07 D3 91 10 04 04 00 00 06 00 21 65', 'Write: FREQ0 (0F) = 6A'], x[:3]
    x = [y for y in x[3:] if not y.startswith('Status read: RXBYTES') and y != 'Strobe SNOP']
    want = ['Strobe SFTX', f'Burst write: FIFO (3F) = {h}', 'Strobe STX', 'Strobe SFRX', 'Strobe SRX', f'Burst read: FIFO (3F) = {h}']
    assert n >= 2 and x[:6 * n] == want * n and x == (want * (n + 2))[:len(x)], (n, x[:7])
    assert res['fw']['differ'] == 0 and 5.9e6 < res['spi'].fmax <= 6.1e6, (res['fw'], res['spi'].fmax)
    return 2 * n
