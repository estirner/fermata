"""The management interface of XFP modules, 10 Gigabit transceivers (XFP MSA, chapter 5: I2C at 100 kHz, address 0x50): the module. The
bench is the network card: it selects page 1 and reads all 256 bytes.
"""
import peers

MS, SPAN_US, STEP_NS, UNTIL_PEERS, LIMIT_MS, firmware = 30, 7000, 100, True, 500, ('pages',)
JUDGE = {'x': ({'SCL': 'uio4', 'SDA': 'uio3'}, 'i2c:scl=SCL:sda=SDA,xfp|xfp=fieldnames-and-values')}


def peers_(b, D):
    h = b.result['host'] = peers.I2cHost(b)
    b.result['reads'] = []

    def card():
        yield b.wait(6000)
        while b.more or len(b.result['reads']) < 2:
            t0 = b.now
            yield from h.write(0x50, [127, 1])
            for a in range(0, 256, 64):
                yield from h.get(0x50, a, 64)
            b.result['reads'].append((t0 - 300, b.now + 300))
            yield b.wait(6000)
    return [card()]


def windows(log, res):
    return res['reads']                                     # the decoder takes one reading of the 256 bytes at a time


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    n, h = len(res['reads']), D.hex().upper()
    want = ['Module identifier: XFP', 'Temp high alarm: 80.0 C', 'Module temperature: 36.5 C', 'Extended id: Power level 3 module, CDR', 'Connector: LC', 'Transceiver compliance: 10GBASE-LR', 'Vendor: FERMATA', 'Vendor part number: ' + h[:16],
            'Vendor serial number: ' + h[16:], 'Vendor revision: 01', 'Wavelength: 1310 nm', 'Manufacturing date: 2026-12-23',
            'Maximum case temperature: 70 C']
    assert n >= 2 and len(x) % n == 0 and x == x[:len(x) // n] * n, (n, len(x))
    miss = [w for w in want if w not in x]
    assert not miss, (miss, x[:len(x) // n])
    raw = [r[2] for r in res['host'].log if r[1] == 'r']
    assert all(r[3] for r in res['host'].log) and len({b''.join(raw[4 * i:4 * i + 4]) for i in range(n)}) == 1
    assert res['fw']['pages'] == n
    return n
