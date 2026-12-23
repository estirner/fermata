"""Oregon Scientific weather sensor, message format 2.1 at 1024 bits a second (reverse engineered; sigrok's captures of a BTHR968): a
THGN123N thermometer and hygrometer, as the keying input of its 433 MHz transmitter sees it. The chip runs at 16 MHz here, so that a halt
may wait for the end of a message, 188 ms.
"""
MHZ, MS, SPAN_US, STEP_NS, PAUSE_FACTOR, LIMIT_MS, HOLD_US = 16, 1640, 150000, 10000, 1, 4000, (500, 60000)
JUDGE = {'x': ({'D': 'uo0'}, 'ook:data=D:decodeas=Manchester:preamble=1010,ook_oregon|ook_oregon')}


def check(text, D, res):
    x = [y.split(': ', 1)[1].strip() for y in text['x']]
    m, want = [], []
    for k in range(8):
        r, c = D[2 * k], D[2 * k + 1]
        n = [1, 13, 2, 0, 1, r >> 4, r & 15, 0, c % 10, c // 10 % 10, c // 100, 0, 5, 4, 0]
        s = sum(n)
        want.append(['Oregon v2.1 Preamble', 'Sync', 'SensorID: 1d20', 'Ch: 1', f'RollingCode: {r:02x}', 'Flags1: 0'] +
                    [f'{v:x}' for v in n[8:]] + [f'{s & 15:x}', f'{s >> 4:x}', '0', '0'] +
                    ['THGN123N,THGR122NX,THGN123N,THGR228N - Temp_Hum', 'Ch 1', 'Batt OK', '+%g\u2103' % (c / 10), 'Hum 45%',
                     f'Checksum OK Calc {s:X} Rx {s:02X}'])
    for y in x:
        if y == want[0][0]:
            m.append([])
        m[-1].append(y)
    if len(m[-1]) < len(want[0]):
        m.pop()                                 # the end of the recording cut it
    assert len(m) >= 8, len(m)
    for i, y in enumerate(m):
        assert y == want[i % 8], (i, y, want[i % 8])
    return len(m)
