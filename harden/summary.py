#!/usr/bin/env python3
"""One Markdown summary of a LibreLane run directory, at whatever step it reached.

usage: harden/summary.py RUN_DIR [--drt-log FILE] [--log FILE] [--grid UM]

Prints: the last step started and whether the flow finished, failed or is
still running; the detailed-routing violation count after every optimisation
pass; the latest detailed-routing DRC report (counts by violation type and
layer, and the fullest 50 um bins with what they overlap); and, when the run
has reached them, the KLayout DRC count, the LVS result, the latest static
timing analysis, utilisation and the power grid's connectivity errors.

Read-only: nothing under RUN_DIR is written or changed.

--drt-log FILE reads the pass table from a saved routing log instead of the
routing step's own log (e.g. runs/drt-2026-10-25.log from the run that died).
--log FILE is the flow's stdout log for the finished/failed decision; by
default it is <run>/../harden.log, the file harden/harden-service.sh writes.
"""
import argparse
import glob
import json
import os
import re
import sys
import time

DBU = 1000.0                      # DEF and OpenROAD report database units per micron
DRT_SKIP_EXT = ('.log', '.json', '.tcl', '.py', '.odb', '.def', '.lef', '.gds',
                '.lyrdb', '.xml', '.sdc', '.v', '.vh')


def read(path):
    try:
        with open(path, errors='replace') as f:
            return f.read()
    except OSError:
        return ''


def load_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def steps(run):
    out = []
    for name in os.listdir(run):
        m = re.match(r'^(\d+)-(.+)$', name)
        p = os.path.join(run, name)
        if m and os.path.isdir(p):
            out.append((int(m.group(1)), name, p))
    out.sort()
    return out


def step_ids(run):
    """Directory name -> step id, from flow.log's 'Running X at path' lines."""
    ids = {}
    for line in read(os.path.join(run, 'flow.log')).splitlines():
        m = re.search(r"Running '([^']+)' at '([^']+)'", line)
        if m:
            ids.setdefault(os.path.basename(m.group(2).rstrip('/')), m.group(1))
    return ids


def metrics(step_dir):
    """The step's accumulated metrics: state_out.json, else or_metrics_out.json."""
    for name in ('state_out.json', 'or_metrics_out.json'):
        d = load_json(os.path.join(step_dir, name))
        if d:
            return d.get('metrics', d)
    return {}


def design_name(run, directory_steps):
    for _, _, p in reversed(directory_steps):
        name = load_json(os.path.join(p, 'config.json')).get('DESIGN_NAME')
        if name:
            return name
    root = run
    for _ in range(4):
        name = load_json(os.path.join(root, 'src', 'user_config.json')).get('DESIGN_NAME')
        if name:
            return name
        root = os.path.dirname(root)
    return '?'


def die_bbox(run, directory_steps, defs):
    for _, _, p in reversed(directory_steps):
        bbox = metrics(p).get('design__die__bbox')
        if isinstance(bbox, str):
            try:
                x0, y0, x1, y1 = (float(v) for v in bbox.split())
                return x0, y0, x1, y1
            except ValueError:
                pass
    for path in defs:
        m = re.search(r'DIEAREA\s*\(\s*(\d+)\s+(\d+)\s*\)\s*\(\s*(\d+)\s+(\d+)\s*\)',
                      read(path)[:4096])
        if m:
            return tuple(float(v) / DBU for v in m.groups())
    return None


def find_defs(run):
    """DEFs under the run, newest first (rows and pins live in these)."""
    out = []
    for path in glob.glob(os.path.join(run, '**', '*.def'), recursive=True):
        try:
            out.append((os.path.getmtime(path), path))
        except OSError:
            pass
    out.sort(reverse=True)
    return [p for _, p in out]


