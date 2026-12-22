#!/usr/bin/env bash
# Run the verification suites: fermata_rvc, fermata_crc, fermata_lane and
# fermata_pins.
#
#   ./run.sh [rtl_dir]
#
# Compiles only rtl_dir/fermata_rvc.v, rtl_dir/fermata_crc.v,
# rtl_dir/fermata_lane.v and rtl_dir/fermata_pins.v (default: model/),
# generates the vector and scenario files, runs every check one at a time and
# prints the format of README.md:
#
#   PASS <name>            /  FAIL <name>: <inputs> expected=<x> got=<y>
#   SUMMARY <passed>/<total>
#
# Exit status is 0 only when every check passes.
set -u

ROOT=$(cd "$(dirname "$0")" && pwd)
RTL_DIR=${1:-"$ROOT/model"}

RVC_CHECKS="rvc_pass_through rvc_all16 rvc_llvm_oracle"
CRC_CHECKS="crc_random crc_catalogue_8step crc_catalogue_4step crc_catalogue_2step crc_catalogue_1step"
LANE_CHECKS="lane_bus lane_tx lane_usb_in lane_usb_armed lane_usb_setup
lane_usb_out lane_usb_parked lane_usb_reset lane_sched_safe lane_eth_tx
lane_eth_rx lane_eth_pulse lane_eth_pulse16ms lane_full0 lane_alien_can
lane_alien_uart
lane_newregs lane_se0len lane_se0len_extra lane_duplex lane_spi_word
lane_spi_reply lane_spi_select lane_spi_modes lane_spi_master lane_avg"
PINS_CHECKS="pins_reset pins_bus pins_src pins_open_drain pins_i2c
pins_park pins_safe pins_lanein pins_lanedir pins_events pins_reserved
pins_sync"

lane_n=0
for name in $LANE_CHECKS; do lane_n=$((lane_n + 1)); done
pins_n=0
for name in $PINS_CHECKS; do pins_n=$((pins_n + 1)); done
TOTAL=$((8 + lane_n + pins_n))

BUILD="$ROOT/tests/build"
VEC="$ROOT/tests/vectors"
mkdir -p "$BUILD" "$VEC"

fail_all() {
    local names=$1 reason=$2
    for name in $names; do
        echo "FAIL $name: $reason"
    done
}

# Simulations run a few at a time (at most MAXPAR), each in its own
# CPU-capped user scope: vvp is single-threaded, so four of them stay
# inside the 400% the scope allows.  Fall back to a plain run if the
# user scope is unavailable.
MAXPAR=4
RUNNER=()
if command -v systemd-run >/dev/null 2>&1; then
    if systemd-run --user --scope -q true >/dev/null 2>&1; then
        RUNNER=(systemd-run --user --scope -p CPUQuota=400% -q)
    fi
fi

# throttle: keep at most MAXPAR background jobs in flight
throttle() {
    while [ "$(jobs -rp | wc -l)" -ge "$MAXPAR" ]; do
        wait -n
    done
}

# Vector generation (Python 3 standard library; llvm-mc is the RVC oracle).
if ! python3 "$ROOT/tests/gen_rvc_vectors.py" "$VEC" >/dev/null; then
    fail_all "$RVC_CHECKS" "vector generation failed"
    echo "SUMMARY 0/$TOTAL"
    exit 1
fi
if ! python3 "$ROOT/tests/gen_crc_vectors.py" "$VEC" >/dev/null; then
    fail_all "$CRC_CHECKS" "vector generation failed"
    echo "SUMMARY 0/$TOTAL"
    exit 1
fi

missing=0
if [ ! -f "$RTL_DIR/fermata_rvc.v" ]; then
    fail_all "$RVC_CHECKS" "missing $RTL_DIR/fermata_rvc.v"
    missing=1
fi
if [ ! -f "$RTL_DIR/fermata_crc.v" ]; then
    fail_all "$CRC_CHECKS" "missing $RTL_DIR/fermata_crc.v"
    missing=1
fi
if [ "$missing" -eq 1 ]; then
    echo "SUMMARY 0/$TOTAL"
    exit 1
fi

passed=0

# run_tb <vvp> <names>: run one testbench, print its lines, count its PASSes.
run_tb() {
    local vvp=$1 names=$2 out name
    out=$(mktemp)
    "${RUNNER[@]}" vvp "$vvp" "+VECDIR=$VEC" >"$out" 2>/dev/null
    cat "$out"
    for name in $names; do
        if grep -qx "PASS $name" "$out"; then
            passed=$((passed + 1))
        elif ! grep -q "^FAIL $name" "$out"; then
            echo "FAIL $name: no result from testbench"
        fi
    done
    rm -f "$out"
}

