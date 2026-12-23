"""Writes flex/RESULTS.md from flex/draw.json and flex/results/*.json, and says what is missing.

usage: python3 flex/report.py
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
COLS = ('speaks', 'pauses', 'wrong')


def load(name):
    p = os.path.join(HERE, 'results', name + '.json')
    return json.load(open(p)) if os.path.exists(p) else None


def row(k, name, long, r):
    if r is None:
        return f'| {k} | `{name}` | {long} | not attempted | | | | |'
    if r.get('failed'):                              # a protocol this chip cannot speak: results/<name>.json says why
        return f"| {k} | [`{name}`](p/{name}) | {long} | **no** | | | | {r['failed']} |"
    say = ' '.join(r['doc'].split('\n\n')[0].split())
    mark = ['yes' if r.get(c, {}).get('ok') else '**no**' for c in COLS[:2]] + \
        ['refused' if r.get('wrong', {}).get('ok') else '**accepted**']
    w = r.get('pauses', {}).get('halt_wait_us')
    return f"| {k} | [`{name}`](p/{name}) | {long} | {mark[0]} | {mark[1]} | {mark[2]} | {max(w):,.0f} | {say} |" if w else \
        f"| {k} | [`{name}`](p/{name}) | {long} | {mark[0]} | {mark[1]} | {mark[2]} | | {say} |"


def main():
    rules = json.load(open(os.path.join(HERE, 'rules.json')))
    d = json.load(open(os.path.join(HERE, 'draw.json')))
    pool = {p['name']: p['longname'] for p in json.load(open(os.path.join(HERE, 'pool.json')))['pool']}
    n, order = d['trial'], d['order']
    res = {x: load(x) for x in order + rules['brief']}
    good = lambda x: res[x] and not res[x].get('failed') and all(res[x].get(c, {}).get('ok') for c in COLS)
    tried = [x for x in order[n:] if res[x]]
    head = ['| # | Decoder | Protocol | speaks | pauses | wrong bit | longest wait (µs) | What the chip does |',
            '|---|---|---|---|---|---|---|---|']
    brief = dict(jtag='JTAG', swd='Serial Wire Debug', ps2='PS/2')
    ok = sum(bool(good(x)) for x in order[:n])
    out = ['# Results of the flexibility trial', '',
           'Written by `report.py` from `results/`. The rules and the columns are explained in [README.md](README.md). "Longest wait" is the '
           'longest of the six halts: how long the debugger waited for the unit on the wire to end.', '',
           f"Round {d['round']} of drand, {rules['round_time']}, gave `{d['randomness']}`.", '',
           f'**The trial: {ok} of {n}** speak, pause and refuse a wrong bit. '
           f'Of the other {len(order) - n} in the drawn order, {len(tried)} were attempted and {sum(bool(good(x)) for x in tried)} pass.', '',
           f'## The trial: the first {n} drawn', ''] + head
    out += [row(k + 1, x, pool[x], res[x]) for k, x in enumerate(order[:n])]
    out += ['', '## The brief\'s own suggestions, not drawn', ''] + head
    out += [row('', x, brief[x], res[x]) for x in rules['brief']]
    out += ['', '## The rest, in the drawn order', ''] + head
    out += [row(n + 1 + k, x, pool[x], res[x]) for k, x in enumerate(order[n:])]
    with open(os.path.join(HERE, 'RESULTS.md'), 'w') as f:
        f.write('\n'.join(out) + '\n')
    print(f'trial {ok}/{n}; the rest {sum(bool(good(x)) for x in tried)}/{len(tried)} attempted of {len(order) - n}; '
          f"brief {sum(bool(good(x)) for x in rules['brief'])}/3")
    print('trial still open:', ' '.join(x for x in order[:n] if not good(x)) or 'none')


main()