def def_rows(path):
    rects, ys = [], []
    for line in read(path).splitlines():
        m = re.match(r'^ROW\s+\S+\s+\S+\s+(-?\d+)\s+(-?\d+)\s+\S+\s+DO\s+(\d+)\s+BY\s+1'
                     r'\s+STEP\s+(\d+)\s+(\d+)', line)
        if m:
            x, y, n, sx, sy = (int(v) for v in m.groups())
            rects.append([x / DBU, y / DBU, (x + n * sx) / DBU, None, sy / DBU])
            ys.append(y / DBU)
    if not rects:
        return []
    uniq = sorted(set(ys))
    height = min((b - a for a, b in zip(uniq, uniq[1:]) if b > a), default=0.0)
    return [[x0, y0, x1, y0 + height] for x0, y0, x1, _, _ in rects]


def def_pin_band(path, die):
    xs, ys = [], []
    inside = False
    for line in read(path).splitlines():
        if re.match(r'^PINS\s', line):
            inside = True
        elif line.startswith('END PINS'):
            break
        elif inside:
            m = re.search(r'PLACED\s*\(\s*(\d+)\s+(\d+)\s*\)', line)
            if m:
                xs.append(int(m.group(1)) / DBU)
                ys.append(int(m.group(2)) / DBU)
    if not xs or die is None:
        return None
    top = max(ys)
    if top < die[3] - 5:                  # pins are not on the die's top edge
        return None
    return min(xs), top, max(xs), die[3]


def macros(run, directory_steps):
    """[(instance, macro, x0, y0, x1, y1)] from src/config.json and the PDK LEFs."""
    root = run
    for _ in range(4):
        cfg_path = os.path.join(root, 'src', 'config.json')
        if os.path.exists(cfg_path):
            break
        root = os.path.dirname(root)
    cfg = load_json(cfg_path)
    pdk_roots = [os.environ.get('PDK_ROOT'), os.path.expanduser('~/.local/share/fermata/pdk')]
    pdk_roots = [p for p in pdk_roots if p]
    out = []
    for macro, spec in (cfg.get('MACROS') or {}).items():
        size = None
        for lef in spec.get('lef') or []:
            suffix = lef.split('::', 1)[-1]
            for pdk in ('ihp-sg13cmos5l', 'ihp-sg13g2'):
                for base in pdk_roots:
                    path = os.path.join(base, pdk, suffix)
                    m = re.search(r'^\s*SIZE\s+([\d.]+)\s+BY\s+([\d.]+)\s*;',
                                  read(path), re.MULTILINE)
                    if m:
                        size = (float(m.group(1)), float(m.group(2)))
                        break
                if size:
                    break
            if size:
                break
        if not size:
            continue
        for inst, place in (spec.get('instances') or {}).items():
            x, y = place.get('location', [0, 0])
            out.append((inst, macro, float(x), float(y), float(x) + size[0], float(y) + size[1]))
    return out


def gaps(rects, width_max=100.0):
    """Channels between adjacent macro pairs: (x0, y0, x1, y1, 'the gap between A and B')."""
    out = []
    for i, a in enumerate(rects):
        for b in rects[i + 1:]:
            for left, right in ((a, b), (b, a)):
                if left[4] <= right[2] and right[2] - left[4] <= width_max:
                    y0, y1 = max(left[3], right[3]), min(left[5], right[5])
                    if y0 < y1:
                        out.append((left[4], y0, right[2], y1,
                                    f'the gap between {left[0]} and {right[0]}'))
            for low, high in ((a, b), (b, a)):
                if low[5] <= high[3] and high[3] - low[5] <= width_max:
                    x0, x1 = max(low[2], high[2]), min(low[4], high[4])
                    if x0 < x1:
                        out.append((x0, low[5], x1, high[3],
                                    f'the gap between {low[0]} and {high[0]}'))
    return out


def overlaps(rect, x0, y0, x1, y1):
    return rect[0] < x1 and x0 < rect[2] and rect[1] < y1 and y0 < rect[3]


