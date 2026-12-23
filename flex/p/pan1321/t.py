"""Panasonic PAN1321 Bluetooth module (its AT command set on a UART at 115200 baud): the host. The bench is the module.
"""
import peers

MS, SPAN_US, STEP_NS, firmware = 30, 2500, 400, ('answers', 'refused')
JUDGE = {'x': ({'T': 'uo0', 'R': 'ui3'}, 'uart:rx=R:tx=T:baudrate=115200,pan1321|pan1321=text-verbose:warnings')}
BIT = 60e6 / 115200


def peers_(b, D):
    b.ui('ui3', 1)
    b.result['t0'] = 12000
    u = b.result['u'] = peers.UartIn(b, 'uo0', BIT)

    def module():
        seen = 0
        while True:
            yield b.wait(3000)
            line = bytes(v for _, v in u.got[seen:])
            k = line.find(b'\r\n')
            if k >= 0:
                seen += k + 2
                yield b.wait(6000)
                yield from peers.uart_send(b, 'ui3', b'ROK\r\n' if line[:k] == b'AT+JRES' else b'OK\r\n', BIT)
    return [u.run(), module()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    ok = 'Device acknowledged last command'
    want = ['Triggering a software reset', 'Device initialized correctly', 'Host set the Bluetooth PIN to "2718"', ok,
            'Host set the Bluetooth name to "Fermata"', ok, 'Auto-accept new connections', ok]
    n = (len(x) - len(want)) // 2
    want += ['Sending 16 data bytes: ' + D.hex(' '), ok] * (n + 1)
    f = res['fw']
    assert n >= 4 and x == want[:len(x)], (n, next((z for z in zip(x, want) if z[0] != z[1]), None))
    assert f['refused'] == 0 and f['answers'] >= n + 4, f
    return n
