// A programmable serial lane (docs/blocks/lane.md): line codes NRZ, NRZI and
// Manchester, bit stuffing, start-pattern hunting, four end rules, a clock
// line in or out (SPI, I2S), full or half duplex, two CRC checkers, a matcher with a 16-entry action table that sends prepared
// replies with no help from the hart (and keeps sending them while the hart
// is halted), an armed transmit packet, a mailbox, and a pulse generator.
// Lane 0 carries low-speed USB and lane 1 10BASE-T; nothing here is specific
// to either.
`default_nettype none

module fermata_lane #(
    parameter TXD_DEPTH = 6,
    parameter RXD_DEPTH = 6,
    parameter HAS_MBOX = 1,
    parameter FULL = 1             // 0: no reply engine (action table, replies, arming, MATCH1, CRC B)
) (
    input  wire        clk,
    input  wire        rst_n,
    input  wire [15:0] cycle,
    input  wire [4:0]  raddr,      // X: read address
    input  wire [4:0]  addr,       // W: access address
    input  wire        re,
    input  wire        we,
    input  wire [31:0] wdata,
    output reg  [31:0] rdata,
    input  wire        rx_a,
    input  wire        rx_b,
    input  wire        rx_sel,     // chip select, active low (ENDMODE 3)
    output reg         tx_a,
    output reg         tx_b,
    output reg         tx_oe,
    input  wire        parked,
    output reg         at_safe,
    output reg         trig,
    output wire [3:0]  ev
`ifdef FORMAL
    ,
    output wire        fv_tx_start,      // a packet starts this clock (formal/lane)
    output wire        fv_start_reply,   // ... and it is a reply word (R0 or R1)
    output wire        fv_rx_push        // a received word goes to the RX FIFO this clock
