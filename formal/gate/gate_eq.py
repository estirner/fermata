#!/usr/bin/env python3
"""Is the hardened netlist the RTL? A register-by-register proof.

usage: gate_eq.py NETLIST SYNTH_NETLIST [--work DIR]

Both designs are cut at their flip-flops and SRAM macros. Every register of
the netlist is tied to the RTL's (a relation: the same bit, its inverse, or a
one-hot code of the JTAG state), and ABC then proves that from any state in
which the relations hold, every register input, clock, reset, SRAM pin and
output is the same function in both: so the relations hold after the next
clock too, and with equal reset values the designs never differ.

Where the relations come from does not matter to the proof (a wrong one makes
ABC find a difference). They are found by name: synthesis keeps the RTL's name
on a register's output net, and layout keeps the register's instance name, so
SYNTH_NETLIST (the *yosys-synthesis step's) names NETLIST's registers. The
few without a name (yosys stores a register that resets to 1 inverted, under
a new name) are paired by simulating their inputs.

Trusted: yosys's reading of the Verilog, the cells' functions in the Liberty
file (gate-level simulation uses the Verilog models instead) and this script.
Not covered: timing, and what a clock domain crossing does in between.
"""
import argparse
import json
import os
import random
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..', '..')
SHARE = os.path.expanduser('~/.local/share/fermata')
BIN = os.path.join(SHARE, 'oss-cad-suite', 'bin')
if not os.path.isdir(BIN):                  # elsewhere: yosys and yosys-abc from the PATH
    BIN = os.path.dirname(shutil.which('yosys') or sys.exit('no yosys on the PATH'))
PDK = os.path.join(os.environ.get('PDK_ROOT', os.path.join(SHARE, 'pdk-e73adb4')), 'ihp-sg13cmos5l')
LIB = os.environ.get('LIBERTY') or PDK + '/libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_typ_1p20V_25C.lib'
TOP = 'tt_um_estirner_fermata'
# States the design never reaches, where the Verilog leaves a value undefined
# and synthesis chose one: lane 0's transmit FIFO has 6 entries, its pointers 3 bits.
# Assumed of the current state and proved of the next, in the same induction.
BELOW = {'soc.io.lane0.txf_rd': 6, 'soc.io.lane0.txf_wr': 6}
N = 2048                                    # random patterns per simulation
MASK = (1 << N) - 1
FN = {                                      # yosys's simple gates: inputs, function, BLIF cover
    '$_BUF_': ('A', lambda a: a, '1 1'),
    '$_NOT_': ('A', lambda a: a ^ MASK, '0 1'),
    '$_AND_': ('AB', lambda a, b: a & b, '11 1'),
    '$_NAND_': ('AB', lambda a, b: (a & b) ^ MASK, '0- 1\n-0 1'),
    '$_OR_': ('AB', lambda a, b: a | b, '1- 1\n-1 1'),
    '$_NOR_': ('AB', lambda a, b: (a | b) ^ MASK, '00 1'),
    '$_XOR_': ('AB', lambda a, b: a ^ b, '10 1\n01 1'),
    '$_XNOR_': ('AB', lambda a, b: a ^ b ^ MASK, '11 1\n00 1'),
    '$_ANDNOT_': ('AB', lambda a, b: a & ~b & MASK, '10 1'),
    '$_ORNOT_': ('AB', lambda a, b: a | (b ^ MASK), '1- 1\n-0 1'),
    '$_MUX_': ('ABS', lambda a, b, s: (a & ~s | b & s) & MASK, '1-0 1\n-11 1'),
}


def yosys(script, log):
    with open(log, 'w') as f:
        r = subprocess.run([os.path.join(BIN, 'yosys'), '-p', script], stdout=f, stderr=subprocess.STDOUT)
    if r.returncode:
        sys.exit(f'yosys failed: {log}')


