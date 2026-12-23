"""The trace port of ARM Cortex-M processors (CoreSight TPIU formatter, ARM IHI 0029, on SWO as a UART at 2 Mbit/s): the processor, with two
streams in one line.
"""
MS, SPAN_US, STEP_NS = 2, 70, 20
JUDGE = {s: ({'T': 'uo0'}, f'uart:rx=T:baudrate=2000000,arm_tpiu:stream={s}|arm_tpiu') for s in (1, 2)}


def check(text, D, res):
    n = 0
    for s, d in ((1, D[:8]), (2, D[8:])):
        x = [y.split(': ', 1)[1] for y in text[s]]
        got = [y for y in x if y.startswith('0x')]
        n = len(got) // 8
        assert n >= 6 and got[:8 * n] == [f'0x{v:02x}' for v in d] * n and len(got) - 8 * n < 8, (s, n, got[:9])
        where = [y for y in x if y.startswith('Stream')]
        assert len(where) >= 4 * n - 4 and where[:8] == ['Stream 1', 'Stream 2'] * 4 and len(where) + len(got) == len(x), (s, where[:9])
    return 2 * n
