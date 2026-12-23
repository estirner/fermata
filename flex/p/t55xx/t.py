"""T5557/ATA5577 RFID tags at 125 kHz (Atmel datasheet: standard write mode, 16 to 31 field clocks for a 0, 48 to 63 for a 1): the
writer.

Hart 1 makes the carrier and hart 0 keys it, so the tag keeps its power while a debugger holds hart 0.
"""
import bench as B

MS, SPAN_US, STEP_NS, HOLD_US, LIMIT_MS = 125, 15000, 1000, (500, 5000), 900
JUDGE = {'x': ({'F': 'uo0'}, 't55xx:data=F:em4100_decode=off|t55xx=fields')}


def windows(log, res):
    lo = [(t, x) for t, x in B.edges(log, 'uo0')][2:]
    off = [(b[0] - a[0]) / 480 for a, b in zip(lo, lo[1:]) if a[1] == 0]
    res['gaps'] = [x for x in off if x > 0.6]                   # field clocks without a carrier
    return [(0, None)]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    want = sum((['Opcode: 10', 'Lock: 0', f"Data: {int.from_bytes(D[4 * i:4 * i + 4], 'big'):X}", f'Addr: {i + 1}'] for i in range(4)), [])
    assert len(x) >= 16 and len(x) % 4 == 0, x
    for i, y in enumerate(x):
        assert y == want[i % 16], (i, y, want[i % 16])
    g = res['gaps']
    assert len(g) >= 39 * (len(x) // 4) and all(24 <= v < 25 or 30 <= v < 31 for v in g), sorted(set(g))
    return len(x) // 4
