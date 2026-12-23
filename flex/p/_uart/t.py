"""UART, the framework's own trial."""
MS, SPAN_US = 3, 80
JUDGE = {'uart': ({'TX': 'uo0'}, 'uart:rx=TX:baudrate=115200')}


def check(text, D, res):
    got = bytes(int(x.split(': ')[1], 16) for x in text['uart'] if x.startswith('uart-1: ') and len(x.split(': ')[1]) == 2)
    assert not [x for x in text['uart'] if 'error' in x.lower()], 'framing'
    assert len(got) >= 8 and got == (D[:8] * (len(got) // 8 + 1))[:len(got)], got.hex()
    return len(got)
