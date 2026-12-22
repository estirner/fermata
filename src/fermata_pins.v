// Pins, ownership and wire events (docs/blocks/pins.md): each output pin's
// source (a hart's OUT register or a lane), open-drain pulls ORed over every
// hart, park rules for halted owners, safepoint conditions, the lanes' input
// pins and owners, res_safe per hart, and six edge-event slots.
`default_nettype none

module fermata_pins (
    input  wire        clk,
    input  wire        rst_n,
    input  wire [4:0]  raddr,
    input  wire [1:0]  rhart,
    input  wire [4:0]  addr,
    input  wire [1:0]  hart,
    input  wire        we,
    input  wire [31:0] wdata,
    output reg  [31:0] rdata,
    input  wire [7:0]  ui_in,
    input  wire [7:0]  uio_in,
    output reg  [6:0]  uo_out,
    output reg  [7:0]  uio_out,
    output reg  [7:0]  uio_oe,
    // Lanes
    input  wire [1:0]  l_tx_a,
    input  wire [1:0]  l_tx_b,
    input  wire [1:0]  l_tx_oe,
    output wire [1:0]  l_rx_a,       // raw pads; each lane synchronises its own
    output wire [1:0]  l_rx_b,
    output wire [1:0]  l_rx_sel,
    input  wire [1:0]  l_at_safe,
    output wire [1:0]  l_parked,
    // Core
    input  wire [3:0]  halted,
    output reg  [3:0]  res_safe,
    output reg  [5:0]  ev_pulse,
    output reg  [5:0]  evstat
`ifdef FORMAL_ISO
    ,
    input  wire [1:0]   fv_h,        // one hart (formal/iso)
    output wire [152:0] fv_shared,  // what every hart shares: ownership of lanes, input selects, event slots
    output wire [15:0]  fv_mine,     // the pins the hart owns
    output wire [15:0]  fv_out,      // its OUT register
    output wire [15:0]  fv_pulls,    // the other harts' pulls
    output wire [207:0] fv_pcfg,
    output wire [15:0]  fv_held
