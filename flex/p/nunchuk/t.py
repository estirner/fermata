"""Nintendo's Nunchuk (I2C at 100 kHz, address 0x52, six bytes a sample): the controller in the player's hand. The bench is the console, which
starts it with the old sequence, so the samples travel scrambled.
"""
import peers

MS, SPAN_US, UNTIL_PEERS = 9, 500, True
JUDGE = {'x': ({'SCL': 'uio4', 'SDA': 'uio3'}, 'i2c:scl=SCL:sda=SDA,nunchuk|nunchuk=reg-0x00:reg-0x01:reg-0x02:reg-0x03:reg-0x04:reg-0x05:'
               'nunchuk-write:cmd-init:warnings:summary')}


def peers_(b, D):
    h, got = peers.I2cHost(b), b.result.setdefault('got', [])

    def host():
        yield b.wait(60 * 400)
        yield from h.write(0x52, [0x40, 0x00])
        cut = b.result['cut'] = [0]
        while b.more or len(got) < 6 or len(got) % 3:
            yield from h.write(0x52, [0])
            yield b.wait(60 * 200)
            got.append((yield from h.read(0x52, 6)))
            cut.append(b.now + 60 * 50)
            yield b.wait(60 * 300)
        b.result['ok'] = all(x[3] for x in h.log)
    return [host()]


def windows(log, res):                                  # from the second sample on the decoder is one register off, so each has its own
    return list(zip(res['cut'], res['cut'][1:]))


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    wire = [bytes((v ^ 0x17) + 0x17 & 0xff for v in r) for r in res['got']]
    S = D + b'\x80\x83'
    assert res['ok'] and wire == [S[6 * (i % 3):6 * (i % 3) + 6] for i in range(len(wire))], wire[:3]
    assert x[:3] == ['Nunchuk write: 0x40', 'Nunchuk write: 0x00', 'Initialize Nunchuk'], x[:3]
    x, w = x[3:], 0
    for r in res['got']:
        ax, ay, az = (r[2 + i] << 2 | r[5] >> 2 + 2 * i & 3 for i in range(3))
        sums = f"Analog stick: {r[0]}/{r[1]}, accelerometer: {ax}/{ay}/{az}, Z: {'not ' * (r[5] & 1)}pressed, C: {'not ' * (r[5] >> 1 & 1)}pressed"
        want = ['Nunchuk write: 0x00', 'Init sequence was 1 bytes long (2 expected)',       # the register's number, to the decoder
                f'Analog stick X position: 0x{r[0]:02X}', f'Analog stick Y position: 0x{r[1]:02X}',
                f'Accelerometer X value bits[9:2]: 0x{r[2] << 2:03X}', f'Accelerometer Y value bits[9:2]: 0x{r[3] << 2:03X}',
                f'Accelerometer Z value bits[9:2]: 0x{r[4] << 2:03X}', sums]
        assert x[w:w + 8] == want, (x[w:w + 8], want)
        w += 8
    assert w == len(x), x[w:]
    return len(res['got'])