# Compile and run the RVC suite.
if iverilog -g2012 -o "$BUILD/tb_rvc.vvp" \
        "$ROOT/tests/tb_rvc.v" "$RTL_DIR/fermata_rvc.v" \
        >"$BUILD/tb_rvc.compile.log" 2>&1; then
    run_tb "$BUILD/tb_rvc.vvp" "$RVC_CHECKS"
else
    fail_all "$RVC_CHECKS" "compile failed"
fi

# Compile and run the CRC suite.
if iverilog -g2012 -o "$BUILD/tb_crc.vvp" \
        "$ROOT/tests/tb_crc.v" "$RTL_DIR/fermata_crc.v" \
        >"$BUILD/tb_crc.compile.log" 2>&1; then
    run_tb "$BUILD/tb_crc.vvp" "$CRC_CHECKS"
else
    fail_all "$CRC_CHECKS" "compile failed"
fi

# The lane suite: one simulation and one protocol check per scenario.
if ! python3 "$ROOT/tests/gen_lane_checks.py" "$VEC" >/dev/null; then
    fail_all "$LANE_CHECKS" "scenario generation failed"
elif [ ! -f "$RTL_DIR/fermata_lane.v" ]; then
    fail_all "$LANE_CHECKS" "missing $RTL_DIR/fermata_lane.v"
elif ! iverilog -g2012 -o "$BUILD/tb_lane.vvp" \
        "$ROOT/tests/tb_lane.v" "$RTL_DIR/fermata_lane.v" \
        >"$BUILD/tb_lane.compile.log" 2>&1; then
    fail_all "$LANE_CHECKS" "compile failed"
else
    # One simulation per check, at most MAXPAR at a time; each prints
    # its own PASS/FAIL lines, collected in order afterwards.
    for name in $LANE_CHECKS; do
        cap="$BUILD/cap_$name.txt"
        regs="$BUILD/regs_$name.txt"
        chk="$BUILD/chk_$name.txt"
        : >"$cap"
        : >"$regs"
        (
        clo=0
        chi=2147483647
        if [ -f "$VEC/$name.win" ]; then
            read -r clo chi <"$VEC/$name.win"
        fi
        out=$(mktemp)
        "${RUNNER[@]}" vvp "$BUILD/tb_lane.vvp" +NAME="$name" \
            +STIM="$VEC/$name.stim" +CAP="$cap" +REGS="$regs" \
            +CLO="$clo" +CHI="$chi" >"$out" 2>/dev/null
        grep '^FAIL' "$out" || true
        python3 "$ROOT/tests/check_lane.py" "$name" "$VEC/$name.exp" \
            "$cap" "$regs" "$out" >"$chk"
        rm -f "$out" "$cap" "$regs"
        ) &
        throttle
    done
    wait
    for name in $LANE_CHECKS; do
        chk="$BUILD/chk_$name.txt"
        cat "$chk"
        if grep -qx "PASS $name" "$chk"; then
            passed=$((passed + 1))
        elif ! grep -q "^FAIL $name" "$chk"; then
            echo "FAIL $name: no result from testbench"
        fi
        rm -f "$chk"
    done
fi

# The pins suite: one simulation per named check.
if [ ! -f "$RTL_DIR/fermata_pins.v" ]; then
    fail_all "$PINS_CHECKS" "missing $RTL_DIR/fermata_pins.v"
elif ! iverilog -g2012 -o "$BUILD/tb_pins.vvp" \
        "$ROOT/tests/tb_pins.v" "$RTL_DIR/fermata_pins.v" \
        >"$BUILD/tb_pins.compile.log" 2>&1; then
    fail_all "$PINS_CHECKS" "compile failed"
else
    for name in $PINS_CHECKS; do
        out="$BUILD/out_$name.txt"
        (
        "${RUNNER[@]}" vvp "$BUILD/tb_pins.vvp" +NAME="$name" >"$out" 2>/dev/null
        ) &
        throttle
    done
    wait
    for name in $PINS_CHECKS; do
        out="$BUILD/out_$name.txt"
        grep -E '^(PASS|FAIL) ' "$out" || true
        if grep -qx "PASS $name" "$out"; then
            passed=$((passed + 1))
        elif ! grep -q "^FAIL $name" "$out"; then
            echo "FAIL $name: no result from testbench"
        fi
        rm -f "$out"
    done
fi

echo "SUMMARY $passed/$TOTAL"
[ "$passed" -eq "$TOTAL" ]
