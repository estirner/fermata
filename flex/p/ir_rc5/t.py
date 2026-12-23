"""Philips RC-5 infrared remote control (36 kHz carrier, 14 bits of 1.78 ms, a frame every 114 ms): the remote. The bench is the receiver
module, which gives the decoder the light without its carrier. The chip runs at 16 MHz here: twelve frames take 1.4 s.
"""
import peers

MHZ, MS, SPAN_US, STEP_NS, LIMIT_MS, PAUSE_FACTOR, HOLD_US = 16, 1420, 20000, 2000, 1900, 1, (500, 30000)
JUDGE = {'x': ({'IR': 'ui3'}, 'ir_rc5:ir=IR|ir_rc5=startbit1:startbit2:togglebit-0:togglebit-1:address:command')}


def peers_(b, D):
    r = b.result['ir'] = peers.IrReceiver(b, khz=36)
    b.result['t0'] = 6000                               # the module's output rests high by then
    return [r.run()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    assert res['ir'].bursts and not res['ir'].off, res['ir'].off[:5]
    n = len(x) // 5
    bits = int.from_bytes(D, 'big') << 4
    got = 0
    for k in range(n):
        s = x[5 * k:5 * k + 5]
        i = k % 12
        w = bits >> 121 - 11 * i & 0x7ff
        assert s[:3] == ['Startbit1: 1', 'Startbit2: 1', f'Togglebit: {k % 2}'], (k, s)
        assert s[3].startswith(f'Address: {w >> 6} (') and s[4].startswith(f'Command: {w & 63} ('), (k, s, w >> 6, w & 63)
        got += 1
    assert got >= 12, got
    return got
