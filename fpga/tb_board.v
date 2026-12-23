`default_nettype none
`timescale 1ns / 1ps

/* The board top (ecpix5.v) in place of the bare chip, for the same short test
   (../test/test.py). It powers up, presses the reset button once, and then
   the test talks to the Pmod pins. The PLL and the pads are the stand-ins
   below. The test's own rst_n and clk do nothing here. */
module tb ();
  reg clk100 = 1'b0;
  always #5 clk100 = ~clk100;

  reg clk = 1'b0, rst_n = 1'b1, ena = 1'b1;
  reg [7:3] ui_hi = 5'd0;
  reg button_n = 1'b1;
  wire [7:0] uo_out, uio;
  wire tck, tms, tdi;
  pullup up[7:0] (uio);

  ecpix5 user_project (.clk100(clk100), .rst_button_n(button_n), .ui({ui_hi, tdi, tms, tck}), .uo(uo_out), .uio(uio));

  integer falls = 0, rises = 0;
  always @(negedge user_project.rst_n) falls = falls + 1;
  always @(posedge user_project.rst_n) if ($time > 0) rises = rises + 1;
  task check(input integer n);
    if (falls != n || rises != n || user_project.rst_n !== 1'b1 || (^uo_out) === 1'bx) begin
      $display("FAIL: reset fell %0d and rose %0d times, %0d wanted; uo %b", falls, rises, n, uo_out);
      $fatal;
    end
  endtask
  initial begin
    #30_000 check(1);           // the power-up sequence alone
    button_n = 1'b0;
    #1_000 button_n = 1'b1;
    #20_000 check(2);           // and once more by the button
    $display("board: reset by power-up and by the button, both high, low, high");
  end

  reg  [4*2048-1:0] jp_cmds = 0;
  reg  [11:0] jp_ncmds = 0;
  reg  jp_go = 1'b0;
  wire jp_done;
  wire [2047:0] jp_results;
  wire [11:0] jp_nresults;
  jtag_player #(.HALF(14), .N(2048)) jp (
      .clk(clk100), .cmds(jp_cmds), .ncmds(jp_ncmds), .go(jp_go), .done(jp_done), .results(jp_results),
      .nresults(jp_nresults), .tck(tck), .tms(tms), .tdi(tdi), .tdo(uo_out[7]));
endmodule

// Lattice's PLL as this board uses it: CLKI / CLKI_DIV * CLKFB_DIV, no clock before it locks
module EHXPLLL #(
    parameter CLKI_DIV = 1, CLKFB_DIV = 1, CLKOP_DIV = 1, CLKOP_CPHASE = 0, CLKOP_FPHASE = 0,
    PLLRST_ENA = "", INTFB_WAKE = "", STDBY_ENABLE = "", DPHASE_SOURCE = "", OUTDIVIDER_MUXA = "",
    OUTDIVIDER_MUXB = "", OUTDIVIDER_MUXC = "", OUTDIVIDER_MUXD = "", CLKOP_ENABLE = "", FEEDBK_PATH = ""
) (
    input wire RST, STDBY, CLKI, CLKFB, PHASESEL0, PHASESEL1, PHASEDIR, PHASESTEP, PHASELOADREG, PLLWAKESYNC, ENCLKOP,
    output reg CLKOP, LOCK
);
  realtime a, half;
  initial begin
    CLKOP = 1'b0; LOCK = 1'b0;
    @(posedge CLKI) a = $realtime;
    @(posedge CLKI) half = ($realtime - a) * CLKI_DIV / CLKFB_DIV / 2;
    #3_000 LOCK = 1'b1;
  end
  always wait (LOCK) #(half) CLKOP = ~CLKOP;
endmodule

module BB (input wire I, T, output wire O, inout wire B);
  assign B = T ? 1'bz : I;
  assign O = B;
endmodule
`default_nettype wire
