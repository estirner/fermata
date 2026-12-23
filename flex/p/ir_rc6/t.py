"""Philips RC-6 infrared remote control, mode 0 (36 kHz carrier, bits of 889 us, a frame every 107 ms): the remote. The bench is the
receiver module, which gives the decoder the light without its carrier. The chip runs at 16 MHz here: eight frames take 0.85 s.
"""
import peers

MHZ, MS, SPAN_US, STEP_NS, LIMIT_MS, PAUSE_FACTOR, HOLD_US = 16, 900, 20000, 2000, 1900, 1, (500, 30000)
JUDGE = {'x': ({'IR': 'ui3'}, 'ir_rc6:ir=IR|ir_rc6=sync:startbit:field:togglebit:address:command')}


def peers_(b, D):
    r = b.result['ir'] = peers.IrReceiver(b, khz=36)
    b.result['t0'] = 6000                               # the module's output rests high by then
    return [r.run()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    assert res['ir'].bursts and not res['ir'].off, res['ir'].off[:5]
    for i in range(len(x) - 8, -1, -1):                 # the decoder says these twice when the first address bit is a 0 like the toggle bit
        if x[i] == 'Synchronisation' and x[i:i + 4] == x[i + 4:i + 8]:
            del x[i:i + 4]
    n = len(x) // 6
    assert n >= 8, x
    for k in range(n):
        i = 2 * k % 16
        want = ['Synchronisation', 'Startbit', 'Field: 0', f'Toggle: {1 - k % 2}', f'Address: {D[i]:02X}', f'Data: {D[i + 1]:02X}']
        assert x[6 * k:6 * k + 6] == want, (k, x[6 * k:6 * k + 6], want)
    return n
