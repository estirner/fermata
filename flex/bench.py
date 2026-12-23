"""The bench: the chip's pads, peers written as Python generators, a debugger, and sigrok as the judge.

A peer is a generator over a Bench `b`. It yields what it waits for and is
resumed with the pads:

    yield b.edge('uo2')              any change of the pin (or pins)
    yield b.edge('uo2', t=600)       the same, or 600 clocks at the latest
    yield b.wait(60)                 60 clocks

and in between it reads pins (b.get), drives inputs (b.ui), drives or pulls
the bidirectional pins (b.drive, b.release). One clock is 16.667 ns.
"""
import ctypes
import os
import re
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
BIT = {**{f'uo{i}': i for i in range(8)}, **{f'uio{i}': 8 + i for i in range(8)}, **{f'ui{i}': 16 + i for i in range(8)},
       **{f'req{i}': 24 + i for i in range(4)}, **{f'halted{i}': 28 + i for i in range(4)}}
US = 60
MHZ = 60                                        # the chip's clock; run.py sets it from a test's MHZ


def lib():
    L = ctypes.CDLL(os.path.join(HERE, 'build', 'libfermata.so'))
    u64, u32, p, i = ctypes.c_uint64, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_int
    for n, res, args in (('sim_new', p, []), ('sim_free', None, [p]), ('sim_mem', None, [p, i, i, u32]),
                         ('sim_peek', u32, [p, i]), ('sim_run', u64, [p, u64, u32, i]), ('sim_pads', u32, [p]),
                         ('sim_cycle', u64, [p]), ('sim_clashes', u64, [p]), ('sim_ui', None, [p, i]),
                         ('sim_uio', None, [p, i, i, i]), ('sim_jtag', None, [p, ctypes.c_char_p, i]),
                         ('sim_jtag_busy', i, [p]), ('sim_jtag_take', i, [p, ctypes.c_char_p, i]), ('sim_log_len', u64, [p]),
                         ('sim_log_t', ctypes.POINTER(u64), [p]), ('sim_log_v', ctypes.POINTER(u32), [p])):
        f = getattr(L, n)
        f.restype, f.argtypes = res, args
    return L


