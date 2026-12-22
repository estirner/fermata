#!/bin/sh
# Lane spec 1.5 changes nothing for firmware written to 1.4: with the new
# fields at 0 (HUNT[28], TIMES[31:26], WIN[31:28]) and ENDMODE 3 unused, the
# lane equals the one hardened on 2026-11-15 (formal/ref/lane_14.v), register for
# register, for every input: an inductive proof over matching registers
# (Yosys equiv_make, equiv_induct). Needs the OSS CAD Suite.
set -e
cd "$(dirname "$0")"
export PATH="$HOME/.local/share/fermata/oss-cad-suite/bin:$PATH"    # or wherever it is on the PATH
cp ../ref/lane_14.v old.v
# The registers that grew keep their old bits; the proof matches registers by name and width
sed -i -e 's/    input  wire        rx_b,/&\n    input  wire        rx_sel,/' \
    -e "s/reg \[27:0\] hunt;/reg [28:0] hunt;/; s/hunt <= wdata\[27:0\]/hunt <= {1'b0, wdata[27:0]}/" \
    -e "s/reg \[25:0\] times;/reg [31:0] times;/; s/times <= wdata\[25:0\]/times <= {6'd0, wdata[25:0]}/" \
    -e "s/reg \[22:0\] win;/reg [26:0] win;/; s/win <= {wdata\[22:16\]/win <= {4'd0, wdata[22:16]/" old.v
# Writes with the new fields cleared (so those registers are constant 0), ENDMODE 3
# taken as 1.4 did, and the phase's sign bit 0 (only AVG can set it: every other
# next value is a sum of non-negative terms less one)
sed -e "s/hunt <= wdata\[28:0\]/hunt <= {1'b0, wdata[27:0]}/" \
    -e "s/times <= wdata;/times <= {6'd0, wdata[25:0]};/" \
    -e "s/win <= {wdata\[31:28\], /win <= {4'd0, /" \
    -e "s/{rx_ph\[24\], rx_ph}/{2'b00, rx_ph[23:0]}/" \
    -e '/input  wire \[31:0\] wdata,/!s/\bwdata\b/wdm/g' \
    -e "s/^    localparam A_CFG = .*/    wire [31:0] wdm = wdata \& ~(addr == 5'h02 ? 32'h1000_0000 : addr == 5'h04 ? 32'hfc00_0000 : addr == 5'h05 ? 32'hf000_0000 : 32'd0);\n&/" \
    -e "s/wire       selmode = .*/wire       selmode = 1'b0;/" ../../src/fermata_lane.v > new.v
for f in 1 0; do
    if [ $f = 1 ]; then P="-set TXD_DEPTH 6 -set RXD_DEPTH 8 -set HAS_MBOX 1 -set FULL 1"
    else P="-set TXD_DEPTH 2 -set RXD_DEPTH 2 -set HAS_MBOX 0 -set FULL 0"; fi
    ../cap.sh yosys -ql "full$f.log" -p "
        read_verilog -sv old.v; chparam $P fermata_lane; prep -flatten -top fermata_lane; memory_map; opt -full; rename fermata_lane gold; design -stash gold
        read_verilog -sv new.v; chparam $P fermata_lane; prep -flatten -top fermata_lane; memory_map; opt -full; rename fermata_lane gate; design -stash gate
        design -copy-from gold gold; design -copy-from gate gate
        equiv_make gold gate equiv; hierarchy -top equiv; async2sync; opt -full
        equiv_struct; equiv_simple -undef; equiv_induct -undef -seq 2; equiv_status -assert"
    grep -E "^Found|Equivalence successfully|Unproven" "full$f.log" | sed "s/^/FULL=$f: /" | tail -4
done
