"""AUD, the branch trace port of Renesas SuperH processors (SH7058 manual, chapter on the Advanced User Debugger): the processor.
"""
MS, SPAN_US, STEP_NS = 1, 6, 10
JUDGE = {'x': ({'CK': 'uo0', 'S': 'uo1', 'D3': 'uio3', 'D2': 'uio2', 'D1': 'uio1', 'D0': 'uio0'},
               'aud:audck=CK:naudsync=S:audata3=D3:audata2=D2:audata1=D1:audata0=D0')}


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    want = [f'0x{int.from_bytes(D[i:i + 4], "big") ^ v:08X}' for i in range(0, 16, 4) for v in (0, 5, 0x75, 0x2475)]
    assert len(x) >= 32 and x == (want * (len(x) // 16 + 1))[:len(x)], [(a, b) for a, b in zip(x, want) if a != b][:4] or x[:4]
    return len(x)
