"""HDMI-CEC (HDMI 1.4, supplement 1: one open-drain wire, 2.4 ms a bit): a player that commands the television. The bench is the
television and acknowledges; it refuses one message, which is sent again. A full message lasts 0.39 s, so the chip runs at 4 MHz here.
"""
MHZ, MS, SPAN_US, STEP_NS, PAUSE_FACTOR, LIMIT_MS, HOLD_US, firmware = 4, 1500, 90000, 5000, 1, 9000, (2000, 60000), ('sent', 'refused', 'lost')
JUDGE = {'x': ({'C': 'uio3'}, 'cec:cec=C|cec=sections:warnings')}


def peers_(b, D):
    ms = 4000

    def low():
        while b.get('uio3'):
            yield b.edge('uio3')
        t0 = b.now
        while not b.get('uio3'):
            yield b.edge('uio3')
        return t0, b.now - t0

    def tv():
        k = 0
        while True:
            t0, n = yield from low()
            if n < 3.5 * ms:
                continue
            blocks, eom = [], 0
            while not eom:
                v = 0
                for _ in range(9):
                    t0, n = yield from low()
                    v = v << 1 | (n < 1.05 * ms)
                blocks.append(v >> 1)
                eom, mine = v & 1, blocks[0] & 15 == 0
                while b.get('uio3'):
                    yield b.edge('uio3')
                t0 = b.now
                k += mine and len(blocks) == 1
                if mine and k != 2:                         # the second message to the television finds it busy
                    b.od('uio3', 0)
                    yield b.at(t0 + 1.5 * ms)
                    b.od('uio3', 1)
                elif mine:
                    break
                yield b.at(t0 + 1.8 * ms)
    b.spawn(tv())
    return []


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    v = 'HDR: Playback_1, TV | OPC: VENDOR_COMMAND | OPS: ' + ', '.join(f'0x{y:02x}' for y in D[:14]) + ' | R: ACK'
    a = 'HDR: Playback_1, Broadcast | OPC: ACTIVE_SOURCE | OPS: 0x10, 0x00 | R: ACK'
    no = 'HDR: Playback_1, TV | OPC: NONE. Aborted cmd | R: NACK'
    want = [v, a, no] + [v, a] * len(x)
    assert len(x) >= 5 and x == want[:len(x)], x
    assert res['fw']['refused'] == 1 and res['fw']['lost'] == 0 and res['fw']['sent'] - len(x) + 1 in (-1, 0), res['fw']
    return len(x)
