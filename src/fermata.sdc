# Fermata's timing constraints: LibreLane's base.sdc, with a smaller clock
# uncertainty for hold checks only.
#
# base.sdc sets one clock uncertainty, 0.25 ns, for setup and hold alike.
# For setup it stands for clock jitter and margin over a cycle, and stays.
# A hold check compares one clock edge with itself, so jitter cancels; the
# skew between launch and capture comes from the propagated clock tree, and
# on-chip variation from the 5 percent timing derate. After clock-tree
# synthesis the skew was about 0.05 ns at the fast corner, and every one of
# the 534 flip-flop hold violations lay inside the 0.25 ns (worst -0.126 ns),
# which cost about 1,100 delay cells (10 percent of all cells) and put a
# 0.63 ns delay cell on the slowest setup path (2026-11-10). Hold keeps
# 0.1 ns of uncertainty as margin for what neither the tree nor the derate
# models; timing repair adds its own hold margin on top.

source $::env(SCRIPTS_DIR)/base.sdc

set_clock_uncertainty -hold 0.1 [all_clocks]
puts "\[INFO] Fermata: hold clock uncertainty 0.1 ns (setup keeps $::env(CLOCK_UNCERTAINTY_CONSTRAINT) ns)"

# The debug port's clock. TCK (ui_in[0]) clocks the JTAG transport's 150 flops
# (src/hazard3/hazard3_jtag_dtm.v). Without a clock here LibreLane neither
# builds it a clock tree nor times it: the layout of 2026-11-15 had it on a
# data fanout tree with 1.26 ns of skew, 0.01 ns from a hold violation.
# 10 MHz; the debugger moves TMS and TDI on the falling edge and samples TDO
# on the rising one, and the transport moves TDO on the falling one. The two
# domains meet only in the transport's synchronisers.
set tck_port [get_ports {ui_in[0]}]
set jtag_in [get_ports {ui_in[1] ui_in[2]}]
set jtag_out [get_ports {uo_out[7]}]
set core_clock [get_clocks $clock_name]
create_clock -name tck -period 100 $tck_port
set_clock_groups -asynchronous -group $core_clock -group [get_clocks tck]
set_clock_uncertainty -setup 0.25 [get_clocks tck]
set_clock_uncertainty -hold 0.2 [get_clocks tck]
set_clock_transition $::env(CLOCK_TRANSITION_CONSTRAINT) [get_clocks tck]
unset_input_delay -clock $core_clock $tck_port
unset_input_delay -clock $core_clock $jtag_in
unset_output_delay -clock $core_clock $jtag_out
set_input_delay -max 20 -clock tck -clock_fall $jtag_in
set_input_delay -min 0 -clock tck -clock_fall $jtag_in
set_output_delay -max 20 -clock tck $jtag_out
set_output_delay -min 0 -clock tck $jtag_out
if { ![info exists ::env(OPENLANE_SDC_IDEAL_CLOCKS)] || !$::env(OPENLANE_SDC_IDEAL_CLOCKS) } {
    set_propagated_clock [get_clocks tck]
}
puts "\[INFO] Fermata: TCK is a clock of its own, 100 ns, asynchronous to $clock_name"