`endif
);
    localparam A_CFG = 5'h00, A_RATE = 5'h01, A_HUNT = 5'h02, A_TAIL = 5'h03, A_TIMES = 5'h04, A_WIN = 5'h05,
               A_PULSE = 5'h06, A_CRCCFG = 5'h07, A_CRCAP = 5'h08, A_CRCAR = 5'h09, A_CRCB = 5'h0a,
               A_MATCH0 = 5'h0b, A_CARE0 = 5'h0c, A_MATCH1 = 5'h0d, A_CARE1 = 5'h0e, A_REPLY = 5'h0f,
               A_TXD = 5'h18, A_TXGO = 5'h19, A_RXD = 5'h1a, A_STAT = 5'h1b, A_TSTAMP = 5'h1c,
               A_UNIT = 5'h1d, A_MBOX0 = 5'h1e, A_MBOX1 = 5'h1f;
    localparam [1:0] RAW = 2'd0, NRZ = 2'd1, NRZI = 2'd2, MAN = 2'd3;
    localparam [1:0] ACT_NONE = 2'd0, ACT_REPLY = 2'd1, ACT_NEXT = 2'd2, ACT_ACCEPT = 2'd3;
    localparam [1:0] AW_NONE = 2'd0, AW_NEXT = 2'd1, AW_ACCEPT = 2'd2, AW_ARM = 2'd3;
    localparam [1:0] SRC_R0 = 2'd0, SRC_R1 = 2'd1, SRC_ARM = 2'd2;
    localparam [3:0] TXDP = TXD_DEPTH[3:0], RXDP = RXD_DEPTH[3:0];
    localparam TPW = TXD_DEPTH > 1 ? $clog2(TXD_DEPTH) : 1;   // FIFO pointer widths
    localparam RPW = RXD_DEPTH > 1 ? $clog2(RXD_DEPTH) : 1;
    localparam integer TXD_LAST = TXD_DEPTH - 1, RXD_LAST = RXD_DEPTH - 1;
    localparam [TPW-1:0] TXDM1 = TXD_LAST[TPW-1:0];
    localparam [RPW-1:0] RXDM1 = RXD_LAST[RPW-1:0];

    // ------------------------------------------------------------------
    // Configuration

    reg [15:0] cfg;
    reg [23:0] rate;
    reg [28:0] hunt;
    reg [19:0] tail;
    reg [31:0] times;
    reg [26:0] win;                // {WIN[31:28], WIN[22:0]}
    reg [22:0] pulse;
    reg [20:0] crccfg;
    reg [31:0] crca_poly, crca_res, crcb;
    reg [23:0] match0, match1, care1;
    reg [28:0] care0;
    reg [31:0] reply;
    reg [10:0] act [0:15];

    wire [1:0] code = cfg[1:0];
    wire [2:0] stuff_n = cfg[4:2];
    wire       stuffany = cfg[5], msb = cfg[6], diffout = cfg[7], idle_a = cfg[8], idle_b = cfg[9];
    wire       rxen = cfg[10];
    wire [1:0] endmode = cfg[12:11];
    wire       chknib = cfg[13], awaitarm = cfg[14], cd = cfg[15];
    wire [7:0] pattern = hunt[7:0];
    wire [2:0] plen = hunt[10:8];
    wire [3:0] rsph = hunt[15:12], wlo = hunt[19:16], whi = hunt[23:20], rxlen = hunt[27:24];
    wire       avg = hunt[28];
    wire [3:0] tailn = tail[19:16];
    wire [15:0] tsym = tail[15:0];
    wire [7:0] quiet = times[7:0], resetlen = times[15:8];
    wire [9:0] delay = times[25:16];
    wire [5:0] se0len = times[31:26];
    wire       diffin = se0len != 6'd0;             // the line is a differential pair
    wire [11:0] window = win[11:0];
    wire [6:0] mblen = win[22:16];
    wire       duplex = win[23], clkin = win[24], ckpol = win[25], clkout = win[26];
    wire       selmode = endmode == 2'd3;           // a unit is a chip select
    wire       txck = clkin && !clkout;             // the peer's clock paces the transmitter
    wire [15:0] pper = pulse[15:0];
    wire [3:0] pw = pulse[19:16];
    wire [1:0] psym = pulse[21:20];
    wire       pen = pulse[22];
    wire [4:0] caw = crccfg[4:0];
    wire       ainit = crccfg[5], amsb = crccfg[6];
    wire [3:0] cbw = crccfg[11:8];
    wire       binit = crccfg[12], bmsb = crccfg[13];
    wire [4:0] crcstart = crccfg[20:16];
    wire [4:0] toff = care0[28:24];

    wire [31:0] maska = 32'hffff_ffff >> (5'd31 - caw);
    wire [15:0] maskb = 16'hffff >> (4'd15 - cbw);

    // ------------------------------------------------------------------
    // State declared early (used across sections)

    reg        tx_busy;
    reg [2:0]  holdoff;
    reg        hunting;
    reg        armed;
    reg [1:0]  aw_mode;
    reg        aw_got;

    // ------------------------------------------------------------------
    // RX FIFO: {err, crcb_ok, crca_ok, pat_ok, last, nbits-1, data}

    reg [24:0] rxf [0:RXD_DEPTH-1];
    reg [RPW-1:0] rxf_rd, rxf_wr;
    reg [3:0]  rxf_cnt;
    reg        rx_push;
    reg [24:0] rx_push_d;
    reg        q_rx_valid;          // the RXD value delivered to W was an entry
    wire       rx_pop = re && addr == A_RXD && q_rx_valid && rxf_cnt != 4'd0;
    wire [RPW-1:0] rxf_rd1 = rxf_rd == RXDM1 ? {RPW{1'b0}} : rxf_rd + 1'b1;
    wire [RPW-1:0] rxf_wr1 = rxf_wr == RXDM1 ? {RPW{1'b0}} : rxf_wr + 1'b1;
    wire       rxf_full = rxf_cnt == RXDP;

    // ------------------------------------------------------------------
    // TX FIFO: {nbits-1, data}

    reg [19:0] txf [0:TXD_DEPTH-1];
    reg [TPW-1:0] txf_rd, txf_wr;
    reg [3:0]  txf_cnt;
    wire       tx_push = we && addr == A_TXD && txf_cnt != TXDP;
    reg        tx_popq;             // the TX engine takes the head this clock
    wire [TPW-1:0] txf_rd1 = txf_rd == TXDM1 ? {TPW{1'b0}} : txf_rd + 1'b1;
    wire [TPW-1:0] txf_wr1 = txf_wr == TXDM1 ? {TPW{1'b0}} : txf_wr + 1'b1;
    wire [19:0] txf_head = txf[txf_rd];
    wire       txf_nonempty = txf_cnt != 4'd0;

    // ------------------------------------------------------------------
    // RX: synchronise, edges, sampling ticks

    reg [1:0]  s1, s2;
    reg        lvl_q, se0_q, smp_prev;
    reg [24:0] rx_ph;               // signed, one unit = 2^24: AVG can take it below 0
    reg [1:0]  sel_s;               // chip select, synchronised, 1 = selected
    reg        sel_q, ck_q;
    reg [7:0]  quiet_cnt;
    // A differential pair changes level only when both lines have: a crossover
    // where both read 0 (USB's TLST) or 1 for a while delays both edges alike
    wire       lvl = diffin && s2[1] == s2[0] ? lvl_q : s2[1];
    wire       se0 = s2 == 2'b00;
    wire       edge_in = lvl != lvl_q;
    wire       rx_on = rxen && (duplex || (!tx_busy && holdoff == 3'd0));
    wire       in_win = rx_ph[23:20] >= wlo && rx_ph[23:20] <= whi;
    // An edge restarts the phase; with AVG only the first after a pause does,
    // and the others pull it by 1/8 (hunting) or 1/64 of the error
    wire       resync = edge_in && (avg ? hunting && quiet_cnt[7:2] != 6'd0 : (hunting || in_win));
    wire [25:0] rx_sum = {rx_ph[24], rx_ph} + {2'b00, rate};
    wire       ph_over = !rx_sum[25] && rx_sum[24];
    wire [24:0] ph_n = {rx_sum[25], rx_sum[23:0]};
    wire [7:0] ph_err = {rsph, 4'd0} - ph_n[23:16];
    wire [24:0] ph_pull = hunting ? {{4{ph_err[7]}}, ph_err, 13'd0} : {{7{ph_err[7]}}, ph_err, 10'd0};
    // The clock line: receive on the edge away from CKPOL, transmit on the edge to it
    wire       ck = s2[0];
    wire       sel = sel_s[1];
    wire       rx_edge = ck != ckpol && ck_q == ckpol;
    wire       tx_edge = ck == ckpol && ck_q != ckpol;
    wire       tx_ok = !txck || ((!selmode || sel) && ck == ckpol);   // a start waits for the half before the sample
    wire       desel = txck && selmode && !sel;
    wire       rx_tick = rx_on && (clkin ? rx_edge : !resync && ph_over);

    reg        mh, mfirst;
    wire       man = code == MAN;
    wire       pair_bad = man && mh && (lvl == mfirst);
    wire       take = rx_tick && (!man || (mh && !pair_bad));
    wire       bitv = code == NRZI ? (lvl == smp_prev) : lvl;

    // Hunting
    reg [7:0]  hwin;
    reg [3:0]  hcnt;                // bits taken since hunting began (saturates at 8)
    wire [7:0] hwin_n = {bitv, hwin[7:1]};
    wire [7:0] lenmask = 8'hff >> (3'd7 - plen);
    wire       pat_hit = ((hwin_n >> (3'd7 - plen)) & lenmask) == (pattern & lenmask) && hcnt >= {1'b0, plen};
    wire       unit_start = hunting && (selmode ? rx_on && sel && !sel_q : take && pat_hit);

    // The unit
    reg [11:0] ubits;               // data bits so far (saturating)
    reg [23:0] m;
    reg [2:0]  run;
    reg        lastbit, stuff_err;
    reg [31:0] crca;
    reg [15:0] crcb_s;
    reg        oka, okb;
    reg [15:0] rx_sh;
    reg [3:0]  wcnt;                // bits in the partial word
    reg        pend_v;
    reg [15:0] pend_d;
    reg [3:0]  pend_n;              // nbits-1 of the pending word
    reg        accept_unit;
    reg [63:0] mb_cap;
    reg [9:0]  se0_cnt;
    reg        end_q, head_q;
    reg [15:0] tstart, tend;

    wire       is_stuff = stuff_n != 3'd0 && run == stuff_n;
    wire       dbit = take && !hunting && !is_stuff;              // a data bit of the unit
    wire       sbit = take && !hunting && is_stuff;

    // CRC A and B, one bit
    wire        fa = (amsb ? crca[caw] : crca[0]) ^ bitv;
    wire [31:0] crca_n = amsb ? (((crca << 1) ^ (fa ? crca_poly : 32'd0)) & maska)
                              : ((crca >> 1) ^ (fa ? crca_poly : 32'd0));
    wire        fb = (bmsb ? crcb_s[cbw] : crcb_s[0]) ^ bitv;
    wire [15:0] crcb_n = bmsb ? (((crcb_s << 1) ^ (fb ? crcb[15:0] : 16'd0)) & maskb)
                              : ((crcb_s >> 1) ^ (fb ? crcb[15:0] : 16'd0));
    wire        crc_on = ubits >= {7'd0, crcstart};

    // The word being built, with this bit
    wire [15:0] sh_n = msb ? {rx_sh[14:0], bitv} : (rx_sh | ({15'd0, bitv} << wcnt));
    wire        word_done = dbit && wcnt == rxlen;
    wire        end_len = word_done && endmode == 2'd0;

    // Type and quiet as bits arrive (bits not yet received are 0)
    wire [23:0] m_sh = m >> toff;
    wire [3:0]  type_now = m_sh[3:0];
    wire [10:0] e_now = FULL ? act[type_now] : 11'd0;
    wire        push_ok_now = !parked && !accept_unit && !e_now[9];

    wire end_cond = !hunting && rx_on &&
                    ((endmode == 2'd1 && se0 && se0_q && se0_cnt >= {4'd0, se0len}) ||
                     (selmode && !sel) ||
                     (endmode == 2'd2 && quiet != 8'd0 && quiet_cnt >= quiet) || end_len);

    // ------------------------------------------------------------------
    // End event: flags from the registered unit

    wire [3:0]  utype = m_sh[3:0];
    wire [3:0]  unib = m_sh[7:4];
    wire        chk_ok = !chknib || unib == ~utype;
    wire [23:0] vmask = ubits >= 12'd24 ? 24'hff_ffff : ((24'd1 << ubits[4:0]) - 24'd1);
    wire        pat_ok = (((m ^ match0) & care0[23:0]) == 24'd0) && ((care0[23:0] & ~vmask) == 24'd0) && chk_ok;
    wire        arm_ok = !FULL || ((m ^ match1) & care1) == 24'd0;
    // Without the reply engine a matched unit (pat_ok) raises the trigger and nothing else
    wire [10:0] e = FULL ? act[utype] : 11'b100_0100_0000;
    wire        crc_sel_ok = e[7] ? okb : oka;
    wire        len_err = endmode == 2'd1 && (diffin ? ubits[2:0] > 3'd1 : ubits[2:0] != 3'd0);
    wire        uerr = stuff_err || len_err;
    wire        cond = (!e[6] || pat_ok) && (!e[8] || crc_sel_ok) && !stuff_err;
    wire        cond_next = (!e[8] || crc_sel_ok) && !stuff_err;
    wire [1:0]  act_sel = parked ? e[4:3] : e[1:0];
    wire        rsel = parked ? e[5] : e[2];
    wire        push_ok_end = !parked && !accept_unit && !e[9];
    wire [24:0] end_entry = pend_v ? {uerr, okb, oka, pat_ok, 1'b1, pend_n, pend_d}
                                   : {uerr, okb, oka, pat_ok, 1'b1, wcnt - 4'd1, rx_sh};
    wire        end_has_word = pend_v || wcnt != 4'd0;
    wire        act_q = selmode ? head_q : end_q;      // when the action table is asked
    // The start of an EOP, or a last bit stretched by hubs, can add a bit to the unit
    wire [11:0] mb_bits = {5'd0, mblen} + 12'd1;
    wire        mb_len_ok = ubits == mb_bits || (diffin && ubits == mb_bits + 12'd1);

    // ------------------------------------------------------------------
    // Owed reply and await

    reg        owe;
    reg [9:0]  owe_cnt;
    reg [1:0]  owe_src;
    reg        aw_rsel_r;           // the reply register for the await
    reg [11:0] aw_cnt;
    reg [63:0] mbox;
    reg        mbfull;

    // ------------------------------------------------------------------
    // TX engine state

    reg [23:0] tx_ph;
    reg        tx_tailing, tx_half, tx_from_reply, tx_from_arm, man_bit, tx_lvl, tx_prev;
    reg [15:0] tx_sh;
    reg [4:0]  tx_left;
    reg [3:0]  tail_i;
    reg [2:0]  tx_run;
    reg        go_at_v, go_w;
    reg [15:0] go_at_c;
    reg [19:0] pcnt;
    reg [3:0]  pon;                 // pulse clocks left
    reg        pulse_on;

    wire [24:0] tx_sum = {1'b0, tx_ph} + {1'b0, rate};
    wire        tx_tick = tx_busy && (txck ? tx_edge : tx_sum[24]);

    // Starts
    wire txgo_w   = we && addr == A_TXGO;
    wire tx_flush = txgo_w && wdata[19] && !tx_busy;
    wire go_now   = txgo_w && wdata[19:16] == 4'd0 && !armed;     // bits 16-19 make it something else
    wire go_at    = go_at_v && cycle == go_at_c && !armed;
    wire owe_fire = owe && owe_cnt == 10'd0 && !tx_busy && tx_ok;
    wire owe_arm  = owe_fire && owe_src == SRC_ARM && armed;
    wire owe_word = owe_fire && owe_src != SRC_ARM;
    wire tx_start = !tx_busy && tx_ok && (owe_word || owe_arm || ((go_now || go_at || go_w) && !owe_fire));

    // The next symbol's source at a tick (not tail, not a Manchester second half).
    // A start emits the packet's first symbol in its own clock, so the start's
    // reply word comes straight from REPLY; per-packet state is reset at the end.
    wire        s_rep = tx_start && owe_word;
    wire [15:0] rword = owe_src == SRC_R1 ? reply[31:16] : reply[15:0];
    wire        cur_rep = tx_busy ? tx_from_reply : s_rep;
    wire        tick_eff = tx_start || tx_tick;
    wire        lvl0 = tx_busy ? tx_lvl : idle_a;     // NRZI starts each packet at IDLE_A
    wire        need_stuff = stuff_n != 3'd0 && code != RAW && tx_run == stuff_n;
    wire        use_head = tx_left == 5'd0 && !cur_rep && txf_nonempty;
    wire [4:0]  head_n = {1'b0, txf_head[19:16]} + 5'd1;
    wire [15:0] wsrc = s_rep ? rword : use_head ? txf_head[15:0] : tx_sh;
    wire [4:0]  wleft = s_rep ? 5'd16 : use_head ? head_n : tx_left;
    wire        have_bit = wleft != 5'd0;
    wire        dsel_msb = wsrc[wleft[3:0] - 4'd1];
    wire        dbit_tx = msb ? dsel_msb : wsrc[0];
    wire        d1_tx = wsrc[1];
    // The tick on which the packet ends
    wire        tx_end_now = tx_tick && (tx_tailing ? tail_i == tailn
                                                    : !tx_half && !need_stuff && !have_bit && tailn == 4'd0);

    // ------------------------------------------------------------------
    // Sequential logic

    integer i, irx, itx;
    wire stat_w = we && addr == A_STAT;

    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            cfg <= 16'd0; rate <= 24'd0; hunt <= 29'd0; tail <= 20'd0; times <= 32'd0; win <= 27'd0;
            pulse <= 23'd0; crccfg <= 21'd0; crca_poly <= 32'd0; crca_res <= 32'd0; crcb <= 32'd0;
            match0 <= 24'd0; care0 <= 29'd0; match1 <= 24'd0; care1 <= 24'd0; reply <= 32'd0;
            for (i = 0; i < 16; i = i + 1) act[i] <= 11'd0;
        end else if (we)
            case (addr)
                A_CFG:    cfg <= wdata[15:0];
                A_RATE:   rate <= wdata[23:0];
                A_HUNT:   hunt <= wdata[28:0];
                A_TAIL:   tail <= wdata[19:0];
                A_TIMES:  times <= wdata;
                A_WIN:    win <= {wdata[31:28], wdata[22:16], 4'd0, wdata[11:0]};
                A_PULSE:  pulse <= wdata[22:0];
                A_CRCCFG: crccfg <= {wdata[20:16], 2'd0, wdata[13:8], 1'b0, wdata[6:0]};
                A_CRCAP:  crca_poly <= wdata;
                A_CRCAR:  crca_res <= wdata;
                A_CRCB:   if (FULL) crcb <= wdata;
                A_MATCH0: match0 <= wdata[23:0];
                A_CARE0:  care0 <= wdata[28:0];
                A_MATCH1: if (FULL) match1 <= wdata[23:0];
                A_CARE1:  if (FULL) care1 <= wdata[23:0];
                A_REPLY:  if (FULL) reply <= wdata;
                5'h10, 5'h11, 5'h12, 5'h13, 5'h14, 5'h15, 5'h16, 5'h17: if (FULL) begin
                    act[{addr[2:0], 1'b0}] <= wdata[10:0];
                    act[{addr[2:0], 1'b1}] <= wdata[26:16];
                end
                default: ;
            endcase

    // Sticky status
    reg overrun, txovf, busreset, coll, ended;
    reg [11:0] u_len;
    reg [3:0]  u_type;
    reg        u_pat, u_oka, u_okb, u_arm, u_err;

    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            s1 <= 2'b00; s2 <= 2'b00; lvl_q <= 1'b0; se0_q <= 1'b0; smp_prev <= 1'b0; rx_ph <= 25'd0;
            sel_s <= 2'b00; sel_q <= 1'b0; ck_q <= 1'b0; head_q <= 1'b0;
            mh <= 1'b0; mfirst <= 1'b0; hwin <= 8'd0; hcnt <= 4'd0; hunting <= 1'b1;
            ubits <= 12'd0; m <= 24'd0; run <= 3'd0; lastbit <= 1'b0; stuff_err <= 1'b0;
            crca <= 32'd0; crcb_s <= 16'd0; oka <= 1'b0; okb <= 1'b0;
            rx_sh <= 16'd0; wcnt <= 4'd0; pend_v <= 1'b0; pend_d <= 16'd0; pend_n <= 4'd0;
            accept_unit <= 1'b0; mb_cap <= 64'd0; quiet_cnt <= 8'd0; se0_cnt <= 10'd0; end_q <= 1'b0;
            tstart <= 16'd0; tend <= 16'd0;
            rx_push <= 1'b0; rx_push_d <= 25'd0;
            owe <= 1'b0; owe_cnt <= 10'd0; owe_src <= SRC_R0;
            aw_mode <= AW_NONE; aw_got <= 1'b0; aw_rsel_r <= 1'b0; aw_cnt <= 12'd0;
            mbox <= 64'd0; mbfull <= 1'b0; trig <= 1'b0;
            overrun <= 1'b0; txovf <= 1'b0; busreset <= 1'b0; coll <= 1'b0; ended <= 1'b0;
            u_len <= 12'd0; u_type <= 4'd0; u_pat <= 1'b0; u_oka <= 1'b0; u_okb <= 1'b0; u_arm <= 1'b0;
            u_err <= 1'b0;
        end else begin
            s1 <= {rx_a, rx_b};
            s2 <= s1;
            lvl_q <= lvl;
            se0_q <= se0;
            sel_s <= {sel_s[0], !rx_sel};
            sel_q <= sel;
            ck_q <= ck;
            rx_ph <= resync ? {1'b0, rsph, 20'd0} : avg && edge_in && in_win ? ph_n + ph_pull : ph_n;
            rx_push <= 1'b0;
            trig <= 1'b0;

            // Bus reset: SE0 for RESETLEN x 4 clocks
            se0_cnt <= se0 ? (se0_cnt == 10'h3ff ? se0_cnt : se0_cnt + 10'd1) : 10'd0;
            if (resetlen != 8'd0 && se0 && se0_cnt == {resetlen, 2'b00} - 10'd1)
                busreset <= 1'b1;
            if (cd && tx_busy && edge_in)
                coll <= 1'b1;

            quiet_cnt <= edge_in ? 8'd0 : (rx_tick && quiet_cnt != 8'hff ? quiet_cnt + 8'd1 : quiet_cnt);

            if (rx_tick) begin
                if (man) begin
                    mh <= pair_bad ? 1'b1 : ~mh;
                    mfirst <= lvl;
                end
                if (code == NRZI)
                    smp_prev <= lvl;
            end

            // Hunting for the start pattern
            if (take && hunting) begin
                hwin <= hwin_n;
                if (hcnt != 4'd8) hcnt <= hcnt + 4'd1;
            end
            if (unit_start) begin
                hunting <= 1'b0;
                ubits <= 12'd0; m <= 24'd0; run <= 3'd0; lastbit <= 1'b0; stuff_err <= 1'b0;
                crca <= ainit ? maska : 32'd0;
                crcb_s <= (FULL && binit) ? maskb : 16'd0;
                oka <= 1'b0; okb <= 1'b0;
                rx_sh <= 16'd0; wcnt <= 4'd0; pend_v <= 1'b0;
                tstart <= cycle;
                quiet_cnt <= 8'd0;
                accept_unit <= 1'b0;
                if ((aw_mode == AW_NEXT || aw_mode == AW_ACCEPT) && !aw_got) begin
                    aw_got <= 1'b1;
                    accept_unit <= aw_mode == AW_ACCEPT;
                end else if (aw_mode == AW_ARM)
                    aw_mode <= AW_NONE;
            end

            // A stuffed bit
            if (sbit) begin
                if (bitv != (stuffany ? ~lastbit : 1'b0))
                    stuff_err <= 1'b1;
                run <= stuffany ? 3'd1 : 3'd0;
                lastbit <= bitv;
            end

            // A full word goes out when another bit comes, or at once in a chip select
            if (pend_v && (dbit || selmode)) begin
                pend_v <= 1'b0;
                if (push_ok_now) begin
                    rx_push <= 1'b1;
                    rx_push_d <= {5'b00000, pend_n, pend_d};
                end
            end
            head_q <= selmode && word_done && ubits == {8'd0, wcnt};  // the first word is complete

            // A data bit
            if (dbit) begin
                run <= stuffany ? (bitv == lastbit ? run + 3'd1 : 3'd1) : (bitv ? run + 3'd1 : 3'd0);
                lastbit <= bitv;
                if (ubits != 12'hfff)
                    ubits <= ubits + 12'd1;
                if (ubits < 12'd24)
                    m[ubits[4:0]] <= bitv;
                if (crc_on) begin
                    crca <= crca_n;
                    if (FULL) crcb_s <= crcb_n;
                end
                if (ubits[2:0] == 3'd7) begin
                    oka <= ((crc_on ? crca_n : crca) & maska) == (crca_res & maska);
                    okb <= FULL && ((crc_on ? crcb_n : crcb_s) & maskb) == (crcb[31:16] & maskb);
                end
                if (HAS_MBOX && accept_unit && ubits >= 12'd8 && ubits < 12'd72)
                    mb_cap[ubits[5:0] - 6'd8] <= bitv;
                if (word_done) begin
                    pend_v <= 1'b1;
                    pend_d <= sh_n;
                    pend_n <= rxlen;
                    rx_sh <= 16'd0;
                    wcnt <= 4'd0;
                end else begin
                    rx_sh <= sh_n;
                    wcnt <= wcnt + 4'd1;
                end
            end

            // End condition: back to hunting; the end event is next clock
            end_q <= 1'b0;
            if (end_cond) begin
                hunting <= 1'b1;
                hcnt <= 4'd0;
                end_q <= 1'b1;
            end

            // A transmission abandons a unit in progress
            if (tx_start && !hunting && !duplex) begin
                hunting <= 1'b1;
                hcnt <= 4'd0;
                head_q <= 1'b0;
                pend_v <= 1'b0;
                wcnt <= 4'd0;
                rx_sh <= 16'd0;
                accept_unit <= 1'b0;
            end

            // The end event
            if (end_q) begin
                ended <= 1'b1;
                tend <= cycle;
                u_len <= ubits; u_type <= utype; u_pat <= pat_ok; u_oka <= oka; u_okb <= okb;
                u_arm <= arm_ok; u_err <= uerr;
                if (end_has_word && push_ok_end) begin
                    rx_push <= 1'b1;
                    rx_push_d <= end_entry;
                end
                pend_v <= 1'b0; wcnt <= 4'd0; rx_sh <= 16'd0;
                accept_unit <= 1'b0;
                if (aw_got) begin
                    aw_mode <= AW_NONE;
                    aw_got <= 1'b0;
                    if (aw_mode == AW_NEXT && cond_next) begin
                        owe <= 1'b1; owe_cnt <= delay; owe_src <= {1'b0, aw_rsel_r};
                    end
                    if (aw_mode == AW_ACCEPT && cond_next && mb_len_ok) begin
                        if (HAS_MBOX) begin
                            mbox <= mb_cap;
                            mbfull <= 1'b1;
                        end
                        owe <= 1'b1; owe_cnt <= delay; owe_src <= {1'b0, aw_rsel_r};
                    end
                end
            end
            // The action table: at the end event, or after a chip select's first word
            if (act_q && !aw_got && cond) begin
                trig <= e[10];
                case (act_sel)
                    ACT_REPLY: begin
                        owe <= 1'b1;
                        owe_cnt <= delay;
                        owe_src <= (!parked && armed && arm_ok) ? SRC_ARM : {1'b0, rsel};
                    end
                    ACT_NEXT, ACT_ACCEPT: if (!selmode) begin
                        aw_mode <= act_sel == ACT_NEXT ? AW_NEXT : AW_ACCEPT;
                        aw_got <= 1'b0;
                        aw_rsel_r <= rsel;
                        aw_cnt <= window;
                    end
                    default: ;
                endcase
            end

            // Await window
            if (aw_mode != AW_NONE && !aw_got && !(end_q && !aw_got && cond && (act_sel == ACT_NEXT || act_sel == ACT_ACCEPT))) begin
                if (aw_cnt == 12'd0)
                    aw_mode <= AW_NONE;
                else
                    aw_cnt <= aw_cnt - 12'd1;
            end

            // Owed reply countdown
            if (owe && owe_cnt != 10'd0 && !(act_q || end_q))
                owe_cnt <= owe_cnt - 10'd1;
            if (owe_fire || desel)
                owe <= 1'b0;

            // After an armed packet, await the peer's handshake
            if (tx_end_now && tx_from_arm && awaitarm) begin
                aw_mode <= AW_ARM; aw_got <= 1'b0; aw_cnt <= window;
            end

            if (rx_push && rxf_full)
                overrun <= 1'b1;

            if (stat_w) begin
                if (wdata[4]) overrun <= 1'b0;
                if (wdata[5]) txovf <= 1'b0;
                if (wdata[6]) busreset <= 1'b0;
                if (wdata[7]) coll <= 1'b0;
                if (wdata[9]) ended <= 1'b0;
            end
            if (we && addr == A_TXD && txf_cnt == TXDP)
                txovf <= 1'b1;
            if (we && addr == A_MBOX1)
                mbfull <= 1'b0;
        end

    // RX FIFO storage
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            rxf_rd <= {RPW{1'b0}}; rxf_wr <= {RPW{1'b0}}; rxf_cnt <= 4'd0;
            for (irx = 0; irx < RXD_DEPTH; irx = irx + 1) rxf[irx] <= 25'd0;
        end else begin
            if (rx_push && !rxf_full) begin
                rxf[rxf_wr] <= rx_push_d;
                rxf_wr <= rxf_wr1;
            end
            if (rx_pop)
                rxf_rd <= rxf_rd1;
            rxf_cnt <= rxf_cnt + {3'd0, rx_push && !rxf_full} - {3'd0, rx_pop};
        end

    // TX FIFO storage
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            txf_rd <= {TPW{1'b0}}; txf_wr <= {TPW{1'b0}}; txf_cnt <= 4'd0;
            for (itx = 0; itx < TXD_DEPTH; itx = itx + 1) txf[itx] <= 20'd0;
        end else begin
            if (tx_push) begin
                txf[txf_wr] <= wdata[19:0];
                txf_wr <= txf_wr1;
            end
            if (tx_popq)
                txf_rd <= txf_rd1;
            txf_cnt <= txf_cnt + {3'd0, tx_push} - {3'd0, tx_popq};
            if (tx_flush || (desel && sel_q && !armed)) begin  // TXGO bit 19 while idle, or a chip select's end
                txf_rd <= tx_push ? txf_wr1 : txf_wr;
                txf_cnt <= 4'd0;
            end
        end

    // ------------------------------------------------------------------
    // TX engine

    // Emit one data or stuffed bit d (the first half for Manchester)
    task emit_bit(input d);
        begin
            case (code)
                NRZ: begin
                    tx_a <= d; tx_b <= clkout ? ckpol : diffout ? ~d : idle_b;
                    if (clkout) begin tx_half <= 1'b1; man_bit <= d; end
                end
                NRZI: begin
                    tx_lvl <= d ? lvl0 : ~lvl0;
                    tx_a <= d ? lvl0 : ~lvl0;
                    tx_b <= diffout ? (d ? ~lvl0 : lvl0) : idle_b;
                end
                MAN: begin tx_a <= ~d; tx_b <= d; tx_half <= 1'b1; man_bit <= d; end
                default: ;
            endcase
            tx_prev <= d;
        end
    endtask

    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            tx_busy <= 1'b0; tx_ph <= 24'd0; tx_tailing <= 1'b0; tx_half <= 1'b0; tx_from_reply <= 1'b0;
            tx_from_arm <= 1'b0; man_bit <= 1'b0; tx_lvl <= 1'b0; tx_prev <= 1'b0; tx_sh <= 16'd0;
            tx_left <= 5'd0; tail_i <= 4'd0; tx_run <= 3'd0; tx_a <= 1'b0; tx_b <= 1'b0; tx_oe <= 1'b0;
            holdoff <= 3'd0; armed <= 1'b0; go_at_v <= 1'b0; go_w <= 1'b0; go_at_c <= 16'd0; tx_popq <= 1'b0;
            pcnt <= 20'd0; pon <= 4'd0; pulse_on <= 1'b0;
        end else begin
            tx_popq <= 1'b0;
            if (holdoff != 3'd0)
                holdoff <= holdoff - 3'd1;

            // Bus side of TXGO
            if (txgo_w) begin
                if (wdata[17] && FULL) armed <= 1'b1;
                if (wdata[18]) armed <= 1'b0;
                if (wdata[16] && !wdata[17] && !wdata[18]) begin
                    go_at_v <= 1'b1;
                    go_at_c <= wdata[15:0];
                end
            end
            if (go_at_v && cycle == go_at_c)
                go_at_v <= 1'b0;
            // A start that must wait for the peer's clock
            if (tx_start || tx_flush || (desel && sel_q)) go_w <= 1'b0;
            else if ((go_now || go_at) && !tx_busy && !tx_ok) go_w <= 1'b1;

            // Pulse generator: every (PPER + 1) x 16 clocks while idle
            if (!pen || tx_busy) begin
                pcnt <= 20'd0;
                pulse_on <= 1'b0;
            end else begin
                if (pcnt == {pper, 4'hf}) begin
                    pcnt <= 20'd0;
                    pulse_on <= 1'b1;
                    pon <= pw;
                end else begin
                    pcnt <= pcnt + 20'd1;
                    if (pulse_on) begin
                        if (pon == 4'd0) pulse_on <= 1'b0;
                        else pon <= pon - 4'd1;
                    end
                end
            end

            if (desel && tx_busy) begin                   // deselected: stop at once
                tx_busy <= 1'b0; tx_oe <= 1'b0;
                tx_a <= idle_a; tx_b <= idle_b;
                tx_tailing <= 1'b0; tail_i <= 4'd0; tx_run <= 3'd0; tx_prev <= 1'b0;
                tx_half <= 1'b0; tx_left <= 5'd0; tx_from_reply <= 1'b0;
            end else if (!tx_busy && !tx_start) begin
                tx_ph <= 24'd0;
                if (pulse_on) begin
                    tx_a <= psym[0]; tx_b <= psym[1]; tx_oe <= 1'b1;
                end else begin
                    tx_a <= idle_a; tx_b <= idle_b; tx_oe <= 1'b0;
                end
            end else begin
                if (tx_start) begin                       // the first symbol goes out now
                    tx_busy <= 1'b1;
                    tx_ph <= rate;                        // so each symbol lasts its whole period
                    pulse_on <= 1'b0;
                    tx_from_reply <= s_rep;
                    tx_from_arm <= owe_arm;
                    if (owe_arm) armed <= 1'b0;
                end else
                    tx_ph <= tx_sum[23:0];
                if (tick_eff) begin
                    tx_oe <= 1'b1;                        // with every symbol; the end below clears it
                    if (tx_tailing) begin
                        if (tail_i == tailn) begin
                            tx_busy <= 1'b0;
                            tx_oe <= 1'b0;
                            tx_a <= idle_a; tx_b <= idle_b;
                            holdoff <= 3'd4;
                            tx_tailing <= 1'b0; tail_i <= 4'd0; tx_run <= 3'd0; tx_prev <= 1'b0;
                            tx_half <= 1'b0; tx_left <= 5'd0; tx_from_reply <= 1'b0;
                        end else begin
                            tx_a <= tsym[{tail_i[2:0], 1'b0}];
                            tx_b <= tsym[{tail_i[2:0], 1'b1}];
                            tail_i <= tail_i + 4'd1;
                        end
                    end else if (tx_half) begin
                        tx_a <= man_bit; tx_b <= clkout ? ~ckpol : ~man_bit;   // or the clock's second half
                        tx_half <= 1'b0;
                    end else if (need_stuff) begin
                        emit_bit(stuffany ? ~tx_prev : 1'b0);
                        tx_run <= stuffany ? 3'd1 : 3'd0;
                    end else if (have_bit) begin
                        if (use_head)
                            tx_popq <= 1'b1;
                        if (code == RAW) begin
                            tx_a <= wsrc[0]; tx_b <= d1_tx;
                            tx_sh <= wsrc >> 2;
                            tx_left <= wleft > 5'd2 ? wleft - 5'd2 : 5'd0;
                        end else begin
                            emit_bit(dbit_tx);
                            tx_run <= stuffany ? (dbit_tx == tx_prev ? tx_run + 3'd1 : 3'd1)
                                               : (dbit_tx ? tx_run + 3'd1 : 3'd0);
                            tx_sh <= msb ? wsrc : wsrc >> 1;
                            tx_left <= wleft - 5'd1;
                        end
                    end else if (tailn != 4'd0) begin
                        tx_tailing <= 1'b1;
                        tx_a <= tail[0]; tx_b <= tail[1];
                        tail_i <= 4'd1;
                    end else begin
                        tx_busy <= 1'b0;
                        tx_oe <= 1'b0;
                        tx_a <= idle_a; tx_b <= idle_b;
                        holdoff <= 3'd4;
                        tx_run <= 3'd0; tx_prev <= 1'b0; tx_half <= 1'b0; tx_left <= 5'd0; tx_from_reply <= 1'b0;
                    end
                end
            end
        end

`ifdef FORMAL
    assign fv_tx_start = tx_start;
    assign fv_start_reply = owe_word;
    assign fv_rx_push = rx_push && !rxf_full;
