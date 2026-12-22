// Proof 2 for a lane (docs/verification.md section 5): a parked lane shows
// only its rule's waveforms. From a clock where the lane is parked and at a
// safepoint, and while it stays parked with no bus writes (its hart is halted;
// a debugger or another hart writing the lane's registers is outside the
// claim: the I/O block lets any hart write any lane), every packet
// the lane starts is a prepared reply word (R0 or R1: a NAK or an ACK), never
// FIFO data or an armed packet, and no received word reaches the RX FIFO.
// The line inputs are free: any traffic may arrive.
module park #(parameter TXD = 6, parameter RXD = 8, parameter MB = 1, parameter FULL = 1) (
    input wire        clk,
    input wire [15:0] cycle,
    input wire [4:0]  raddr,
    input wire [4:0]  addr,
    input wire        re,
    input wire        we,
    input wire [31:0] wdata,
    input wire        rx_a,
    input wire        rx_b,
    input wire        rx_sel,
    input wire        parked
);
    reg [1:0] cnt = 2'd0;
    always @(posedge clk) if (cnt != 2'd3) cnt <= cnt + 2'd1;
    wire rst_n = cnt != 2'd0;

    wire [31:0] rdata;
    wire tx_a, tx_b, tx_oe, at_safe, trig, tx_start, start_reply, rx_push;
    wire [3:0] ev;
    fermata_lane #(.TXD_DEPTH(TXD), .RXD_DEPTH(RXD), .HAS_MBOX(MB), .FULL(FULL)) dut (
        .clk(clk), .rst_n(rst_n), .cycle(cycle), .raddr(raddr), .addr(addr), .re(re), .we(we), .wdata(wdata),
        .rdata(rdata), .rx_a(rx_a), .rx_b(rx_b), .rx_sel(rx_sel), .tx_a(tx_a), .tx_b(tx_b), .tx_oe(tx_oe), .parked(parked),
        .at_safe(at_safe), .trig(trig), .ev(ev),
        .fv_tx_start(tx_start), .fv_start_reply(start_reply), .fv_rx_push(rx_push));

    // The window: parked from a clock at a safepoint, no writes since. at_safe
    // is a register, so it shows a write two clocks later; the window opens
    // only on an at_safe that already reflects the last write, as in the chip,
    // where a hart's last write is four clocks before the X stage its halt takes.
    reg [1:0] since_we = 2'd0;
    always @(posedge clk) since_we <= we ? 2'd0 : (since_we == 2'd3 ? 2'd3 : since_we + 2'd1);
    reg in_window = 1'b0;
    always @(posedge clk)
        if (!rst_n || !parked || we) in_window <= 1'b0;
        else if (at_safe && since_we >= 2'd2) in_window <= 1'b1;

    wire window = in_window && parked && !we;          // a write this clock is outside the claim
    always @* if (rst_n && window) begin
        assert (!tx_start || start_reply);
        assert (!rx_push);
    end
    // Against a vacuous proof (task cover): the window opens, and in lane 0 a
    // prepared reply starts inside it, so the assertions above can bite.
    generate if (FULL) begin : c_reply
        always @* if (rst_n) cover (window && tx_start && start_reply);
    end else begin : c_window
        always @* if (rst_n) cover (window && rx_a != rx_b);
    end endgenerate
endmodule