class Design:
    """Gates between cut points. A net is a string; '0' and '1' are constants."""

    def __init__(self):
        self.gates = {}                     # output net -> (type, input nets)
        self.flops = {}                     # name -> dict(d, clk, rst, q, init, names)
        self.cuts = {}                      # name -> net: SRAM outputs and top inputs (free variables)
        self.outs = {}                      # name -> net: SRAM inputs and top outputs (compared)

    def add(self, typ, out, ins):
        assert out not in self.gates, out
        self.gates[out] = (typ, ins)

    def flop(self, name, typ, conn, names):
        m = re.match(r'\$_DFF_([PN])(?:([PN])([01]))?_$', typ)
        if not m:
            sys.exit(f'{name}: unexpected storage cell {typ}')
        clk, rst, init = conn['C'], '1', None
        if m[1] == 'N':
            clk = self.inv(clk)
        if m[2] and conn['R'] != ('1' if m[2] == 'N' else '0'):
            rst, init = conn['R'] if m[2] == 'N' else self.inv(conn['R']), int(m[3])
        self.flops[name] = dict(d=conn['D'], clk=clk, rst=rst, q=conn['Q'], init=init, names=names)

    def inv(self, net):
        out = '~' + net
        self.gates.setdefault(out, ('$_NOT_', (net,)))
        return out

    def order(self):
        """Gates in topological order; the free nets must be cut points."""
        free = {'0', '1'} | set(self.cuts.values()) | {f['q'] for f in self.flops.values()}
        seen, out = set(free), []
        for root in list(self.gates):
            stack = [root]
            while stack:
                n = stack[-1]
                if n in seen:
                    stack.pop()
                    continue
                if n not in self.gates:
                    self.gates[n] = ('undriven', ())
                todo = [i for i in self.gates[n][1] if i not in seen]
                if todo:
                    if len(stack) > 100000:
                        sys.exit(f'combinational loop at {n}')
                    stack += todo
                else:
                    seen.add(n)
                    out.append(n)
                    stack.pop()
        self.topo = out

    def simulate(self, free):
        v = {'0': 0, '1': MASK, **free}
        for n in self.topo:
            t, ins = self.gates[n]
            v[n] = 0 if t == 'undriven' else FN[t][1](*(v[i] for i in ins))
        return v


def load(path):
    with open(path) as f:
        return json.load(f)['modules']


def bits_of(name, bits):
    return [(name if len(bits) == 1 else f'{name}[{i}]', b) for i, b in enumerate(bits)]


def aliases(mod):
    out = {}
    for name, n in mod['netnames'].items():
        if name[0] != '$' and not re.fullmatch(r'_\d+_', name):
            off = n.get('offset', 0)
            for i, b in enumerate(n['bits']):
                out.setdefault(b, set()).add(f'{name}[{i + off}]' if len(n['bits']) > 1 or off else name)
                if len(n['bits']) == 1 and not off:     # write_verilog may split a word into bits
                    out[b].add(name + '[0]')
    return out


def frame(des, mod, macros):
    """Top-level ports and SRAM pins as cut points."""
    s = str
    for p, port in mod['ports'].items():
        for name, b in bits_of(p, port['bits']):
            (des.cuts if port['direction'] == 'input' else des.outs)[name] = s(b)
    for cname, c in mod['cells'].items():
        if c['type'].startswith('RM_IHPSG13'):
            for p, bits in c['connections'].items():
                outp = macros[c['type']]['ports'][p]['direction'] == 'output'
                for name, b in bits_of(p, bits):
                    if outp:
                        des.cuts[f'{cname}.{name}'] = s(b)
                    else:
                        des.outs[f'{cname}.{name}'] = s(b)


