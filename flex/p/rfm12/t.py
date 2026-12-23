"""HopeRF RFM12B 433 MHz radio over SPI (its datasheet: 16-bit commands, the FIFO read at 2.5 MHz or less): the host, at 2.5 MHz. The bench
is the radio, at 49.3 kbit/s; the packet it was given comes back. sigrok's decoder fails on the commands
that change the frequency and the sync bytes, so both stay as after reset.
"""
import peers

MS, SPAN_US, STEP_NS, firmware = 15, 2500, 20, ('differ', 'rounds')
FASTEST = {'uio5': 2.5e6}
JUDGE = {'x': ({'C': 'uio5', 'S': 'uio6', 'O': 'uo3', 'I': 'ui7'}, 'spi:clk=C:cs=S:mosi=O:miso=I,rfm12|rfm12=commands:return')}
BYTE = round(8 / (10e6 / 29 / 7) * 60e6)


def peers_(b, D):
    r = b.result['radio'] = dict(power=8, reg=[0xaa, 0xaa], want=False, fifo=[], over=0, air=bytearray(), late=0)
    b.ui('ui4', 1)

    def irq():
        b.ui('ui4', 0 if (r['power'] & 0x20 and r['want']) or r['fifo'] else 1)

    def answer(got):
        if not got:
            return (0x80 if r['want'] or r['fifo'] else 0) | (0x20 if r['over'] else 0)
        if got[0] == 0xb0:
            return r['fifo'].pop(0) if r['fifo'] and len(got) == 1 else 0
        return 0

    def done(got):
        if got[0] == 0xb8:
            r['next'], r['want'] = got[1], False
        elif got[0] == 0x82:
            r['power'] = got[1]
            if got[1] & 0x20:
                b.spawn(send())
            elif got[1] & 0x80:
                b.spawn(listen())
        elif got[0] == 0xca and not got[1] & 2:
            r['fifo'].clear()
        irq()

    def send():
        r['air'] = bytearray()
        for i in range(99):                             # the register has room at once: two bytes are already in it
            r['want'], r['next'] = True, None
            irq()
            yield b.wait(BYTE)
            if not r['power'] & 0x20:
                break
            if r['next'] is None:
                r['late'] += 1
            r['air'].append(r['next'] or 0)
        r['want'] = False
        irq()

    def listen():
        a = bytes(r['air'])
        k = a.find(b'\x2d\xd4')
        yield b.wait(4 * BYTE)
        for v in a[k + 2:k + 18] if k >= 0 else b'':
            yield b.wait(BYTE)
            if len(r['fifo']) >= 2:
                r['late'] += 1
            r['fifo'].append(v)
            irq()
    d = b.result['spi'] = peers.SpiDevice(b, answer, done=done)
    return [d.run()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    n = res['fw']['rounds']
    for w in ('Frequency: 433MHz', 'Capacitance: 12.0pF', '49.3kbps', 'VDI: Fast', 'Bandwidth: 134kHz', 'FIFO trigger level: 8',
              'FSK frequency delta: 75kHz', 'Clock output: 1.66MHz', 'Low battery voltage: 3.15V'):
        assert w in x, (w, x[:60])
    rows = [(a, c) for a, c in zip(x, x[1:]) if c.startswith('Data: ')]
    tx = [int(c[6:]) for a, c in rows if a == 'Transmitter register command']
    rx = [int(c[6:], 16) for a, c in rows if a == 'FIFO read command']
    # (the datasheet's 90 kHz: the decoder leaves out its +1)
    one = [0xaa, 0xaa, 0x2d, 0xd4] + list(D) + [0xaa]
    assert n >= 2 and tx[:21 * n] == one * n and rx[:16 * n] == list(D) * n, (n, tx[:21], rx[:16], len(tx), len(rx))
    assert res['fw']['differ'] == 0 and not res['radio']['late'] and res['spi'].fmax <= 2.51e6, (res['fw'], res['radio'], res['spi'].fmax)
    return 37 * n
