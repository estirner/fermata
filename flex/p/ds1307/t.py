"""Dallas DS1307 real-time clock (its datasheet; 100 kHz I2C): the clock chip. The bench is the host: it sets the control register and
reads time and RAM.

The clock runs in another hart, so it keeps time while a debugger holds the hart that answers the bus; a host that asks meanwhile
has its clock stretched.
"""
import peers

MS, SPAN_US, UNTIL_PEERS, firmware = 10, 1500, True, ()
JUDGE = {'x': ({'SCL': 'uio4', 'SDA': 'uio3'}, 'i2c:scl=SCL:sda=SDA,ds1307|ds1307')}


def peers_(b, D):
    h = b.result['host'] = peers.I2cHost(b)

    def host():
        yield b.wait(6000)
        yield from h.write(0x68, [7, 0x10])                 # square wave on, 1 Hz
        n = 0
        while b.more or n < 3:
            yield from h.get(0x68, 0, 24)
            yield b.wait(3000)
            n += 1
    return [host()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    got = [int(y[6:], 16) for y in x if y.startswith('SRAM: ')]
    when = [y for y in x if y.startswith('Read date/time: ')]
    reads = [r for r in res['host'].log if r[1] == 'r']
    assert all(r[3] for r in res['host'].log) and len(reads) == len(when) >= 3, (len(reads), len(when))
    assert bytes(got) == D * len(reads) and all(r[2][8:] == D and r[2][7] == 0x10 for r in reads), bytes(got).hex()
    assert when[0].endswith('Wednesday, 23.12.2026 10:22:59') and when[-1].endswith('Wednesday, 23.12.2026 10:23:00'), when
    assert not [y for y in x if 'Ignoring' in y] and x.count('Square wave output: enabled') == len(reads) + 1
    return len(reads)