def describes(bin_rect, rects, channels, pin_band, rows):
    names = [f'{r[0]} ({r[1]})' if r[1] else r[0]
             for r in rects if overlaps(r[2:], *bin_rect)]
    if names:
        return f'overlaps {", ".join(sorted(set(names)))}'
    labels = [c[4] for c in channels if overlaps(c[:4], *bin_rect)]
    if pin_band and overlaps(pin_band, *bin_rect):
        labels.append('the pin edge at the top')
    if any(overlaps(r, *bin_rect) for r in rows):
        labels.append('the standard-cell area')
    if not labels:
        return 'empty die area'
    seen, out = set(), []
    for label in labels:
        if label not in seen:
            seen.add(label)
            out.append(label)
    return '; '.join(out)


IT = re.compile(r'Start (\d+)(?:st|nd|rd|th) optimization iteration')
VI = re.compile(r'Number of violations = (\d+)')


def drt_rounds(text):
    """One record per detailed_route invocation (a step may run several).

    Each record: index (the drt-run number when the command line is in the
    log), passes (numbers, in order), counts ({pass: violations}), final (the
    count after the guide-tiles phase, which has no pass number), guides
    (whether that phase was seen) and running (the pass without a count yet).
    """
    rounds, cur, pending, run = [], None, False, None
    for line in text.splitlines():
        m = re.search(r'drt-run-(\d+)', line)
        if m:
            run = int(m.group(1))
        if 'DRT-0194' in line:                       # Start detail routing.
            cur = {'index': run, 'passes': [], 'counts': {}, 'final': None,
                   'guides': False, 'running': None}
            rounds.append(cur)
            pending = False
            continue
        if cur is None:
            continue
        if 'guides tiles iteration' in line:
            cur['guides'] = True
            continue
        m = IT.search(line)
        if m:
            cur['running'] = int(m.group(1))
            if cur['running'] not in cur['counts']:
                cur['passes'].append(cur['running'])
            pending = True
            continue
        m = VI.search(line)
        if m:
            if pending:
                cur['counts'][cur['running']] = int(m.group(1))
                pending = False
            else:
                cur['final'] = int(m.group(1))
    return rounds


def pick_drt_log(run, directory_steps, override, log):
    if override:
        return override, read(override)
    cands = []
    for _, name, p in directory_steps:
        if 'detailedrouting' not in name:
            continue
        for path in glob.glob(os.path.join(p, 'openroad-detailedrouting.log')) + \
                glob.glob(os.path.join(p, '**', 'openroad-detailedrouting.log'), recursive=True):
            cands.append(path)
    if log and os.path.exists(log):
        cands.append(log)
    best, best_rows = None, 0
    for path in cands:
        rows = sum(len(r['passes']) for r in drt_rounds(read(path)))
        if rows > best_rows:
            best, best_rows = path, rows
    if best is None:                      # nothing with passes yet: show the step log
        best = cands[0] if cands else None
    return best, (read(best) if best else '')


def drc_reports(step_dir):
    out = []
    for path in glob.glob(os.path.join(step_dir, '**', '*'), recursive=True):
        name = os.path.basename(path).lower()
        if not os.path.isfile(path) or 'drc' not in name:
            continue
        if name.endswith(DRT_SKIP_EXT):
            continue
        try:
            if os.path.getsize(path) == 0:
                continue
        except OSError:
            continue
        out.append(path)
    out.sort(key=lambda p: os.path.getmtime(p))
    return out


BOX = re.compile(r'bbox\s*=\s*\(\s*(-?[\d.]+)[,\s]+(-?[\d.]+)\s*\)\s*-\s*'
                 r'\(\s*(-?[\d.]+)[,\s]+(-?[\d.]+)\s*\)(?:.*?(?:on\s+Layer|layer:)\s*(\S+))?')
TYPE = re.compile(r'violation type:\s*(.+?)\s*$')


def parse_drc(text):
    """Records from an OpenROAD/DRT text DRC report."""
    records, cur = [], None
    for line in text.splitlines():
        m = TYPE.search(line)
        if m:
            cur = {'type': m.group(1), 'layer': '', 'srcs': ''}
            records.append(cur)
            continue
        if cur is None:
            continue
        m = re.search(r'srcs?:\s*(.*)', line)
        if m:
            cur['srcs'] = m.group(1).strip()
        m = BOX.search(line)
        if m:
            x1, y1, x2, y2 = (float(v) for v in m.groups()[:4])
            cur['box'] = (x1, y1, x2, y2)
            cur['layer'] = m.group(5) or cur['layer']
    for r in records:
        if 'box' in r and max(r['box'][0], r['box'][2]) > 10000:   # database units
            r['box'] = tuple(v / DBU for v in r['box'])
    return [r for r in records if 'box' in r]


