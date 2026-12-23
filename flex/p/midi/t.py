"""MIDI 1.0 (31250 baud): a keyboard that sends notes, controls, the timing clock and a system exclusive message."""
MS, SPAN_US, STEP_NS, HOLD_US, LIMIT_MS = 48, 3000, 1000, (300, 3000), 400
JUDGE = {'x': ({'T': 'uo0'}, 'uart:rx=T:baudrate=31250,midi|midi')}


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    sysex = "system exclusive: for 'Non-Commercial' with payload " + ' '.join(f'0x{v:02x}' for b in D for v in (b >> 4, b & 15))
    n = sum(y.strip() == sysex for y in x)
    k = len(x) // 19
    assert n >= 2 and n in (k, k + 1), (n, len(x), [y for y in x if 'exclusive' in y][:1])
    assert not [y for y in x if 'UNHANDLED' in y or 'truncated' in y or 'Unknown' in y], x[:20]
    notes = [y for y in x if 'note on' in y]
    want = [f'note = {D[i] & 0x7f} ' for i in range(8)], [f'velocity = {D[i + 8] >> 1 | 1})' for i in range(8)]
    assert len(notes) >= 8 * n and all(y.startswith('Channel 3: ') and want[0][i % 8] in y and y.endswith(want[1][i % 8])
                                       for i, y in enumerate(notes)), notes[:8]
    assert sum('timing clock' in y for y in x) in (len(notes), len(notes) + 1), len(notes)
    assert f'to instrument {(D[0] & 0x7f) + 1} ' in x[0], x[0]
    return len(x)
