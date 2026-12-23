"""The bus of a Z80 processor (Zilog UM0080; a Z84C00 may run at any clock up to 6 MHz): the processor, at 500 kHz (at
1 MHz this firmware did not keep the exact number of clocks an instruction takes). It runs a program from the bench's memory that
pushes and pops every register. The chip has no pins for the address: two 74HC574 registers outside it hold that, the bench models
them, and the judge sees data and control only.
"""
import bisect

import bench as B

MS, SPAN_US, STEP_NS, firmware = 1.8, 16, 200, ('unknown',)
W = {**{f'D{i}': f'uio{i}' for i in range(8)}, 'M1': 'uo0', 'RD': 'uo1', 'WR': 'uo2', 'MR': 'uo3'}
S = 'z80:' + ':'.join(f'd{i}=D{i}' for i in range(8)) + ':m1=M1:rd=RD:wr=WR:mreq=MR|z80='
JUDGE = {'i': (W, S + 'instr'), 'o': (W, S + 'wop:rop'), 'w': (W, S + 'warn')}
PROGRAM = bytes.fromhex('310080 f5c5d5e5 08d9 f5c5d5e5 e1d1c1f1 08d9 e1d1c1f1 c30000')
NAMES = ['LD SP,8000h'] + ['PUSH ' + r for r in ('AF', 'BC', 'DE', 'HL')] + ["EX AF,AF'", 'EXX'] + \
    ['PUSH ' + r for r in ('AF', 'BC', 'DE', 'HL')] + ['POP ' + r for r in ('HL', 'DE', 'BC', 'AF')] + ["EX AF,AF'", 'EXX'] + \
    ['POP ' + r for r in ('HL', 'DE', 'BC', 'AF')] + ['JP 0000h']
STATES = [10] + [11] * 4 + [4, 4] + [11] * 4 + [10] * 4 + [4, 4] + [10] * 4 + [10]
FETCH = [0] + list(range(3, 3 + len(NAMES) - 1))


def peers_(b, D):
    mem = b.result['mem'] = bytearray(65536)
    mem[:len(PROGRAM)] = PROGRAM
    fetched = b.result['fetched'] = []

    def memory():
        lo = hi = 0
        pins = ('uo0', 'uo1', 'uo2', 'uo3', 'uo4')
        old = [b.get(p) for p in pins]
        while True:
            yield b.edge(*pins)
            m1, rd, wr, mreq, le = new = [b.get(p) for p in pins]
            if le and not old[4]:
                hi, lo = lo, b.pads >> 8 & 255                      # the two registers in a row
            a = hi << 8 | lo
            if not mreq and not rd and (old[3] or old[1]):
                if not m1:
                    fetched.append(a)
                yield b.wait(9)                                     # 150 ns access time
                for i in range(8):
                    b.drive(f'uio{i}', mem[a] >> i & 1)
            elif (mreq or rd) and not old[3] and not old[1]:
                for i in range(8):
                    b.release(f'uio{i}')
            if wr and not old[2] and (hi or lo):                    # not the pins' first rise after reset
                assert a >= 0x7ff0, hex(a)
                mem[a] = b.pads >> 8 & 255
            old = new
    return [memory()]


def windows(log, res):
    start = [t for t, x in B.edges(log, 'uo4') if x][0]             # the first address: before it the pins are not set up
    m1, fall = B.edges(log, 'uo0'), []
    for t, x in B.edges(log, 'uo3'):
        if not x and t > start and [v for u, v in m1[:bisect.bisect_right(m1, (t - 1, 9))]][-1] == 0:
            fall.append(t)                                          # /MREQ falls in an opcode fetch, half a T state after T1 begins
    res['states'] = [(b - a) / 120 for a, b in zip(fall, fall[1:])]
    return [(start, None)]


def check(text, D, res):
    i, o = ([y.split(': ', 1)[1] for y in text[k]] for k in 'io')
    n = len(i) // len(NAMES)
    w = [D[2 * k:2 * k + 2].hex().upper() for k in range(8)]
    assert n >= 3 and not text['w'], (len(i), text['w'][:3])
    for k, y in enumerate(i):
        assert y == NAMES[k % len(NAMES)], (k, y, NAMES[k % len(NAMES)])
    want = w + w[7:3:-1] + w[3::-1]
    for k, y in enumerate(o):
        assert y == want[k % 16], (k, y, want[k % 16])
    assert res['fetched'][:len(FETCH) * n] == FETCH * n and res['fw']['unknown'] == 0, res['fetched'][:24]
    assert bytes(res['mem'][0x7ff0:0x8000]) == stack(D), res['mem'][0x7ff0:0x8000].hex()
    late = [(k, s) for k, s in enumerate(res['states']) if abs(s - STATES[k % len(STATES)]) > 0.04]
    assert len(late) <= res['halts'], late[:8]                      # T states an instruction; a pause makes one longer
    return len(i)


def stack(D):
    """What sixteen pushed bytes leave below 0x8000: the last word pushed is the lowest, low byte first."""
    return b''.join(bytes((D[2 * k + 1], D[2 * k])) for k in range(7, -1, -1))
