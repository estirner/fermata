# The layout: area, floorplan and timing

The full design fits 8x4 tiles, hardened with the tools and versions of Tiny
Tapeout's `ttihp27a` action. This is the layout in `gds/`, of 22 December 2026:

| Check | Result |
|---|---|
| Detailed routing | 0 violations |
| Design rules (KLayout DRC) | 0 errors |
| Layout against circuit (LVS) | 0 differences |
| Tiny Tapeout's precheck | passes |
| Netlist against RTL | proven equal (`formal/gate`) |
| Setup margin at 60 MHz | +0.38 ns slow corner, +6.67 typical, +9.98 fast |
| Hold margin | +0.28 ns slow corner, +0.14 typical, +0.04 fast |
| Nets over the antenna ratio | 0 (56 in November's layout) |
| Supply drop, as OpenROAD estimates it | under 1 mV |
| Power, as the timing tool estimates it | 22 mW at the typical corner |
| Area | cells fill 57 percent of what the SRAMs leave free |

Three kinds of warning remain. At the slow corner 23 SRAM input pins see
edges of up to 1.07 ns, where the SRAM's timing tables end at 0.60 ns; those
SRAMs still have at least 1.6 ns of setup margin. Six SRAM outputs drive up to
14 percent more wire than their tables cover. Four nets have more than eight
loads.

## What fills the chip

| Part | Area (um2) |
|---|---|
| Lane 0, with the reply engine | 136,377 |
| Lane 1, without it | 78,403 |
| Core: four harts, safepoints, triggers | 110,630 |
| Pins | 46,003 |
| Debug module and JTAG transport | 35,165 |
| Five SRAM macros | 344,309 |
| The die, 8x4 tiles, 1724.16 x 710.64 um | 1,225,264 |

The logic figures are from synthesis on 2026-11-14 (typical corner); layout
adds buffers and drive strength. Lane 1 lost its reply engine to save about
29,000 um2, because Ethernet needs no automatic replies.

## One horizontal layer decides everything

This process gives signals three layers, and only one of them, Metal3, runs
horizontally. (Metal1 is also horizontal, but it belongs to the cells: see
the lessons.) The SRAM macros fill Metal1 to Metal3, so a wire can cross one
only on Metal4, where it meets the macro's supply columns. The floorplan
therefore has one job: no signal should ever want to cross a macro.

"Overflow" below is global routing's count of wires beyond capacity.
Detailed routing is the step that must end with 0 violations.

| Floorplan | What changed | Overflow | Detailed routing |
|---|---|---|---|
| first | macros on the left, as in the 6x4 trial | 27,488 | not run |
| A | every macro 435 um to the right | 12,993 | not run |
| B | A, less dense (58 percent) | 11,174 | not run |
| D | the SRAMs grouped on the right, pins facing a shared channel | 20,561 | not run |
| B2 | B, aligned to the power grid | 14,147 | stuck at about 8,000 |
| E2 | the data SRAM back on a die edge, so every macro is on one | 2,687 | about 450 |
| E6 | a 12 um strip without cells along every macro's pins | 2,328 | 96 |
| E7 | E6, signals also on Metal1 | 1,392 | 30, but see below |
| E11 | no cells in the pockets that macros wall off | 767 | 7 |
| E13 | the two register files aligned | 71 | 0 after 6 passes |

## What the study taught

1. **A macro belongs on a die edge.** In B2 the data SRAM stood in the middle
   of the logic. 6,816 of its 7,984 Metal4 shorts lay over that one macro,
   from 59 nets that had to cross it. Back on the edge, the overflow fell to a
   fifth.
2. **Cells in a pocket drag wires across macros.** 104 cells sat in slivers
   between macros and the die edge, and every net to them crossed a macro.
   Blocking those pockets took the violations left after eight routing passes
   from 2,440 to 123, and to 7 at the end.
3. **Metal1 is not free, although the router says so.** E7 and the first full
   run routed signals on it, and the router reported a clean result. KLayout
   then found 8,442 design-rule errors, and the circuit check (LVS) 3,417
   wrong nets: the cells' outlines do not show all of their own Metal1. The
   final chip keeps signals on Metal2 to Metal4.
4. **Two runs with the same settings differ more than most settings do.**
   Placements vary from run to run, so a change of less than about a factor
   of two in one probe proved nothing.
5. **Probe before the full run.** `harden/probe.sh` stops after any step, and
   starts from a saved one. Global routing answers in five minutes what a full
   run answers in hours.

## Timing

The clock is 60 MHz because it divides both a low-speed USB bit (40 clocks)
and a 10BASE-T half-bit (3 clocks). Static timing analysis covers three
corners; the slow one (1.08 V, 125 C) decides setup and the fast one
(1.32 V, -40 C) hold.

- **The pipeline was cut for it.** The first core missed the slow corner by
  4.62 ns, because every decision waited for the register file, whose SRAM
  answers only after 5.6 ns. Now the execute stage does only what the data
  SRAM needs, and the write-back stage decides everything else. In December
  the slowest path left, the range check on jumps, moved there too. Both
  changes are proven to alter nothing (`formal/xw`, `formal/iow`,
  `formal/addr`).
- **The wires are heavier than the tools assume.** LibreLane takes each
  layer's capacitance from the technology file. The sign-off extraction finds
  1.8 times that on the median net, so repair saw slack that did not exist
  (+0.24 ns estimated, -2.55 ns at sign-off). `src/config.json` uses 1.6 times
  (`LAYERS_RC`). OpenROAD's own settings for IHP's sister process use 1.8 to 2.0.
- **Repair needs a margin.** After global routing the flow repairs to 2.0 ns
  of setup slack, because sign-off comes out up to 1.7 ns worse than the
  estimate on this floorplan.
- **Hold is checked with 0.1 ns of clock uncertainty** (`src/fermata.sdc`).
  LibreLane's 0.25 ns, meant for setup, had put 1,095 delay cells into the
  6x4 trial; the clock's skew there was 0.05 ns.
- **The debug port has a clock of its own**, TCK, which was not constrained
  until December. The November layout had 1.26 ns of skew on it and 0.01 ns of
  hold margin; now it has 0.9 ns, and hold is met with the clock's uncertainty
  counted.

## The power grid

The 2-port and 1-port SRAMs carry supply columns on Metal4 at different
pitches (17.68 and 11.24 um). A power stripe may cross a macro only on one of
its own columns. The flow has no step for that, so `harden/fermata_pdn.py`
adds one: each stripe runs until it meets a macro without a matching column.
OpenROAD's `check_power_grid` then verifies that every cell row reaches both
supplies.

After routing, OpenROAD checks the grid again and estimates the voltage drop.
Each SRAM's supply column is two pins, `VDD!` and `VDDARRAY!`, and our stripes
join them across a gap of about 6 um. The macro's abstract marks that gap as
blocked, so the check called all 47 crossings shorts and stopped the run. The
macro's real layout has no metal there. `harden/sram_gaps.py` compares each gap
with the real layout and opens the empty ones, for this one check; routing,
DRC and LVS use the foundry's files. (Magic, which also reads the abstracts,
reports 118 overlaps in the same 47 places.) With the gaps open the check still
refuses a floating stripe and a stripe moved off its column.

## Reproducing it

`BUILD.md` has the commands. The tools, the process kit and their versions
are those of Tiny Tapeout's `ttihp27a` action.
