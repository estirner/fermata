# First clean hardening, 2026-11-09

The output of `harden/summary.py` on the run from commit 5cd729b (the spike's RTL: core, debug module and transport, five SRAMs; no lanes, pin logic or safepoint controller yet). The GDS and logs are kept in `runs/archive/2026-11-09-first-clean/`, which is not in git.

# tt_um_estirner_fermata — runs/wokwi

- Last step: **73 Misc.ReportManufacturability** (`73-misc-reportmanufacturability`), finished, latest file write 2026-11-09 23:16
- Flow: **finished** (`final/metrics.json` written)

## Detailed routing

Source: `45-openroad-detailedrouting/openroad-detailedrouting.log`

3 detailed_route invocations.

### Round 1 (drt-run-0)

| Pass | Violations | Change |
|---|---|---|
| 0 | 10038 |  |
| 1 | 5381 | -4657 |
| 2 | 5048 | -333 |
| 3 | 983 | -4065 |
| 4 | 142 | -841 |
| 5 | 16 | -126 |

Final count after the guide-tiles phase: 0.

### Round 2 (drt-run-1)

| Pass | Violations | Change |
|---|---|---|
| 0 | 991 |  |
| 1 | 186 | -805 |
| 2 | 148 | -38 |
| 3 | 14 | -134 |

Final count after the guide-tiles phase: 0.

### Round 3 (drt-run-2)

| Pass | Violations | Change |
|---|---|---|
| 0 | 91 |  |
| 1 | 26 | -65 |
| 2 | 11 | -15 |

Final count after the guide-tiles phase: 0.

Final violation count: **0** after round 3: routed clean.

## Routing DRC report

Latest: `45-openroad-detailedrouting/drt-run-0/tt_um_estirner_fermata.drc-4.rpt` (1 report found)

142 violations

| Violation type | Count |
|---|---|
| Short | 86 |
| Metal Spacing | 56 |

| Layer | Count |
|---|---|
| Metal2 | 126 |
| Metal3 | 16 |

### Fullest 50 um bins (violation assigned by box centre)

| Bin x, y (um) | Violations | Overlaps |
|---|---|---|
| 800-850, 450-500 | 90 | the standard-cell area |
| 700-750, 400-450 | 30 | the standard-cell area |
| 800-850, 500-550 | 7 | the standard-cell area |
| 550-600, 400-450 | 6 | the standard-cell area |
| 750-800, 450-500 | 4 | the standard-cell area |
| 750-800, 400-450 | 3 | the standard-cell area |
| 600-650, 450-500 | 2 | the standard-cell area |

## KLayout DRC

63-klayout-drc: **0** violations

| Rule | Count |
|---|---|

## LVS

67-netgen-lvs: **0** errors

| Mismatch kind | Count |
|---|---|
| device difference | 0 |
| net difference | 0 |
| property fail | 0 |
| unmatched device | 0 |
| unmatched net | 0 |
| unmatched pin | 0 |

## Timing per corner

Sign-off: `56-openroad-stapostpnr` re-measured every corner after routing; its `state_out.json` numbers are below, with its max-slew and max-cap violation counts.

| Corner | Setup WS (ns) | Setup TNS (ns) | Hold WS (ns) | Hold TNS (ns) | Max slew | Max cap | Measured in |
|---|---|---|---|---|---|---|---|
| nom_fast_1p32V_m40C | 8.243 | 0.000 | 0.109 | 0.000 | 25 | 4 | 56-openroad-stapostpnr — sign-off |
| nom_slow_1p08V_125C | -4.622 | -502.808 | 0.562 | 0.000 | 146 | 4 | 56-openroad-stapostpnr — sign-off |
| nom_typ_1p20V_25C | 3.514 | 0.000 | 0.284 | 0.000 | 42 | 4 | 56-openroad-stapostpnr — sign-off |

## Utilisation

73-misc-reportmanufacturability: total 52.9 %, standard cells 23.9 %

## Power grid

`21-openroad-generatepdn/VGND-grid-errors.rpt`: 161 unconnected shapes
`21-openroad-generatepdn/VPWR-grid-errors.rpt`: 289 unconnected shapes
31-checker-powergridviolations: 33960 connectivity violations (VGND 12142, VPWR 21818); the metric is measured before Fermata.SramStripes
`error.log` has PSM-0069 ("Check connectivity failed"): expected, because Fermata.SramStripes adds the SRAM stripes after GeneratePDN.
