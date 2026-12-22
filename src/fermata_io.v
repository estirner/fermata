// Fermata's I/O block on the core's bus: pins and ownership (I/O words
// 0x00-0x1f), lane 0 (0x20-0x3f, low-speed USB) and lane 1 (0x40-0x5f,
// 10BASE-T). Byte address = 0xffff_f800 + 4 x word; 32-bit accesses only.
// The bus (fermata_core.v): raddr in X, whose data each block registers for
// W with no side effects; the access in W, decided. An X read in the same
// clock as a W access to its register sees that access's effect.
`default_nettype none

module fermata_io (
    input  wire        clk,
    input  wire        rst_n,
    input  wire [15:0] cycle,
    input  wire [8:0]  raddr,
    input  wire [1:0]  rhart,
    input  wire [8:0]  addr,
    input  wire [1:0]  hart,
    input  wire        re,
    input  wire        we,
    input  wire [3:0]  be,
    input  wire [31:0] wdata,
    output wire [31:0] rdata,
    input  wire [7:0]  ui_in,
    input  wire [7:0]  uio_in,
    output wire [6:0]  uo_out,
    output wire [7:0]  uio_out,
    output wire [7:0]  uio_oe,
    input  wire [3:0]  halted,
    output wire [3:0]  res_safe,
    output wire [7:0]  ext_trig,
    output wire [15:0] events
);
    wire       w_pins = addr[8:5] == 4'd0, w_l0 = addr[8:5] == 4'd1, w_l1 = addr[8:5] == 4'd2;
    reg  [3:0] rreg;                 // the region X's read address chose, for W
    always @(posedge clk or negedge rst_n)
        if (!rst_n) rreg <= 4'd0;
        else rreg <= raddr[8:5];

    wire [31:0] rd_pins, rd_l0, rd_l1;
    assign rdata = rreg == 4'd0 ? rd_pins : rreg == 4'd1 ? rd_l0 : rreg == 4'd2 ? rd_l1 : 32'd0;

    wire [1:0] tx_a, tx_b, tx_oe, rx_a, rx_b, rx_sel, at_safe, parked, trig;
    wire [3:0] ev0, ev1;
    wire [5:0] ev_pulse, evstat;

    fermata_pins pins (
        .clk(clk), .rst_n(rst_n), .raddr(raddr[4:0]), .rhart(rhart), .addr(addr[4:0]), .hart(hart),
        .we(we && w_pins), .wdata(wdata), .rdata(rd_pins),
        .ui_in(ui_in), .uio_in(uio_in), .uo_out(uo_out), .uio_out(uio_out), .uio_oe(uio_oe),
        .l_tx_a(tx_a), .l_tx_b(tx_b), .l_tx_oe(tx_oe), .l_rx_a(rx_a), .l_rx_b(rx_b), .l_rx_sel(rx_sel),
        .l_at_safe(at_safe), .l_parked(parked),
        .halted(halted), .res_safe(res_safe), .ev_pulse(ev_pulse), .evstat(evstat));

    fermata_lane #(.TXD_DEPTH(6), .RXD_DEPTH(8), .HAS_MBOX(1)) lane0 (
        .clk(clk), .rst_n(rst_n), .cycle(cycle),
        .raddr(raddr[4:0]), .addr(addr[4:0]), .re(re && w_l0), .we(we && w_l0), .wdata(wdata), .rdata(rd_l0),
        .rx_a(rx_a[0]), .rx_b(rx_b[0]), .rx_sel(rx_sel[0]), .tx_a(tx_a[0]), .tx_b(tx_b[0]), .tx_oe(tx_oe[0]),
        .parked(parked[0]), .at_safe(at_safe[0]), .trig(trig[0]), .ev(ev0));

    fermata_lane #(.TXD_DEPTH(2), .RXD_DEPTH(2), .HAS_MBOX(0), .FULL(0)) lane1 (
        .clk(clk), .rst_n(rst_n), .cycle(cycle),
        .raddr(raddr[4:0]), .addr(addr[4:0]), .re(re && w_l1), .we(we && w_l1), .wdata(wdata), .rdata(rd_l1),
        .rx_a(rx_a[1]), .rx_b(rx_b[1]), .rx_sel(rx_sel[1]), .tx_a(tx_a[1]), .tx_b(tx_b[1]), .tx_oe(tx_oe[1]),
        .parked(parked[1]), .at_safe(at_safe[1]), .trig(trig[1]), .ev(ev1));

    assign ext_trig = {ev_pulse, trig};
    assign events = {2'b00, evstat, ev1, ev0};
    wire _unused = &{1'b0, be};
endmodule

`default_nettype wire
