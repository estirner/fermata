"""Metal4 power stripes for Fermata's SRAM macros (an OpenROAD odb script).

Runs after OpenROAD.GeneratePDN as the step Fermata.SramStripes
(librelane_plugin_fermata.py). The tile's power grid is Metal4 stripes over
Metal1 rails, but nothing may cross an IHP SRAM macro on Metal4 except on one
of its own supply columns: VDD! and VDDARRAY! columns take VPWR, VSS! columns
take VGND. This script

1. reads every SRAM instance's Metal4 supply columns from its master, so any
   macro of the family works (1P and 2P, any size, orientation N or FS);
2. removes every tile stripe that overlaps a macro's x range;
3. picks columns on each macro, a VPWR column every PICK-th one with the
   nearest VGND column beside it;
4. draws each as a stripe that grows from its macro until it meets a macro
   with no same-net column at that x (stopping short of it) or the core edge,
   with vias down to the Metal1 rails wherever it crosses a standard-cell row
   outside the macros. A stripe that reaches both edges is also a power pin
   (Tiny Tapeout's precheck wants every power pin within 10 um of the top and
   the bottom edge); one that would reach the top beside a signal pin ends
   20 um below it.

Written for Fermata after reading how WilliamZhang20/protocol-emulator
(odb_sram_stripes.py) and Ken Pettit's ihp-um-janestreet-prism (odb_stripes.py)
solved the same problem for one macro type; both are Apache-2.0.
"""
import click
import odb
from reader import click_odb

SUPPLY = {"VDD!": "VPWR", "VDDARRAY!": "VPWR", "VSS!": "VGND"}
LAYER = "Metal4"
STRIPE_W_UM = 2.1          # Tiny Tapeout's pin check wants >= 2.1 um
MARGIN_UM = 2.0            # tile stripes this close to a macro go too
PIN_CLEAR_UM = 3.0         # keep stripes this far from signal pins
TOP_CLEAR_UM = 20.0        # a stripe beside a top-edge signal pin ends this far below the top
STRIPE_GAP_UM = 1.0        # least space between two stripes that run side by side
RAIL_VIAS = ("via1_2_2100_440", "via2_3_2100_440", "via3_4_2100_440")


def is_sram(master):
    return master.isBlock() and master.findMTerm("VSS!") is not None


def columns(inst):
    """{net: [(x0, x1)]} of the instance's Metal4 supply columns, die frame."""
    if inst.getOrient() not in ("R0", "MX"):
        raise click.ClickException(f"{inst.getName()}: orientation {inst.getOrient()} would turn its columns")
    ox = inst.getBBox().xMin()
    out = {"VPWR": set(), "VGND": set()}
    master = inst.getMaster()
    for pin, net in SUPPLY.items():
        mterm = master.findMTerm(pin)
        if mterm is None:
            continue
        for mpin in mterm.getMPins():
            for box in mpin.getGeometry():
                layer = box.getTechLayer()
                if layer is not None and layer.getName() == LAYER and box.yMax() - box.yMin() > box.xMax() - box.xMin():
                    out[net].add((ox + box.xMin(), ox + box.xMax()))
    return {n: sorted(v) for n, v in out.items()}


