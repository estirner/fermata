// Ports of fermata_lane (specs/lane.md section 2, version 1.5). Parameters:
// TXD_DEPTH and RXD_DEPTH (1 to 8), HAS_MBOX (0 or 1), FULL (0 or 1, spec
// 1.4). The suite instantiates it twice: lane 0 with 6, 8, 1, 1 and lane 1
// with 2, 2, 0, 0.
`default_nettype none
module fermata_lane #(
    parameter TXD_DEPTH = 6,
    parameter RXD_DEPTH = 6,
    parameter HAS_MBOX = 1,
    parameter FULL = 1
) (
    input  wire        clk,
    input  wire        rst_n,
    input  wire [15:0] cycle,
    input  wire [4:0]  raddr,
    input  wire [4:0]  addr,
    input  wire        re,
    input  wire        we,
    input  wire [31:0] wdata,
    output reg  [31:0] rdata,
    input  wire        rx_a,
    input  wire        rx_b,
    input  wire        rx_sel,    // chip select, active low (ENDMODE 3)
    output reg         tx_a,
    output reg         tx_b,
    output reg         tx_oe,
    input  wire        parked,
    output reg         at_safe,
    output reg         trig,
    output wire [3:0]  ev
);
endmodule
`default_nettype wire
