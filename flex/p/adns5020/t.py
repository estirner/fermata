"""Avago ADNS-5020 optical mouse sensor (its datasheet: one data wire, a clock of up to 1 MHz): the sensor, at 500 kHz. The bench is the
mouse's controller, which reads the movements.
"""
MS, SPAN_US, UNTIL_PEERS, LIMIT_MS, SETTLE_US = 8, 60, True, 200, 700
JUDGE = {'x': ({'CLK': 'uio5', 'CS': 'uio6', 'IO': 'uio3'}, 'spi:clk=CLK:mosi=IO:miso=IO:cs=CS:cpol=1:cpha=1,adns5020|adns5020')}
H = 60


def peers_(b, D):
    r = b.result
    r.update(log=[], moves=[], missed=0)
    b.drive('uio6', 1)
    b.drive('uio5', 1)

    def byte(v=None):
        x = 0
        for i in range(7, -1, -1):
            b.drive('uio5', 0)
            if v is None:
                b.release('uio3')
            else:
                b.drive('uio3', v >> i & 1)
            yield b.wait(H)
            b.drive('uio5', 1)
            x = x << 1 | b.get('uio3')
            yield b.wait(H)
        return x

    def access(a, v=None):
        b.drive('uio6', 0)
        yield b.wait(60)
        yield from byte(a if v is None else a | 0x80)
        if v is None:
            b.release('uio3')
            yield b.wait(60 * 4)                        # the sensor has 4 us to fetch it
        x = yield from byte(v)
        yield b.wait(60)
        b.release('uio3')
        b.drive('uio6', 1)
        yield b.wait(60 * 5)
        r['log'].append((a, x, v is not None))
        return x

    def host():
        yield b.wait(60 * 300)
        r['t0'] = b.now - 60 * 20
        assert (yield from access(0)) == 0x12 and (yield from access(0x3f)) == 0xfe
        yield from access(0x3a, 0x5a)
        yield from access(0x0d, 0x01)
        assert (yield from access(0x0d)) == 1
        while b.more or len(r['moves']) < 16 or len(r['moves']) % 8:
            m = yield from access(2)
            if m == 0x80:
                r['moves'].append(((yield from access(3)), (yield from access(4))))
            else:
                r['missed'] += m == 0xff                # nobody drives the wire
            yield b.wait(60 * 100)
    return [host()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    names = {0: 'Product_ID', 2: 'Motion', 3: 'Delta_X', 4: 'Delta_Y', 0xd: 'Mouse_Control', 0x3a: 'Chip_Reset', 0x3f: 'Inv_Rev_ID'}
    say = [f'{names[a]}: {f"{v:#x}" if w else v}' for a, v, w in res['log']]
    assert x == say, next((p for p in zip(x, say) if p[0] != p[1]), (len(x), len(say)))
    m = res['moves']
    assert m == [(D[2 * i % 16], D[2 * i % 16 + 1]) for i in range(len(m))], m[:9]
    assert sum(a == 2 for a, _, _ in res['log']) == len(m) + res['missed'] and (res['halts'] or not res['missed']), res['missed']
    return len(m)
