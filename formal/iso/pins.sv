// Isolation at the pins: the other harts being halted or not, and whatever
// they do to their own pins and OUT registers, changes nothing on a pin or a
// lane that hart h owns, in any clock. Two copies of the pin block, A and B,
// see the same pads and the same accesses from h; the other harts' halts,
// writes and lanes are unrelated. iso.sv shows that h's accesses are the same
// in every clock, lane_iso.v that its lane is.
//
// What harts share by design stays outside the claim, as assumptions:
//   - another hart leaves h's pins, lane ownership, the input selects and the
//     event slots alone (nothing in hardware stops it: docs/blocks/pins.md);
//   - on an open-drain pin of h, the other harts pull alike in A and B (an
//     I2C wire is meant to be pulled by both ends);
//   - a pin of h that a lane drives is driven by h's own lane;
//   - h takes a pin over at the same level in A and B;
//   - h reads the settings of its own pins only.
module iso_pins (
    input wire        clk,
    input wire [7:0]  ui_in, uio_in,
    input wire [1:0]  hart, rhart,                       // whose W and X it is: the rotation, the same in both
    input wire        a_we, b_we,
    input wire [4:0]  a_addr, b_addr, a_raddr, b_raddr,
    input wire [31:0] a_wdata, b_wdata,
    input wire [1:0]  a_txa, a_txb, a_txoe, a_safe, b_txa, b_txb, b_txoe, b_safe,
    input wire [3:0]  a_halted, b_halted
);
    reg [1:0] cnt = 2'd0;
    always @(posedge clk) if (cnt != 2'd3) cnt <= cnt + 2'd1;
    wire rst_n = cnt != 2'd0;
    (* anyconst *) reg [1:0] h;

`define PINS(P) \
    wire [31:0] P``rdata; wire [6:0] P``uo; wire [7:0] P``uio, P``uoe; \
    wire [1:0] P``rxa, P``rxb, P``rxs, P``parked; wire [3:0] P``rs; wire [5:0] P``evp, P``evs; \
    wire [152:0] P``shared; wire [15:0] P``mine, P``out, P``pulls, P``held; wire [207:0] P``pcfg; \
    fermata_pins P``pins ( \
        .clk(clk), .rst_n(rst_n), .raddr(P``raddr), .rhart(rhart), .addr(P``addr), .hart(hart), .we(P``we), \
        .wdata(P``wdata), .rdata(P``rdata), .ui_in(ui_in), .uio_in(uio_in), .uo_out(P``uo), .uio_out(P``uio), \
        .uio_oe(P``uoe), .l_tx_a(P``txa), .l_tx_b(P``txb), .l_tx_oe(P``txoe), .l_rx_a(P``rxa), .l_rx_b(P``rxb), \
        .l_rx_sel(P``rxs), .l_at_safe(P``safe), .l_parked(P``parked), .halted(P``halted), .res_safe(P``rs), \
        .ev_pulse(P``evp), .evstat(P``evs), .fv_h(h), .fv_shared(P``shared), .fv_mine(P``mine), .fv_out(P``out), \
        .fv_pulls(P``pulls), .fv_pcfg(P``pcfg), .fv_held(P``held));
    `PINS(a_)
    `PINS(b_)

    // The lanes h owns (OWN is the top of fv_shared: lane 1's enable and hart, 0, lane 0's)
    wire [6:0] own = a_shared[152:146];
    wire [1:0] lane = {own[6] && own[5:4] == h, own[2] && own[1:0] == h};

    // What another hart may write: its OUT register, and pins that are not h's
    // and do not become h's
    function other_ok(input [4:0] addr, input [31:0] d, input [15:0] mine);
        other_ok = addr == 5'h00 || (addr >= 5'h0b && addr <= 5'h0f) ||
                   (addr[4] && !mine[addr[3:0]] && !(d[7] && d[6:5] == h));
    endfunction

    reg [15:0] was = 16'd0;                             // h owned the pin in the last clock too
    always @(posedge clk) was <= rst_n ? a_mine : 16'd0;
    reg r_h = 1'b0, r_own = 1'b0;                       // the last clock's read was h's; it read OWN
    always @(posedge clk) begin r_h <= rst_n && rhart == h; r_own <= a_raddr == 5'h02; end

    integer p;
    reg [12:0] c;
    always @* begin
        c = 13'd0;
        assume (a_halted[h] == b_halted[h]);
        if (hart == h) assume (a_we == b_we && a_addr == b_addr && a_wdata == b_wdata);
        else begin
            if (a_we) assume (other_ok(a_addr, a_wdata, a_mine));
            if (b_we) assume (other_ok(b_addr, b_wdata, b_mine));
        end
        if (rhart == h) assume (a_raddr == b_raddr && (!a_raddr[4] || a_mine[a_raddr[3:0]]));
        for (p = 0; p < 2; p = p + 1)
            if (lane[p]) assume (a_txa[p] == b_txa[p] && a_txb[p] == b_txb[p] && a_txoe[p] == b_txoe[p] && a_safe[p] == b_safe[p]);
        for (p = 0; p < 16; p = p + 1) if (a_mine[p]) begin
            c = a_pcfg[13 * p +: 13];
            if (c[2:0] == 3'd1 || c[2:0] == 3'd2) assume (lane[0]);
            else if (c[2:0] == 3'd3 || c[2:0] == 3'd4) assume (lane[1]);
            else if (c[3]) assume (a_pulls[p] == b_pulls[p]);
            if (!was[p]) begin
                assume (a_held[p] == b_held[p]);
                if (p < 7) assume (a_uo[p] == b_uo[p]);
            end
        end
    end

    reg started = 1'b0;
    always @(posedge clk) started <= 1'b1;
    integer q;
    always @* if (started) begin
        // the state h depends on
        assert (a_shared == b_shared && a_out == b_out && a_mine == b_mine);
        for (q = 0; q < 16; q = q + 1) begin
            if (a_mine[q]) assert (a_pcfg[13 * q +: 13] == b_pcfg[13 * q +: 13]);
            // the pads: every pin h owns
            if (was[q]) assert (a_held[q] == b_held[q]);
            if (was[q] && q < 7) assert (a_uo[q] == b_uo[q]);
            if (was[q] && q >= 8) assert (a_uio[q - 8] == b_uio[q - 8] && a_uoe[q - 8] == b_uoe[q - 8]);
        end
        // what its lanes and its firmware see (OWN also shows the other harts' safepoints)
        assert (a_rxa == b_rxa && a_rxb == b_rxb && a_rxs == b_rxs);
        for (q = 0; q < 2; q = q + 1) if (lane[q]) assert (a_parked[q] == b_parked[q]);
        assert (a_rs[h] == b_rs[h] && a_evp == b_evp && a_evs == b_evs);
        if (r_h) assert (r_own ? {a_rdata[31:12], a_rdata[8 + h], a_rdata[7:0]} == {b_rdata[31:12], b_rdata[8 + h], b_rdata[7:0]}
                               : a_rdata == b_rdata);
    end

    // Not vacuous: h drives a pin high while another hart, halted in A only, has its own pin parked there
    wire [1:0] o = h + 2'd1;
    always @* if (rst_n) cover (was[8] && a_uio[0] && a_uoe[0] && a_halted[o] && !b_halted[o] && a_pcfg[13 * 9 + 7] &&
                                a_pcfg[13 * 9 + 5 +: 2] == o && a_uoe[1] && !b_uoe[1]);
endmodule
