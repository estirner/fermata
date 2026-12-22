"""A hardening probe's routing outlook: global routing's overflow table and the
global-routing guide boxes that fall inside a macro's interior, per macro and
layer. The macros obstruct Metal1-4 inside (their LEFs), so guides there
send detailed routing across them: in probe B2 such crossings over the data
SRAM drew 6,816 Metal4 shorts (docs/layout.md).

usage: python3 harden/probe_report.py runs/probeE1
"""
import collections
import glob
import json
import os
import re
import sys

SIZE = {'RM_IHPSG13_2P_64x32_c2': (702.83, 74.87), 'RM_IHPSG13_1P_1024x16_c2_bm_bist': (236.8, 336.46),
        'RM_IHPSG13_1P_512x32_c2_bm_bist': (416.64, 191.34)}
GCELL = 7.2


def main(run):
    cfg = json.load(open(os.path.join(run, 'resolved.json')))
    rects = {}
    for m, v in cfg['MACROS'].items():
        for inst, p in v['instances'].items():
            x, y = p['location']
            rects[inst] = (x, y, x + SIZE[m][0], y + SIZE[m][1])
    grt = sorted(glob.glob(os.path.join(run, '*-openroad-globalrouting', '*.log')))
    if grt:
        t = open(grt[-1]).read()
        i = t.rfind('Final congestion report')
        print('\n'.join(t[i:].splitlines()[:9]))
    guides = sorted(glob.glob(os.path.join(run, '*', 'after_grt.guide')))
    if not guides:
        return
    g = guides[-1]
    count = collections.Counter()
    nets = collections.defaultdict(set)
    cur = None
    for line in open(g):
        s = line.split()
        if len(s) == 1 and s[0] not in '()':
            cur = s[0]
        elif len(s) == 5:
            x1, y1, x2, y2 = (int(a) / 1000 for a in s[:4])
            for inst, (a, b, c, d) in rects.items():
                if x1 >= a + GCELL and x2 <= c - GCELL and y1 >= b + GCELL and y2 <= d - GCELL:
                    count[(inst, s[4])] += 1
                    nets[inst].add(cur)
    print(f'guide boxes inside macros ({os.path.relpath(g, run)}):')
    for inst in rects:
        per = {lay: n for (i, lay), n in count.items() if i == inst}
        print(f'  {inst:16s} {sum(per.values()):5d} boxes, {len(nets[inst]):4d} nets  {per}')


if __name__ == '__main__':
    main(sys.argv[1])
