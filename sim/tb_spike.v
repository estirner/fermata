// Week-1 spike: Fermata (debug port and core) and the reference low-speed USB
// device in one simulation, so that gdb can halt a hart while Linux holds
// the USB device. The USB half is wired as in tb_usb.v, and the reference
// 10BASE-T transmitter sends echo requests for the kernel to answer through
// tap0. JTAG reaches the chip through jtag_player, which Python fills one
// batch at a time.
`timescale 1ns / 1ps
`default_nettype none

module tb_spike #(parameter CPB = 40, parameter [3:0] BOOT_HALTED = 4'b0000, parameter JTAG_HALF = 8,
                  parameter real CLK_HALF_NS = 8.333, parameter JP_N = 2048,
                  parameter HB = 3, parameter CLK_HZ = 60_000_000, parameter ETH_COUNT = 200,
                  parameter ETH_GAP_US = 20000) (
    input  wire rst_n,
    input  wire [4*JP_N-1:0] jp_cmds,
    input  wire [11:0] jp_ncmds,
    input  wire jp_go,
    output wire jp_done,
    output wire [JP_N-1:0] jp_results,
    output wire [11:0] jp_nresults,
    output wire tck,
    output wire tms,
    output wire tdi,
    output wire tdo,
    output wire [6:0] gpio,
    input  wire host_oe,
    input  wire host_dp,
    input  wire host_dm,
    output wire line_dp,
    output wire line_dm,
    output wire contention,
    output wire [6:0] address,
    output wire configured,
    output wire td_p,
    output wire td_n,
    output wire [7:0] frames_sent,
    input  wire [4:0] ui_hi          // ui[7:3]
);
    // The clock runs inside the simulator: a clock driven from Python costs a
    // round trip per edge and holds Verilator near 0.2 M cycles/s.
    reg clk = 1'b0;
    always #(CLK_HALF_NS) clk = ~clk;

    jtag_player #(.HALF(JTAG_HALF), .N(JP_N)) jp (
        .clk(clk), .cmds(jp_cmds), .ncmds(jp_ncmds), .go(jp_go), .done(jp_done),
        .results(jp_results), .nresults(jp_nresults), .tck(tck), .tms(tms), .tdi(tdi), .tdo(tdo));

    wire [7:0] uo_out, uio_out, uio_oe;
`ifdef GL_TEST
    // The hardened netlist (sim/run.py spike_gl): parameters are fixed at
    // synthesis, so BOOT_HALTED is the chip's default, 4'b1111 (every hart
    // halted until the debugger resumes it).
    tt_um_estirner_fermata chip (
`else
    tt_um_estirner_fermata #(.BOOT_HALTED(BOOT_HALTED)) chip (
`endif
        .ui_in({ui_hi, tdi, tms, tck}), .uo_out(uo_out), .uio_in(8'd0), .uio_out(uio_out), .uio_oe(uio_oe),
        .ena(1'b1), .clk(clk), .rst_n(rst_n));
    assign tdo = uo_out[7];
    assign gpio = uo_out[6:0];

    wire dev_dp, dev_dm, dev_oe;
    assign line_dp = dev_oe ? dev_dp : (host_oe ? host_dp : 1'b0);
    assign line_dm = dev_oe ? dev_dm : (host_oe ? host_dm : 1'b1);
    assign contention = dev_oe & host_oe;
    usb_ls_hid #(.CPB(CPB)) usbdev (
        .clk(clk), .rst_n(rst_n), .dp_i(line_dp), .dm_i(line_dm),
        .dp_o(dev_dp), .dm_o(dev_dm), .oe(dev_oe), .address(address), .configured(configured));

    eth10_tx_ping #(.HB(HB), .CLK_HZ(CLK_HZ), .GAP_US(ETH_GAP_US), .COUNT(ETH_COUNT)) eth (
        .clk(clk), .rst_n(rst_n), .td_p(td_p), .td_n(td_n), .frames_sent(frames_sent));

    // Firmware images, preloaded into the SRAM models. The netlist is flat:
    // its macro instances are escaped names such as \soc.dmem .
    string f;
    initial begin
        if ($value$plusargs("imem_even=%s", f)) begin
            $display("tb_spike: instruction SRAM, even halfwords, from %s", f);
`ifdef GL_TEST
            $readmemh(f, chip.\soc.imem_even .i_SRAM_1P_behavioral_bm_bist.memory);
`else
            $readmemh(f, chip.soc.imem_even.i_SRAM_1P_behavioral_bm_bist.memory);
`endif
        end
`ifdef GL_TEST
        if ($value$plusargs("imem_odd=%s", f)) $readmemh(f, chip.\soc.imem_odd .i_SRAM_1P_behavioral_bm_bist.memory);
        if ($value$plusargs("dmem=%s", f)) $readmemh(f, chip.\soc.dmem .i_SRAM_1P_behavioral_bm_bist.memory);
`else
        if ($value$plusargs("imem_odd=%s", f)) $readmemh(f, chip.soc.imem_odd.i_SRAM_1P_behavioral_bm_bist.memory);
        if ($value$plusargs("dmem=%s", f)) $readmemh(f, chip.soc.dmem.i_SRAM_1P_behavioral_bm_bist.memory);
`endif
    end

`ifdef DUMP
    initial begin
        $dumpfile("tb_spike.fst");
        $dumpvars(0, tb_spike);
    end
`endif
endmodule

`default_nettype wire
