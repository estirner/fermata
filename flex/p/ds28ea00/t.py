"""Maxim DS28EA00 1-Wire thermometer (its datasheet, standard speed): the thermometer. The bench is the host: it searches for the device,
writes its alarm limits, and reads eight temperatures. A conversion takes 1.5 ms here, up to 750 ms in a real one.
"""
import peers

MS, SPAN_US, STEP_NS, LIMIT_MS, UNTIL_PEERS = 300, 6000, 1000, 900, True
JUDGE = {'x': ({'O': 'uio3'}, 'onewire_link:owr=O,onewire_network,ds28ea00')}


def rom_(D):
    r = b'\x42' + D[:6]
    return r + bytes([peers.crc8_ow(r)])


def temps(D):
    v = int.from_bytes(D[6:], 'big')
    return [(v >> 70 - 10 * i & 0x3ff) - 160 for i in range(8)]


def peers_(b, D):
    h = b.result['host'] = peers.OneWireHost(b)
    s = b.result['got'] = []

    def host():
        yield b.wait(60 * 300)
        b.result['t0'] = b.now - 60 * 100
        yield from h.reset()
        rom = b.result['rom'] = yield from h.search()
        yield from h.reset()
        yield from h.write(0x55, *rom, 0x4e, D[0] ^ 0xff, D[1] ^ 0xff, 0x7f)
        while b.more or len(s) < 8 or len(s) % 8:
            yield from h.reset()
            yield from h.write(0x55, *rom, 0x44)
            while not (yield from h.byte()):
                pass
            yield from h.reset()
            yield from h.write(0x55, *rom, 0xbe)
            s.append((yield from h.read(9)))
            yield b.wait(60 * 300)
    return [host()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x'] if y.startswith('ds28ea00')]
    rom, r, s, t = rom_(D), 'Reset/presence: true', res['got'], temps(D)
    who = f'ROM: 0x{int.from_bytes(rom, "little"):016x}'
    assert res['rom'] == rom, res['rom']
    head = [r, who, r, who, "Function command: 0x4e 'Write scratchpad'"] + \
        [f"TODO 'WRITE SCRATCHPAD': 0x{v:02x}" for v in (D[0] ^ 0xff, D[1] ^ 0xff, 0x7f)]
    y = [v for v in x if v != 'Reset/presence: false' and v != 'Temperature conversion status: 0x00']
    assert len(x) - len(y) >= len(s) and (res['halts'] or not res['host'].missed)
    want = list(head)
    for i in range(len(s)):
        p = (t[i % 8] & 0xffff).to_bytes(2, 'little') + bytes([D[0] ^ 0xff, D[1] ^ 0xff, 0x7f, 0xff, 0, 0x10])
        p += bytes([peers.crc8_ow(p)])
        assert s[i] == p, (i, s[i].hex(), p.hex())
        z = y[len(want) + 3]
        assert z.startswith('Temperature conversion status: 0x') and int(z[-2:], 16) & 0x80, z      # ones once it is done
        want += [r, who, "Function command: 0x44 'Convert temperature'", z, r, who, "Function command: 0xbe 'Read scratchpad'"]
        want += [f'Scratchpad data: 0x{v:02x}' for v in p]
    assert y == want, next((p for p in zip(y, want) if p[0] != p[1]), (len(y), len(want)))
    return len(s)
