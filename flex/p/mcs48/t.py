"""The program memory bus of Intel's MCS-48 microcontrollers (8039 datasheet, a cycle of 2.5 to 15 us): the processor's side, 6 us a cycle. The
bench is an address latch and a 2716 EPROM.
"""
MS, SPAN_US, STEP_NS, HOLD_US, firmware = 0.7, 2.5, 25, (20, 200), ('reads', 'wrong')
JUDGE = {'x': (dict(ALE='uo0', PSEN='uo1', A8='uo2', A9='uo3', A10='uo4', A11='ui7', **{f'D{i}': f'uio{i}' for i in range(8)}),
               'mcs48:ale=ALE:psen=PSEN:a8=A8:a9=A9:a10=A10:a11=A11:' + ':'.join(f'd{i}=D{i}' for i in range(8)))}


def rom(a):
    return (a ^ a >> 3 ^ 0x5a) & 0xff


def peers_(b, D):
    def memory():
        a = 0
        while True:
            yield b.edge('uo0', 'uo1')
            if b.get('uo0'):
                while b.get('uo0'):
                    a, t = b.pads >> 2 & 7, b.pads >> 8 & 0xff
                    yield b.edge('uo0', *[f'uio{i}' for i in range(8)], *[f'uo{i}' for i in range(2, 5)])
                a = a << 8 | t
            elif not b.get('uo1'):
                yield b.wait(27)                        # 450 ns
                for i in range(8):
                    b.drive(f'uio{i}', rom(a) >> i & 1)
                while not b.get('uo1'):
                    yield b.edge('uo1')
                yield b.wait(5)
                for i in range(8):
                    b.release(f'uio{i}')
    return [memory()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    bits = int.from_bytes(D, 'big') << 4
    a = [bits >> 121 - 11 * i & 0x7ff for i in range(12)]
    f = res['fw']
    want = [f'{v:04X}:{rom(v):02X}' for v in a]
    assert len(x) >= 24 and x == (want * (len(x) // 12 + 1))[:len(x)], (len(x), next((z for z in zip(x, want * 99) if z[0] != z[1]), None))
    assert not f['wrong'] and f['reads'] >= len(x) - 1, f
    return len(x)
