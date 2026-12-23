"""EJTAG, the debug port of MIPS processors (MIPS EJTAG specification 2.6; the clock runs at 0.7 to 1.2 MHz): the probe, which feeds a
stopped processor its instructions. The bench is the processor: it executes what it is given.
"""
import peers

MS, SPAN_US, STEP_NS, PAUSE_FACTOR, LIMIT_MS, firmware = 25, 40, 50, 1.3, 120, ('idcode', 'impcode', 'differ', 'rounds', 'lost')
JUDGE = {'x': ({'TDI': 'uo2', 'TDO': 'ui3', 'TCK': 'uo0', 'TMS': 'uo1'}, 'jtag:tdi=TDI:tdo=TDO:tck=TCK:tms=TMS,jtag_ejtag|'
               'jtag_ejtag=pracc:reset')}
ID, IMP = 0x00000001, 0x60414000
PRNW, PRACC, PROBEN, BRK, DM = 1 << 19, 1 << 18, 1 << 15, 1 << 12, 1 << 3


def cpu(ram):
    """A MIPS that knows lui, lw, sw and beq; it yields the accesses that go to the probe."""
    r, pc, npc = [0] * 32, 0xff200200, 0xff200204

    def mem(a, v=None):
        if a >> 20 == 0xff2:
            return (yield (a, v))
        if v is not None:
            ram[a] = v
        return ram.get(a, 0)
    while True:
        i = yield (pc, None)
        op, rs, rt, imm = i >> 26, i >> 21 & 31, i >> 16 & 31, i & 0xffff
        simm, nxt = imm - (imm >> 15 << 16), npc + 4
        if op == 15:
            r[rt] = imm << 16
        elif op == 35:
            r[rt] = yield from mem(r[rs] + simm)
        elif op == 43:
            yield from mem(r[rs] + simm, r[rt])
        elif op == 4:
            nxt = npc + simm * 4 if r[rs] == r[rt] else nxt
        else:
            assert i == 0, f'{pc:x}: {i:08x}'
        r[0] = 0
        pc, npc = npc, nxt


def peers_(b, D):
    ram = b.result['ram'] = {}
    s = dict(cpu=None, at=None, data=0, on=False)

    def capture(ir, v):
        if ir == 10:
            a = s['at']
            return PROBEN * s['on'] | DM * s['on'] | (PRACC | (PRNW if a[1] is not None else 0) if a else 0)
        return {3: IMP, 8: s['at'][0] if s['at'] else 0, 9: s['at'][1] or 0 if s['at'] else 0}[ir]

    def update(ir, v):
        if ir == 9:
            s['data'] = v
        elif ir == 10:
            if v & BRK and not s['on']:
                s.update(on=True, cpu=cpu(ram))
                s['at'] = next(s['cpu'])
            elif s['at'] and not v & PRACC:
                s['at'] = s['cpu'].send(s['data'] if s['at'][1] is None else None)
    t = peers.Tap(b, tck='uo0', tms='uo1', tdi='uo2', tdo='ui3', idcode=ID, irlen=5, idcode_ir=1, user=(3, 8, 9, 10), capture=capture,
                  update=update)
    return [t.run()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    w = [int.from_bytes(D[i:i + 4], 'little') for i in range(0, 16, 4)]
    say, a = [], 0x200

    def fetch(v):
        nonlocal a
        say.append(f'PrAcc: Load/Fetch, A: 0x{0xff200000 + a:08X}, D: 0x{v:08X}')
        a += 4
    fetch(0x3c0fff20)
    fetch(0x3c0ea000)
    for i in range(4):
        fetch(0x8de80000 | 4 * i)
        say.append(f'PrAcc: Load/Fetch, A: 0x{0xff200000 + 4 * i:08X}, D: 0x{w[i]:08X}')
        fetch(0xadc80000 | 4 * i)
    for i in range(4):
        fetch(0x8dc80000 | 4 * i)
        fetch(0xade80000 | 16 + 4 * i)
        say.append(f'PrAcc: Store, A: 0x{0xff200010 + 4 * i:08X}, D: 0x{w[i]:08X}')
    fetch(0x1000ffed)
    fetch(0)
    n, f = len(x) // len(say), res['fw']
    assert n >= 3 and x == (say * (n + 1))[:len(x)], (n, next((z for z in zip(x, say * (n + 1)) if z[0] != z[1]), None))
    assert f == dict(idcode=ID, impcode=IMP, differ=0, rounds=f['rounds'], lost=0) and f['rounds'] >= 3, f
    assert [res['ram'][0xa0000000 + 4 * i] for i in range(4)] == w, res['ram']
    return len(x)
