"""Floorplan variants for the 8x4 hardening probes: a macro placement on top
of a base merged config, with the Metal4 routing obstructions recomputed
over every macro and the placement obstructions given. Checks overlaps, the
core's bounds and the right-edge stripe rule (BUILD.md: keep a macro's right
edge at or below 1709.83 so the tile stripes at 1712.88 and 1716.98 survive,
and a left edge at or above 20.1 for the ones at 12.88 and 16.98).

usage: python3 harden/variant.py BASE.json OUT.json  (placements edited below)
"""
import json
import sys

SIZE = {'RM_IHPSG13_2P_64x32_c2': (702.83, 74.87), 'RM_IHPSG13_1P_1024x16_c2_bm_bist': (236.8, 336.46),
        'RM_IHPSG13_1P_512x32_c2_bm_bist': (416.64, 191.34)}


def make(base, out, place, fp_obs, extra=None, block_m23=False):
    c = json.load(open(base))
    rects = {}
    for m, v in c['MACROS'].items():
        for inst in v['instances']:
            x, y, o = place[inst]
            v['instances'][inst] = {'location': [x, y], 'orientation': o}
            w, h = SIZE[m]
            rects[inst] = (x, y, round(x + w, 2), round(y + h, 2))
    for a in rects:
        x0, y0, x1, y1 = rects[a]
        assert x0 >= 20.1 or x0 < 1, (a, 'left edge strip')
        assert x1 <= 1709.83 and y1 <= 702.35 and y0 >= 11.34, (a, rects[a])
        for b in rects:
            if a < b:
                p, q = rects[a], rects[b]
                assert not (p[0] < q[2] and q[0] < p[2] and p[1] < q[3] and q[1] < p[3]), ('overlap', a, b)
    c['ROUTING_OBSTRUCTIONS'] = [['Metal4', *r] for r in rects.values()]
    if block_m23:
        # Metal3 is solid inside every macro and Metal2 is hundreds of
        # fragments, between which global routing found capacity; detailed
        # routing then crossed the macro on Metal4. Block both over the
        # interior, leaving 2 um open at the pin edge (top for FS, bottom for N).
        for inst, (x0, y0, x1, y1) in rects.items():
            o = place[inst][2]
            r = [x0, y0, x1, round(y1 - 2, 2)] if o == 'FS' else [x0, round(y0 + 2, 2), x1, y1]
            c['ROUTING_OBSTRUCTIONS'] += [['Metal2', *r], ['Metal3', *r]]
    c['FP_OBSTRUCTIONS'] = fp_obs
    c.update(extra or {})
    c['PL_MAX_DISPLACEMENT_Y'] = 300              # legalisation may lift a cell clear of a 336 um macro
    json.dump(c, open(out, 'w'), indent=2)
    for k, r in rects.items():
        print(f'{k:16s} {r}')


