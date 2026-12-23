"""The framework's own trial: an I2C device."""
import peers
MS, SPAN_US, UNTIL_PEERS = 12, 1500, True
JUDGE = {'i2c': ({'SCL': 'uio4', 'SDA': 'uio3'}, 'i2c:scl=SCL:sda=SDA')}


def peers_(b, D):
    m = b.m = peers.I2cHost(b)

    def go():
        yield b.wait(60000)
        n = 0
        while b.more or n < 2:
            n += 1
            assert (yield from m.get(0x2a, 0, 16)) == D or b.mode == 'wrong'
            yield b.wait(3000)
            yield from m.write(0x2b, [1])
            yield b.wait(3000)
    b.result['m'] = m
    return [go()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['i2c']]
    got = bytes(int(y.split(': ')[1], 16) for y in x if y.startswith('Data read'))
    assert len(got) >= 32 and got == D * (len(got) // 16), got.hex()
    return x.count('Stop')
