"""Xicor X2444 nonvolatile RAM over its serial bus (its datasheet: up to 1 MHz, 10 ms for a store): the host, at about 400 kHz. The bench is
the memory; it answers with the timing of a real one (sigrok's sample capture x2444m.sr).
"""
import peers

MS, SPAN_US, STEP_NS, PAUSE_FACTOR, firmware = 28, 50, 50, 1.3, ('differ', 'rounds')
FASTEST = {'uo1': 1e6}
JUDGE = {'x': ({'CE': 'uo0', 'SK': 'uo1', 'DI': 'uo2', 'DO': 'ui3'}, 'spi:clk=SK:mosi=DI:miso=DO:cs=CE:cs_polarity=active-high,x2444m|x2444m')}


def peers_(b, D):
    s = b.result['chip'] = dict(ram=[0xffff] * 16, rom=[0xffff] * 16, we=False, recalled=False, busy=0, bad=[])

    def answer(got):
        if got and got[0] & 0x86 == 0x86 and len(got) < 3:
            return s['ram'][got[0] >> 3 & 15] >> (8 if len(got) == 1 else 0) & 0xff
        return 0xff

    def done(got):
        c = got[0] & 7
        if b.now < s['busy'] or not got[0] & 0x80 or len(got) != (3 if c in (3, 6, 7) else 1):
            s['bad'].append(got)
        elif c == 5:
            s['ram'], s['recalled'] = s['rom'][:], True
        elif c in (0, 4):
            s['we'] = c == 4
        elif c == 3 and s['we'] and s['recalled']:
            s['ram'][got[0] >> 3 & 15] = got[1] << 8 | got[2]
        elif c == 1 and s['we'] and s['recalled']:
            s['rom'], s['busy'] = s['ram'][:], b.now + 60 * 9900
        elif c == 2:
            s['recalled'] = False
    b.ui('ui3', 1)
    return [peers.SpiDevice(b, answer, sck='uo1', cs='uo0', mosi='uo2', miso='ui3', cs_active=1, done=done).run()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    w = [int.from_bytes(D[i:i + 2], 'big') for i in range(0, 16, 2)]
    w += [v ^ 0xffff for v in w]
    want = ['RCL', 'WREN'] + [f'WRITE: 0x{i:x} => 0x{v:04x}' for i, v in enumerate(w)] + ['STO'] + \
        [f'WRITE: 0x{i:x} => 0x0000' for i in range(16)] + ['RCL'] + [f'READ: 0x{i:x} => 0x{v:04x}' for i, v in enumerate(w)] + \
        ['WRDS', 'SLEEP']
    assert len(x) >= 2 * len(want), len(x)
    for i, y in enumerate(x):
        assert y == want[i % len(want)], (i, y, want[i % len(want)])
    assert not res['chip']['bad'] and res['fw']['differ'] == 0 and res['fw']['rounds'] >= 2, (res['chip']['bad'], res['fw'])
    return len(x)