class Bench:
    def __init__(self, fw):
        self.L = lib()
        self.s = self.L.sim_new()
        for which, name in enumerate(('imem_even', 'imem_odd', 'dmem')):
            with open(os.path.join(fw, name + '.hex')) as f:
                for w, x in enumerate(f):
                    self.L.sim_mem(self.s, which, w, int(x, 16))
        self.now = self.L.sim_cycle(self.s)
        self.pads = self.L.sim_pads(self.s)
        self._ui, self._oe, self._val, self._pull = 0, 0, 0, 0xff
        self.tasks = []                             # [generator, deadline or None, watch mask, waits for JTAG]
        self.fw = fw

    def close(self):
        self.L.sim_free(self.s)
        self.s = None

    # ---- what a peer yields
    def edge(self, *pins, t=None):
        return (None if t is None else self.now + round(t), sum(1 << BIT[p] for p in set(pins)), False)

    def wait(self, clocks):
        return (self.now + max(1, round(clocks)), 0, False)

    def at(self, t):
        return (max(self.now + 1, round(t)), 0, False)

    # ---- pins
    def get(self, pin):
        return self.pads >> BIT[pin] & 1

    def ui(self, pin, v):
        k = int(pin[2:])
        assert 3 <= k <= 7, 'ui[0-2] are JTAG'
        self._ui = self._ui & ~(1 << k) | (v & 1) << k
        self.L.sim_ui(self.s, self._ui)

    def drive(self, pin, v):
        k = int(pin[3:])
        self._oe |= 1 << k
        self._val = self._val & ~(1 << k) | (v & 1) << k
        self.L.sim_uio(self.s, self._oe, self._val, self._pull)

    def release(self, pin):
        self._oe &= ~(1 << int(pin[3:]))
        self.L.sim_uio(self.s, self._oe, self._val, self._pull)

    def od(self, pin, v):
        """Open drain: 0 pulls the line low, 1 lets go."""
        self.release(pin) if v else self.drive(pin, 0)

    def pulldown(self, pin):
        self._pull &= ~(1 << int(pin[3:]))
        self.L.sim_uio(self.s, self._oe, self._val, self._pull)

    # ---- the scheduler
    def spawn(self, gen):
        t = [gen, self.now, 0, False, False]       # the last: started
        self.tasks.append(t)
        return t

    def _resume(self, t):
        try:
            started, t[4] = t[4], True
            t[1], t[2], t[3] = t[0].send(self.pads if started else None)
        except StopIteration:
            self.tasks.remove(t)

    def run(self, until=None, task=None):
        """Until a clock, or until a task has finished."""
        while (until is None or self.now < until) and (task is None or task in self.tasks):
            ripe = [t for t in self.tasks if t[1] is not None and t[1] <= self.now]
            for t in ripe:
                if t in self.tasks:
                    self._resume(t)
            if ripe:
                continue
            stop = min([t[1] for t in self.tasks if t[1] is not None] + ([until] if until is not None else []),
                       default=self.now + 60000000)
            watch = 0
            for t in self.tasks:
                watch |= t[2]
            jt = any(t[3] for t in self.tasks)
            before = self.pads
            self.now = self.L.sim_run(self.s, stop, watch, jt)
            self.pads = self.L.sim_pads(self.s)
            changed = before ^ self.pads
            done = jt and not self.L.sim_jtag_busy(self.s)
            for t in list(self.tasks):
                if t in self.tasks and (t[2] & changed or t[3] and done):
                    self._resume(t)

    # ---- the record
    def log(self):
        n = self.L.sim_log_len(self.s)
        return self.L.sim_log_t(self.s)[:n], self.L.sim_log_v(self.s)[:n]

    def symbols(self):
        nm = subprocess.run(['llvm-nm', os.path.join(self.fw, 'fw.elf')], capture_output=True, text=True).stdout
        return {x.split()[-1]: int(x.split()[0], 16) for x in nm.splitlines() if len(x.split()) == 3}

    def peek(self, addr):
        return self.L.sim_peek(self.s, addr // 4)


class Debugger:
    """The RISC-V debug module over the chip's own JTAG pins (debug specification 0.13.2)."""
    DATA0, CONTROL, STATUS, ABSTRACTCS, COMMAND, PB0, PB1 = 0x04, 0x10, 0x11, 0x16, 0x17, 0x20, 0x21

    def __init__(self, b):
        self.b = b
        self.ir = None

    def _run(self, bits):
        """bits: (tms, tdi, sample). One TCK each; returns the sampled TDO bits."""
        q = bytearray()
        for tms, tdi, sample in bits:
            v = tms << 1 | tdi
            q.append(v)
            if sample:
                q.append(0x80)
            q += bytes((4 | v, v))
        self.b.L.sim_jtag(self.b.s, bytes(q), len(q))
        while self.b.L.sim_jtag_busy(self.b.s):
            yield (None, 0, True)
        out = ctypes.create_string_buffer(len(bits) + 8)
        n = self.b.L.sim_jtag_take(self.b.s, out, len(bits) + 8)
        return sum(x << i for i, x in enumerate(out.raw[:n]))

    def _scan(self, value, n, ir=False, idle=6):
        b = [(1, 0, 0)] * (2 if ir else 1) + [(0, 0, 0)] * 2
        b += [(int(i == n - 1), value >> i & 1, 1) for i in range(n)] + [(1, 0, 0)] + [(0, 0, 0)] * idle
        return (yield from self._run(b))

    def start(self):
        yield from self._run([(1, 0, 0)] * 6 + [(0, 0, 0)])
        yield from self._scan(0x10, 5, ir=True)
        yield from self._scan(1 << 16, 32)
        yield from self._scan(0x11, 5, ir=True)
        yield from self.write(self.CONTROL, 1)

    def write(self, a, v):
        yield from self._scan(a << 34 | (v & 0xffffffff) << 2 | 2, 41)

    def read(self, a):
        yield from self._scan(a << 34 | 1, 41)
        r = yield from self._scan(0, 41)
        assert r & 3 == 0, f'DMI status {r & 3}'
        return r >> 2 & 0xffffffff

    def halted(self, h):
        yield from self.write(self.CONTROL, 1 | h << 16)
        return bool((yield from self.read(self.STATUS)) >> 9 & 1)

    def halt(self, h, limit=4500000):
        yield from self.write(self.CONTROL, 1 | h << 16 | 1 << 31)
        t0 = self.b.now
        while not (yield from self.read(self.STATUS)) >> 9 & 1:
            assert self.b.now - t0 < limit, f'hart {h} did not halt'
            if self.b.now - t0 > 60000:
                yield self.b.wait(3000)                     # a long wait: ask less often
        yield from self.write(self.CONTROL, 1 | h << 16)

    def resume(self, h):
        yield from self.write(self.CONTROL, 1 | h << 16 | 1 << 30)
        for _ in range(50):
            if (yield from self.read(self.STATUS)) >> 17 & 1:
                break
        else:
            raise AssertionError(f'hart {h} did not resume')
        yield from self.write(self.CONTROL, 1 | h << 16)

    def _command(self, c):
        yield from self.write(self.COMMAND, c)
        cs = yield from self.read(self.ABSTRACTCS)
        assert cs >> 8 & 7 == 0 and not cs >> 12 & 1, f'abstractcs {cs:#x}'

    def reg(self, n, v=None):
        if v is None:
            yield from self._command(2 << 20 | 1 << 17 | 0x1000 | n)
            return (yield from self.read(self.DATA0))
        yield from self.write(self.DATA0, v)
        yield from self._command(2 << 20 | 1 << 17 | 1 << 16 | 0x1000 | n)

    def csr(self, n):
        """A CSR of the selected, halted hart, through the program buffer (s0 kept)."""
        s0 = yield from self.reg(8)
        yield from self.write(self.PB0, n << 20 | 2 << 12 | 8 << 7 | 0x73)
        yield from self.write(self.PB1, 0x00100073)
        yield from self._command(2 << 20 | 1 << 18 | 0x1008)
        v = yield from self.reg(8)
        yield from self.reg(8, s0)
        return v


def edges(log, pin):
    """[(clock, level)] of one pin's changes."""
    k, out, prev = BIT[pin], [], None
    for t, v in zip(*log):
        x = v >> k & 1
        if x != prev:
            out.append((t, x))
            prev = x
    return out


def vcd(log, path, chans, t0=0, t1=None, step_ns=10, invert=()):
    """The named pins as a VCD on a step_ns grid (sigrok's sample rate)."""
    ids = {n: chr(33 + i) for i, n in enumerate(chans)}
    ks = [(ids[n], BIT[p], int(n in invert)) for n, p in chans.items()]
    with open(path, 'w') as f:
        f.write(f'$timescale {step_ns} ns $end\n$scope module chip $end\n')
        f.writelines(f'$var wire 1 {ids[n]} {n} $end\n' for n in chans)
        f.write('$upscope $end\n$enddefinitions $end\n')
        prev, last, before = None, 0, None
        for t, v in zip(*log):
            if t < t0:
                before = v
                continue
            if t1 is not None and t > t1:
                break
            if prev is None:
                v0 = v if before is None else before
                f.write('#0\n' + ''.join(f'{(v0 >> k & 1) ^ x}{c}\n' for c, k, x in ks))
                prev = v0
            ch = ''.join(f'{(v >> k & 1) ^ x}{c}\n' for c, k, x in ks if (v ^ prev) >> k & 1)
            if ch:
                at = max(last + 1, round((t - t0) * 1000 / MHZ / step_ns))
                f.write(f'#{at}\n{ch}')
                last = at
            prev = v
        f.write(f'#{max(last + 1, round(((t1 or log[0][-1]) - t0) * 1000 / MHZ / step_ns))}\n')


def sigrok(path, decoders, samples=False):
    """The decoders' annotations, one per line. 'stack|filter' keeps only the annotations sigrok-cli's -A names."""
    env = {k: v for k, v in os.environ.items() if not k.startswith('PYTHON') and k != 'VIRTUAL_ENV'}
    env['PATH'] = '/usr/bin:' + env.get('PATH', '')
    source = ['-I', 'vcd', '-i', path]
    if decoders.startswith('swim'):                 # it wants the sample rate before the first sample: a session file has it
        subprocess.run(['sigrok-cli'] + source + ['-o', path + '.sr'], check=True, env=env)
        source = ['-i', path + '.sr']
    cmd = ['sigrok-cli'] + source + (['--protocol-decoder-samplenum'] if samples else [])
    stack, _, only = decoders.partition('|')
    r = subprocess.run(cmd + ['-P', stack] + (['-A', only] if only else []), capture_output=True, text=True, timeout=900, env=env)
    if os.path.exists(path + '.sr'):
        os.remove(path + '.sr')
    if r.returncode or re.search(r'^(srd|sr|cli): ', r.stderr, re.M):
        raise RuntimeError(f'sigrok-cli: {r.stderr.strip()[-600:]}')
    return [x for x in r.stdout.splitlines() if x.strip()]
