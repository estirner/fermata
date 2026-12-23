"""NXP PCA9571 output expander over I2C (its datasheet; UM10204, standard mode, 100 kHz): the host, at 88 kHz. The bench is the expander."""
import peers

MS, SPAN_US, firmware = 9, 180, ('differ', 'i2c_nacks')
FASTEST = {'uio4': 100e3}
JUDGE = {'x': ({'SCL': 'uio4', 'SDA': 'uio3'}, 'i2c:scl=SCL:sda=SDA,pca9571|pca9571')}


def peers_(b, D):
    st = b.result['chip'] = dict(out=0xff, seen=[])

    def put(n, v):
        st['out'] = v
        st['seen'].append(v)
        return True
    return [peers.I2cDevice(b, lambda a: a >> 1 == 0x25, put, lambda n: st['out']).run()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    assert len(x) >= 32 and not [y for y in x if 'Warning' in y], x[:6]
    for i, y in enumerate(x):
        assert y == f"Outputs {'read' if i % 2 else 'set'}: {D[i // 2 % 16]:02X}", (i, y)
    assert bytes(res['chip']['seen'][:16]) == D and res['fw'] == dict(differ=0, i2c_nacks=0), res['fw']
    return len(x)