if __name__ == '__main__':
    base, out, which = sys.argv[1], sys.argv[2], sys.argv[3]
    R1 = (447.36, 11.34, 'FS')
    IE, IO = (1225.48, 11.34, 'FS'), (1472.76, 11.34, 'FS')
    imem_gap = [1462.28, 11.34, 1472.76, 347.8]
    if which == 'E1':        # the data SRAM top right, beside the core; regs2 shifted left
        make(base, out, {'soc.regs1': (438.72, 11.34, 'FS'), 'soc.regs2': (579.36, 627.48, 'N'),
                         'soc.imem_even': IE, 'soc.imem_odd': IO, 'soc.dmem': (1292.64, 510.30, 'N')},
             [imem_gap, [1282.19, 627.48, 1292.64, 702.35]])
    elif which == 'E2':      # the data SRAM bottom left on the die edge, regs1 beside it
        make(base, out, {'soc.regs1': R1, 'soc.regs2': (650.88, 627.48, 'N'),
                             'soc.imem_even': IE, 'soc.imem_odd': IO, 'soc.dmem': (20.16, 11.34, 'FS')},
             [imem_gap, [436.80, 11.34, 447.36, 86.21]])
    elif which == 'E3':      # E2, and no cells in the gap between regs1 and the instruction banks: cells there
        # reached the banks' pins through the banks on Metal4 (E2's detailed routing, 2026-11-14)
        make(base, out, {'soc.regs1': R1, 'soc.regs2': (650.88, 627.48, 'N'),
                         'soc.imem_even': IE, 'soc.imem_odd': IO, 'soc.dmem': (20.16, 11.34, 'FS')},
             [imem_gap, [436.80, 11.34, 447.36, 86.21], [1150.19, 11.34, 1225.48, 347.8]],
             {'DRT_OPT_ITERS': 64})
    elif which == 'E4':      # E2, with Metal2 and Metal3 also blocked over the macros' interiors
        make(base, out, {'soc.regs1': R1, 'soc.regs2': (650.88, 627.48, 'N'),
                         'soc.imem_even': IE, 'soc.imem_odd': IO, 'soc.dmem': (20.16, 11.34, 'FS')},
             [imem_gap, [436.80, 11.34, 447.36, 86.21]], {'DRT_OPT_ITERS': 64}, block_m23=True)
    elif which == 'E5':      # E4 with global routing's default 50 overflow iterations (the probes had 10)
        make(base, out, {'soc.regs1': R1, 'soc.regs2': (650.88, 627.48, 'N'),
                         'soc.imem_even': IE, 'soc.imem_odd': IO, 'soc.dmem': (20.16, 11.34, 'FS')},
             [imem_gap, [436.80, 11.34, 447.36, 86.21]], {'DRT_OPT_ITERS': 64, 'GRT_OVERFLOW_ITERS': 50},
             block_m23=True)
    elif which == 'E6':      # E2 with a 12 um cell-free strip on every macro's pin side
        place = {'soc.regs1': R1, 'soc.regs2': (650.88, 627.48, 'N'),
                 'soc.imem_even': IE, 'soc.imem_odd': IO, 'soc.dmem': (20.16, 11.34, 'FS')}
        strips = []
        for inst, (x, y, o) in place.items():
            m = next(k for k, v in SIZE.items() if (inst.startswith('soc.regs') and '2P' in k) or
                     (inst.startswith('soc.imem') and '1024' in k) or (inst == 'soc.dmem' and '512' in k))
            w, h = SIZE[m]
            strips.append([x, round(y + h, 2), round(x + w, 2), round(y + h + 12, 2)] if o == 'FS' else
                          [x, round(y - 12, 2), round(x + w, 2), y])
        make(base, out, place, [imem_gap, [436.80, 11.34, 447.36, 86.21]] + strips,
             {'DRT_OPT_ITERS': 64, 'GRT_OVERFLOW_ITERS': 10})
    elif which == 'E7':      # E6, and signals may route on Metal1 (horizontal, free over the filler)
        main_e6 = json.load(open(out.replace('E7', 'E6')))
        c = dict(main_e6)
        c.update({'RT_MIN_LAYER': 'Metal1', 'RT_CLOCK_MIN_LAYER': 'Metal2',
                  'GRT_LAYER_ADJUSTMENTS': [0.6, 0.3, 0.3, 0.3, 0.3]})
        json.dump(c, open(out, 'w'), indent=2)
    elif which == 'E8':      # E7 with a 5 um macro halo and a 4-gcell global-routing macro extension
        c = json.load(open(out.replace('E8', 'E7')))
        c.update({'FP_MACRO_HORIZONTAL_HALO': 5, 'FP_MACRO_VERTICAL_HALO': 5, 'GRT_MACRO_EXTENSION': 4,
                  'PL_MAX_DISPLACEMENT_Y': 400})    # a cell the placer left on the right bank must clear it
        json.dump(c, open(out, 'w'), indent=2)
    elif which == 'E9':      # E7 with global routing's capacity reserve 0.2 on Metal2-4 (Metal1 stays 0.6)
        c = json.load(open(out.replace('E9', 'E7')))
        c.update({'GRT_ADJUSTMENT': 0.2, 'GRT_LAYER_ADJUSTMENTS': [0.6, 0.2, 0.2, 0.2, 0.2]})
        json.dump(c, open(out, 'w'), indent=2)
    else:
        raise SystemExit('variant E1 to E9')
