"""Runs the protocols of flex/p on the simulated chip and judges them.

usage: python3 flex/run.py [name ...] [--jobs 6] [--keep]     (all of them without a name)

Each protocol runs three times, from its own image:
  speaks  the decoder must read the drawn payload back, whole and with no error
  pauses  the same, while a debugger halts the hart in the middle of units: every halt
          must wait for the unit's end (never forced), the decoder must still read
          every unit clean, and hart 3's square wave must not move by one clock
  wrong   the image built with one payload bit flipped: the judge must refuse it
Results go to flex/results/<name>.json; flex/report.py makes the table, flex/RESULTS.md.
"""
import argparse
import bisect
import concurrent.futures as cf
import importlib.util
import json
import os
import random
import shutil
import subprocess
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import bench as B  # noqa: E402

HALTS = 6
FIXED = '5ac30f9981e47b2612fe6da0b7384c55'                  # the payload of a protocol outside the draw


def draw():
    with open(os.path.join(HERE, 'draw.json')) as f:
        return json.load(f)


def payload(name):
    if name.startswith('_') or not os.path.exists(os.path.join(HERE, 'draw.json')):
        return bytes.fromhex(FIXED)
    return bytes.fromhex(draw()['payload'].get(name, FIXED))


def load(name):
    spec = importlib.util.spec_from_file_location('t_' + name, os.path.join(HERE, 'p', name, 't.py'))
    t = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(t)
    return t


