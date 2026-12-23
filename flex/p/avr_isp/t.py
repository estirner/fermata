"""In-system programming of AVR microcontrollers over their SPI pins (ATmega88 datasheet, serial programming: SCK below a quarter of the
chip's clock, 9 ms to erase and 4.5 ms to write a page): the programmer, at 125 kHz. The bench is an ATmega88. sigrok's decoder names the
commands that identify the chip and prints the others in hexadecimal.
"""
import peers

MS, SPAN_US, STEP_NS, LIMIT_MS, PAUSE_FACTOR, firmware = 48, 200, 500, 400, 1.2, ('differ', 'refused', 'signature', 'rounds')
FASTEST = {'uio5': 250e3}
JUDGE = {'x': ({'C': 'uio5', 'R': 'uio6', 'O': 'uo3', 'I': 'ui7'}, 'spi:clk=C:cs=R:mosi=O:miso=I,avr_isp|avr_isp')}
ID, FUSE = bytes([0x1e, 0x93, 0x0a]), {(0x50, 0): 0x62, (0x58, 8): 0xdf, (0x50, 8): 0xf9}


def peers_(b, D):
    s = b.result['chip'] = dict(flash=bytearray(b'\x5a' * 256), page=bytearray(b'\xff' * 64), enabled=False, early=0, busy=0, reset=0)

    def answer(got):
        if not got:
            s['enabled'] = False
            return 0
        i = got[len(got) // 4 * 4:]
        if len(i) == 3:
            if tuple(i) == (0xac, 0x53, 0):
                s['enabled'], s['early'] = True, s['early'] + (b.now - s['reset'] < 20000 * 60)
            assert s['enabled'], 'programming was not enabled'
            s['early'] += b.now < s['busy']
            a = (i[2] & 0x1f if i[0] in (0x40, 0x48) else i[1] << 8 | i[2]) * 2 + (i[0] >> 3 & 1)
            if i[0] == 0x30:
                return ID[i[2]]
            if i[0] in (0x20, 0x28):
                return s['flash'][a]
            if (i[0], i[1]) in FUSE:
                return FUSE[i[0], i[1]]
            if i[:2] == [0xac, 0x80]:
                s['flash'][:] = b'\xff' * 256
                s['busy'] = b.now + 9000 * 60
                return 0
        if not i:
            i = got[-4:]
            a = i[2] * 2 & 63 | i[0] >> 3 & 1
            if i[0] in (0x40, 0x48):
                s['page'][a] = i[3]
            elif i[0] == 0x4c:
                k = (i[1] << 8 | i[2]) * 2 & ~63
                s['flash'][k:k + 64] = bytes(x & y for x, y in zip(s['flash'][k:k + 64], s['page']))
                s['busy'], s['page'] = b.now + 4500 * 60, bytearray(b'\xff' * 64)
        return got[-1]                                  # the byte before, back

    def reset():
        while True:
            yield b.edge('uio6')
            s['reset'] = b.now
    d = b.result['spi'] = peers.SpiDevice(b, answer)
    return [d.run(), reset()]


def windows(log, res):
    import bench as B
    return [(next(t for t, v in B.edges(log, 'uio6') if v and t > 0), None)]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    want = ['Programming enable', 'Vendor code: 0x1e (Atmel)', 'Part family / memory size: 0x93', 'Part number: 0x0a', 'Device: Atmel ATmega88',
            'Read fuse bits: 0x62', 'Read fuse high bits: 0xdf', 'Read extended fuse bits: 0xf9', 'Chip erase']
    last = 0
    for c in ([(0x48 if i & 1 else 0x40, 0, i >> 1, D[i], 0) for i in range(16)] + [(0x4c, 0, 0x40, 0, 0)] +
              [(0x28 if i & 1 else 0x20, 0, 0x40 + (i >> 1), 0, 1) for i in range(16)]):
        r = D[(c[2] - 0x40) * 2 + (c[0] >> 3 & 1)] if c[4] else c[2]
        want.append('Unknown command: %02x %02x %02x %02x ' % c[:4] + '(reply: %02x %02x %02x %02x)!' % (last, c[0], c[1], r))
        last = c[3]
    n, f = res['fw']['rounds'], res['fw']
    assert n >= 1 and x[:len(want) * n] == want * n, next(((i, a, c) for i, (a, c) in enumerate(zip(x, want * n)) if a != c), (n, len(x)))
    assert f == dict(differ=0, refused=0, signature=0x1e930a, rounds=n) and not res['chip']['early'], (f, res['chip']['early'])
    return 41 * n
