#!/bin/sh
# The worst setup (max) or hold (min) paths of a LibreLane step's database, with wire delays
# estimated from its placement: harden/paths.sh STEP_DIR [COUNT [CORNER [max|min]]]
# e.g. harden/paths.sh runs/probeT4/11-openroad-resizertimingpostgrt 20
set -e
cd "$(dirname "$0")/.."
step=$PWD/$(realpath --relative-to="$PWD" "$1"); n=${2:-10}; corner=${3:-nom_slow_1p08V_125C}; mode=${4:-max}
t=$(mktemp -d)
r=$HOME/.local/share/fermata/pdk-e73adb4/ihp-sg13cmos5l/libs.ref
case $corner in *slow*) std=slow_1p08V_125C mac=slow_1p08V_125C;; *fast*) std=fast_1p32V_m40C mac=fast_1p32V_m55C;;
    *) std=typ_1p20V_25C mac=typ_1p20V_25C;; esac
libs="$r/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_$std.lib"
for m in 2P_64x32_c2 1P_1024x16_c2_bm_bist 1P_512x32_c2_bm_bist; do libs="$libs $r/sg13cmos5l_sram/lib/RM_IHPSG13_${m}_$mac.lib"; done
cat > "$t/paths.tcl" <<T
set ::env(_TCL_ENV_IN) $step/_env.tcl
set ::env(SCRIPTS_DIR) $PWD/.venv-tt31/lib/python3.12/site-packages/librelane/scripts
source \$::env(SCRIPTS_DIR)/openroad/common/io.tcl
set ::env(CURRENT_ODB) $step/tt_um_estirner_fermata.odb          ;# after the step's own environment, which names its input
set ::env(_LIB_CORNER_0) "$corner $libs"
set ::env(_PNR_EXCLUDED_CELLS) ""
read_current_odb
read_sdc $step/tt_um_estirner_fermata.sdc
set_propagated_clock [all_clocks]
source \$::env(SCRIPTS_DIR)/openroad/common/set_rc.tcl
estimate_parasitics -placement
puts "@@@"
report_worst_slack -$mode
report_tns -$mode
foreach pe [find_timing_paths -path_delay $mode -sort_by_slack -group_path_count $n -scene $corner -unique_paths_to_endpoint] {
    puts "[get_property \$pe slack] [get_full_name [get_property \$pe startpoint]] -> [get_full_name [get_property \$pe endpoint]]"
}
puts "@@@"
report_clock_skew -$([ $mode = max ] && echo setup || echo hold)
report_checks -path_delay $mode -scene $corner -group_path_count 1 -format full -fields {slew cap input net fanout}
T
docker run --rm --cpus=2 --user "$(id -u):$(id -g)" -v "$HOME:$HOME" -v "$t:$t" -w "$PWD" \
    ghcr.io/librelane/librelane:3.1.0rc1 openroad -exit -no_splash "$t/paths.tcl"
rm -r "$t"
