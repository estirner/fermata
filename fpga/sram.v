// The chip's five IHP SRAM macros, written so that an FPGA tool maps them to
// its own memories. Same names, ports and behaviour as IHP's models, but a
// write mask counts by the byte, which is all that src/ uses. The inner names
// are IHP's too, so flex/ can run on these files (SRAM=fpga flex/build.sh).
`default_nettype none
module SRAM_1P_behavioral_bm_bist #(
    parameter P_DATA_WIDTH = 16, P_ADDR_WIDTH = 10
) (
    input  wire                    A_CLK, A_MEN, A_WEN, A_REN,
    input  wire [P_ADDR_WIDTH-1:0] A_ADDR,
    input  wire [P_DATA_WIDTH-1:0] A_DIN, A_BM,
    output reg  [P_DATA_WIDTH-1:0] A_DOUT
);
    reg [P_DATA_WIDTH-1:0] memory [0:2**P_ADDR_WIDTH-1];
    genvar i;
    generate for (i = 0; i < P_DATA_WIDTH; i = i + 8) begin : lane
        always @(posedge A_CLK) if (A_MEN) begin
            if (A_WEN && A_BM[i]) begin
                memory[A_ADDR][i +: 8] <= A_DIN[i +: 8];
                if (A_REN) A_DOUT[i +: 8] <= A_DIN[i +: 8];
            end else if (A_REN) A_DOUT[i +: 8] <= memory[A_ADDR][i +: 8];
        end
    end endgenerate
endmodule

module RM_IHPSG13_1P_1024x16_c2_bm_bist (
    input  wire        A_CLK, A_MEN, A_WEN, A_REN, A_DLY,
    input  wire [9:0]  A_ADDR,
    input  wire [15:0] A_DIN, A_BM,
    output wire [15:0] A_DOUT,
    input  wire        A_BIST_CLK, A_BIST_EN, A_BIST_MEN, A_BIST_WEN, A_BIST_REN,
    input  wire [9:0]  A_BIST_ADDR,
    input  wire [15:0] A_BIST_DIN, A_BIST_BM
);
    SRAM_1P_behavioral_bm_bist #(16, 10) i_SRAM_1P_behavioral_bm_bist (
        .A_CLK(A_CLK), .A_MEN(A_MEN), .A_WEN(A_WEN), .A_REN(A_REN), .A_ADDR(A_ADDR), .A_DIN(A_DIN), .A_BM(A_BM), .A_DOUT(A_DOUT));
endmodule

module RM_IHPSG13_1P_512x32_c2_bm_bist (
    input  wire        A_CLK, A_MEN, A_WEN, A_REN, A_DLY,
    input  wire [8:0]  A_ADDR,
    input  wire [31:0] A_DIN, A_BM,
    output wire [31:0] A_DOUT,
    input  wire        A_BIST_CLK, A_BIST_EN, A_BIST_MEN, A_BIST_WEN, A_BIST_REN,
    input  wire [8:0]  A_BIST_ADDR,
    input  wire [31:0] A_BIST_DIN, A_BIST_BM
);
    SRAM_1P_behavioral_bm_bist #(32, 9) i_SRAM_1P_behavioral_bm_bist (
        .A_CLK(A_CLK), .A_MEN(A_MEN), .A_WEN(A_WEN), .A_REN(A_REN), .A_ADDR(A_ADDR), .A_DIN(A_DIN), .A_BM(A_BM), .A_DOUT(A_DOUT));
endmodule

// The register file: port A only writes, port B only reads, as src/ wires them
module RM_IHPSG13_2P_64x32_c2 (
    input  wire        A_CLK, A_MEN, A_WEN, A_REN, A_DLY,
    input  wire [5:0]  A_ADDR,
    input  wire [31:0] A_DIN,
    output wire [31:0] A_DOUT,
    input  wire        B_CLK, B_MEN, B_WEN, B_REN, B_DLY,
    input  wire [5:0]  B_ADDR,
    input  wire [31:0] B_DIN,
    output reg  [31:0] B_DOUT
);
    reg [31:0] memory [0:63];
    always @(posedge A_CLK) if (A_MEN && A_WEN) memory[A_ADDR] <= A_DIN;
    always @(posedge B_CLK) if (B_MEN && B_REN) B_DOUT <= memory[B_ADDR];
    assign A_DOUT = 32'd0;
endmodule
`default_nettype wire
