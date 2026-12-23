"""Modbus RTU (Modbus over serial line 1.02: 19200 baud, even parity, 3.5 characters between frames): the server. The bench is the client, on
an RS-485 port. Another hart collects the request, so one that arrives while a debugger holds the server's hart is answered after the
resume, inside the client's time limit.
"""
import peers

MS, SPAN_US, STEP_NS, UNTIL_PEERS, HOLD_US, firmware = 200, 12000, 2000, True, (500, 9000), ('bad',)
S = 'uart:rx=R:tx=T:baudrate=19200:parity=even,modbus:scchannel=TX:cschannel=RX|modbus='
P = {'R': 'ui4', 'T': 'uo0'}
JUDGE = {'s': (P, S + 'sc'), 'c': (P, S + 'cs'), 'e': (P, S + 'error-indicator')}
BIT = 3125


def crc(d):
    c = 0xffff
    for x in d:
        c ^= x
        for _ in range(8):
            c = c >> 1 ^ (0xa001 if c & 1 else 0)
    return bytes([c & 0xff, c >> 8])


def ask(k):
    v = bytes((37 * k + i * 11) & 0xff for i in range(8))
    return [bytes([17, 3, 0, 100, 0, 8]), bytes([17, 16, 0, 110, 0, 4, 8]) + v, bytes([17, 6, 0, 114, k & 0xff, 0x5a]),
            bytes([17, 3, 0, 110, 0, 5]), bytes([17, 3, 0, 120, 0, 9]), bytes([17, 7])][k % 6 if k % 12 < 6 else 0]


def peers_(b, D):
    b.ui('ui4', 1)
    ear, talk = peers.UartIn(b, bit=BIT, parity='even'), b.result.setdefault('talk', [])

    def client():
        yield b.wait(3 * 38500)
        k = 0
        while b.more or k < 7:
            q, n = ask(k), len(ear.got)
            yield from peers.uart_send(b, 'ui4', q + crc(q), BIT, 'even')
            t0 = b.now
            while len(ear.got) == n:
                yield b.wait(BIT)
                assert b.now - t0 < 60000 * 100, 'no answer in 100 ms'
            while b.now - ear.got[-1][0] < 11 * BIT + 120400:       # 3.5 characters after the last
                yield b.wait(BIT)
            talk.append((q, bytes(x for _, x in ear.got[n:]), ear.got[n][0] - t0))
            k += 1
    b.spawn(ear.run())
    return [client()]


def check(text, D, res):
    talk, mem = res['talk'], bytearray(D) + bytearray(32)
    want = []
    for q, r, wait in talk:
        assert r[-2:] == crc(r[:-2]) and wait >= 3.5 * 11 * BIT, (q.hex(), r.hex(), wait)
        a = 2 * ((q[2] << 8 | q[3]) - 100) if q[1] != 7 else 0
        if q[1] == 16:
            mem[a:a + 8] = q[7:15]
        elif q[1] == 6:
            mem[a:a + 2] = q[4:6]
        body = bytes([17, 0x87, 1]) if q[1] == 7 else bytes([17, 0x83, 2]) if q[1] == 3 and q[5] == 9 else \
            bytes([17, 3, 2 * q[5]]) + mem[a:a + 2 * q[5]] if q[1] == 3 else q[:6]
        assert r[:-2] == body, (q.hex(), r.hex())
        want.append((q, body))
    s, c, e = ([y.split(': ', 1)[1] for y in text[k]] for k in 'sce')
    assert res['fw']['bad'] == 0 and s.count('CRC correct') == len(talk) == s.count('Slave ID: 17'), (res['fw'], s[:12])
    vals = [y for y in s if y.startswith('0x')]
    assert vals == [f'0x{b[i] << 8 | b[i + 1]:04X} / {b[i] << 8 | b[i + 1]}' for q, b in want if b[1] == 3 for i in range(3, len(b), 2)], vals
    assert c.count('CRC correct') == len(talk) and not e, (c, e)
    assert not [y for y in s if 'should be' in y or 'too' in y] and vals[:8] == [f'0x{D[i] << 8 | D[i + 1]:04X} / {D[i] << 8 | D[i + 1]}'
                                                                             for i in range(0, 16, 2)], (s, e)
    return len(talk)
