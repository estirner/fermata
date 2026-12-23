"""The ASCII protocol of Amulet's LCD modules (Amulet Technologies; 115200 baud): the processor that sets the module's variables. The bench is
the module.
"""
import bench as B
import peers

MS, SPAN_US, STEP_NS, firmware = 20, 900, 200, ('differ', 'silent', 'rounds')
JUDGE = {'x': ({'T': 'uo0', 'R': 'ui4'}, 'uart:rx=T:tx=R:baudrate=115200,amulet_ascii|amulet_ascii=commands:fields:warnings')}
BIT = 60e6 / 115200


def peers_(b, D):
    u = peers.UartIn(b, bit=BIT)
    v = b.result['vars'] = {}
    b.ui('ui4', 1)

    def module():
        k = 0
        while True:
            while len(u.got) <= k:
                yield b.wait(400)
            c = u.got[k][1]
            need = {0xd5: 5, 0xd6: 7}.get(c)
            if need is None:
                assert c == 0xd7, hex(c)
                while 0 not in [x for _, x in u.got[k + 3:]]:
                    yield b.wait(400)
                need = 4 + [x for _, x in u.got[k + 3:]].index(0)
            while len(u.got) < k + need:
                yield b.wait(400)
            m = bytes(x for _, x in u.got[k:k + need])
            v[c, m[1:3].decode()] = m[3:]
            k += need
            yield b.wait(BIT * 3)
            yield from peers.uart_send(b, 'ui4', bytes([c + 16]) + m[1:], BIT)
    return [u.run(), module()]


def windows(log, res):
    return [(next(t for t, v in B.edges(log, 'uo0') if v), None)]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    x = [y for y in x if not y.startswith('Command: ') or 'reply' not in y]
    one, h = [], D.hex().upper()
    for i in range(8):
        a = ['Address: 0x%02X' % (0x10 + i), f'Value: 0x{h[2 * i:2 * i + 2]}']
        one += ['Command: Set byte variable (SBV)', *a, 'Command: Set byte variable (SBV)', *a]
    vals = [y for y in x if y.startswith('Value: ')]
    n = res['fw']['rounds']
    want = []
    for i in range(8):
        want += [f'Value: 0x{h[2 * i:2 * i + 2]}'] * 2
    for i in range(16, 32, 4):
        # the decoder takes a reply's word for decimal digits; the bench's module sent the same digits back
        want += [f'Value: 0x{h[i:i + 4].lower()}', None]
    want += ['Value: Fermata'] * 2
    assert n >= 1 and len(vals) >= 26 * n and all(w in (None, y) for w, y in zip(want * n, vals)), [p for p in zip(want, vals) if p[0] not in (None, p[1])]
    assert x[:len(one)] == one and not [y for y in x if 'Unknown' in y or 'abort' in y], x[:12]
    assert res['fw'] == dict(differ=0, silent=0, rounds=n), res['fw']
    assert [v for k, v in sorted(res['vars'].items())] == [h[2 * i:2 * i + 2].encode() for i in range(8)] + \
        [h[i:i + 4].encode() for i in range(16, 32, 4)] + [b'Fermata\0'], res['vars']
    return 13 * n