def read_rtl(work):
    cfg = open(os.path.join(ROOT, 'src', 'config.json')).read()
    files = re.search(r'source_files:\n((?:\s+(?:#.*|- .*)\n)+)', open(os.path.join(ROOT, 'info.yaml')).read())[1]
    files = [os.path.join(ROOT, 'src', f) for f in re.findall(r'- "?([^"\s#]+)', files)]
    defs = re.search(r'"VERILOG_DEFINES":\s*\[(.*?)\]', cfg, re.S)
    defs = ' '.join('-D' + d for d in re.findall(r'"([^"]+)"', defs[1])) if defs else ''
    out = os.path.join(work, 'rtl.json')
    yosys(f'read_verilog -lib {ROOT}/harden/stubs/*.v; read_verilog -sv {defs} -I{ROOT}/src {" ".join(files)}; '
          f'hierarchy -check -top {TOP}; proc; flatten; opt_clean; memory -nomap; memory_map; opt_expr; opt_clean; '
          'dffunmap; techmap; simplemap; dfflegalize -cell $_DFF_?_ x -cell $_DFF_?N?_ x; '
          f'opt_expr -mux_undef -undriven; opt_clean; check; write_json {out}', os.path.join(work, 'rtl.log'))
    mods = load(out)
    mod, des = mods[TOP], Design()
    names = aliases(mod)
    for cname, c in mod['cells'].items():
        if c['type'] in mods or c['type'] == '$scopeinfo':
            continue                        # the SRAM macros are cut in frame()
        conn = {p: (str(b[0]) if b[0] != 'x' else '0') for p, b in c['connections'].items()}
        if c['type'].startswith('$_DFF'):
            nn = names.get(c['connections']['Q'][0], {cname})
            des.flop(min(nn), c['type'], conn, nn)
        elif c['type'] in FN:
            des.add(c['type'], conn['Y'], tuple(conn[p] for p in FN[c['type']][0]))
        else:
            sys.exit(f'RTL cell {c["type"]} is not mapped')
    frame(des, mod, mods)
    return des


def read_gate(work, netlist, tag):
    out = os.path.join(work, tag + '.json')
    yosys(f'read_liberty -overwrite -ignore_miss_func {LIB}; proc; simplemap; opt_clean; read_verilog -lib {ROOT}/harden/stubs/*.v; '
          f'read_verilog {netlist}; setattr -mod -set keep_hierarchy 1 sg13cmos5l_*; hierarchy -top {TOP}; flatten; write_json {out}', os.path.join(work, tag + '.log'))
    mods = load(out)
    mod, des = mods[TOP], Design()
    names = aliases(mod)
    skipped = {}
    for cname, c in mod['cells'].items():
        cell = mods.get(c['type'])
        if cell is None or not cell['cells']:
            if c['type'].startswith('RM_IHPSG13') or c['type'] == '$scopeinfo':
                continue
            driven = [p for p in c['connections'] if cell and cell['ports'][p]['direction'] == 'output']
            tie = re.search(r'tie(hi|lo)', c['type'])
            if tie:
                des.add('$_BUF_', str(c['connections'][driven[0]][0]), ('1' if tie[1] == 'hi' else '0',))
            elif cell and any(o['direction'] == 'output' for o in cell['ports'].values()):
                port = {b: str(c['connections'][p][0]) for p, o in cell['ports'].items()
                        for b in o['bits'] if o['direction'] == 'input' and p in c['connections']}
                for p in driven:            # a buffer in the library is a wire in yosys
                    b = cell['ports'][p]['bits'][0]
                    des.add('$_BUF_', str(c['connections'][p][0]), (b if b in ('0', '1') else port[b],))
            else:
                skipped[c['type']] = skipped.get(c['type'], 0) + 1
            continue
        net = {'0': '0', '1': '1', 'x': '0'}
        for p, o in cell['ports'].items():
            if p in c['connections'] and c['connections'][p]:
                net[o['bits'][0]] = str(c['connections'][p][0])
        for iname, i in cell['cells'].items():
            conn = {p: net.setdefault(b[0], f'{cname}.{b[0]}') for p, b in i['connections'].items()}
            if i['type'].startswith('$_DFF'):
                des.flop(cname, i['type'], conn, names.get(c['connections']['Q'][0], set()))
            elif i['type'] in FN:
                des.add(i['type'], conn['Y'], tuple(conn[p] for p in FN[i['type']][0]))
            else:
                sys.exit(f'{c["type"]}: cell {i["type"]} is not mapped')
        for p, o in cell['ports'].items():  # an output that is another pin's wire
            if o['direction'] == 'output' and p in c['connections'] and c['connections'][p]:
                y = str(c['connections'][p][0])
                if net[o['bits'][0]] != y:
                    des.add('$_BUF_', y, (net[o['bits'][0]],))
    for f in des.flops.values():            # a reset pin on a tie cell (perhaps behind buffers) is no reset
        n, high = f['rst'], True
        while n in des.gates and des.gates[n][0] in ('$_BUF_', '$_NOT_'):
            high ^= des.gates[n][0] == '$_NOT_'
            n = des.gates[n][1][0]
        if n == ('1' if high else '0'):
            f['rst'], f['init'] = '1', None
    frame(des, mod, mods)
    return des, skipped