`endif
);
    localparam A_OUT = 5'h00, A_IN = 5'h01, A_OWN = 5'h02, A_LANEIN = 5'h03, A_EVSTAT = 5'h04;

    reg [15:0] out_r [0:3];
    reg [6:0]  own;                  // [2:0] lane 0 {en, hart}, [6:4] lane 1
    reg [23:0] lanein;
    reg [11:0] evc [0:5];
    reg [12:0] pcfg [0:15];
    reg [15:0] in1, in_s;
    reg [5:0]  evprev;
    reg [15:0] held;

    wire [15:0] in_raw = {uio_in, ui_in};
    assign l_rx_a = {in_raw[lanein[11:8]], in_raw[lanein[3:0]]};
    assign l_rx_b = {in_raw[lanein[15:12]], in_raw[lanein[7:4]]};
    assign l_rx_sel = {in_raw[lanein[23:20]], in_raw[lanein[19:16]]};
    assign l_parked = {own[6] && halted[own[5:4]], own[2] && halted[own[1:0]]};

    // ------------------------------------------------------------------
    // Each output pin

    reg [15:0] val, oe, safe_ok, rd_now, heff;
    integer p, h, k, p2, h2, k3, h3, p3, k4;
    reg [12:0] c;
    reg        od, dir, en, pl, parked_p, lv, loe, own_bit, others, own_pull, pull, is_uio;
    reg [1:0]  oh, park, safe;
    reg [2:0]  src;
    always @* begin
        val = 16'd0; oe = 16'd0; safe_ok = 16'hffff; rd_now = 16'd0; heff = 16'd0;
        c = 13'd0; od = 1'b0; dir = 1'b0; en = 1'b0; pl = 1'b0; parked_p = 1'b0; lv = 1'b0; loe = 1'b0;
        own_bit = 1'b0; others = 1'b0; own_pull = 1'b0; pull = 1'b0; is_uio = 1'b0;
        oh = 2'd0; park = 2'd0; safe = 2'd0; src = 3'd0;
        for (p = 0; p < 16; p = p + 1) begin
            own_pull = 1'b0;
            pull = 1'b0;
            c = pcfg[p];
            src = c[2:0]; od = c[3]; dir = c[4]; en = c[7]; oh = c[6:5]; park = c[9:8]; pl = c[10];
            safe = c[12:11];
            is_uio = p >= 8;
            parked_p = en && halted[oh];
            rd_now[p] = is_uio ? in_s[p] : (p == 7 ? 1'b0 : uo_out[p[2:0]]);
            // PARK 2 holds from the clock the (synchronised) pin reads low
            heff[p] = held[p] || (parked_p && park == 2'd2 && !rd_now[p]);
            lv = src == 3'd1 ? l_tx_a[0] : src == 3'd2 ? l_tx_b[0] : src == 3'd3 ? l_tx_a[1] : l_tx_b[1];
            loe = (src == 3'd1 || src == 3'd2) ? l_tx_oe[0] : l_tx_oe[1];
            own_bit = out_r[oh][p];
            others = 1'b0;
            for (h = 0; h < 4; h = h + 1)
                if (h[1:0] != oh) others = others | out_r[h][p];
            if (src != 3'd0 && src <= 3'd4) begin      // SRC 5-7: reserved, act as firmware
                if (od) begin
                    pull = loe && !lv;
                    val[p] = is_uio ? 1'b0 : !pull;
                    oe[p] = is_uio ? pull : 1'b1;
                end else begin
                    val[p] = lv;
                    oe[p] = is_uio ? (loe || dir) : 1'b1;   // DIR: a clock that rests at its idle level
                end
            end else if (od) begin
                own_pull = !parked_p ? own_bit :
                           park == 2'd0 ? own_bit :
                           park == 2'd1 ? !pl :
                           park == 2'd2 ? (heff[p] | own_bit) : 1'b0;
                pull = others | own_pull;
                val[p] = is_uio ? 1'b0 : !pull;
                oe[p] = is_uio ? pull : 1'b1;
            end else begin
                if (parked_p && park == 2'd1) begin
                    val[p] = pl; oe[p] = 1'b1;
                end else if (parked_p && park == 2'd2 && heff[p]) begin
                    val[p] = 1'b0; oe[p] = 1'b1;
                end else if (parked_p && park == 2'd3) begin
                    val[p] = pl; oe[p] = !is_uio;
                end else begin
                    val[p] = own_bit; oe[p] = is_uio ? dir : 1'b1;
                end
            end
            safe_ok[p] = safe == 2'd1 ? !rd_now[p] : safe == 2'd2 ? rd_now[p] : safe == 2'd0;   // SAFE 3: never
        end
    end

    // res_safe per hart: lanes and pins it owns
    reg [3:0] rs;
    always @* begin
        for (h2 = 0; h2 < 4; h2 = h2 + 1) begin
            rs[h2] = 1'b1;
            if (own[2] && own[1:0] == h2[1:0] && !l_at_safe[0]) rs[h2] = 1'b0;
            if (own[6] && own[5:4] == h2[1:0] && !l_at_safe[1]) rs[h2] = 1'b0;
            for (p2 = 0; p2 < 16; p2 = p2 + 1)
                if (p2 != 7 && pcfg[p2][7] && pcfg[p2][6:5] == h2[1:0] && !safe_ok[p2]) rs[h2] = 1'b0;
        end
    end

    // Event slots
    reg [5:0] fire;
    reg       cur, rise, fall, qok;
    always @* begin
        fire = 6'd0; cur = 1'b0; rise = 1'b0; fall = 1'b0; qok = 1'b0;
        for (k4 = 0; k4 < 6; k4 = k4 + 1) begin
            cur = in_s[evc[k4][3:0]];
            rise = cur && !evprev[k4];
            fall = !cur && evprev[k4];
            qok = !evc[k4][11] || in_s[evc[k4][9:6]] == evc[k4][10];
            fire[k4] = ((evc[k4][4] && rise) || (evc[k4][5] && fall)) && qok;
        end
    end

`ifdef FORMAL_ISO
    genvar g;
    assign fv_shared = {own, lanein, evc[0], evc[1], evc[2], evc[3], evc[4], evc[5], in1, in_s, evprev, ev_pulse,
                        evstat};
    assign fv_out = out_r[fv_h];
    assign fv_pulls = (fv_h == 2'd0 ? 16'd0 : out_r[0]) | (fv_h == 2'd1 ? 16'd0 : out_r[1]) |
                      (fv_h == 2'd2 ? 16'd0 : out_r[2]) | (fv_h == 2'd3 ? 16'd0 : out_r[3]);
    assign fv_held = held;
    generate
        for (g = 0; g < 16; g = g + 1) begin : fv
            assign fv_mine[g] = pcfg[g][7] && pcfg[g][6:5] == fv_h;
            assign fv_pcfg[13 * g +: 13] = pcfg[g];
        end
    endgenerate
