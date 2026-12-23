"""FlexRay, the car network, at 10 Mbit/s (protocol specification 2.1: static slots, 11-bit and 24-bit CRCs): a node that sends in slot 1 and
listens in slot 3 of every 1 ms cycle. The bench is the bus and the other node. Neither corrects its clock: both run from one.
"""
MS, SPAN_US, STEP_NS, PAUSE_FACTOR, firmware = 9, 200, 10, 1.5, ('sent', 'taken', 'bad', 'sum')
JUDGE = {'x': ({'BUS': 'ui3'}, 'flexray:channel=BUS|flexray=tss:reserved-bit:ppi:null-frame:sync-frame:startup-frame:id:length:'
               'header-crc:cycle:data-byte:frame-crc:cid-delimiter:cid:warnings')}


def crc(bits, poly, w, s):
    for x in bits:
        s = (s << 1 ^ (poly if (s >> w - 1 ^ x) & 1 else 0)) & (1 << w) - 1
    return s


def num(v, n):
    return [v >> i & 1 for i in range(n - 1, -1, -1)]


def frame(slot, cycle, data):
    h = [1, 1] + num(slot, 11) + num(len(data) // 2, 7)
    hc = crc(h, 0x385, 11, 0x01a)
    b = [0, 0, 1] + h + num(hc, 11) + num(cycle, 6) + [v for x in data for v in num(x, 8)]
    fc = crc(b, 0x5d6dcb, 24, 0xfedcba)
    b += num(fc, 24)
    return [0] * 9 + [1] + [v for i in range(0, len(b), 8) for v in [1, 0] + b[i:i + 8]] + [0, 1], hc, fc


def peers_(b, D):
    r = b.result
    r.update(ours=[], theirs=[])
    s = dict(us=1, them=1)

    def bus():
        b.ui('ui3', 1)
        while not (b.get('uo0') and b.get('uo1')):
            yield b.edge('uo0', 'uo1')
        r['t0'] = b.now
        while True:
            en = b.get('uo1')
            s['us'] = b.get('uo0') if not en else 1
            b.ui('ui3', s['us'] & s['them'])
            yield b.edge('uo0', 'uo1')
            if en and not b.get('uo1'):
                r['ours'].append(b.now)
                if len(r['ours']) == 1:
                    b.spawn(other(b.now))

    def other(t):
        """Follows our first frame, then keeps the schedule by itself."""
        for k in range(100000):
            yield b.at(t + 60000 * k + 12000)
            for i, v in enumerate(frame(3, k & 63, D[::-1])[0]):
                yield b.at(t + 60000 * k + 12000 + 6 * i)
                s['them'] = v
                b.ui('ui3', s['us'] & v)
            s['them'] = 1
            r['theirs'].append(k)
    return [bus()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    t = res['ours']
    say = []

    def frame_(slot, cycle, data):
        _, hc, fc = frame(slot, cycle, data)
        say.extend(['Transmission start sequence', 'Reserved bit: 0', 'Payload preamble indicator: 0', 'Null frame indicator: data frame',
                    'Sync frame indicator: 1', 'Startup frame indicator: 1', f'Frame ID: {slot}', 'Payload length: 8',
                    f'Header CRC: 0x{hc:X} (OK)', f'Cycle: {cycle}'] + [f'Data byte {i}: 0x{v:02x}' for i, v in enumerate(data)] +
                   [f'Frame CRC: 0x{fc:X} (OK)', 'Frame end sequence', 'Channel idle delimiter'])
    cycles = [round((v - t[0]) / 60000) for v in t]
    assert all(abs(v - t[0] - 60000 * k) <= 1 for v, k in zip(t, cycles)), t      # in its slot, also after a halt
    for k in range(max(res['theirs'][-1], cycles[-1]) + 1):
        if k in cycles:
            frame_(1, k & 63, D)
        if k in res['theirs']:
            frame_(3, k & 63, D[::-1])
    assert x == say, next((p for p in zip(x, say) if p[0] != p[1]), (len(x), len(say)))
    f, k = res['fw'], 0
    for v in D[::-1]:
        k = (k << 1 ^ v) & 0xffffffff
    assert f['bad'] == 0 and f['sum'] == k and len(t) - 1 <= f['taken'] <= f['sent'] <= len(t), (f, len(t))
    assert len(t) >= 8 and (res['halts'] or len(t) == cycles[-1] + 1), cycles
    return len(t) + len(res['theirs'])
