// Both lanes on their own, for sim/test_lane.py: lane 0 on a low-speed USB
// bus shared with the harness's host model (usb_host.py drives host_*; the
// line idles at J through the D- pull-up), lane 1 on 10BASE-T pins. The bus
// is driven from Python as the core drives it: a read address in one clock
// (X), the strobes in the next (W); bus_lane picks the lane.
`timescale 1ns / 1ps
`default_nettype none

module tb_lane #(parameter real CLK_HALF_NS = 8.333) (
    input  wire        rst_n,
    input  wire        bus_lane,
    input  wire [4:0]  raddr,
    input  wire [4:0]  addr,
    input  wire        re,
    input  wire        we,
    input  wire [31:0] wdata,
    output wire [31:0] rdata,
    input  wire [1:0]  parked,
    output wire [1:0]  at_safe,
    output wire [1:0]  trig,
    output wire [7:0]  ev,
    output reg  [15:0] cycle,
    output wire        clk_out,
    // USB
    input  wire        host_oe,
    input  wire        host_dp,
    input  wire        host_dm,
    output wire        line_dp,
    output wire        line_dm,
    output wire        contention,
    // 10BASE-T
    input  wire        eth_rx,
    output wire        td_p,
    output wire        td_n,
    // A clocked peer in place of both (SPI): sync_on puts lane 0 on these pins as a
    // target, and lane 1 on its own clock, read back as a uio pad reads it
    input  wire        sync_on,
    input  wire        sck,
    input  wire        sdi,
    input  wire        cs_n,
    output wire        sdo,
    output wire        sdo_oe,
    input  wire        m_cs_n
);
    reg clk = 1'b0;
    always #(CLK_HALF_NS) clk = ~clk;
    assign clk_out = clk;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) cycle <= 16'd0;
        else cycle <= cycle + 16'd1;

    reg rsel;                      // the lane the read address belonged to
    always @(posedge clk) rsel <= bus_lane;
    wire [31:0] rd0, rd1;
    assign rdata = rsel ? rd1 : rd0;

    wire dev_dp, dev_dm, dev_oe;
    assign line_dp = dev_oe && !sync_on ? dev_dp : (host_oe ? host_dp : 1'b0);
    assign line_dm = dev_oe && !sync_on ? dev_dm : (host_oe ? host_dm : 1'b1);
    assign contention = dev_oe & host_oe & !sync_on;

    fermata_lane #(.TXD_DEPTH(6), .RXD_DEPTH(8), .HAS_MBOX(1)) lane0 (
        .clk(clk), .rst_n(rst_n), .cycle(cycle),
        .raddr(raddr), .addr(addr), .re(re && !bus_lane), .we(we && !bus_lane), .wdata(wdata), .rdata(rd0),
        .rx_a(sync_on ? sdi : line_dp), .rx_b(sync_on ? sck : line_dm), .rx_sel(cs_n), .tx_a(dev_dp), .tx_b(dev_dm), .tx_oe(dev_oe),
        .parked(parked[0]), .at_safe(at_safe[0]), .trig(trig[0]), .ev(ev[3:0]));

    wire e_oe;
    fermata_lane #(.TXD_DEPTH(2), .RXD_DEPTH(2), .HAS_MBOX(0), .FULL(0)) lane1 (
        .clk(clk), .rst_n(rst_n), .cycle(cycle),
        .raddr(raddr), .addr(addr), .re(re && bus_lane), .we(we && bus_lane), .wdata(wdata), .rdata(rd1),
        .rx_a(eth_rx), .rx_b(sync_on & td_n), .rx_sel(m_cs_n), .tx_a(td_p), .tx_b(td_n), .tx_oe(e_oe),
        .parked(parked[1]), .at_safe(at_safe[1]), .trig(trig[1]), .ev(ev[7:4]));
    assign sdo = dev_dp;
    assign sdo_oe = dev_oe && sync_on;
    wire _unused = e_oe;

`ifdef DUMP
    initial begin
        $dumpfile("tb_lane.fst");
        $dumpvars(0, tb_lane);
    end
`endif
endmodule

`default_nettype wire