@click.command()
@click.option("--pick", default=3, type=int, help="use every PICK-th VPWR column of each macro")
@click_odb
def main(reader, pick):
    block, tech = reader.block, reader.tech
    dbu = block.getDefUnits()
    m4 = tech.findLayer(LAYER)
    core = block.getCoreArea()
    ylo, yhi = core.yMin(), core.yMax()
    half_w = int(STRIPE_W_UM * dbu) // 2
    margin, pin_clear, top_clear = int(MARGIN_UM * dbu), int(PIN_CLEAR_UM * dbu), int(TOP_CLEAR_UM * dbu)
    gap = int(STRIPE_GAP_UM * dbu)

    srams = [i for i in block.getInsts() if is_sram(i.getMaster())]
    cols = {i.getName(): columns(i) for i in srams}
    boxes = {i.getName(): i.getBBox() for i in srams}
    pin_x = [(b.xMin(), b.xMax()) for t in block.getBTerms() if t.getSigType() not in ("POWER", "GROUND")
             for p in t.getBPins() for b in p.getBoxes()]
    rail_vias = []
    for prefix in RAIL_VIAS:
        found = [v for v in block.getVias() if v.getName().startswith(prefix)]
        if not found:
            raise click.ClickException(f"no block via named {prefix}* for the rail connections")
        rail_vias.append(found[0])

    def fits(net, x0, x1, name):
        return any(c0 <= x0 and x1 <= c1 for c0, c1 in cols[name][net])

    def extent(net, x0, x1, home):
        """The y range a stripe at [x0, x1] on one of home's columns may cover: it grows from home
        until it meets a macro where [x0, x1] is not one of that macro's `net` columns (stopping
        `margin` short of it) or the core edge. Beside a signal pin it stops TOP_CLEAR_UM below the
        top edge, so the pin's route can drop past its end."""
        hb = boxes[home]
        others = [b for n, b in boxes.items() if n != home and x1 > b.xMin() and x0 < b.xMax()]
        lo, hi = ylo, yhi
        for b in sorted((b for b in others if b.yMax() <= hb.yMin()), key=lambda b: -b.yMax()):
            if not fits(net, x0, x1, names[b]):
                lo = b.yMax() + margin
                break
        for b in sorted((b for b in others if b.yMin() >= hb.yMax()), key=lambda b: b.yMin()):
            if not fits(net, x0, x1, names[b]):
                hi = b.yMin() - margin
                break
        if hi == yhi and any(x1 + pin_clear > p0 and x0 - pin_clear < p1 for p0, p1 in pin_x):
            hi = yhi - top_clear
        return lo, hi

    def centred(c):
        cx = (c[0] + c[1]) // 2
        return cx - half_w, cx + half_w

    # Choose stripes: every pick-th VPWR column of each macro, each with its nearest VGND column.
    # A stripe runs the full height, and is then also a power pin, unless another macro in its x
    # range has no same-net column there: then it stops short of that macro.
    names = {b: n for n, b in boxes.items()}
    chosen = {"VPWR": {}, "VGND": {}}

    def clear(net, s, e):
        """No chosen stripe of either net comes within STRIPE_GAP_UM of s where their y ranges
        overlap, except the same stripe chosen for another macro. Columns of the two SRAM pitches
        can sit a fraction of a micron apart, and stripes from both meet in the gaps between macros."""
        for n, picked in chosen.items():
            for (x0, x1), (lo, hi) in picked.items():
                if n == net and (x0, x1) == s and (lo, hi) == e:
                    continue
                if x0 < s[1] + gap and s[0] < x1 + gap and lo < e[1] and e[0] < hi:
                    return False
        return True
    for inst in srams:
        name = inst.getName()
        vp = [(s, e) for s, e in ((centred(c), extent("VPWR", *centred(c), name)) for c in cols[name]["VPWR"]) if e]
        vg = [(s, e) for s, e in ((centred(c), extent("VGND", *centred(c), name)) for c in cols[name]["VGND"]) if e]
        took = full = skip = 0
        for s, e in vp:
            if skip:
                skip -= 1
                continue
            g = min(vg, key=lambda t: abs(t[0][0] - s[0]), default=None)
            if g is None or abs(g[0][0] - s[0]) > int(12 * dbu):
                continue
            if not clear("VPWR", s, e) or not clear("VGND", *g):
                continue  # another macro's stripe is in the way: try the next column
            chosen["VPWR"][s] = e
            chosen["VGND"][g[0]] = g[1]
            took += 1
            full += e == (ylo, yhi) and g[1] == (ylo, yhi)
            skip = pick - 1
        print(f"[INFO] {name} ({inst.getMaster().getName()}, {inst.getOrient()}): {len(cols[name]['VPWR'])} VPWR / "
              f"{len(cols[name]['VGND'])} VGND columns, {took} pairs taken, {full} of them full height")
        if took < 2:
            raise click.ClickException(f"{name}: only {took} stripe pairs reach it")

    spans = [(b.xMin() - margin, b.xMax() + margin) for b in boxes.values()]
    for net_name in ("VPWR", "VGND"):
        net = block.findNet(net_name)
        swires = list(net.getSWires())
        if not swires:
            raise click.ClickException(f"{net_name} has no special wiring")
        swire = swires[0]
        bpin = next((p for t in net.getBTerms() for p in t.getBPins()), None)
        wires = list(swire.getWires())
        rails = [b for b in wires if b.getTechLayer() is not None and b.getTechLayer().getName() == "Metal1"
                 and b.xMax() - b.xMin() > b.yMax() - b.yMin()]

        def over_macro(x0, x1):
            return any(x1 > s0 and x0 < s1 for s0, s1 in spans)

        # Remove the tile's stripes, their pin shapes and their rail vias in macro x ranges
        removed = 0
        for b in wires:
            layer = b.getTechLayer()
            if layer is not None and layer.getName() == LAYER and over_macro(b.xMin(), b.xMax()):
                odb.dbSBox_destroy(b)
                removed += 1
            elif layer is None and over_macro(b.xMin(), b.xMax()):
                odb.dbSBox_destroy(b)
        if bpin is not None:
            for b in list(bpin.getBoxes()):
                if b.getTechLayer() is not None and b.getTechLayer().getName() == LAYER and over_macro(b.xMin(), b.xMax()):
                    odb.dbBox_destroy(b)

        # Draw the chosen columns over their extents, full-height ones as pins too, with vias to
        # the rails outside the macros
        vias = pins = 0
        for (x0, x1), (lo, hi) in sorted(chosen[net_name].items()):
            odb.dbSBox_create(swire, m4, x0, lo, x1, hi, "STRIPE")
            if bpin is not None and (lo, hi) == (ylo, yhi):
                odb.dbBox_create(bpin, m4, x0, lo, x1, hi)
                pins += 1
            cx = (x0 + x1) // 2
            for r in rails:
                ry = (r.yMin() + r.yMax()) // 2
                inside = any(b.xMin() <= cx <= b.xMax() and b.yMin() <= ry <= b.yMax() for b in boxes.values())
                if r.xMin() <= cx <= r.xMax() and lo <= ry <= hi and not inside:
                    for via in rail_vias:
                        odb.dbSBox_create(swire, via, cx, ry, "STRIPE")
                    vias += 1
        print(f"[INFO] {net_name}: removed {removed} tile stripe pieces over macros, drew {len(chosen[net_name])} "
              f"column stripes ({pins} full height, as pins) with {vias} rail crossings")


if __name__ == "__main__":
    main()