`endif

    // ------------------------------------------------------------------
    // At-safepoint, events

    always @(posedge clk or negedge rst_n)
        if (!rst_n) at_safe <= 1'b1;
        else at_safe <= hunting && !end_q && !head_q && !end_cond && !tx_busy && !tx_start && !owe && !go_at_v && !go_w &&
                        aw_mode == AW_NONE;                // a scheduled start is a unit in flight too

    assign ev = {mbfull, ended, txf_cnt != TXDP, rxf_cnt != 4'd0};

    // ------------------------------------------------------------------
    // Reads: registered for W, and showing a W access in the same clock

    wire        w_same = we && addr == raddr;
    wire        pop_now = rx_pop;
    wire [3:0]  rcnt_after = rxf_cnt - {3'd0, pop_now};
    wire [24:0] head_after = pop_now ? rxf[rxf_rd1] : rxf[rxf_rd];
    wire [31:0] stat_now = {17'd0, at_safe, aw_mode != AW_NONE, armed, tx_busy, hunting, ended, mbfull,
                            coll, busreset, txovf, overrun, rxf_cnt};
    wire [31:0] stat_clr = {22'd0, wdata[9], 1'b0, wdata[7:4], 4'd0};
    reg  [31:0] rv;
    always @* begin
        rv = 32'd0;
        case (raddr)
            A_CFG:    rv = {16'd0, cfg};
            A_RATE:   rv = {8'd0, rate};
            A_HUNT:   rv = {3'd0, hunt};
            A_TAIL:   rv = {12'd0, tail};
            A_TIMES:  rv = times;
            A_WIN:    rv = {win[26:23], 5'd0, win[22:0]};
            A_PULSE:  rv = {9'd0, pulse};
            A_CRCCFG: rv = {11'd0, crccfg};
            A_CRCAP:  rv = crca_poly;
            A_CRCAR:  rv = crca_res;
            A_CRCB:   rv = crcb;
            A_MATCH0: rv = {8'd0, match0};
            A_CARE0:  rv = {3'd0, care0};
            A_MATCH1: rv = {8'd0, match1};
            A_CARE1:  rv = {8'd0, care1};
            A_REPLY:  rv = reply;
            5'h10, 5'h11, 5'h12, 5'h13, 5'h14, 5'h15, 5'h16, 5'h17:
                rv = {5'd0, act[{raddr[2:0], 1'b1}], 5'd0, act[{raddr[2:0], 1'b0}]};
            A_TXD:    rv = {28'd0, TXDP - txf_cnt};
            A_TXGO:   rv = {30'd0, armed, tx_busy};
            A_RXD:    rv = rcnt_after != 4'd0 ? {1'b1, 6'd0, head_after} : 32'd0;
            A_STAT:   rv = stat_w ? stat_now & ~stat_clr : stat_now;
            A_TSTAMP: rv = {tend, tstart};
            A_UNIT:   rv = {11'd0, u_err, u_arm, u_okb, u_oka, u_pat, u_type, u_len};
            A_MBOX0:  rv = HAS_MBOX ? mbox[31:0] : 32'd0;
            A_MBOX1:  rv = HAS_MBOX ? mbox[63:32] : 32'd0;
            default:  rv = 32'd0;
        endcase
    end

    // A W write to a configuration register shows in the same clock's read
    wire cfg_like = raddr <= A_REPLY || (raddr >= 5'h10 && raddr <= 5'h17);
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            rdata <= 32'd0;
            q_rx_valid <= 1'b0;
        end else begin
            rdata <= (w_same && cfg_like) ? rv_written(raddr, wdata) : rv;
            q_rx_valid <= raddr == A_RXD && rcnt_after != 4'd0;
        end

    // The value a configuration register reads after a write of d
    function [31:0] rv_written(input [4:0] a, input [31:0] d);
        case (a)
            A_CFG:    rv_written = {16'd0, d[15:0]};
            A_RATE:   rv_written = {8'd0, d[23:0]};
            A_HUNT:   rv_written = {3'd0, d[28:0]};
            A_TAIL:   rv_written = {12'd0, d[19:0]};
            A_WIN:    rv_written = {d[31:28], 5'd0, d[22:16], 4'd0, d[11:0]};
            A_PULSE:  rv_written = {9'd0, d[22:0]};
            A_CRCCFG: rv_written = {11'd0, d[20:16], 2'd0, d[13:8], 1'b0, d[6:0]};
            A_MATCH0, A_MATCH1, A_CARE1: rv_written = {8'd0, d[23:0]};
            A_CARE0:  rv_written = {3'd0, d[28:0]};
            5'h10, 5'h11, 5'h12, 5'h13, 5'h14, 5'h15, 5'h16, 5'h17:
                rv_written = {5'd0, d[26:16], 5'd0, d[10:0]};
            default:  rv_written = d;
        endcase
    endfunction

    wire _unused = &{1'b0, hwin[0], m_sh[23:8], e_now[10], e_now[8:0], ACT_NONE};
endmodule

`default_nettype wire
