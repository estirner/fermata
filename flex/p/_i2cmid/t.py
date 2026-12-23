"""The framework's own trial: an I2C device that comes up in the middle of a transfer."""
import peers
MS, SPAN_US, UNTIL_PEERS, SETTLE_US = 14, 1500, True, 1500
JUDGE = {'i2c': ({'SCL': 'uio4', 'SDA': 'uio3'}, 'i2c:scl=SCL:sda=SDA')}


def peers_(b, D):
    m = b.m = peers.I2cHost(b)

    def other(data, stop):
        """A write to a chip that is not on this bench: nobody acknowledges, the host goes on."""
        yield from m.start()
        for x in data:
            yield from m.byte(x)
        if stop:
            yield from m.stop()

    def go():
        yield from other([0x2b << 1, 0x55, 0xaa, 0x0f], True)       # the device comes up in here
        yield b.wait(3000)
        n = 0
        while b.more or n < 2:
            n += 1
            assert (yield from m.get(0x2a, 0, 16)) == D or b.mode == 'wrong'
            yield b.wait(3000)
            yield from other([0x2b << 1, 0x33 + n], False)          # and a repeated START to the device
            assert (yield from m.get(0x2a, 0, 16)) == D or b.mode == 'wrong'
            yield b.wait(3000)
    b.result['m'] = m
    return [go()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['i2c']]
    got = bytes(int(y.split(': ')[1], 16) for y in x if y.startswith('Data read'))
    assert len(got) >= 64 and got == D * (len(got) // 16), got.hex()
    return x.count('Stop')
