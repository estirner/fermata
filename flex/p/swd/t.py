"""Serial Wire Debug (ARM IHI 0031, ADIv5), the probe. The bench is a target: a debug port and a memory access port."""
import peers

MS, SPAN_US = 3, 30
JUDGE = {'swd': ({'CLK': 'uo0', 'DIO': 'uio0'}, 'swd:swclk=CLK:swdio=DIO')}
firmware = ('dpidr', 'got', 'rounds', 'faults')


def peers_(b, D):
    b.t = peers.SwdTarget(b, 'uo0', 'uio0', dpidr=int.from_bytes(D[4:8], 'little') | 1)
    return [b.t.run()]


def check(text, D, res):
    v, idr = int.from_bytes(D[:4], 'little'), int.from_bytes(D[4:8], 'little') | 1
    x = [y.split(': ', 1)[1] for y in text['swd']]
    n = min(x.count('JTAG->SWD'), x.count('RDBUFF'))
    assert n >= 2 and x.count('ACK') == 0, x[:20]
    assert not [y for y in x if y in ('FAULT', 'WAIT', 'NOREPLY', 'ERROR')], 'a bad acknowledge'
    data = [y for y in x if y.startswith('0x')]
    want = [idr, 0x50000000, 0, 0x23000052, 0x20000000, v, 0x20000000, None, v]
    for i in range(0, len(data) - 8, 9):
        for got, w in zip(data[i:i + 9], want):
            assert w is None or int(got, 16) == w, (data[i:i + 9], want)
    assert res['fw']['dpidr'] == idr and res['fw']['got'] == v and res['fw']['faults'] == 0, res['fw']
    return x.count('OK')
