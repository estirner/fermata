"""24LC64 I2C EEPROM (Microchip datasheet; UM10204, standard mode, 100 kHz): the host, at 88 kHz. The bench is the EEPROM, busy for 1 ms after
a page write.
"""
import peers

MS, SPAN_US, firmware = 12, 1500, ('differ', 'rounds', 'i2c_nacks')
FASTEST = {'uio4': 100e3}
JUDGE = {'x': ({'SCL': 'uio4', 'SDA': 'uio3'}, 'i2c:scl=SCL:sda=SDA,eeprom24xx:chip=microchip_24lc64|eeprom24xx=page-write:'
              'seq-random-read:warnings')}


def peers_(b, D):
    mem = b.result['mem'] = {}
    st = dict(busy=0, a=0, buf=[], hi=0)

    def select(a):
        st['read'] = a & 1
        return a >> 1 == 0x50 and b.now >= st['busy']

    def put(n, v):
        if n == 0:
            st['hi'] = v & 0x1f
        elif n == 1:
            st['a'], st['buf'] = st['hi'] << 8 | v, []
        else:
            st['buf'].append(v)
        return True

    def get(n):
        v = mem.get(st['a'], 0xff)
        st['a'] = st['a'] + 1 & 8191
        return v

    def done():
        if st['buf']:
            for i, v in enumerate(st['buf']):
                mem[st['a'] & ~31 | st['a'] + i & 31] = v
            st['buf'], st['busy'] = [], b.now + 60000
    return [peers.I2cDevice(b, select, put, get, done).run()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    d = D.hex(' ').upper()
    polls = x.count('Warning: No reply from slave!')
    y = [v for v in x if 'No reply' not in v]
    want = [f'Page write (addr=0120, 16 bytes): {d}', f'Sequential random read (addr=0120, 16 bytes): {d}']
    assert len(y) >= 4 and polls >= 4, (x[:5], polls)
    for i, v in enumerate(y):
        assert v == want[i % 2], (i, v)
    assert res['fw']['differ'] == 0 and bytes(res['mem'][0x120 + i] for i in range(16)) == D, res['fw']
    return len(y)
