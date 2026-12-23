"""PS/2 (IBM's keyboard interface), the keyboard. The bench is the host: it takes the codes, and twice holds the
clock, asks to send and gives the keyboard a command (0xED, then the lamps), which must answer 0xFA.

sigrok's decoder needs a twelfth falling edge to finish a frame and then forgets that edge, so with frames in a
row it loses every other start bit. Each frame is therefore given to it on its own, with the next clock's edge.
"""
import bench as B

MS, SPAN_US, PAUSE_FACTOR = 22, 700, 1
JUDGE = {'ps2': ({'CLK': 'uio3', 'DAT': 'uio4'}, 'ps2:clk=CLK:data=DAT')}
firmware = ('commands', 'ncommands', 'sent', 'aborted')


def peers_(b, D):
    b.result['frames'], b.result['host'] = [], []

    def host():
        def low(t=None):
            """Waits for a falling clock edge; False on a timeout."""
            end = None if t is None else b.now + t
            while not b.get('uio3'):
                yield b.edge('uio3')
            while b.get('uio3'):
                yield b.edge('uio3', t=None if end is None else end - b.now)
                if end is not None and b.now >= end:
                    return False
            return True

        def frame(t=None):
            if not (yield from low(t)):
                return None
            t0, bits = b.now, [b.get('uio4')]
            for _ in range(10):
                assert (yield from low(12000)), 'a frame stopped half way'
                bits.append(b.get('uio4'))
            v = sum(x << i for i, x in enumerate(bits[1:9]))
            assert bits[0] == 0 and bits[10] == 1 and sum(bits[1:10]) % 2 == 1, bits
            b.result['frames'].append((t0, b.now, v))
            return v

        def command(v):
            b.od('uio3', 0)                                         # hold the clock 120 us
            yield b.wait(120 * 60)
            b.od('uio4', 0)                                         # data low: a request to send
            yield b.wait(10 * 60)
            b.od('uio3', 1)
            t0 = b.now
            for x in [v >> i & 1 for i in range(8)] + [1 - bin(v).count('1') % 2, 1]:
                assert (yield from low(15000 * 60)), 'the keyboard never clocked'
                yield b.wait(300)
                b.od('uio4', x)
            assert (yield from low(12000)) and b.get('uio4') == 0, 'no acknowledge'
            b.result['host'].append((t0, b.now, v))
            while not b.get('uio3'):
                yield b.edge('uio3')

        for k in range(1000):
            yield from frame()
            if k in (3, 9):
                yield b.wait(100 * 60)
                if b.get('uio3'):
                    yield from command(0xed if k == 3 else D[8] & 7)
                    assert (yield from frame(60 * 5000)) == 0xfa, 'no 0xFA'
    return [host()]


def windows(log, res):
    fall = [t for t, x in B.edges(log, 'uio3') if x == 0]
    out = []
    for t0, t1, _ in res['frames']:                                 # each frame, up to the next falling edge
        after = [t for t in fall if t > t1 + 2]
        if after:
            out.append((t0 - 60, after[0] + 60))
    return out


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['ps2']]
    got = [int(y[6:], 16) for y in x if y.startswith('Data: ')]
    assert not [y for y in x if 'error' in y.lower()], 'parity'
    codes = [v for v in got if v != 0xfa]
    want = [D[i % 8] for i in range(len(codes) + 8)]
    assert len(codes) >= 8 and codes == want[:len(codes)], bytes(codes).hex()
    assert got.count(0xfa) + (0 if 0xfa not in D[:8] else 0) >= 2 and len(res['host']) == 2, (len(res['host']), got)
    return len(got)