def table(header, rows):
    out = ['| ' + ' | '.join(header) + ' |',
           '|' + '|'.join('---' for _ in header) + '|']
    out += ['| ' + ' | '.join(str(c) for c in row) + ' |' for row in rows]
    return out


def fmt(v, digits=3):
    if v is None:
        return '?'
    return f'{v:.{digits}f}' if isinstance(v, (int, float)) else str(v)


def failure_lines(log_text, limit=12):
    """ERROR/CRITICAL lines of LibreLane's log, minus the expected PSM-0069."""
    keep = []
    for line in log_text.splitlines():
        if re.match(r'\s*\[\d{2}:\d{2}:\d{2}\]\s+(ERROR|CRITICAL)\b', line) \
                and 'PSM-0069' not in line:
            keep.append(line.rstrip())
        elif line.startswith('Traceback (most recent call last)'):
            keep.append(line.rstrip())
    return keep[-limit:]


STA_NAME = re.compile(r'(^|-)(sta|staprepnr|stamidpnr|stapostpnr)')
TIMING = re.compile(r'timing__(?P<kind>setup|hold)__(?P<what>ws|tns)__corner:(?P<corner>.+)$')
LIMITS = re.compile(r'design__max_(?P<what>slew|cap)_violation__count__corner:(?P<corner>.+)$')


def timing_from(metrics, name, into=None):
    """Add every corner's slack and limit-violation counts from one metric set."""
    out = {} if into is None else into
    for key, value in metrics.items():
        t = TIMING.match(key)
        if t:
            out.setdefault(t.group('corner'), {'step': name})[f"{t.group('kind')}_{t.group('what')}"] = value
            continue
        v = LIMITS.match(key)
        if v:
            out.setdefault(v.group('corner'), {'step': name})[v.group('what')] = value
    return out


