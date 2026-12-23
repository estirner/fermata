"""Microchip ATSHA204A authentication chip over I2C at 100 kHz (its datasheet; SHA-256 of FIPS 180-4): the chip. The bench is the host: it
wakes the chip, reads its serial number and slot 1, and has it hash two challenges with the secret key, which Python's hashlib confirms.
Hart 0 keeps the bus and is the one halted; hart 1 works out the hashes.
"""
import hashlib

import peers

MS, SPAN_US, UNTIL_PEERS, LIMIT_MS = 60, 2000, True, 400
JUDGE = {'x': ({'SCL': 'uio4', 'SDA': 'uio3'}, 'i2c:scl=SCL:sda=SDA,atsha204a|atsha204a')}
SN = bytes.fromhex('01235ac30f9981e4ee')
KEY = bytes(0xa5 ^ i * 9 & 0xff for i in range(32))


def crc(d):
    c = 0
    for x in d:
        for i in range(8):
            c = (c << 1 ^ (0x8005 if (c >> 15 ^ x >> i) & 1 else 0)) & 0xffff
    return c.to_bytes(2, 'little')


def command(op, p1, p2, data=b''):
    c = bytes([7 + len(data), op, p1]) + p2.to_bytes(2, 'little') + data
    return c + crc(c)


def challenges(D):
    return [hashlib.sha256(D + bytes([i])).digest() for i in range(2)]


def digest(ch):
    return hashlib.sha256(KEY + ch + b'\x08\x00\x00\x00' + bytes(11) + SN[8:] + bytes(4) + SN[:2] + bytes(2)).digest()


def peers_(b, D):
    h, got = peers.I2cHost(b), b.result.setdefault('got', [])
    assert crc(b'\x04\x11') == b'\x33\x43'              # the datasheet's example

    def ask(c, n):
        for _ in range(3000):
            if (yield from h.write(0x64, b'\x03' + c)):
                break
            yield b.wait(60 * 100)
        yield b.wait(60 * 4000)                         # time to work; after a poll that got no answer sigrok's decoder loses the thread
        while True:
            yield b.wait(60 * 200)
            r = yield from h.read(0x64, n)              # not acknowledged until the answer is ready
            if r:
                return r

    def host():
        yield b.wait(60 * 400)
        while b.more or not got:
            b.od('uio3', 0)                             # the wake pulse: 80 us
            yield b.wait(60 * 80)
            b.od('uio3', 1)
            yield b.wait(60 * 2500)
            r = [(yield from h.read(0x64, 4))]
            r.append((yield from ask(command(2, 0x80, 0), 35)))
            r.append((yield from ask(command(2, 0x82, 8), 35)))
            for c in challenges(D):
                r.append((yield from ask(command(8, 0, 0, c), 35)))
            r.append((yield from ask(command(2, 0x82, 0), 4)))      # the key itself: refused
            yield from h.write(0x64, [1])
            got.append(r)
            yield b.wait(60 * 500)
    return [host()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    hx = lambda v: ' '.join(f'{i:02x}' for i in v)  # noqa: E731
    want = [b'\x04\x11']

    def sent(op, p1, p2, data=b''):
        c = command(op, p1, p2, data)
        name, a = {2: ('Read', f"Zone: {'DATA' if p1 & 2 else 'CONFIG'}, Length: 32 bytes"), 8: ('MAC', 'Mode: 00')}[op]
        return ['Word addr: COMMAND', f'Count: {len(c)}', f'Opcode: {name}', a, f"{'Address' if op == 2 else 'SlotID'}: {p2 >> 8:02x} {p2 & 255:02x}"] + \
            ([f'Challenge: {hx(data)}'] if data else []) + [f'CRC: {c[-2]:02X} {c[-1]:02X}']

    def back(d):
        c = bytes([len(d) + 3]) + d
        want.append(c)
        return [f'Count: {len(d) + 3}', f'Data: {hx(d)}', f'CRC: {crc(c)[0]:02X} {crc(c)[1]:02X}']
    say = ['Count: 4']
    cfg = SN[:4] + bytes.fromhex('00090400') + SN[4:] + bytes.fromhex('00010 0c80055008f8080a182e0a3609440a085'.replace(' ', ''))
    say += sent(2, 0x80, 0) + back(cfg) + sent(2, 0x82, 8) + back(D + bytes(v ^ 0xff for v in D))
    for c in challenges(D):
        say += sent(8, 0, 0, c) + back(digest(c))
    say += sent(2, 0x82, 0) + back(b'\x0f') + ['Status: Execution error', 'Word addr: SLEEP']
    n = len(res['got'])
    for r in res['got']:
        assert r == [w + crc(w) for w in want], next((p[0].hex(), p[1].hex()) for p in zip(r, want) if p[0][:-2] != p[1])
    assert x == say * n, next((p for p in zip(x, say * n) if p[0] != p[1]), (len(x), n * len(say)))
    return 6 * n
