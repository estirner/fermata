"""The instruction trace of ARM Cortex-M processors (ETMv3.4, ARM IHI 0014, in the CoreSight formatter's frames, on SWO as a UART at
2 Mbit/s): the processor.
"""
MS, SPAN_US, STEP_NS = 3, 250, 20
JUDGE = {'x': ({'T': 'uo0'}, 'uart:rx=T:baudrate=2000000,arm_tpiu:stream=2,arm_etmv3|arm_etmv3=trace:branch:exception:execution:pc')}


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    say, pc = ['Synchronization', 'I-Sync: Tracing enabled, PC 0x08000100, thumb state'], 0x08000100

    def run(e, n=0):
        for i in range(e + n):
            say.append(f'PC 0x{pc + 2 * i:08x}')
        say.append(f'{e} instructions executed' + (f', {n} skipped due to condition codes' if n else ''))
    for i in range(8):
        run(i + 1)
        pc = 0x08000000 | int.from_bytes(D[2 * i:2 * i + 2], 'big') << 1
        say.append(f'Branch to 0x{pc:08x}')
    run(3, 1)
    pc = 0x08000040
    say.append(f'Branch to 0x{pc:08x}, exception SysTick')
    run(5)
    say.append('Exception exit')
    n = sum(y == 'Synchronization' for y in x)
    x = [y for y in x if not y.startswith('Unhandled ignore')]
    assert n >= 6 and x[:(n - 1) * len(say)] == say * (n - 1), next((p for p in zip(x, say * n) if p[0] != p[1]), (len(x), n * len(say)))
    return n - 1