def recoded(log):
    """The state machines yosys re-encoded: signal -> {state: bit}."""
    out = {}
    for m in re.finditer(r"Recoding FSM `\$fsm\$\\(\S+?)\$\d+' .*?\n.*one-hot.*\n((?:  [01]+ -> [-1]+\n)+)", log):
        out[m[1]] = {int(a, 2): len(b) - 1 - b.index('1') for a, b in re.findall(r'  ([01]+) -> ([-1]+)', m[2])}
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('netlist')
    ap.add_argument('synth', help="the synthesis step's netlist; its log, or the part on state machines, lies beside it")
    ap.add_argument('--work', default=os.path.join(HERE, 'work'))
    a = ap.parse_args()
    os.makedirs(a.work, exist_ok=True)
    rtl = read_rtl(a.work)
    synth, _ = read_gate(a.work, a.synth, 'synth')
    gate, skipped = read_gate(a.work, a.netlist, 'gate')
    log = a.synth[:-2] + '.log'             # gds/ (harden/collect.sh), or a LibreLane step
    if not os.path.exists(log):
        log = os.path.join(os.path.dirname(a.synth), 'yosys-synthesis.log')
    fsms = recoded(open(log).read())
    print(f'RTL: {len(rtl.flops)} registers, {len(rtl.gates)} gates; netlist: {len(gate.flops)}, {len(gate.gates)}; '
          f'cells without logic: {skipped}')
    if set(gate.flops) != set(synth.flops):
        sys.exit('layout added or removed registers: ' + str(list(set(gate.flops) ^ set(synth.flops))[:10]))
    if set(rtl.outs) != set(gate.outs):
        sys.exit('ports differ: ' + str(sorted(set(rtl.outs) ^ set(gate.outs))[:10]))

    # 1. Pair registers by name.
    by_name = {n: r for r, f in rtl.flops.items() for n in f['names']}
    pair, onehot, left_g = {}, {}, []       # gate flop -> (rtl flop, inverted); gate flop -> (signal, states)
    for g, f in synth.flops.items():
        hit = None
        for n in sorted(f['names']):
            m = re.fullmatch(r'(.*)\[(\d+)\]', n)
            if m and m[1] in fsms:
                onehot[g] = (m[1], [s for s, b in fsms[m[1]].items() if b == int(m[2])])
                hit = True
                break
            if n in by_name:
                hit = by_name[n]
                pair[g] = hit
                break
        if hit is None:
            left_g.append(g)
    used = set(pair.values())
    if len(used) != len(pair):
        sys.exit('two netlist registers have one RTL name')
    fsm_bits = {r for s in fsms for r in rtl.flops for n in rtl.flops[r]['names'] if re.fullmatch(re.escape(s) + r'(\[\d+\])?', n)}
    left_r = [r for r in rtl.flops if r not in used and r not in fsm_bits]
    if not any(k[0] in fsms for k in onehot.values()):
        fsms = {}
    # The code words of a re-encoded machine that found no name (state 0's bit is stored inverted).
    for s, code in fsms.items():
        have = {st for sig, sts in onehot.values() if sig == s for st in sts}
        for st in code:
            if have and st not in have:
                left_r.append((s, st))
    print(f'by name: {len(pair)} registers, {len(onehot)} one-hot state bits; '
          f'{len(left_g)} netlist and {len(left_r)} RTL registers left')

    def init_r(r):
        if isinstance(r, tuple):
            bits = [rtl.flops[f'{r[0]}[{i}]']['init'] for i in range(4)]
            return int(sum(b << i for i, b in enumerate(bits)) == r[1])
        return rtl.flops[r]['init']

    # 2. Pair the rest by simulation: unpaired registers at their reset value,
    #    paired ones random; equal register inputs make a pair.
    rng = random.Random(1)
    rtl.order()
    gate.order()
    const = {}                              # RTL registers that never leave their reset value (0 without one)
    twin = {}                               # RTL registers equal to another one

    def sims():
        fr, fg = {}, {}
        for n in set(rtl.cuts) | set(gate.cuts):    # an SRAM output one side leaves open is still free
            fr[rtl.cuts.get(n, '')] = fg[gate.cuts.get(n, '')] = rng.getrandbits(N)
        vr = {}
        for r, f in rtl.flops.items():
            vr[r] = MASK * (f['init'] or 0) if r in left_r or r in const else rng.getrandbits(N)
        for r, o in twin.items():
            vr[r] = vr[o]
        for r, f in rtl.flops.items():
            fr[f['q']] = vr[r]
        for g, f in gate.flops.items():
            if g in pair:
                fg[f['q']] = value(vr, pair[g]) ^ (MASK if inverted(g, pair[g]) else 0)
            elif g in onehot:
                fg[f['q']] = value(vr, (onehot[g][0], onehot[g][1][0]))
            else:
                fg[f['q']] = MASK * (f['init'] or 0)
        return rtl.simulate(fr), gate.simulate(fg)

    def value(v, r):
        """An RTL register's value, or that of 'signal s is in state st'."""
        if not isinstance(r, tuple):
            return v[r]
        out = MASK
        for i in range(4):
            b = v[f'{r[0]}[{i}]']
            out &= b if r[1] >> i & 1 else b ^ MASK
        return out

    def next_r(v, r):
        if not isinstance(r, tuple):
            return v[rtl.flops[r]['d']]
        return value({f'{r[0]}[{i}]': v[rtl.flops[f'{r[0]}[{i}]']['d']] for i in range(4)}, r)

    def inverted(g, r):
        i, j = gate.flops[g]['init'], init_r(r)
        return i is not None and j is not None and i != j

    # A bit of a word whose other bits have names: yosys numbers a word's
    # registers in order. Simulation seldom reaches the write of such a word.
    number = {g: int(m[1]) for g in gate.flops for m in [re.fullmatch(r'_(\d+)_', g)] if m}
    owner = {r: g for g, r in pair.items()}
    by_number = {number[g]: g for g in left_g if g in number}
    neighbours = 0
    for r in [r for r in left_r if isinstance(r, str)]:
        m = re.fullmatch(r'(.*)\[(\d+)\]', r)
        sib = [(abs(k - int(m[2])), k) for k in range(64) if f'{m[1]}[{k}]' in owner] if m else []
        if sib:
            k = min(sib)[1]
            g = by_number.get(number[owner[f'{m[1]}[{k}]']] + int(m[2]) - k)
            if g in left_g:
                pair[g] = r
                left_g.remove(g)
                left_r.remove(r)
                neighbours += 1

    for r in [r for r in left_r if not isinstance(r, str)]:     # and the bits of a one-hot code
        bit = fsms[r[0]][r[1]]
        near = {fsms[s][sts[0]]: g for g, (s, sts) in onehot.items() if s == r[0]}
        k = min(near, key=lambda b: abs(b - bit))
        g = by_number.get(number[near[k]] + bit - k)
        if g in left_g:
            pair[g] = r
            left_g.remove(g)
            left_r.remove(r)
            neighbours += 1

    def last_one():
        """On each clock, the last register that resets to 1."""
        n = 0
        for clk in ('clk', 'ui_in[0]'):
            gs = [g for g in left_g if synth.flops[g]['clk'] == synth.cuts[clk]]
            rs = [r for r in left_r if isinstance(r, str) and rtl.flops[r]['init'] and rtl.flops[r]['clk'] == rtl.cuts[clk]]
            if len(gs) == len(rs) == 1:
                pair[gs[0]] = rs[0]
                left_g.remove(gs[0])
                left_r.remove(rs[0])
                n += 1
        return n

    while left_g or left_r:
        vr, vg = sims()
        sig = {}
        for r in left_r:
            d, i = next_r(vr, r), init_r(r) or 0
            sig.setdefault(d ^ (MASK * i), []).append(r)
        new = 0
        for g in list(left_g):
            s = vg[gate.flops[g]['d']] ^ (MASK * (gate.flops[g]['init'] or 0))
            if s and len(sig.get(s, [])) == 1:
                pair[g] = sig.pop(s)[0]
                left_g.remove(g)
                left_r.remove(pair[g])
                new += 1
        if not left_g:                      # RTL registers the netlist does not have
            for r in sig.pop(0, []):        # (one without a reset is constant after its first clock)
                const[r] = init_r(r) or 0
                left_r.remove(r)
                new += 1
            seen = {vr[rtl.flops[r]['d']]: r for r in used}
            for r in list(left_r):
                o = seen.get(next_r(vr, r))
                if o and init_r(o) == init_r(r):
                    twin[r] = o
                    left_r.remove(r)
                    new += 1
        if not new:
            new = last_one()
            neighbours += new
        if not new:
            break
    if left_g:
        sys.exit(f'{len(left_g)} netlist registers found no partner: {left_g[:8]}; RTL: {left_r[:20]}')

    # 3. The two halves as BLIF: the same inputs (RTL registers, SRAM outputs, ports), the same outputs.
    regs = [r for r in rtl.flops if r not in const and r not in twin]
    pis = sorted(set(rtl.cuts) | set(gate.cuts)) + ['q:' + r for r in regs]
    pos = []

    def write(path, des, is_rtl):
        lines, k = [], [0]

        def gate_(t, ins):
            k[0] += 1
            lines.append(f'.names {" ".join(ins)} t{k[0]}\n{FN[t][2]}')
            return f't{k[0]}'

        def nm(n):
            return {'0': 'const0', '1': 'const1'}.get(n, 'n' + re.sub(r'[^\w~.$:]', '_', n))

        def state(s, st, q):
            t = 'const1'
            for i in range(4):
                b = q(f'{s}[{i}]')
                t = gate_('$_AND_', (t, b if st >> i & 1 else gate_('$_NOT_', (b,))))
            return t

        lines.append('.names const0\n.names const1\n1')
        idx = {p: f'i{i}' for i, p in enumerate(pis)}
        for n, net in des.cuts.items():
            lines.append(f'.names {idx[n]} {nm(net)}\n1 1')

        def q(r):
            r = twin.get(r, r)
            return f'const{const[r]}' if r in const else idx['q:' + r]

        if is_rtl:
            for r, f in des.flops.items():
                lines.append(f'.names {q(r)} {nm(f["q"])}\n1 1')
        else:
            for g, f in des.flops.items():
                r = pair.get(g) or (onehot[g][0], onehot[g][1][0])
                s = state(*r, q) if isinstance(r, tuple) else q(r)
                lines.append(f'.names {s} {nm(f["q"])}\n{0 if inverted(g, r) else 1} 1')
        for n in des.topo:
            t, ins = des.gates[n]
            if t == 'undriven':
                print(f'undriven: {n} in {os.path.basename(path)}')
                lines.append(f'.names {nm(n)}')
            else:
                lines.append(f'.names {" ".join(nm(i) for i in ins)} {nm(n)}\n{FN[t][2]}')
        def below(limit, bits):
            """The word held in these nets is less than limit."""
            t = 'const0'
            for v in range(limit):
                u = 'const1'
                for i, b in enumerate(bits):
                    u = gate_('$_AND_', (u, b if v >> i & 1 else gate_('$_NOT_', (b,))))
                t = gate_('$_OR_', (t, u))
            return t

        words = {s: [r for i in range(8) for r in [by_name.get(f'{s}[{i}]')] if r] for s in BELOW}
        inside = 'const1'
        for s, limit in BELOW.items():
            inside = gate_('$_AND_', (inside, below(limit, [q(r) for r in words[s]])))
        outs = [(f'o:{n}', nm(des.outs[n])) for n in sorted(des.outs)]
        for g in sorted(gate.flops):
            r = pair.get(g) or (onehot[g][0], onehot[g][1][0])
            names = [f'{r[0]}[{i}]' for i in range(4)] if isinstance(r, tuple) else [r]
            if is_rtl:
                d = state(*r, lambda n: nm(rtl.flops[n]['d'])) if isinstance(r, tuple) else nm(rtl.flops[r]['d'])
                clk, rst = nm(rtl.flops[names[0]]['clk']), nm(rtl.flops[names[0]]['rst'])
            else:
                f = gate.flops[g]
                d, clk, rst = nm(f['d']), nm(f['clk']), nm(f['rst'])
                d = gate_('$_NOT_', (d,)) if inverted(g, r) else d
            outs += [(f'd:{g}', d), (f'clk:{g}', clk), (f'rst:{g}', rst)]
        for r in sorted(const) + sorted(twin):      # on the RTL's side alone: they keep their relation
            if is_rtl:
                outs.append((f'keep:{r}', nm(rtl.flops[r]['d'])))
            elif r in const:
                outs.append((f'keep:{r}', f'const{const[r]}'))
            else:                                   # its twin's input, which d: proves for the netlist too
                g = owner[twin[r]]
                d = nm(gate.flops[g]['d'])
                outs.append((f'keep:{r}', gate_('$_NOT_', (d,)) if inverted(g, twin[r]) else d))
        outs = [(n, gate_('$_AND_', (net, inside))) for n, net in outs]
        for s, limit in BELOW.items():
            nxt = below(limit, [nm(rtl.flops[r]['d']) for r in words[s]]) if is_rtl else 'const1'
            outs.append((f'range:{s}', gate_('$_AND_', (nxt, inside))))
        head = [f'.model {"rtl" if is_rtl else "gate"}', '.inputs ' + ' '.join(idx[p] for p in pis)]
        pos[:] = [n for n, _ in outs]
        head.append('.outputs ' + ' '.join(f'z{i}' for i in range(len(outs))))
        for i, (_, s) in enumerate(outs):
            lines.append(f'.names {s} z{i}\n1 1')
        with open(path, 'w') as f:
            f.write('\n'.join(head + lines) + '\n.end\n')

    for r in fsm_bits:                      # a state register the netlist never had
        if r not in used and not any(re.match(re.escape(s) + r'\b', r) for s, _ in onehot.values()):
            sys.exit(f'state register {r} has no partner')
    bad = [g for g, r in pair.items() if (gate.flops[g]['init'] is None) != (init_r(r) is None)]
    for s in BELOW:
        if any(rtl.flops[r]['init'] != 0 for r in (by_name[f'{s}[{i}]'] for i in range(3))):
            sys.exit(f'{s} does not reset to 0')
    if bad:
        sys.exit(f'a register with a reset is paired with one without: {bad[:5]}')
    for g, (s, sts) in onehot.items():
        if init_r((s, sts[0])) != gate.flops[g]['init']:
            sys.exit(f'{g}: wrong reset state')
    owner = {r: g for g, r in pair.items()}
    for r, o in twin.items():
        if any(rtl.flops[r][k] != rtl.flops[o][k] for k in ('clk', 'rst', 'init')):
            sys.exit(f'{r} and {o} have different clocks or resets')
    unread = left_r
    print(f'paired by simulation: {len(pair) - len(used) - neighbours}, by position: {neighbours}; RTL registers constant: {len(const)}, merged: {len(twin)}; '
          f'without a partner: {len(unread)} {unread[:12]}')
    write(os.path.join(a.work, 'rtl.blif'), rtl, True)
    write(os.path.join(a.work, 'gate.blif'), gate, False)
    with open(os.path.join(a.work, 'outputs.txt'), 'w') as f:
        f.write('\n'.join(f'z{i} {n}' for i, n in enumerate(pos)) + '\n')
    r = subprocess.run([os.path.join(BIN, 'yosys-abc'), '-c', 'cec -n rtl.blif gate.blif'],
                       cwd=a.work, capture_output=True, text=True)
    ok = 'Networks are equivalent' in r.stdout
    with open(os.path.join(a.work, 'cec.log'), 'w') as f:
        f.write(r.stdout + r.stderr)
    for m in re.finditer(r'failed for.*?:((?:\s+(?:po|z)\d+)+)', r.stdout):
        named = [int(re.sub(r'\D', '', w)) for w in m[1].split()]
        print('differ:', [pos[i] for i in named])
    print(f'{"PROVEN" if ok else "NOT PROVEN"}: {len(pos)} functions ({len(gate.flops)} registers x input, clock and reset, '
          f'{len(rtl.outs)} SRAM pins and outputs, {len(const)} constant registers, {len(BELOW)} pointer ranges)')
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
