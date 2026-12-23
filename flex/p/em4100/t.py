"""EM4100 RFID tag (EM Microelectronic's datasheet: 64 cycles of the 125 kHz field a bit, Manchester): the tag. The bench is the reader's
field.
"""
import bench as B

MS, SPAN_US, STEP_NS, PAUSE_FACTOR, LIMIT_MS, HOLD_US = 172, 25000, 4000, 1, 900, (500, 3000)
JUDGE = {'x': ({'D': 'uo0'}, 'em4100:data=D|em4100=fields:tags')}


def peers_(b, D):
    def field():
        v = 0
        while True:
            yield b.wait(240)
            v ^= 1
            b.ui('ui4', v)
    b.spawn(field())
    return []


def windows(log, res):
    return [(next(t for t, v in B.edges(log, 'uo0') if v) + 60, None)]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    tags = [y[5:] for y in x if y.startswith('Tag: ')]
    d = (D + D[:4]).hex().upper()
    want = [d[i:i + 10] for i in range(0, 40, 10)]
    assert len(tags) >= 4 and tags == (want * (len(tags) // 4 + 1))[:len(tags)], tags
    assert not [y for y in x if 'ERROR' in y] and x.count('Header') - len(tags) in (0, 1), x[-20:]
    return len(tags)
