// Testbench top for the low-speed USB harness: the device under test and a
// host side that cocotb drives. The bus is resolved here, not in Python: the
// device drives when its output enable is up, else the host model, else the
// line idles in J (the device's 1.5 k pull-up on D-, the host's pull-downs).
`timescale 1ns / 1ps
`default_nettype none

module tb_usb #(parameter CPB = 40) (
    input  wire clk,
    input  wire rst_n,
    input  wire host_oe,
    input  wire host_dp,
    input  wire host_dm,
    output wire line_dp,
    output wire line_dm,
    output wire contention,
    output wire [6:0] address,
    output wire configured
);
    wire dev_dp, dev_dm, dev_oe;
    assign line_dp = dev_oe ? dev_dp : (host_oe ? host_dp : 1'b0);
    assign line_dm = dev_oe ? dev_dm : (host_oe ? host_dm : 1'b1);
    assign contention = dev_oe & host_oe;

    usb_ls_hid #(.CPB(CPB)) dut (
        .clk(clk), .rst_n(rst_n), .dp_i(line_dp), .dm_i(line_dm),
        .dp_o(dev_dp), .dm_o(dev_dm), .oe(dev_oe), .address(address), .configured(configured));

`ifdef DUMP
    initial begin
        $dumpfile("tb_usb.fst");
        $dumpvars(0, tb_usb);
    end
`endif
endmodule

`default_nettype wire
