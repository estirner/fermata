"""Maxim DS2408 1-Wire switch with eight channels (its datasheet, standard speed): the switch. The bench is the host: it searches for the
device, reads the channels, sets them, and reads the registers with their CRC-16.
"""
import peers

MS, SPAN_US, STEP_NS, LIMIT_MS, UNTIL_PEERS = 90, 6000, 1000, 600, True
JUDGE = {'x': ({'O': 'uio3'}, 'onewire_link:owr=O,onewire_network,ds2408')}


def rom_(D):
    r = bytes([0x29]) + D[:6]
    return r + bytes([peers.crc8_ow(r)])


def peers_(b, D):
    h = b.result['host'] = peers.OneWireHost(b)
    s = b.result['got'] = []

    def host():
        yield b.wait(60 * 300)
        b.result['t0'] = b.now - 60 * 100
        while b.more or len(s) < 2:
            yield from h.reset()
            rom = yield from h.search()
            yield from h.reset()
            yield from h.write(0xcc, 0xf5)
            pio = yield from h.read(10)
            yield from h.reset()
            yield from h.write(0x55, *rom, 0x5a, 0xa5, 0x5a)
            done = yield from h.read(2)
            pins = sum(b.get(f'uo{i}') << i for i in range(4))
            yield from h.reset()
            yield from h.write(0xcc, 0xf0, 0x88, 0x00)
            regs = yield from h.read(10)
            s.append((rom, pio, done, pins, regs))
            yield b.wait(60 * 500)
    return [host()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x'] if y.startswith('ds2408')]
    rom, r, s = rom_(D), 'Reset/presence: true', res['got']
    regs = bytes([0xa5, 0xa5, 0, 0, 0, 0x88, 0xff, 0xff])
    crc = peers.crc16_ow(b'\xf0\x88\x00' + regs)
    who = f'ROM: 0x{int.from_bytes(rom, "little"):016x} (family code 0x29)'
    want = [r, who, r, 'Channel Access Read (0xf5)'] + [f'PIO sample: 0x{v:02x}' for v in D[7:]]     # the decoder leaves out the first
    want += [r, who, 'Channel Access Write (0x5a)', 'Data: 0xa5 (bit-inversion correct: 0x5a)', 'Success']
    want += [r, 'Read PIO Registers (0xf0)', 'Target address: 0x0088'] + [f'Data: 0x{v:02x}' for v in regs + crc]
    y = [v for v in x if v != 'Reset/presence: false']
    n = len(s)
    assert len(x) - len(y) == res['host'].missed and (res['halts'] or not res['host'].missed)
    assert y == want * n, next((p for p in zip(y, want * n) if p[0] != p[1]), (len(y), n * len(want)))
    assert s == [(rom, D[6:], b'\xaa\xa5', 5, regs + crc)] * n, s[0]
    return 4 * n
