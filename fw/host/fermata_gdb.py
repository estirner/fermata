"""gdb commands for Fermata's safepoints and wire breakpoints, through OpenOCD
(docs/blocks/safepoint.md). Each hart is its own OpenOCD target and gdb port
(sim/openocd-fermata.cfg: hart h on port 3333 + h); the commands act on the
hart of the connection, which must be halted (the trigger CSRs are written
in Debug Mode only).

    (gdb) target extended-remote :3333
    (gdb) source fw/host/fermata_gdb.py
    (gdb) wire-break lane0        # halt after lane 0's next matching unit (a USB IN token)
    (gdb) wire-break ev0 ev1      # or any of several inputs: lane0, lane1, ev0-ev5
    (gdb) continue                # the hart runs; the halt is polite (cause 2)
    (gdb) wire-break off
    (gdb) fermata-safe            # MSAFE: firmware mode, safe steps, forced, bound
    (gdb) fermata-safe bound 100  # the bound in 64-clock steps (100: 107 us)
    (gdb) fermata-safe step on    # a step runs to the next safepoint

The inputs are the core's `ext_trig` (docs/blocks/pins.md section 5): lane 0's
and lane 1's `trig` (a unit that matched its pattern and action), then the six
pin-event slots EV0-EV5, which firmware or the debugger configures.
"""
import gdb

INPUTS = {'lane0': 0, 'lane1': 1, **{f'ev{k}': 2 + k for k in range(6)}}
MSAFE = 'csr1984'                   # 0x7c0; sim/openocd-fermata.cfg exposes it


def monitor(cmd):
    return gdb.execute(f'monitor {cmd}', to_string=True)


def reg_read(name):
    out = monitor(f'reg {name}')
    return int(out.split(':')[-1].split()[0], 16)


class WireBreak(gdb.Command):
    """wire-break INPUT... | off: a polite halt on a wire event (Sdtrig tmexttrigger)."""

    def __init__(self):
        super().__init__('wire-break', gdb.COMMAND_BREAKPOINTS)

    def invoke(self, arg, from_tty):
        names = arg.split()
        if not names:
            t = reg_read('tdata1')
            sel = [n for n, b in INPUTS.items() if t >> 28 == 7 and t >> (6 + b) & 1]
            print(f'tdata1 {t:#010x}: ' + (f'wire break on {" ".join(sel)}' + (' (hit)' if t >> 26 & 1 else '')
                                           if sel else 'no wire break'))
            return
        if names == ['off']:
            monitor('reg tdata1 0')
            print('wire break off')
            return
        bad = [n for n in names if n not in INPUTS]
        if bad:
            raise gdb.GdbError(f'unknown input {bad}; inputs: {" ".join(INPUTS)}')
        sel = sum(1 << INPUTS[n] for n in names)
        monitor(f'reg tdata1 {7 << 28 | 1 << 27 | sel << 6 | 1:#x}')    # type 7, dmode, select, action 1
        t = reg_read('tdata1')
        if t >> 28 != 7:
            raise gdb.GdbError(f'tdata1 reads {t:#x}: is the hart halted?')
        print(f'wire break on {" ".join(names)} (tdata1 {t:#010x}); continue to arm it')


class FermataSafe(gdb.Command):
    """fermata-safe [bound N | fw on|off | step on|off]: MSAFE (0x7c0)."""

    def __init__(self):
        super().__init__('fermata-safe', gdb.COMMAND_RUNNING)

    def invoke(self, arg, from_tty):
        a = arg.split()
        m = reg_read(MSAFE)
        if len(a) == 2:
            if a[0] == 'bound':
                m = (m & 0xffff) | (int(a[1], 0) & 0xffff) << 16
            elif a[0] in ('fw', 'step'):
                bit = 1 if a[0] == 'fw' else 2
                m = m | bit if a[1] == 'on' else m & ~bit
            else:
                raise gdb.GdbError('fermata-safe [bound N | fw on|off | step on|off]')
            monitor(f'reg {MSAFE} {m:#x}')
            m = reg_read(MSAFE)
        b = m >> 16
        print(f'MSAFE {m:#010x}: firmware mode {"on" if m & 1 else "off"}, safe steps {"on" if m & 2 else "off"}, '
              f'last halt {"forced" if m & 4 else "polite"}, bound {b} x 64 clocks ({b * 64 / 60:.0f} us at 60 MHz)')


WireBreak()
FermataSafe()
