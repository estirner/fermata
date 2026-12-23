"""TI TCA6408A input and output expander over I2C (SCPS192; UM10204, standard mode, 100 kHz): the host, at 88 kHz. The bench is the expander."""
import peers

MS, SPAN_US, firmware = 17, 300, ('differ', 'i2c_nacks')
FASTEST = {'uio4': 100e3}
JUDGE = {'x': ({'SCL': 'uio4', 'SDA': 'uio3'}, 'i2c:scl=SCL:sda=SDA,tca6408a|tca6408a')}


def peers_(b, D):
    r = {0: 0, 1: 0xff, 2: 0, 3: 0xff}
    st = dict(p=0)

    def put(n, v):
        if n:
            r[st['p']] = v
        else:
            st['p'] = v
        return True

    def get(n):
        return (r[1] & ~r[3] | r[3]) ^ r[2] if st['p'] == 0 else r[st['p']]
    return [peers.I2cDevice(b, lambda a: a >> 1 == 0x20, put, get).run()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    want = ['Polarity inversion register', 'Polarity inverted: 00', 'Configuration register', 'Configuration: 00']
    for v in D:
        want += ['Output port', f'Outputs set: {v:02X}', 'Input port', f'State of inputs: {v:02X}']
    assert len(x) >= len(want), len(x)
    for i, y in enumerate(x):
        assert y == want[i % len(want)], (i, y)
    assert res['fw'] == dict(differ=0, i2c_nacks=0), res['fw']
    return len(x) // 2
