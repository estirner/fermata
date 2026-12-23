"""Nordic nRF24L01+ 2.4 GHz radio over SPI (its specification: mode 0, up to 10 MHz): the host, at 10 MHz. The bench is the radio; the
packet it was given comes back.
"""
import peers

MS, SPAN_US, STEP_NS, firmware = 2, 4, 5, ('differ', 'rounds')
FASTEST = {'uio5': 10e6}
JUDGE = {'x': ({'C': 'uio5', 'S': 'uio6', 'O': 'uo3', 'I': 'ui7'}, 'spi:clk=C:cs=S:mosi=O:miso=I,nrf24l01|nrf24l01')}


def peers_(b, D):
    s = b.result['radio'] = dict(reg={}, status=0x0e, tx=b'', rx=b'', sent=0)

    def answer(got):
        if not got:
            return s['status']
        return (s['rx'] + bytes(32))[len(got) - 1] if got[0] == 0x61 else 0

    def done(got):
        c = got[0]
        if c == 0xa0:
            s['tx'] = bytes(got[1:])
        elif c == 0x27:
            s['status'] &= ~got[1]
        elif 0x20 <= c < 0x40:
            s['reg'][c & 31] = bytes(got[1:])
        elif c == 0xe2:
            s['rx'] = b''

    def air():
        while True:
            yield b.edge('uo0')
            if not b.get('uo0') or not s['reg'].get(0):
                continue
            t0 = b.now
            if s['reg'][0][0] & 1:
                yield b.wait(300 * 60)
                if s['tx']:
                    s['rx'], s['tx'] = s['tx'], b''
                    s['status'] |= 0x40
            else:
                yield b.edge('uo0')
                assert b.now - t0 >= 600, 'CE was high for less than 10 us'
                yield b.wait(300 * 60)                      # 130 us to settle, then the packet
                s['status'] |= 0x20
                s['sent'] += 1
    d = b.result['spi'] = peers.SpiDevice(b, answer, done=done)
    return [d.run(), air()]


def show(d):
    return ''.join(chr(v) if chr(v).isprintable() else f'\\x{v:02X}' for v in d)


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    tx, rx = f'TX payload = "{show(D)}"', f'RX payload = "{show(D)}"'
    n = res['fw']['rounds']
    pay = [y for y in x if 'payload = ' in y]
    assert n >= 2 and pay[:2 * n] == [tx, rx] * n and set(pay) <= {tx, rx}, (n, pay[:3], tx)
    for w in ('CONFIG = "0E"', 'CONFIG = "0F"', 'RF_CH = "4C"', 'TX_ADDR = "31746D7246"', 'RX_PW_P0 = "10"', 'STATUS = "20"', 'STATUS = "40"'):
        assert x.count('Cmd W_REGISTER: ' + w) >= n, w
    assert not [y for y in x if 'unknown' in y or 'missing' in y or 'excess' in y], x[:9]
    assert res['fw']['differ'] == 0 and 9.9e6 < res['spi'].fmax <= 10.1e6, (res['fw'], res['spi'].fmax)
    return len(pay)
