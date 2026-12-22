// Testbench top for the 10BASE-T harness: the reference transmitter alone.
`timescale 1ns / 1ps
`default_nettype none

module tb_eth #(parameter HB = 3, parameter CLK_HZ = 60_000_000) (
    input  wire       clk,
    input  wire       rst_n,
    output wire       td_p,
    output wire       td_n,
    output wire [7:0] frames_sent
);
    eth10_tx_ping #(.HB(HB), .CLK_HZ(CLK_HZ)) dut (
        .clk(clk), .rst_n(rst_n), .td_p(td_p), .td_n(td_n), .frames_sent(frames_sent));

`ifdef DUMP
    initial begin
        $dumpfile("tb_eth.fst");
        $dumpvars(0, tb_eth);
    end
`endif
endmodule

`default_nettype wire
