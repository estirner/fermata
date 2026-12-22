// A lane does not notice other harts' reads: the only thing that reaches it
// from them is the read address in their X stage. Built twice, with two
// unrelated read addresses there (WHICH), and otherwise the same inputs: the
// accesses to the lane are its owner's, with the read address one clock before
// the access, as the core gives them. Then every register and output of the
// lane is the same in both, but for the two that hold the last read (rdata and
// q_rx_valid); those are the same after the owner's own read.
module lane_iso #(parameter WHICH = 0, parameter TXD = 6, parameter RXD = 8, parameter MBOX = 1, parameter FULL = 1) (
    input wire         clk, rst_n,
    input wire  [15:0] cycle,
    input wire         x_own,                  // the owner's instruction is in X
    input wire  [4:0]  x_addr, other_a, other_b,
    input wire         w_re, w_we,             // its access, decided in W
    input wire  [31:0] w_wdata,
    input wire         rx_a, rx_b, rx_sel, parked,
    output wire        tx_a, tx_b, tx_oe, at_safe, trig,
    output wire [3:0]  ev,
    output wire [31:0] own_rdata               // what its load gets
);
    reg       w_own;
    reg [4:0] w_addr;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin w_own <= 1'b0; w_addr <= 5'd0; end
        else begin w_own <= x_own; w_addr <= x_addr; end
    wire [31:0] rdata;
    assign own_rdata = w_own ? rdata : 32'd0;
    fermata_lane #(.TXD_DEPTH(TXD), .RXD_DEPTH(RXD), .HAS_MBOX(MBOX), .FULL(FULL)) lane (
        .clk(clk), .rst_n(rst_n), .cycle(cycle), .raddr(x_own ? x_addr : WHICH ? other_b : other_a), .addr(w_addr),
        .re(w_own && w_re), .we(w_own && w_we), .wdata(w_wdata), .rdata(rdata), .rx_a(rx_a), .rx_b(rx_b),
        .rx_sel(rx_sel), .tx_a(tx_a), .tx_b(tx_b), .tx_oe(tx_oe), .parked(parked), .at_safe(at_safe), .trig(trig),
        .ev(ev));
endmodule
