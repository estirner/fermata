"""SD card in SD mode (SD Physical Layer Simplified Specification: 400 kHz while identifying, up to 25 MHz after): the host, at about 300 kHz
throughout, on one data line. The bench is an SDHC card, which checks every CRC and keeps the block.

sigrok's decoder reads the command line only; the bench checks the data line.
"""
import bench as B

MS, SPAN_US, PAUSE_FACTOR, STEP_NS, LIMIT_MS = 55, 8000, 1, 100, 400
FASTEST = {'uo0': 400e3}
firmware = ('faults', 'differ', 'rounds')
JUDGE = {'x': ({'CMD': 'uio0', 'CLK': 'uo0', 'DAT0': 'uio1'}, 'sdcard_sd:cmd=CMD:clk=CLK:dat0=DAT0|sdcard_sd=cmd:raw-bits:fields')}


def crc(bits, poly, w):
    c = 0
    for x in bits:
        c = (c << 1 ^ (poly if (c >> w - 1 & 1) ^ x else 0)) & (1 << w) - 1
    return c


def peers_(b, D):
    log = b.result['cmds'] = []
    st = b.result['card'] = dict(blocks={}, status=[])
    bits = lambda v, n: [v >> i & 1 for i in range(n - 1, -1, -1)]

    def rise():
        while True:
            yield b.edge('uo0')
            if b.get('uo0'):
                return

    def put(pin, seq, gap):
        """Bits that change with falling clocks, after `gap` clocks; the line is let go after them."""
        for x in [None] * gap + seq + [None]:
            while b.get('uo0'):
                yield b.edge('uo0')
            yield b.wait(1)
            b.release(pin) if x is None else b.drive(pin, x)
            yield from rise()

    def respond(first, v):
        r = bits(first, 8) + bits(v, 32)
        yield from put('uio0', r + (bits(crc(r, 9, 7), 7) if first != 0x3f else [1] * 7) + [1], 4)

    def card():
        ready = 0
        while True:
            yield from rise()
            if b.get('uio0'):
                continue
            c = [0]
            for _ in range(47):
                yield from rise()
                c.append(b.get('uio0'))
            v = int(''.join(map(str, c)), 2)
            n, arg = v >> 40 & 63, v >> 8 & 0xffffffff
            assert c[1] == 1 and c[47] == 1 and crc(c[:40], 9, 7) == v >> 1 & 127, f'command {v:012x}'
            log.append((n, arg))
            if n == 8:
                yield from respond(8, arg & 0xfff)
            elif n == 41:
                ready += 1
                yield from respond(0x3f, 0xc0ff8000 if ready > 1 else 0x00ff8000)
            elif n == 2:
                cid = bits(int.from_bytes(b'\x03SDFLEXT\x10\x12\x34\x56\x78\x01\x8c', 'big'), 120)
                yield from put('uio0', [0, 0] + [1] * 6 + cid + bits(crc(cid, 9, 7), 7) + [1], 4)
            elif n == 3:
                yield from respond(3, 0x45670520)
            elif n in (7, 13, 55, 17, 24):
                yield from respond(n, 0x00000920 if n != 55 else 0x00400120)
            if n == 24:
                while b.get('uio1'):
                    yield from rise()
                d = []
                for _ in range(4096 + 17):
                    yield from rise()
                    d.append(b.get('uio1'))
                ok = crc(d[:4096], 0x1021, 16) == int(''.join(map(str, d[4096:4112])), 2) and d[4112] == 1
                st['status'].append(ok)
                st['blocks'][arg] = bytes(int(''.join(map(str, d[i:i + 8])), 2) for i in range(0, 4096, 8))
                yield from put('uio1', [0] + ([0, 1, 0] if ok else [1, 0, 1]) + [1] + [0] * 40, 2)
            if n == 17:
                d = [x for v in st['blocks'][arg] for x in bits(v, 8)]
                yield from put('uio1', [0] + d + bits(crc(d, 0x1021, 16), 16) + [1], 10)
    return [card()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    block = int.from_bytes(D[:4], 'little') & 0x03ffffff
    args = [int(y[10:], 16) for y in x if y.startswith('Argument: 0x')]
    names = [y for y in x if y.startswith(('CMD', 'ACMD'))]
    n = res['fw']['rounds']
    assert n >= 1 and names[:4] == ['CMD0 (GO_IDLE_STATE): Reset all SD cards', 'CMD8 (SEND_IF_COND): Send interface condition to card',
                                    'CMD55 (APP_CMD): Next command is an application-specific command',
                                    'ACMD41 (SD_SEND_OP_COND): Send HCS info and activate the card init process'], names[:4]
    assert sum(y.startswith('CMD24') for y in names) >= n and sum(y.startswith('CMD17') for y in names) >= n, names
    assert args.count(block) >= 2 * n and 0x1aa in args, (hex(block), [hex(v) for v in args])
    assert x.count('Reply: R1') >= 3 * n and 'Reply: R7' in x and 'Reply: R3' in x and 'Reply: R6' in x and 'R2' in x, 'replies'
    assert res['fw']['faults'] == 0 and res['fw']['differ'] == 0, res['fw']
    assert all(res['card']['status']) and res['card']['blocks'][block] == D * 32, 'the block'
    return len(names)
