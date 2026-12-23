"""S/PDIF digital audio (IEC 60958-3, consumer; 48 kHz stereo, 6.144 million symbols a second): the source. The chip runs at 49.152 MHz here,
an audio crystal's frequency, so that every symbol is exactly eight clocks long. The stream has no pause of its own: a halt waits for the
end of a block (192 frames, 4 ms), and the line is still until the resume.
"""
import bench

MHZ, MS, SPAN_US, STEP_NS, PAUSE_FACTOR, LIMIT_MS, HOLD_US = 49.152, 13, 3500, 10, 1, 120, (100, 800)
JUDGE = {'x': ({'S': 'uo0'}, 'spdif:data=S|spdif=bitrate:preamble:samples:validity:subcode:chan_stat:parity')}
STATUS = (0x0202000004).to_bytes(24, 'little')


def windows(log, res):
    """Each stretch without a pause on its own: a receiver, and the decoder, must find the clock again after one."""
    e, out = [t for t, _ in bench.edges(log, 'uo0')][1:], []
    res['widths'] = {y - x for w, x, y in zip(e, e[1:], e[2:]) if x - w < 200 and y - x < 200}      # the first after a pause may be a clock short
    first = e[0]
    for x, y in zip(e, e[1:] + [e[-1] + 1000]):
        if y - x > 200:
            out.append((first - 1, x + 20))                 # the decoder counts its first pulse from the window's start
            first = y
    return out


def check(text, D, res):
    assert res['widths'] == {8, 16, 24}, res['widths']
    v = [int.from_bytes(D[i:i + 2], 'big') for i in range(0, 16, 2)]
    runs = []
    for y in (z.split(': ', 1)[1] for z in text['x']):
        runs.append([]) if y.startswith('Signal Bitrate') else runs[-1].append(y)
    n = 0
    for r in runs:
        k = 1                                           # the first half frame goes into finding the clock
        for i in range(0, len(r) - 5, 6):
            f, ch = divmod(k, 2)
            s, c = v[f % 4 * 2 + ch], STATUS[f % 192 >> 3] >> f % 8 & 1
            want = [f"Preamble {'W' if ch else 'M' if f % 192 else 'B'}", f'Audio 0x{s << 8:x}', 'V', 'S: 0', f'C: {c}',
                    f'P: {(bin(s).count("1") + c) & 1}']
            assert r[i:i + 6] == want, (k, r[i:i + 6], want)
            k += 1
        n += k // 384
        # every stretch but the last ends with a whole block; its very last bit shows only if the resting line makes the closing edge
        assert k % 384 in (0, 383) or r is runs[-1], k
    assert n >= 3, n
    return n