def build(name, D, mode):
    wrong = mode == 'wrong'
    d = os.path.join(HERE, 'build', 'p', f'{name}_{mode}')
    shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(os.path.join(HERE, 'p', name), d, ignore=shutil.ignore_patterns('*.py', '__pycache__'))
    for h in [os.path.join(HERE, 'flex.h')] + [os.path.join(HERE, 'lib', x) for x in os.listdir(os.path.join(HERE, 'lib'))]:
        shutil.copy(h, d)
    D = bytes([D[0] ^ 0x04]) + D[1:] if wrong else D
    with open(os.path.join(d, 'draw.h'), 'w') as f:
        f.write(f'#pragma once\n#define MHZ {B.MHZ}\n' + ''.join(f'#define DRAW{i} 0x{x:02x}u\n' for i, x in enumerate(D)))
        f.write('#define DRAW_BYTES ' + ', '.join(f'0x{x:02x}' for x in D) + '\n')
    r = subprocess.run([os.path.join(HERE, '..', 'fw', 'build.sh'), d], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError('build: ' + '\n'.join(x for x in r.stderr.splitlines() if 'error' in x)[:600])
    size = subprocess.run(['llvm-size', os.path.join(d, 'fw.elf')], capture_output=True, text=True).stdout.split()
    return d, int(size[size.index('filename') + 1]) if 'filename' in size else 0


def halter(b, t, log, rng):
    """Halts the protocol's hart in the middle of HALTS units, somewhere different each time."""
    dbg = b.dbg
    mid = getattr(t, 'MID', 'uo5')
    span = getattr(t, 'SPAN_US', 200)                       # how far into a unit a request may fall
    hold = getattr(t, 'HOLD_US', (50, 800))
    yield b.wait(getattr(t, 'SETTLE_US', 100) * B.MHZ)
    while len(log) < getattr(t, 'HALTS', HALTS):
        while not b.get(mid):
            yield b.edge(mid)
        yield b.wait(rng.uniform(0, span) * B.MHZ)
        if not b.get(mid):
            continue
        t0 = b.now
        yield from dbg.halt(t.HART)
        lt, lv = b.log()
        k = max(0, bisect.bisect_left(lt, t0) - 1)
        req, done = ([c for c, x in B.edges((lt[k:], lv[k:]), f'{p}{t.HART}') if x and c >= t0] for p in ('req', 'halted'))
        forced = (yield from dbg.csr(0x7c0)) >> 2 & 1
        log.append(dict(request=req[0] if req else None, halted=done[0] if done else None, forced=forced))
        yield b.wait(rng.uniform(*hold) * B.MHZ)
        yield from dbg.resume(t.HART)
        yield b.wait(rng.uniform(0, 3 * span) * B.MHZ)


def simulate(name, mode, keep):
    t = load(name)
    t.HART = getattr(t, 'HART', 0)
    D = payload(name)
    B.MHZ = getattr(t, 'MHZ', 60)                           # the chip's clock, which its board sets: a very slow protocol runs it slower
    ms1 = 1000 * B.MHZ
    fw, size = build(name, D, mode)
    b = B.Bench(fw)
    b.mode, b.result, halts = mode, {}, []
    b.more = mode == 'pause'                                # a peer that leads goes on until the halts are done
    try:
        b.dbg = B.Debugger(b)
        peers = [b.spawn(g) for g in t.peers_(b, D)] if hasattr(t, "peers_") else []

        def boot():
            yield from b.dbg.start()
            for h in (3, 0, 1, 2):
                yield from b.dbg.resume(h)
        b.run(task=b.spawn(boot()))
        ms = t.MS * (getattr(t, 'PAUSE_FACTOR', 2) if mode == 'pause' else 1)
        end = b.now + round(ms * ms1)
        if mode == 'pause':
            b.run(task=b.spawn(halter(b, t, halts, random.Random(name))), until=b.now + round(ms1 * getattr(t, 'LIMIT_MS', 300)))
            assert len(halts) == getattr(t, 'HALTS', HALTS), f'only {len(halts)} halts landed in a unit'
            b.more = False
            end = max(end, b.now + round(t.MS * ms1))
        if peers and getattr(t, 'UNTIL_PEERS', False):
            for p in peers:
                b.run(task=p, until=b.now + round(ms1 * getattr(t, 'LIMIT_MS', 300)))
                assert p not in b.tasks, 'a peer never finished'
        else:
            b.run(until=end)
        log = b.log()
        out = dict(**({'mhz': B.MHZ} if B.MHZ != 60 else {}), chip_ms=round(b.now / ms1, 2), image_bytes=size)
        if getattr(t, 'REFERENCE', True):
            e = B.edges(log, 'uo6')[2:]
            off = [y[0] - x[0] for x, y in zip(e, e[1:]) if y[0] - x[0] != 100]
            assert len(e) > 100 and not off, f'the reference pin moved: {off[:5]} of {len(e)}'
            out['reference_edges'] = len(e)
        for pin, top in getattr(t, 'FASTEST', {}).items():      # the highest clock the standard allows, in Hz: no period is shorter
            r = [c for c, v in B.edges(log, pin) if v]
            short = min(y - x for x, y in zip(r, r[1:]))
            assert short >= B.MHZ * 1e6 / top - 1e-6, f'{pin} runs at {B.MHZ / short:.3g} MHz for a moment'
            out['fastest_mhz'] = float(f'{B.MHZ / short:.3g}')
        clash = b.L.sim_clashes(b.s)
        assert clash <= getattr(t, 'CLASHES', 0), f'{clash} clocks with two drivers on a pin'
        for h in halts:
            assert not h['forced'], f'a forced halt: {h} of {halts}'
            assert h['request'] and h['halted'], h
        if halts:
            w = [(h['halted'] - h['request']) / B.MHZ for h in halts]
            out['halt_wait_us'] = [round(x, 1) for x in w]
            assert max(w) > 0
        b.result['halts'] = len(halts)
        path = os.path.join(HERE, 'build', f'{name}_{mode}.vcd')
        try:
            text = {}
            for k, (chans, dec) in (t.JUDGE(D) if callable(t.JUDGE) else t.JUDGE).items():
                text[k] = []
                ws = t.windows(log, b.result) if hasattr(t, 'windows') else [(b.result.get('t0', 0), None)]
                for w in ws[k] if isinstance(ws, dict) else ws:
                    B.vcd(log, path, chans, t0=w[0], t1=w[1], step_ns=getattr(t, 'STEP_NS', 10),
                          invert=getattr(t, 'INVERT', ()))
                    text[k] += B.sigrok(path, dec)
        finally:
            if not keep and os.path.exists(path):
                os.remove(path)
        if hasattr(t, 'firmware'):
            sym = b.symbols()
            b.result['fw'] = {v: b.peek(sym[v]) for v in t.firmware}      # what the firmware itself read
        return t, D, b.result, text, out
    finally:
        if b.s:
            b.close()


def one(name, key, keep=False):
    """One run of one protocol: its part of the results, and the test's description."""
    mode = dict(speaks='plain', pauses='pause', wrong='wrong')[key]
    t0, doc = time.time(), ''
    try:
        t, D, res, text, out = simulate(name, mode, keep)
        if keep:
            with open(os.path.join(HERE, 'build', f'{name}_{mode}.txt'), 'w') as f:
                f.write('\n'.join(f'## {k}\n' + '\n'.join(v) for k, v in text.items()) + '\n')
        doc = (t.__doc__ or '').strip()
        try:
            r = dict(ok=mode != 'wrong', units=t.check(text, D, res), **out)
            if mode == 'wrong':
                r['why'] = 'the judge accepted a wrong payload bit'
        except AssertionError as e:
            r = dict(ok=mode == 'wrong', why=str(e)[:400], **out)
    except Exception as e:                                  # the run itself failed: never a pass, even for 'wrong'
        r = dict(ok=False, why=f'{type(e).__name__}: {e}'[:900], where=traceback.format_exc()[-700:])
    r['seconds'] = round(time.time() - t0, 1)
    return r, doc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('names', nargs='*')
    ap.add_argument('--jobs', type=int, default=6)
    ap.add_argument('--keep', action='store_true', help='keep the VCDs and the decoders\' text in flex/build')
    ap.add_argument('--only', choices=['speaks', 'pauses', 'wrong'])
    a = ap.parse_args()
    names = a.names or sorted(d for d in os.listdir(os.path.join(HERE, 'p')) if not d.startswith('_') and
                              os.path.exists(os.path.join(HERE, 'p', d, 't.py')))
    os.makedirs(os.path.join(HERE, 'results'), exist_ok=True)
    bad = 0
    keys = (a.only,) if a.only else ('speaks', 'pauses', 'wrong')
    got = {n: {} for n in names}
    with cf.ProcessPoolExecutor(a.jobs) as ex:
        fs = {ex.submit(one, n, k, a.keep): (n, k) for n in names for k in keys}
        for f in cf.as_completed(fs):
            n, k = fs[f]
            got[n][k], doc = f.result()
            got[n]['doc'] = doc or got[n].get('doc', '')
            if not all(x in got[n] for x in keys):
                continue
            r = dict(name=n, doc=got[n]['doc'], **{x: got[n][x] for x in keys})
            bad += not all(r[x]['ok'] for x in keys)
            print(f'{n:16s} ' + ' '.join(f"{x} {'yes' if r[x]['ok'] else 'NO'}" for x in keys) +
                  '  ' + '/'.join(str(r[x]['seconds']) for x in keys) + ' s', flush=True)
            for x in keys:
                if not r[x]['ok']:
                    print(f"    {x}: {r[x].get('why')}\n{r[x].get('where', '')}", flush=True)
            if not a.only and not n.startswith('_'):
                with open(os.path.join(HERE, 'results', n + '.json'), 'w') as g:
                    json.dump(r, g, indent=1)
                    g.write('\n')
    raise SystemExit(bad > 0)


if __name__ == '__main__':
    main()
