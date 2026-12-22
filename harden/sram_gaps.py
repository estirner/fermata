"""Open the supply-column gaps in the SRAMs' abstracts, for OpenROAD's power check only.

    python3 harden/sram_gaps.py OUT_DIR MACRO.lef MACRO.gds [MACRO2.lef MACRO2.gds ...]

An IHP SRAM's VPWR column is two Metal4 pins, VDD! and VDDARRAY!, with about 6 um
between them, and the abstract (LEF) covers that gap with an obstruction.
Fermata's stripes (harden/fermata_pdn.py) bridge the gap on purpose: both pins
need power. OpenROAD 26 calls any power shape over an obstruction a short
(PSM-0043) and fails the net (PSM-0069).

This writes a copy of each LEF to OUT_DIR without those obstructions, but only
where the macro's real layout (GDS) has no Metal4 at all under them; an
obstruction over real metal stays, and OpenROAD then reports it. Only the step
Fermata.IRDropReport reads the copies. Routing, KLayout's DRC and LVS use the
foundry's files.
"""
import os
import re
import sys

import klayout.db as kdb

PINS = ("VDD!", "VDDARRAY!")
REACH_UM = 0.5             # the obstruction starts and ends this close to the two pins
METAL4 = (50, 0)
RECT = re.compile(r"\s*RECT((?: -?[\d.]+){4}) ;")


def open_gaps(lef_path, gds_path, out_path):
    lines = open(lef_path).read().splitlines(keepends=True)
    name = next(l.split()[1] for l in lines if l.startswith("MACRO "))
    pin = layer = None
    in_obs = False
    pins, obs = [], []     # (pin, box), (line number, box)
    for n, line in enumerate(lines):
        words = line.split()
        if words[:1] == ["PIN"]:
            pin = words[1]
        elif words[:1] == ["END"] and len(words) > 1 and words[1] == pin:
            pin = None
        elif words[:1] == ["OBS"]:
            in_obs = True
        elif words[:1] == ["LAYER"]:
            layer = words[1]
        elif layer == "Metal4" and (m := RECT.match(line)):
            box = tuple(float(v) for v in m[1].split())
            if in_obs:
                obs.append((n, box))
            elif pin in PINS:
                pins.append((pin, box))

    layout = kdb.Layout()
    layout.read(gds_path)
    top = layout.cell(name)
    metal = kdb.Region(top.begin_shapes_rec(layout.layer(*METAL4)))

    drop, kept = set(), 0
    for n, (x0, y0, x1, y1) in obs:
        under = {p for p, b in pins if x0 <= b[0] and b[2] <= x1 and 0 <= y0 - b[3] < REACH_UM}
        over = {p for p, b in pins if x0 <= b[0] and b[2] <= x1 and 0 <= b[1] - y1 < REACH_UM}
        if not (under and over and under != over):
            continue
        if (metal & kdb.Region(kdb.DBox(x0, y0, x1, y1).to_itype(layout.dbu))).is_empty():
            drop.add(n)
        else:
            kept += 1
    with open(out_path, "w") as f:
        f.writelines(l for n, l in enumerate(lines) if n not in drop)
    print(f"[INFO] {name}: {len(drop)} supply gaps opened, {kept} kept closed over real Metal4")


def main():
    out, files = sys.argv[1], sys.argv[2:]
    os.makedirs(out, exist_ok=True)
    for lef, gds in zip(files[::2], files[1::2], strict=True):
        open_gaps(lef, gds, os.path.join(out, os.path.basename(lef)))


if __name__ == "__main__":
    main()
