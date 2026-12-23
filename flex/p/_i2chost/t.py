"""The framework's own trial: an I2C host."""
import peers
MS, SPAN_US, firmware = 8, 1500, ('got', 'i2c_nacks')
JUDGE = {'i2c': ({'SCL': 'uio4', 'SDA': 'uio3'}, 'i2c:scl=SCL:sda=SDA')}


def peers_(b, D):
    reg, st = bytearray(16), dict(p=0)

    def put(n, v):
        if n:
            reg[st['p'] & 15] = v
            st['p'] += 1
        else:
            st['p'] = v
        return True

    def get(n):
        st['p'] += 1
        return reg[st['p'] - 1 & 15]
    return [peers.I2cDevice(b, lambda a: a >> 1 == 0x2a, put, get).run()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['i2c']]
    got = bytes(int(y.split(': ')[1], 16) for y in x if y.startswith('Data read'))
    assert len(got) >= 16 and got[:len(got) // 8 * 8] == D[:8] * (len(got) // 8), got.hex()
    assert res['fw']['got'] == int.from_bytes(D[:4], 'little') and not res['fw']['i2c_nacks'], res['fw']
    return x.count('Stop')
