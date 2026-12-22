// Blackbox for synthesis, ports as in IHP-Open-PDK 2bbec755
// libs.ref/sg13g2_sram/verilog/RM_IHPSG13_2P_64x32_c2.v (Apache-2.0).
(* blackbox *)
module RM_IHPSG13_2P_64x32_c2 (
    input wire A_CLK,
    input wire A_MEN,
    input wire A_WEN,
    input wire A_REN,
    input wire [5:0] A_ADDR,
    input wire [31:0] A_DIN,
    input wire A_DLY,
    output wire [31:0] A_DOUT,
    input wire B_CLK,
    input wire B_MEN,
    input wire B_WEN,
    input wire B_REN,
    input wire [5:0] B_ADDR,
    input wire [31:0] B_DIN,
    input wire B_DLY,
    output wire [31:0] B_DOUT
);
endmodule
