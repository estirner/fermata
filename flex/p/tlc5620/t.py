"""Texas Instruments TLC5620 quad DAC (datasheet: a clock of up to 1 MHz, 11-bit words, LOAD and LDAC): the controller, at 750 kHz."""
MS, SPAN_US, STEP_NS = 1.5, 50, 50
FASTEST = {'uo0': 1e6}
JUDGE = {'x': ({'C': 'uo0', 'D': 'uo1', 'L': 'uo2', 'A': 'uo3'}, 'tlc5620:clk=C:data=D:load=L:ldac=A|'
              'tlc5620=dac-select:gain:value:invalid-cmd:ldac-fall')}


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    want = []
    for i in range(16):
        want += [f'DAC select: DAC{"ABCD"[i % 4]}', f'Gain: x{1 + (i >> 2 & 1)}', f'DAC value: {D[i]}']
        if i % 4 == 3:
            want.append('Falling edge on LDAC')
    assert len(x) >= 2 * len(want), x
    for i, y in enumerate(x):
        assert y == want[i % len(want)], (i, y, want[i % len(want)])
    return len(x) // len(want) * 4