def sta_corners(directory_steps):
    """(corner -> values, sign-off flag) from the step that measured each corner.

    STAPostPNR, when it has run, is the sign-off: every corner and the max-slew
    and max-cap counts come from its own `state_out.json` metrics. Otherwise a
    step's own numbers are `or_metrics_out.json`, and a step with no own metrics
    measured the corners its `state_out.json` gained over its `state_in.json`.
    """
    post = None
    for _, name, p in directory_steps:
        if 'stapostpnr' in name:
            post = (name, p)
    if post:
        name, p = post
        corners = timing_from(load_json(os.path.join(p, 'state_out.json')).get('metrics', {}), name)
        if corners:
            return corners, True
    out = {}
    for _, name, p in directory_steps:
        if not STA_NAME.search(name):
            continue
        own = load_json(os.path.join(p, 'or_metrics_out.json'))
        if own and timing_from(own, name, {}):
            out.update(timing_from(own, name, {}))
            continue
        before = load_json(os.path.join(p, 'state_in.json')).get('metrics', {})
        after = load_json(os.path.join(p, 'state_out.json')).get('metrics', {})
        timing_from({k: v for k, v in after.items() if k not in before}, name, out)
    return out, False


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('run_dir')
    ap.add_argument('--drt-log', default=None, help='saved detailed-routing log to read passes from')
    ap.add_argument('--log', default=None, help="the flow's stdout log (default <run>/../harden.log)")
    ap.add_argument('--grid', type=float, default=50.0, help='DRC bin size in microns (default 50)')
    a = ap.parse_args()

    run = os.path.abspath(a.run_dir.rstrip('/'))
    if not os.path.isdir(run):
        sys.exit(f'{run}: not a directory')
    directory_steps = steps(run)
    ids = step_ids(run)
    design = design_name(run, directory_steps)
    log_path = a.log or os.path.join(os.path.dirname(run), 'harden.log')
    log_text = read(log_path) if os.path.exists(log_path) else ''

    last = directory_steps[-1] if directory_steps else None
    print(f'# {design} — {run}')
    print()
    if last:
        n, name, path = last
        sid = ids.get(name, '?')
        newest = os.path.getmtime(path)
        for entry in glob.glob(os.path.join(path, '*')):
            try:
                newest = max(newest, os.path.getmtime(entry))
            except OSError:
                pass
        age = time.strftime('%Y-%m-%d %H:%M', time.localtime(newest))
        done = os.path.exists(os.path.join(path, 'state_out.json'))
        print(f'- Last step: **{n:02d} {sid}** (`{name}`), '
              f'{"finished" if done else "no state_out.json yet"}, latest file write {age}')
    else:
        print('- Last step: none (no step directory yet)')

    final = os.path.join(run, 'final', 'metrics.json')
    exit_line = None
    for line in reversed(log_text.splitlines()[-8:]):
        m = re.match(r'^exit (\d+)\s*$', line.strip())
        if m:
            exit_line = int(m.group(1))
            break
    if exit_line not in (None, 0):
        where = '; `final/` was written' if os.path.exists(final) else ''
        print(f'- Flow: **failed** ({log_path} ends with `exit {exit_line}`{where})')
    elif os.path.exists(final):
        print('- Flow: **finished** (`final/metrics.json` written)')
    elif exit_line == 0:
        print(f'- Flow: **finished** ({log_path} ends with `exit 0`)')
    elif log_text:
        print(f'- Flow: **running or killed** ({log_path} has no `exit` line yet)')
    else:
        print('- Flow: **unknown** (no `final/` and no run log)')
    if exit_line not in (None, 0):
        bad = failure_lines(log_text)
        print()
        print(f'## Failure — last {len(bad)} error lines of {log_path}')
        print()
        print('```')
        print('\n'.join(bad) if bad else '(no line matched ERROR/Traceback)')
        print('```')

    # ---- detailed routing -------------------------------------------------
    drt_step = None
    for _, name, p in reversed(directory_steps):
        if 'detailedrouting' in name:
            drt_step = p
            break
    drt_source, drt_text = pick_drt_log(run, directory_steps, a.drt_log, log_path)
    rounds = drt_rounds(drt_text)
    print()
    print('## Detailed routing')
    print()
    if drt_source:
        shown = os.path.relpath(drt_source, run) if drt_source.startswith(run + os.sep) else drt_source
        if drt_source == log_path:
            note = ' (the flow log)'
        elif not drt_source.startswith(run + os.sep):
            note = ' (saved log, outside the run)'
        else:
            note = ''
        print(f'Source: `{shown}`{note}')
        print()
    if not rounds:
        print('No detailed_route invocation found in the routing log.')
    else:
        print(f'{len(rounds)} detailed_route invocation{"s" if len(rounds) != 1 else ""}.')
        for number, r in enumerate(rounds, 1):
            print()
            label = f'Round {number}'
            if r['index'] is not None:
                label += f' (drt-run-{r["index"]})'
            print(f'### {label}')
            print()
            counted = [(p, r['counts'][p]) for p in r['passes'] if p in r['counts']]
            if counted:
                table_rows = []
                for i, (p, v) in enumerate(counted):
                    delta = '' if i == 0 else f'{v - counted[i - 1][1]:+d}'
                    table_rows.append((p, v, delta))
                print('\n'.join(table(('Pass', 'Violations', 'Change'), table_rows)))
            else:
                print('No optimisation pass in this invocation.')
            if r['final'] is not None:
                print()
                where = ' after the guide-tiles phase' if r['guides'] else ''
                print(f'Final count{where}: {r["final"]}.')
            if r['running'] is not None and r['running'] not in r['counts']:
                print()
                print(f'Pass {r["running"]} is running: no violation count yet.')
        last = rounds[-1]
        final = last['final']
        if final is None:
            counted = [last['counts'][p] for p in last['passes'] if p in last['counts']]
            final = counted[-1] if counted else None
        print()
        if final is None:
            print(f'Final violation count: no count yet (round {len(rounds)}).')
        elif final == 0:
            print(f'Final violation count: **0** after round {len(rounds)}: routed clean.')
        else:
            print(f'Final violation count: **{final}** after round {len(rounds)}: not clean.')

    # ---- routing DRC report ----------------------------------------------
    print()
    print('## Routing DRC report')
    print()
    reports = drc_reports(drt_step) if drt_step else []
    if not reports:
        print('No DRC report written yet.')
    else:
        newest = reports[-1]
        others = [os.path.relpath(p, run) for p in reports[:-1]][-8:]
        print(f'Latest: `{os.path.relpath(newest, run)}` '
              f'({len(reports)} report{"s" if len(reports) > 1 else ""} found)')
        if others:
            print(f'Older: {", ".join(f"`{o}`" for o in others)}')
        print()
        records = parse_drc(read(newest))
        if not records:
            head = read(newest).splitlines()[:12]
            print('No `violation type:` record parsed; first lines:')
            print()
            print('```')
            print('\n'.join(head))
            print('```')
        else:
            kinds, layers = {}, {}
            for r in records:
                kinds[r['type']] = kinds.get(r['type'], 0) + 1
                layer = r['layer'] or '?'
                layers[layer] = layers.get(layer, 0) + 1
            print(f'{len(records)} violations')
            print()
            print('\n'.join(table(('Violation type', 'Count'),
                                  sorted(kinds.items(), key=lambda kv: -kv[1]))))
            print()
            print('\n'.join(table(('Layer', 'Count'),
                                  sorted(layers.items(), key=lambda kv: -kv[1]))))

            defs = find_defs(run)
            die = die_bbox(run, directory_steps, defs)
            macro_rects = macros(run, directory_steps)
            channels = gaps(macro_rects)
            pin_band, row_rects = None, []
            for path in defs:
                if not row_rects:
                    row_rects = def_rows(path)
                if pin_band is None and die:
                    pin_band = def_pin_band(path, die)
                if row_rects and pin_band:
                    break
            bins = {}
            for r in records:
                x1, y1, x2, y2 = r['box']
                bx = int((x1 + x2) / 2 // a.grid)
                by = int((y1 + y2) / 2 // a.grid)
                bins[(bx, by)] = bins.get((bx, by), 0) + 1
            top = sorted(bins.items(), key=lambda kv: (-kv[1], -kv[0][1], kv[0][0]))[:10]
            grid_rows = []
            for (bx, by), count in top:
                rect = (bx * a.grid, by * a.grid, (bx + 1) * a.grid, (by + 1) * a.grid)
                grid_rows.append((f'{rect[0]:.0f}-{rect[2]:.0f}, {rect[1]:.0f}-{rect[3]:.0f}',
                                  count, describes(rect, macro_rects, channels, pin_band, row_rects)))
            print()
            print(f'### Fullest {a.grid:g} um bins (violation assigned by box centre)')
            print()
            print('\n'.join(table(('Bin x, y (um)', 'Violations', 'Overlaps'), grid_rows)))

    # ---- sign-off sections -------------------------------------------------
    def find_step(*parts):
        for _, name, p in reversed(directory_steps):
            if all(part in name for part in parts):
                return name, p
        return None, None

    print()
    print('## KLayout DRC')
    print()
    kl_name, kl = find_step('klayout-drc')
    if not kl:
        print('Not reached.')
    else:
        m = metrics(kl)
        count = m.get('klayout__drc_error__count')
        if count is None:
            print(f'{kl_name}: no `klayout__drc_error__count` metric')
        else:
            print(f'{kl_name}: **{count}** violations')
        rules = load_json(os.path.join(kl, 'reports', 'drc.klayout.json'))
        if rules:
            items = sorted(((k, v) for k, v in rules.items() if k != 'total' and v),
                           key=lambda kv: -kv[1])[:10]
            print()
            print('\n'.join(table(('Rule', 'Count'), items)))

    print()
    print('## LVS')
    print()
    lvs_name, lvs = find_step('netgen-lvs')
    if not lvs:
        print('Not reached.')
    else:
        m = metrics(lvs)
        print(f'{lvs_name}: **{m.get("design__lvs_error__count", "?")}** errors')
        kinds = [(k.rsplit('__', 1)[0].replace('design__lvs_', '').replace('_', ' '), v)
                 for k, v in m.items()
                 if k.startswith('design__lvs_') and k != 'design__lvs_error__count']
        if kinds:
            print()
            print('\n'.join(table(('Mismatch kind', 'Count'),
                                  sorted(kinds, key=lambda kv: (-kv[1], kv[0])))))

    print()
    print('## Timing per corner')
    print()
    corners, signoff = sta_corners(directory_steps)
    if not corners:
        print('Not reached.')
    else:
        header = ['Corner', 'Setup WS (ns)', 'Setup TNS (ns)', 'Hold WS (ns)', 'Hold TNS (ns)']
        if signoff:
            print('Sign-off: `' + next(n for _, n, _ in reversed(directory_steps) if 'stapostpnr' in n)
                  + '` re-measured every corner after routing; its `state_out.json` '
                  'numbers are below, with its max-slew and max-cap violation counts.')
            header += ['Max slew', 'Max cap']
        else:
            print('Each row comes from the step that measured that corner itself '
                  '(`or_metrics_out.json`, or the first step whose `state_out.json` '
                  'gained the corner); `state_out.json` copies older numbers forward '
                  'and is not used after that.')
        print()
        header.append('Measured in')
        rows = []
        for corner in sorted(corners):
            c = corners[corner]
            note = ''
            if 'staprepnr' in c['step']:
                note = ' — before placement: not a sign-off number'
            elif 'stapostpnr' in c['step']:
                note = ' — sign-off'
            row = [corner, fmt(c.get('setup_ws')), fmt(c.get('setup_tns')),
                   fmt(c.get('hold_ws')), fmt(c.get('hold_tns'))]
            if signoff:
                row += [fmt(c.get('slew'), 0), fmt(c.get('cap'), 0)]
            row.append(f"{c['step']}{note}")
            rows.append(tuple(row))
        print('\n'.join(table(tuple(header), rows)))

    print()
    print('## Utilisation')
    print()
    util = None
    for _, _, p in reversed(directory_steps):
        m = metrics(p)
        if 'design__instance__utilization' in m:
            util = (p, m)
            break
    if util:
        p, m = util
        print(f'{os.path.basename(p)}: total {m["design__instance__utilization"] * 100:.1f} %, '
              f'standard cells {m.get("design__instance__utilization__stdcell", 0) * 100:.1f} %')
    else:
        print('Not reached.')

    print()
    print('## Power grid')
    print()
    rpts = sorted(glob.glob(os.path.join(run, '*', '*-grid-errors.rpt')))
    if not rpts:
        print('No grid error report.')
    else:
        for path in rpts:
            count = read(path).count('violation type:')
            print(f'`{os.path.relpath(path, run)}`: {count} unconnected shapes')
    pg_name, pg = None, None
    for _, name, p in reversed(directory_steps):
        if 'powergrid' in name:
            pg_name, pg = name, p
            break
    if pg:
        m = metrics(pg)
        total = m.get('design__power_grid_violation__count')
        per = {k.rsplit('net:', 1)[1]: v for k, v in m.items()
               if k.startswith('design__power_grid_violation__count__net:')}
        print(f'{pg_name}: {total if total is not None else "?"} connectivity violations'
              + (f' ({", ".join(f"{k} {v}" for k, v in sorted(per.items()))})' if per else '')
              + '; the metric is measured before Fermata.SramStripes')
    errlog = read(os.path.join(run, 'error.log'))
    if 'PSM-0069' in errlog:
        print(f'`error.log` has PSM-0069 ("Check connectivity failed"): expected, '
              'because Fermata.SramStripes adds the SRAM stripes after GeneratePDN.')


if __name__ == '__main__':
    main()
