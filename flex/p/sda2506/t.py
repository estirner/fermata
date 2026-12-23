"""Siemens SDA 2506-5 serial EEPROM (its datasheet: clock high 2.5 to 60 us, low at least 5 us; 10 to 20 ms to erase or write a byte): the
host. The bench is the memory, blank but for one byte.
"""
MS, SPAN_US, STEP_NS, PAUSE_FACTOR, LIMIT_MS, HOLD_US, firmware = 275, 12000, 2000, 1, 900, (300, 3000), ('differ', 'rounds', 'erased',
                                                                                                         'written')
FASTEST = {'uio4': 133e3}
JUDGE = {'x': ({'C': 'uio4', 'D': 'uio3', 'E': 'uio6'}, 'sda2506:clk=C:d=D:ce=E|sda2506=data:commands:warnings')}
CK, D_, CE = 'uio4', 'uio3', 'uio6'


def peers_(b, D):
    mem = b.result['mem'] = bytearray(b'\xff' * 128)
    mem[0x21] = 0
    b.result['ops'] = ops = []

    def chip():
        sh = 0
        while not b.get(CE):
            yield b.edge(CE)
        while True:
            while b.get(CE):
                yield b.edge(CK, CE)
                if b.get(CE) and b.get(CK):
                    sh = (sh >> 1 | b.get(D_) << 15) & 0xffff
            erase, cb, a, n = b.get(D_), sh >> 15, sh >> 8 & 0x7f, 0
            start = v = None
            while not b.get(CE):
                was = b.get(CK)
                yield b.edge(CK, CE)
                if was and not b.get(CK) and not b.get(CE):
                    if cb:
                        assert start is None and b.get(D_) == erase, 'D changed at the start pulse'
                        start = b.now
                    else:
                        v = mem[a] if n == 0 else v >> 1
                        yield b.wait(150)               # 2.5 us
                        b.od(D_, v & 1)
                        n += 1
            b.release(D_)
            if start:
                ms = (b.now - start) / 60000
                assert 10 <= ms <= 20, f'{ms} ms'
                mem[a] = 0xff if erase else mem[a] & (sh & 0xff)
                ops.append(('erase' if erase else 'write', a, sh & 0xff))
    b.spawn(chip())
    return []


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    fw, blank = res['fw'], bytearray(b'\xff' * 16)
    blank[1] = 0
    want, ops = [], []
    for flip in (0, 0xff) * 4:
        for i in range(16):
            v = D[i] ^ flip
            r = [f'addr: {0x20 + i:02X}', 'CB: 00', f'read: {0x20 + i:02X}', 'read', f'{blank[i]:02X}']
            want += r
            for e in ([1] if v & ~blank[i] else []) + ([0] if v != blank[i] else []):
                want += [f'addr: {0x20 + i:02X}', 'CB: 01'] + ([f'Erase: {0x20 + i:02X}'] if e else [f'data: {v:02X}', f'Write to {0x20 + i:02X}: {v:02X}'])
            blank[i] = v
        want += [y for i in range(16) for y in (f'addr: {0x20 + i:02X}', 'CB: 00', f'read: {0x20 + i:02X}', 'read', f'{blank[i]:02X}')]
    first = next((i for i, (a, b) in enumerate(zip(x, want)) if a != b), len(x))
    assert first >= len(x) - 1, (first, x[max(0, first - 6):first + 4], want[max(0, first - 6):first + 4])
    assert fw['rounds'] >= 1 and fw['differ'] == 0 and fw['erased'] >= 1, fw
    return fw['erased'] + fw['written'] + sum(y == 'read' for y in x)
