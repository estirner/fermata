"""The instrumentation trace of ARM Cortex-M processors (ITM and DWT packets, ARMv7-M Architecture Reference Manual, appendix D4; SWO as a
UART at 2 Mbit/s): the processor.
"""
MS, SPAN_US, STEP_NS = 4, 300, 20
JUDGE = {'x': ({'T': 'uo0'}, 'uart:rx=T:baudrate=2000000,arm_itm|arm_itm')}


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    n = sum(y.startswith('1: 0x') for y in x) // 4
    w = [f"1: 0x{int.from_bytes(D[i:i + 4], 'little'):08x}" for i in range(0, 16, 4)]
    say = []
    for i in range(n):                                  # the decoder has no name for a synchronisation packet; text waits for a pause
        say += ['Unhandled sync: 00'] * 5 + ['Unhandled sync: 00 00 00 00 00 80'] + (['0: "Fermata"'] if i else []) + w[:2] + \
            (['Thread'] if i else []) + ['Enter: SysTick', f'Timestamp: {669 * i + 666} (exact)'] + w[2:] + \
            ['SysTick', 'Exit: SysTick', 'Resume: Thread', 'PC: 0x08001234', '2: 0xbeef', f'Timestamp: {669 * i + 669} (exact)']
    assert n >= 6 and x[:len(say)] == say, next((p for p in zip(x, say) if p[0] != p[1]), (len(x), len(say)))
    return n
