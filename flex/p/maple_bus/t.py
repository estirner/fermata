"""The Dreamcast's Maple bus (Marcus Comstedt's description of the wire: two lines that take turns as clock and data, 2 Mbit/s): the
console. The bench is a vibration pack, which acknowledges each frame.
"""
MS, SPAN_US, STEP_NS, firmware = 5, 60, 25, ('acks', 'wrong')
JUDGE = {'x': ({'A': 'uio0', 'B': 'uio1'}, 'maple_bus:sdcka=A:sdckb=B|maple_bus=start:end:size:source:dest:command:data:checksum:warnings')}


def peers_(b, D):
    A, Z = 'uio0', 'uio1'
    got = b.result['got'] = []

    def pack():
        while True:
            falls = 0                                       # the start: four falls of B while A is low
            a, z = b.get(A), b.get(Z)
            while True:
                yield b.edge(A, Z)
                a1, z1 = b.get(A), b.get(Z)
                if a and not a1:
                    falls = 0
                falls += z and not z1 and not a1
                rose, a, z = a1 and not a, a1, z1
                if rose and falls == 4:
                    break
            bits, t = [], 0
            while not (len(bits) % 8 == 3 and b.now - t > 60 and a and z):
                yield b.edge(A, Z, t=70)
                a1, z1 = b.get(A), b.get(Z)
                if a and not a1 or z and not z1 and (bits or not a1 or z1):
                    bits.append(z1 if a and not a1 else a1)
                    t = b.now
                a, z = a1, z1
            got.append(bits)
            yield b.wait(50 * 60)
            out = [(0, 1)] + [(0, 0), (0, 1)] * 4 + [(1, 1), (1, 0)]
            for v in (0, 1, 0, 7, 6):
                for i in range(7, 0, -2):
                    p, q = v >> i & 1, v >> i - 1 & 1
                    out += [(1, p), (0, p), (q, 1), (q, 0)]
            out += [(1, 1), (1, 0), (0, 0), (1, 0), (0, 0), (1, 0), (1, 1)]
            for p, q in out:
                b.drive(A, p)
                b.drive(Z, q)
                yield b.wait(15)
            b.release(A)
            b.release(Z)
    return [pack()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    f = res['fw']
    want = []
    for k in range(4):
        v = [2, 0, 1, 0x0e, 0, 0, 1, 0] + list(D[4 * k:4 * k + 4])
        s = 0
        for i in v:
            s ^= i
        want += ['Start pattern', 'Size: 02', 'SrcAP: 00', 'DstAP: 01', 'Cmd: 0E'] + [f'Data: {i:02X}' for i in v[4:]] + \
            [f'Cksum: {s:02X}', 'End pattern', 'Start pattern', 'Size: 00', 'SrcAP: 01', 'DstAP: 00', 'Cmd: 07', 'Cksum: 06', 'End pattern']
    frames = [int(''.join(map(str, y[:-3])), 2).to_bytes(13, 'big')[8:12] for y in res['got']]
    assert frames == [D[4 * (k % 4):4 * (k % 4) + 4] for k in range(len(frames))], frames
    n = f['acks']
    assert n >= 4 and not f['wrong'], f
    long = want * (n // 4 + 2)
    assert len(x) >= 22 * n and x == long[:len(x)], next((i, z) for i, z in enumerate(zip(x, long)) if z[0] != z[1])
    return n
