"""HDCP 2.2 on HDMI's DDC bus (Digital Content Protection LLC, "HDCP 2.2 on HDMI", section 2.14; 100 kHz I2C): the display's side
of the message exchange, with no cryptography: the payload stands where the certificate, random numbers and hashes go. sigrok's HDCP
decoder names the messages and its I2C decoder reads the payload. The bench is the source.
"""
import zlib

import peers

MS, SPAN_US, HOLD_US, LIMIT_MS, UNTIL_PEERS, firmware = 80, 2500, (50, 3000), 900, True, ('in_crc', 'messages')
W = {'SCL': 'uio4', 'SDA': 'uio3'}
JUDGE = {'x': (W, 'i2c:scl=SCL:sda=SDA,hdcp|hdcp'), 'i': (W, 'i2c:scl=SCL:sda=SDA|i2c=data-read')}
MSG = {2: 12, 5: 33, 9: 9, 11: 25}                          # what the source sends, and how long
ANS = {2: (3, 534), 5: (7, 33), 9: (10, 33)}                # what the display answers


def message(k):
    return bytes([k]) + bytes(37 * i + 11 * k & 255 for i in range(MSG[k] - 1))


def peers_(b, D):
    h = b.result['host'] = peers.I2cHost(b)
    got = b.result['got'] = []

    def host():
        yield b.wait(6000)
        while b.more or not got:
            ver = yield from h.get(0x3a, 0x50, 1)
            assert ver == b'\4'
            for k in (2, 5, 9, 11):
                yield from h.write(0x3a, bytes([0x60]) + message(k))
                if k in ANS:
                    st = yield from h.get(0x3a, 0x70, 2)
                    n = int.from_bytes(st, 'little') & 0x3ff
                    assert n == ANS[k][1], (k, st)
                    got.append((k, (yield from h.get(0x3a, 0x80, n))))
            st = yield from h.get(0x3a, 0x70, 2)
            assert st == b'\0\0', st
            yield b.wait(6000)
    return [host()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    names = {2: 'AKE_Init', 3: 'AKE_Send_Cert', 5: 'AKE_Stored_km', 7: 'AKE_Send_H_prime', 9: 'LC_Init', 10: 'LC_Send_L_prime',
             11: 'SKE_Send_Eks'}
    want, data = ['HDCP2'], b'\4'
    for k in (2, 5, 9, 11):
        want.append(f'Write_Message, {names[k]}')
        if k in ANS:
            a, n = ANS[k]
            body = (D * 34)[:n - 1] if a != 3 else (D * 34)[:530] + b'\2\0\0'
            want += [f'RxStatus, reauth False, ready False, length {n}', f'Read_Message, {names[a]}']
            data += n.to_bytes(2, 'little') + bytes([a]) + body
    want.append('RxStatus, reauth False, ready False, length 0')
    data += b'\0\0'
    rounds = len(x) // len(want)
    assert rounds >= 1 and x == want * rounds, x[:14]
    read = bytes(int(y.split(': ')[2], 16) for y in text['i'])
    assert read == data * rounds, (len(read), len(data) * rounds)
    sent = b''.join(message(k) for k in (2, 5, 9, 11)) * rounds
    assert res['fw'] == dict(in_crc=zlib.crc32(sent) ^ 0xffffffff, messages=4 * rounds), res['fw']
    return len(x)
