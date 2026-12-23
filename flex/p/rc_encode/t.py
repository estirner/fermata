"""PT2262 remote control encoder (Princeton Technology datasheet), at the 76 kHz oscillator of its infrared circuit: the encoder.

A digit is two pulses of 1:3 or 3:1 over 32 oscillator periods each; a word is twelve digits and a sync pulse 1:31.
"""
MS, SPAN_US, STEP_NS = 100, 9000, 1000
JUDGE = {'rc': ({'D': 'uo0'}, 'rc_encode:data=D|rc_encode=bits')}


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['rc']]
    words = [w.split() for w in ' '.join(x).split('Sync')]
    words = [w for w in words if len(w) == 12]
    assert 'U' not in x and len(words) == x.count('Sync') >= 7, (len(words), x.count('Sync'))
    want = f"{int.from_bytes(D, 'big'):0128b}".ljust(133, '0')
    for i, w in enumerate(words):
        v = 0
        for d in w:
            v = v * 3 + '01f'.index(d)
        assert f'{v:019b}' == want[19 * (i % 7):][:19], (i, w)
    return len(words)
