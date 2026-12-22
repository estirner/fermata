# LibreLane's IR-drop step (scripts/openroad/irdrop.tcl of 3.1.0rc1) on the
# design read back from its DEF, with macro abstracts whose supply-column gaps
# are open. harden/sram_gaps.py makes those abstracts and says why.
source $::env(SCRIPTS_DIR)/openroad/common/io.tcl

read_pnr_libs
read_lefs
log_cmd read_def $::env(CURRENT_DEF)
set_global_vars
log_cmd read_current_sdc

source $::env(SCRIPTS_DIR)/openroad/common/set_power_nets.tcl
source $::env(SCRIPTS_DIR)/openroad/common/set_rc.tcl

read_spef $::env(CURRENT_SPEF_DEFAULT_CORNER)

puts "\[INFO\] Using voltage extracted from lib ($::env(LIB_VOLTAGE)V) for power nets and 0V for ground nets…"
puts "%OL_CREATE_REPORT irdrop.rpt"
foreach {nets volts} [list $::env(VDD_NETS) $::env(LIB_VOLTAGE) $::env(GND_NETS) 0] {
    foreach net $nets {
        set_pdnsim_net_voltage -net $net -voltage $volts
        log_cmd analyze_power_grid -net $net -voltage_file $::env(STEP_DIR)/net-$net.csv
    }
}
puts "%OL_END_REPORT"
