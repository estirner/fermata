"""tb_chip's wire log (+WIRELOG=path, one line "<ns> <hex>" per change) as a
VCD that sigrok-cli reads, with the channels named.

The log's 32 bits: [7:0] uo_out, [15:8] uio pads, [23:16] ui_in, [27:24]
req_halt, [31:28] halted (tb_chip.v). A channel is a name and a bit number.

    to_vcd(log, vcd, {'TX': 2, 'RX': 20}, t0_ns=0, t1_ns=None)
    decode(vcd, 'uart:rx=RX:baudrate=115200') -> sigrok-cli's annotation lines
"""
import subprocess

UO, UIO, UI, REQ, HALTED = 0, 8, 16, 24, 28


def read(log):
    out = []
    with open(log) as f:
        for line in f:
            p = line.split()
            if len(p) == 2:                     # a line still being written is skipped
                # a pad not yet driven (the JTAG pins at time 0) logs as x or z: count it 0
                out.append((int(p[0]), int(''.join('0' if c in 'xXzZ' else c for c in p[1]), 16)))
    return out


def to_vcd(log, vcd, channels, t0_ns=0, t1_ns=None, step_ns=10):
    """Writes the channels between t0_ns and t1_ns, on a step_ns grid (sigrok
    takes the VCD timescale as its sample rate)."""
    ev = read(log)
    ids = {n: chr(33 + i) for i, n in enumerate(channels)}
    with open(vcd, 'w') as f:
        f.write(f'$timescale {step_ns} ns $end\n$scope module chip $end\n')
        for n in channels:
            f.write(f'$var wire 1 {ids[n]} {n} $end\n')
        f.write('$upscope $end\n$enddefinitions $end\n')
        prev = None
        cur = ev[0][1] if ev else 0
        for t, v in ev:
            if t < t0_ns:
                cur = v
                continue
            if t1_ns is not None and t > t1_ns:
                break
            if prev is None:
                f.write('#0\n' + ''.join(f'{cur >> b & 1}{ids[n]}\n' for n, b in channels.items()))
                prev = cur
            ch = [(n, v >> b & 1) for n, b in channels.items() if (v ^ prev) >> b & 1]
            if ch:
                f.write(f'#{(t - t0_ns) // step_ns}\n' + ''.join(f'{x}{ids[n]}\n' for n, x in ch))
            prev = v
        end = t1_ns if t1_ns is not None else (ev[-1][0] if ev else 0)
        f.write(f'#{max(0, end - t0_ns) // step_ns + 1}\n')


def decode(vcd, *decoders, ann=None):
    """sigrok-cli's text output for a stack of decoders, one line per annotation."""
    cmd = ['sigrok-cli', '-I', 'vcd', '-i', vcd]
    for d in decoders:
        cmd += ['-P', d]
    if ann:
        cmd += ['-A', ann]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if r.returncode:
        raise RuntimeError(f'sigrok-cli failed: {r.stderr.strip()}')
    return [line for line in r.stdout.splitlines() if line.strip()]


def edges(log, bit):
    """[(ns, level)] of one bit's changes."""
    out, prev = [], None
    for t, v in read(log):
        x = v >> bit & 1
        if x != prev:
            out.append((t, x))
            prev = x
    return out
