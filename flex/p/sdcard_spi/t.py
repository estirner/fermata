"""SD card in SPI mode (SD Physical Layer Simplified Specification, chapter 7; the host's clock here is 1 MHz): the card. The bench is the
host: it sets the card up, writes a block and reads two, and checks every CRC.
"""
import bench as B

MS, SPAN_US, STEP_NS, LIMIT_MS, UNTIL_PEERS, firmware = 40, 4000, 100, 900, True, ('crc_errors', 'blocks_in', 'blocks_out')
JUDGE = {'x': ({'C': 'ui4', 'S': 'uio6', 'O': 'ui3', 'I': 'uio3'}, 'spi:clk=C:cs=S:mosi=O:miso=I,sdcard_spi|sdcard_spi')}


def crc7(m):
    c = 0
    for x in m:
        for i in range(8):
            c = (c << 1 & 0x7f) ^ (9 if (c >> 6 ^ x >> (7 - i)) & 1 else 0)
    return c << 1 | 1


def crc16(m):
    c = 0
    for x in m:
        c ^= x << 8
        for _ in range(8):
            c = c << 1 & 0xffff ^ (0x1021 if c & 0x8000 else 0)
    return c.to_bytes(2, 'big')


def peers_(b, D):
    s = b.result['host'] = dict(waited=0, runs=[], rounds=0, log=[])
    b.drive('uio6', 1)
    b.ui('ui4', 0)
    b.ui('ui3', 1)

    def byte(v=0xff):
        r = 0
        for i in range(7, -1, -1):
            b.ui('ui3', v >> i & 1)
            yield b.wait(30)
            r = r << 1 | b.get('uio3')
            b.ui('ui4', 1)
            yield b.wait(30)
            b.ui('ui4', 0)
        return r

    def until(ok, limit, what):
        for i in range(limit):
            v = yield from byte()
            if ok(v):
                return v
        raise AssertionError(what)

    def select():
        b.drive('uio6', 0)
        yield b.wait(60)
        for i in range(100000):                             # a busy card holds its output low
            if (yield from byte()) == 0xff:
                break
            s['waited'] += 1
        else:
            raise AssertionError('busy for ever')

    def command(c, a=0):
        m = bytes([0x40 | c]) + a.to_bytes(4, 'big')
        for v in m + bytes([crc7(m)]):
            yield from byte(v)
        return (yield from until(lambda v: not v & 0x80, 9, f'no answer to CMD{c}'))

    def read(n):
        assert (yield from until(lambda v: v != 0xff, 100, 'no data')) == 0xfe
        d = []
        for _ in range(n + 2):
            d.append((yield from byte()))
        assert crc16(d[:n]) == bytes(d[n:]), 'wrong CRC-16 from the card'
        return bytes(d[:n])

    def one(c, a=0, n=0, body=None):
        t0 = b.now - 60
        yield from select()
        r = [(yield from command(c, a))]
        for _ in range(n if n < 16 else 0):
            r.append((yield from byte()))
        if n >= 16 and not r[0]:
            r = yield from read(n)
        if body is not None:
            for v in b'\xff\xfe' + body + crc16(body):
                yield from byte(v)
            r.append((yield from byte()) & 0x1f)
            yield from until(lambda v: v == 0xff, 1000, 'busy after a write for ever')
        b.drive('uio6', 1)
        yield b.wait(60)
        yield from byte()                                   # eight clocks for the card to let go
        s['runs'].append((t0, b.now))
        s['log'].append((c, r))
        yield b.wait(3000)
        return r

    def host():
        yield b.wait(60000)                                 # power is up for 1 ms
        for _ in range(10):                                 # 80 clocks with chip select high
            yield from byte()
        assert (yield from one(0)) == [1]
        assert (yield from one(8, 0x1aa, 4)) == [1, 0, 0, 1, 0xaa]
        assert (yield from one(59, 1)) == [1]
        for i in range(9):
            assert (yield from one(55)) == [i < 2 and 1 or 0] or i > 1
            if (yield from one(41, 1 << 30)) == [0]:
                break
        assert (yield from one(58, 0, 4)) == [0, 0x80, 0xff, 0x80, 0]
        assert (yield from one(16, 512)) == [0]
        csd = yield from one(9, 0, 16)
        assert csd[15] == crc7(csd[:15]) and (csd[6] & 3) << 10 | csd[7] << 2 | csd[8] >> 6 == 511, csd.hex()
        s['first'] = len(s['runs'])
        while b.more or s['rounds'] < 1:
            body = bytes(D[i & 15] ^ 255 & i * 7 + s['rounds'] for i in range(512))
            assert (yield from one(24, 512, 0, body)) == [0, 5]
            assert (yield from one(17, 512, 512)) == body, 'block 1 came back changed'
            s['block0'] = yield from one(17, 0, 512)
            s.setdefault('bodies', []).append(body)
            s['rounds'] += 1
    return [host()]


def windows(log, res):
    s = res['host']                                         # the set-up, then each block by itself: the decoder never leaves a block command
    return [(s['runs'][0][0], s['runs'][s['first'] - 1][1])] + s['runs'][s['first']:]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    s, n = res['host'], res['host']['rounds']
    k = [i for i, y in enumerate(x) if y.startswith('CMD0 (GO_IDLE_STATE)')]
    names = [y for y in x if y.startswith(('CMD', 'ACMD', 'Block data', 'CSD', 'Card is busy'))]
    want = ['CMD0 (GO_IDLE_STATE): Reset the SD card', 'CMD8: 48 00 00 01 aa 87', 'CMD59 (CRC_ON_OFF): Turn the SD card CRC option on']
    head = [y for y in names if not y.startswith(('Block', 'Card', 'CMD24', 'CMD17'))]
    assert head[:3] == want and 'CMD16 (SET_BLOCKLEN): Set the block length to 512 bytes' in head and 'CMD58: 7a 00 00 00 00 fd' in head, (head, k)
    tail = names[len(head):]
    want = []
    for body in s['bodies']:
        want += ['CMD24 (WRITE_BLOCK): Write a block to address 0x0200', f'Block data: {list(body)}', 'Card is busy',
                 'CMD17 (READ_SINGLE_BLOCK): Read a block from address 0x0200', f'Block data: {list(body)}',
                 'CMD17 (READ_SINGLE_BLOCK): Read a block from address 0x0000', f'Block data: {list(D) * 32}']
    assert tail == want, next(((a[:200], c[:200]) for a, c in zip(tail, want) if a != c), (len(tail), len(want)))
    assert x.count('Data accepted') == n and res['fw'] == dict(crc_errors=0, blocks_in=n, blocks_out=2 * n), res['fw']
    assert not s['waited'] or res['halts'], s['waited']
    return len(s['runs'])
