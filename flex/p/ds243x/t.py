"""Maxim DS2433 1-Wire EEPROM (its datasheet, standard speed): the host. The bench is the memory."""
import peers

MS, SPAN_US, STEP_NS, LIMIT_MS, firmware = 85, 6000, 1000, 500, ('differ', 'bad', 'rounds')
JUDGE = {'x': ({'O': 'uio3'}, 'onewire_link:owr=O,onewire_network,ds243x')}
ROM = bytes.fromhex('23c0ffee000000')


def crc8(d):
    c = 0
    for x in d:
        c ^= x
        for _ in range(8):
            c = c >> 1 ^ (0x8c if c & 1 else 0)
    return c


def crc16(d):
    c = 0
    for x in d:
        c ^= x
        for _ in range(8):
            c = c >> 1 ^ (0xa001 if c & 1 else 0)
    return (c ^ 0xffff).to_bytes(2, 'little')


def peers_(b, D):
    mem = b.result['mem'] = bytearray(512)
    s = dict(pad=bytearray(32), ta=0, es=0)

    def script(dev):
        rom = yield from dev.take()
        if rom == 0x33:
            for v in ROM + bytes([crc8(ROM)]):
                yield from dev.give(v)
            return
        assert rom == 0xcc, hex(rom)
        c = yield from dev.take()
        ta = (yield from dev.take()) | (yield from dev.take()) << 8
        sent = [c, ta & 0xff, ta >> 8]
        if c == 0x0f:
            s['ta'] = ta
            for i in range(ta & 31, 32):
                s['pad'][i] = v = yield from dev.take()
                sent.append(v)
                s['es'] = i
            for v in crc16(sent):
                yield from dev.give(v)
        elif c == 0xaa:
            for v in [s['es']] + list(s['pad'][s['ta'] & 31:]):
                yield from dev.give(v)
                sent.append(v)
            for v in crc16(sent):
                yield from dev.give(v)
        elif c == 0x55:
            es = yield from dev.take()
            if (ta, es) == (s['ta'], s['es']):
                a = ta & ~31
                mem[a + (ta & 31):a + es + 1] = s['pad'][ta & 31:es + 1]
                s['es'] |= 0x80
        elif c == 0xf0:
            while True:
                yield from dev.give(mem[ta % 512])
                ta += 1
    return [peers.OneWireDevice(b, script).run()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x'] if y.startswith('ds243x')]
    rom = int.from_bytes(ROM + bytes([crc8(ROM)]), 'little')
    r, want = 'Reset/presence: true', []
    want += [r, f'ROM: 0x{rom:016x} (family code is 0x23, DS2433 detected)']
    for p in range(2):
        d, a = D[8 * p:8 * p + 8], 0x18 + 0x20 * p
        hx, t = 'Data: ' + ','.join(f'0x{v:02x}' for v in d), f'Target address: 0x{a:04x}'
        want += [r, 'Function command: Write scratchpad (0x0f)', t, hx, 'CRC: ok',
                 r, 'Function command: Read scratchpad (0xaa)', t, 'Data status (E/S): 0x1f', hx, 'CRC: ok',
                 r, 'Function command: Copy scratchpad (0x55)', f'Authorization pattern (TA1, TA2, E/S): 0x{a:02x},0x00,0x1f',
                 r, 'Function command: Read memory (0xf0)', t] + [f'Data: 0x{v:02x}' for v in d] + [r]
    n = res['fw']['rounds']
    assert n >= 1 and x[:n * len(want)] == want * n, next(((i, a, b) for i, (a, b) in enumerate(zip(x, want * n)) if a != b), (n, len(x)))
    assert res['fw'] == dict(differ=0, bad=0, rounds=n) and res['mem'][0x18:0x20] + res['mem'][0x38:0x40] == D, res['fw']
    return n * 9