`endif

    // ------------------------------------------------------------------
    // Registers

    wire [4:0]  wev5 = addr - 5'h05, rev5 = raddr - 5'h05;
    wire [2:0]  wev = wev5[2:0], rev = rev5[2:0];

    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            for (h3 = 0; h3 < 4; h3 = h3 + 1) out_r[h3] <= 16'd0;
            own <= 7'd0;
            lanein <= 24'h5d4398;         // lane 0: uio[0], uio[1], select uio[5]; lane 1: ui[3], ui[4], select ui[5]
            for (k3 = 0; k3 < 6; k3 = k3 + 1) evc[k3] <= 12'd0;
            for (p3 = 0; p3 < 16; p3 = p3 + 1) pcfg[p3] <= 13'd0;
            in1 <= 16'd0; in_s <= 16'd0; evprev <= 6'd0; held <= 16'd0;
            evstat <= 6'd0; ev_pulse <= 6'd0; res_safe <= 4'hf;
            uo_out <= 7'd0; uio_out <= 8'd0; uio_oe <= 8'd0;
        end else begin
            in1 <= in_raw;
            in_s <= in1;
            for (k3 = 0; k3 < 6; k3 = k3 + 1) evprev[k3] <= in_s[evc[k3][3:0]];
            ev_pulse <= fire;
            evstat <= evstat | fire;
            res_safe <= rs;
            for (p3 = 0; p3 < 16; p3 = p3 + 1)
                held[p3] <= pcfg[p3][7] && halted[pcfg[p3][6:5]] && pcfg[p3][9:8] == 2'd2 && (held[p3] || !rd_now[p3]);
            uo_out <= val[6:0];
            uio_out <= val[15:8];
            uio_oe <= oe[15:8];
            if (we) begin
                case (addr)
                    A_OUT:    out_r[hart] <= wdata[15:0] & 16'hff7f;
                    A_OWN:    own <= {wdata[6:4], 1'b0, wdata[2:0]};
                    A_LANEIN: lanein <= wdata[23:0];
                    A_EVSTAT: evstat <= (evstat | fire) & ~wdata[5:0];
                    5'h05, 5'h06, 5'h07, 5'h08, 5'h09, 5'h0a: evc[wev] <= wdata[11:0];
                    default:
                        if (addr[4] && addr[3:0] != 4'd7) pcfg[addr[3:0]] <= wdata[12:0];
                endcase
            end
        end

    // Reads, registered for W, showing a W write of the same clock
    wire        wsame = we && addr == raddr;
    reg  [31:0] rv;
    always @* begin
        rv = 32'd0;
        case (raddr)
            A_OUT:    rv = {16'd0, (we && addr == A_OUT && hart == rhart) ? (wdata[15:0] & 16'hff7f) : out_r[rhart]};
            A_IN:     rv = {16'd0, in_s};
            A_OWN:    rv = {20'd0, res_safe, 1'b0, wsame ? wdata[6:4] : own[6:4], 1'b0, wsame ? wdata[2:0] : own[2:0]};
            A_LANEIN: rv = {8'd0, wsame ? wdata[23:0] : lanein};
            A_EVSTAT: rv = {26'd0, wsame ? (evstat | fire) & ~wdata[5:0] : evstat};
            5'h05, 5'h06, 5'h07, 5'h08, 5'h09, 5'h0a:
                      rv = {20'd0, wsame ? wdata[11:0] : evc[rev]};
            default:
                if (raddr[4] && raddr[3:0] != 4'd7) rv = {19'd0, wsame ? wdata[12:0] : pcfg[raddr[3:0]]};
        endcase
    end
    always @(posedge clk or negedge rst_n)
        if (!rst_n) rdata <= 32'd0;
        else rdata <= rv;
endmodule

`default_nettype wire
