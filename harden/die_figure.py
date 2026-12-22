"""Draw the finished die with each block's cells in its own colour (docs/die.png).

    harden/die_figure.py RUN_DIR [OUT]       (needs numpy and matplotlib)

Synthesis flattens the design, so a cell no longer says which block it came
from. Registers do: Yosys keeps the RTL name on the net each one drives. A
logic cell gets the block that most of the pins it drives belong to, worked
backwards from the registers and SRAM pins until nothing changes; what stays
undecided, and the clock and reset trees, are drawn grey.
"""
import collections
import glob
import os
import re
import sys

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Patch, Rectangle

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PDK = os.path.expanduser(os.environ.get('PDK_ROOT', '~/.local/share/fermata/pdk-e73adb4'))
TOP = 'tt_um_estirner_fermata'
BLOCKS = [('lane 0', '#257de0', 'soc.io.lane0.'), ('lane 1', '#00b894', 'soc.io.lane1.'),
          ('core (four harts)', '#f47230', 'soc.core.'), ('pins, debug, clock tree, shared', '#c9c7c1', None)]
SRAMS = {'soc.dmem': 'data SRAM\n2 KB', 'soc.imem_even': 'program SRAM\n2 KB', 'soc.imem_odd': 'program SRAM\n2 KB',
         'soc.regs1': 'register file, copy 1', 'soc.regs2': 'register file, copy 2'}
INK, MUTED = '#191919', '#666666'


def sizes(paths):
    out = {}
    for p in paths:
        for m in re.finditer(r'MACRO (\S+)(.*?)END \1', open(p).read(), re.S):
            s = re.search(r'SIZE\s+([\d.]+)\s+BY\s+([\d.]+)', m[2])
            if s:
                out[m[1]] = (float(s[1]), float(s[2]))
    return out


def block_of(name):
    n = name.replace('\\', '')
    for k, (_, _, prefix) in enumerate(BLOCKS[:3]):
        if n.startswith(prefix):
            return k
    return 3 if n.startswith('soc.') else None


def main(run, out):
    text = open(f'{run}/final/def/{TOP}.def').read()
    dbu = int(re.search(r'UNITS DISTANCE MICRONS (\d+)', text)[1])
    w, h = (int(v) / dbu for v in re.search(r'DIEAREA \( 0 0 \) \( (\d+) (\d+) \)', text).groups())
    lef = sizes(glob.glob(f'{PDK}/ihp-sg13cmos5l/libs.ref/*/lef/*.lef'))
    place = {}
    for m in re.finditer(r'^\s*- (\S+) (\S+) .*?(?:PLACED|FIXED) \( (\d+) (\d+) \) (\S+)', text[text.index('\nCOMPONENTS'):text.index('\nEND COMPONENTS')], re.M | re.S):
        if m[2] in lef:
            place[m[1].replace('\\', '')] = (m[2], int(m[3]) / dbu, int(m[4]) / dbu, m[5])

    nets = {}
    body = text[text.index('\nNETS'):text.index('\nEND NETS')]
    outpin = re.compile(r'^(Y|X|Q|Q_N|L_HI|L_LO|A_DOUT.*|B_DOUT.*)$')
    drives, loads = {}, collections.defaultdict(list)
    for m in re.finditer(r'\n\s*- (\S+)((?:\s*\( \S+ \S+ \))+)', body):
        net, pins = m[1].replace('\\', ''), re.findall(r'\( (\S+) (\S+) \)', m[2])
        for inst, pin in pins:
            inst = inst.replace('\\', '')
            if inst != 'PIN' and inst in place and outpin.match(pin):
                drives.setdefault(net, inst)
            elif inst != 'PIN':
                loads[net].append(inst)
    del nets
    label = {}
    for net, inst in drives.items():
        k = block_of(net)
        if k is not None and 'dfr' in place[inst][0]:
            label[inst] = k
    flops = dict(label)
    fan = collections.defaultdict(list)
    for net, inst in drives.items():
        fan[inst] += loads[net]
    for _ in range(40):
        changed = 0
        for inst, outs in fan.items():
            if inst in flops or inst in SRAMS or len(outs) > 64:
                continue
            votes = collections.Counter(label[o] if o in label else 2 for o in outs if o in label or o in SRAMS)
            if votes:
                k = votes.most_common(1)[0][0]
                changed += label.get(inst) != k
                label[inst] = k
        if not changed:
            break

    fig, ax = plt.subplots(figsize=(11, 5.3), dpi=170)
    count = collections.Counter()
    boxes = collections.defaultdict(list)
    for inst, (cell, x, y, _) in place.items():
        if inst in SRAMS or re.search('fill|decap|antenna', cell):
            continue
        k = label.get(inst, 3)
        cw, ch = lef[cell]
        boxes[k].append(((x, y), cw, ch))
        count[k] += cw * ch
    from matplotlib.collections import PatchCollection
    for k in (3, 2, 1, 0):
        ax.add_collection(PatchCollection([Rectangle(*b) for b in boxes[k]], facecolor=BLOCKS[k][1], edgecolor='none', linewidth=0))
    for inst, name in SRAMS.items():
        cell, x, y, _ = place[inst]
        cw, ch = lef[cell]
        ax.add_patch(Rectangle((x, y), cw, ch, facecolor='#f3f2ee', edgecolor=MUTED, linewidth=0.8))
        ax.text(x + cw / 2, y + ch / 2, name, ha='center', va='center', color=INK, fontsize=9)
    ax.add_patch(Rectangle((0, 0), w, h, fill=False, edgecolor=INK, linewidth=0.8))
    ax.set_xlim(-6, w + 6); ax.set_ylim(-6, h + 6); ax.set_aspect('equal'); ax.axis('off')
    ax.plot([0, 200], [-22, -22], color=INK, linewidth=1.5, clip_on=False)
    ax.text(208, -22, '200 um', va='center', color=MUTED, fontsize=9)
    ax.legend(handles=[Patch(facecolor=c, label=n) for n, c, _ in BLOCKS], loc='upper right', bbox_to_anchor=(1.0, -0.015),
              ncol=4, frameon=False, fontsize=9, labelcolor=INK, handlelength=1.1, columnspacing=1.6)
    fig.savefig(out, bbox_inches='tight', facecolor='white', pad_inches=0.12)
    print({BLOCKS[k][0]: round(v) for k, v in count.items()}, f'{len(place)} cells')


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else os.path.join(ROOT, 'docs/die.png'))
