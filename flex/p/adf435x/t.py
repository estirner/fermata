"""Analog Devices ADF4351 synthesizer (its datasheet: 32-bit registers, a clock of up to 20 MHz): the controller, at 10 MHz. The bench is the
synthesizer, which works out its frequency and says when it has locked.
"""
import peers

MS, SPAN_US, STEP_NS, firmware = 1.5, 60, 10, ('locks', 'unlocked')
FASTEST = {'uio5': 20e6}
JUDGE = {'x': ({'C': 'uio5', 'D': 'uo3', 'L': 'uio6'}, 'spi:clk=C:mosi=D:cs=L,adf435x|adf435x')}


def hops(D):
    for i in range(0, 16, 4):
        w = int.from_bytes(D[i:i + 4], 'big')
        yield dict(int=220 + (w >> 27), frac=w >> 12 & 0xfff, phase=w & 0xfff, div=w >> 25 & 3, power=w >> 24 & 1)


def peers_(b, D):
    regs, tuned = {}, b.result.setdefault('tuned', [])

    def done(got):
        v = int.from_bytes(bytes(got), 'big')
        regs[v & 7] = v
        if v & 7 == 0 and len(regs) == 6:
            n, frac, mod = v >> 15 & 0xffff, v >> 3 & 0xfff, regs[1] >> 3 & 0xfff
            vco = 10.0 / (regs[2] >> 14 & 0x3ff) * (n + frac / mod)
            ok = 2200 <= vco <= 4400 and frac < mod and regs[2] >> 26 & 7 == 6
            tuned.append((vco / (1 << (regs[4] >> 20 & 7)), ok))
            b.spawn(lock(ok))

    def lock(ok):
        b.ui('ui4', 0)
        yield b.wait(40 * 60)
        b.ui('ui4', int(ok))
    return [peers.SpiDevice(b, lambda got: 0, mosi='uo3', sck='uio5', cs='uio6', miso='ui7', done=done).run()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    want = []
    for h in hops(D):
        want += ['Register: 4', f"Output Power: {('-4dBm', '-1dBm')[h['power']]}", 'Output Enable: Enabled', 'AUX Output Power: -4dBm',
                 'AUX Output Select: Divided Output', 'AUX Output Enable: Disabled', 'MTLD: Disabled', 'VCO Power-Down: VCO Powered Up',
                 'Band Select Clock Divider: 80', f"RF Divider Select: ÷{1 << h['div']}", 'Feedback Select: Fundamental',
                 'Register: 1', 'MOD: 4095', f"Phase: {h['phase']}", 'Prescalar: 8/9', 'Phase Adjust: Off',
                 'Register: 0', f"FRAC: {h['frac']}", f"INT: {h['int']}"]
    k = x.index('Register: 4')
    head = x[:k]
    assert head[:2] == ['Register: 5', 'LD Pin Mode: Digital Lock Detect'] and 'MUXOUT: Digital Lock Detect' in head and \
        'R Counter: 1' in head and 'PD Polarity: Positive' in head, head
    x = x[k:]
    assert len(x) >= 2 * len(want), len(x)
    for i, y in enumerate(x):
        assert y == want[i % len(want)], (i, y, want[i % len(want)])
    f = [10 * (h['int'] + h['frac'] / 4095) / (1 << h['div']) for h in hops(D)]
    t = res['tuned']
    assert all(ok and abs(v - f[i % 4]) < 1e-6 for i, (v, ok) in enumerate(t)), t[:4]
    assert res['fw']['unlocked'] == 0 and res['fw']['locks'] >= len(t) - 1, (res['fw'], len(t))
    return len(t)
