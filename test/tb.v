`default_nettype none
`timescale 1ns / 1ps

/* Tiny Tapeout's testbench: the chip, its 60 MHz clock and a JTAG player
   (../sim/jtag_player.v) that test.py drives through ../harness. The same
   bench runs the RTL and the hardened netlist (GATES=yes): the chip boots
   halted with empty memories, and the test loads its program over JTAG. */
module tb ();
  initial begin
    $dumpfile("tb.fst");
    $dumpvars(1, tb);
    #1;
  end

  reg clk = 1'b0;
  always #8.333 clk = ~clk;

  reg rst_n = 1'b1;
  reg ena = 1'b1;
  reg [7:3] ui_hi = 5'd0;
  reg [7:0] uio_in = 8'hff;
  wire [7:0] uo_out, uio_out, uio_oe;
  wire tck, tms, tdi;

  tt_um_estirner_fermata user_project (
      .ui_in  ({ui_hi, tdi, tms, tck}),
      .uo_out (uo_out),
      .uio_in (uio_in),
      .uio_out(uio_out),
      .uio_oe (uio_oe),
      .ena    (ena),
      .clk    (clk),
      .rst_n  (rst_n)
  );

  reg  [4*2048-1:0] jp_cmds = 0;
  reg  [11:0] jp_ncmds = 0;
  reg  jp_go = 1'b0;
  wire jp_done;
  wire [2047:0] jp_results;
  wire [11:0] jp_nresults;
  jtag_player #(.HALF(8), .N(2048)) jp (
      .clk(clk), .cmds(jp_cmds), .ncmds(jp_ncmds), .go(jp_go), .done(jp_done), .results(jp_results),
      .nresults(jp_nresults), .tck(tck), .tms(tms), .tdi(tdi), .tdo(uo_out[7]));
endmodule
