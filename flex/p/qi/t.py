"""Qi, the wireless charging of phones (WPC, system description part 1, version 1.1: 2 kbit/s bi-phase, at least 7 ms and at most 21 ms between
packets): the phone. The bench is the charger; it takes its field away when the phone is full.
"""
from functools import reduce

MS, SPAN_US, STEP_NS, LIMIT_MS, PAUSE_FACTOR, HOLD_US = 400, 12000, 5000, 1500, 1, (500, 3000)
JUDGE = {'x': ({'Q': 'uo0'}, 'qi:qi=Q|qi=bytes:packets')}


def peers_(b, D):
    s = b.result['charger'] = dict(first=[], gaps=[])

    def charger():
        yield b.wait(2000 * 60)
        while True:
            b.ui('ui4', 1)
            t0 = b.now
            yield b.edge('uo0')
            s['first'].append((b.now - t0) / 60000)
            n, last = 0, b.now
            while n < 8:                                # packets, each followed by silence
                yield b.edge('uo0', t=120000)
                if b.now - last >= 120000:
                    n += 1
                    if n < 8:
                        yield b.edge('uo0')
                        s['gaps'].append((b.now - last) / 60000)
                last = b.now
            b.ui('ui4', 0)
            yield b.wait(5000 * 60)
    b.ui('ui4', 0)
    return [charger()]


def packets(D):
    p = [[0x01, D[0]], [0x71, 0x10, D[1], D[2], D[3] & 0x7f, D[4], D[5], D[6]], [0x51, 10, 0, 0, 0x20, 0], [0x03, D[7]], [0x04, D[8]],
         [0x68, *D[9:15]], [0x05, D[15]], [0x02, 1]]
    return [x + [reduce(lambda a, c: a ^ c, x)] for x in p]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    ce = D[7] if D[7] < 128 else D[7] - 256
    names = [f'Signal Strength: {D[0]}', f'Identification: Version = 1.0, Manufacturer = {D[1:3].hex()}, Device = {D[3] & 0x7f:02x}{D[4:7].hex()}',
             'Configuration: Power Class = 0, Maximum Power = 10, Prop = 0,Count = 0, Window Size = 4, Window Offset = 0',
             f'Control Error: {ce}', f'Received Power: {D[8]}', 'Proprietary', f'Charge Status: {D[15]}', 'End Power Transfer: Charge Complete']
    want = []
    for name, p in zip(names, packets(D)):
        for v in p:
            want += ['Start bit', f'{v:02x}', 'Parity bit', 'Stop bit']
        want += [name, 'Checksum OK']
    n = len(x) // len(want)
    got = [y for y in x if y not in ('Start bit', 'Parity bit', 'Stop bit')]
    want = [y for y in want if y not in ('Start bit', 'Parity bit', 'Stop bit')]
    n = len(got) // len(want)
    assert n >= 1 and got == (want * (n + 1))[:len(got)], next((p for p in zip(got, want * (n + 1)) if p[0] != p[1]), (n, len(got)))
    assert not [y for y in x if 'rror' in y and not y.startswith('Control')]
    s = res['charger']
    assert all(19 <= v <= 64 for v in s['first']) and all(7 <= v for v in s['gaps']), s
    assert res['halts'] or max(s['gaps']) <= 21, s
    return 8 * n
