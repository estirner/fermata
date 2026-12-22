# Shorten the wires of a legal placement: OpenROAD's improve_placement moves
# and swaps cells between legal places. LibreLane 3.1.0rc1 has no step for it
# (OpenROAD's own flow scripts run it after detailed placement).
source $::env(SCRIPTS_DIR)/openroad/common/io.tcl
read_current_odb
source $::env(SCRIPTS_DIR)/openroad/common/dpl_cell_pad.tcl

log_cmd improve_placement
if { [info exists ::env(PL_OPTIMIZE_MIRRORING)] && $::env(PL_OPTIMIZE_MIRRORING) } {
    optimize_mirroring
}
check_placement -verbose

write_views
report_design_area_metrics
