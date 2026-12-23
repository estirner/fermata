"""JTAG with the two TAPs of an STM32F1 (ST's manual RM0008, chapter 31; ARM Debug Interface 5): the debugger. The bench is the chip, its
debug port and its memory.
"""
import peers

MS, SPAN_US, STEP_NS, firmware = 7, 14, 10, ('idcode', 'differ', 'rounds', 'bad_ack')
JUDGE = {'x': ({'TDI': 'uo2', 'TDO': 'ui3', 'TCK': 'uo0', 'TMS': 'uo1'}, 'jtag:tdi=TDI:tdo=TDO:tck=TCK:tms=TMS,jtag_stm32|'
               'jtag_stm32=commands:warnings')}
DP, AP = 0x1f << 4 | 10, 0x1f << 4 | 11


def peers_(b, D):
    s = b.result['chip'] = dict(res=0, ctrl=0, tar=0, csw=0, mem={}, errors=[])

    def capture(ir, v):
        return s['res'] << 3 | 2                            # OK; the boundary scan TAP's bypass bit, on top, captures 0

    def update(ir, v):
        v &= (1 << 35) - 1
        data, a, rnw = v >> 3, v >> 1 & 3, v & 1
        if ir == DP:
            if a == 1:
                if rnw:
                    s['res'] = s['ctrl'] | (s['ctrl'] & 0x50000000) << 1
                else:
                    s['ctrl'] = data
            elif a == 0:
                s['errors'].append('reserved')
        else:
            if not s['ctrl'] & 0x50000000:
                s['errors'].append('not powered')
            if a == 0:
                s['csw'] = data
            elif a == 1:
                s['tar'] = data
            elif a == 3:
                if rnw:
                    s['res'] = s['mem'].get(s['tar'], 0)
                else:
                    s['mem'][s['tar']] = data
                s['tar'] += 4
    t = peers.Tap(b, tck='uo0', tms='uo1', tdi='uo2', tdo='ui3', idcode=0x3ba00477, irlen=9, idcode_ir=0x1f << 4 | 14,
                  user=(DP, AP), capture=capture, update=update)
    t.regs = {DP: [0, 36], AP: [0, 36], 0x1f << 4 | 14: [0x3ba00477, 33]}
    t.capture = lambda ir, v: 0x3ba00477 if ir & 15 == 14 else capture(ir, v)
    t.update = lambda ir, v: None if ir & 15 == 14 else update(ir, v)
    return [t.run()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    w = [int.from_bytes(D[i:i + 4], 'little') for i in range(0, 16, 4)]
    assert not [y for y in x if 'WARNING' in y or 'UNKNOWN' in y or 'Reserved' in y or 'WAIT' in y], x[:8]
    ids = [y for y in x if y.startswith('IDCODE: ')]
    assert ids and set(ids) == {'IDCODE: 0x3ba00477 (ARM Ltd.: JTAG-DP/JTAG-DP)'}, ids[:2]
    n = res['fw']['rounds']
    wrote = [y for y in x if y.startswith('New transaction: ') and y.endswith('A: 11, RnW: Write request')]
    assert n >= 2 and wrote[:4 * n] == [f'New transaction: DATA: {v:#x}, A: 11, RnW: Write request' for v in w] * n, (n, wrote[:4])
    got = [y for y in x if y.startswith('Previous')]
    for v in w:
        assert got.count(f'Previous transaction result: DATA: {v:#x}, ACK: OK/FAULT') >= n, hex(v)
    assert res['fw'] == dict(idcode=0x3ba00477, differ=0, rounds=n, bad_ack=0) and not res['chip']['errors'], (res['fw'], res['chip'])
    return len(wrote) + len(got)
