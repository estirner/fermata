// fermata_lane: this repo's model of the programmable serial lane, written
// from specs/lane.md (version 1.5) for clarity rather than area.  One clocked
// block holds the machine.  Its field aliases are the register fields as they
// stood at the edge that starts the clock (a write takes effect on the next
// clock); the read path at the bottom reads the registers after this clock's
// write, which is the bus rule of section 2 (registers store only the bits of
// their named fields, section 9).  The blocking assignments inside that one
// block are deliberate: state updates in program order, so the read path sees
// this clock's write, and a lint tool's BLKSEQ warning is expected.  A packet
// loads the transmit phase accumulator with RATE (section 7), so every symbol,
// the first included, lasts its whole period.  FULL = 0 drops the reply engine
// (section 9): the action table, the prepared replies, arming, MATCH1/CARE1 and
// CRC B read 0 and ignore writes, and trig is a plain pat_ok pulse.
//
// 1.5: every new field is off when 0, and the lane is then the 1.4 lane.
// SE0LEN != 0 holds the receiver's level while the lines are equal and
// stretches the SE0 that ends a unit (section 4).  AVG = 1 replaces the
// hunting edge restart with a first-edge-after-pause restart and fractional
// moves (section 3); the RX accumulator is 25 bits so an AVG move can pull
// the phase below 0 just after a tick (it then does not tick again until it
// passes 1).  DUPLEX = 1 keeps RX running through a transmission.  CLKIN = 1
// takes RX ticks from rx_b's sampling edge and TX symbol steps from its
// return to CLKPOL, and a start then waits for the clock (and, with ENDMODE
// 3, for select) before its first symbol goes out at once.  CLKOUT = 1 (CODE
// 1) makes the clock: two accumulator ticks per bit, tx_b CLKPOL then
// ~CLKPOL, idle at IDLE_B.  ENDMODE 3 starts a unit on the synchronised
// select fall, pushes each full word one clock after its last bit, asks the
// action table once one clock after the first word, and a select rise stops
// the transmitter and empties the TX FIFO unless a packet is armed.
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
    input  wire        rx_sel,
    output reg         tx_a,
    output reg         tx_b,
    output reg         tx_oe,
    input  wire        parked,
    output reg         at_safe,
    output reg         trig,
    output wire [3:0]  ev
);

    localparam [1:0] C_RAW  = 2'd0,
                     C_NRZ  = 2'd1,
                     C_NRZI = 2'd2,
                     C_MAN  = 2'd3;

    localparam [1:0] ACT_REPLY  = 2'd1,
                     ACT_NEXT   = 2'd2,
                     ACT_ACCEPT = 2'd3;

    localparam [1:0] AW_NONE   = 2'd0,
                     AW_ARM    = 2'd1,
                     AW_NEXT   = 2'd2,
                     AW_ACCEPT = 2'd3;

    // ------------------------------------------------------------------
    // Register file, mailbox, FIFOs
    // ------------------------------------------------------------------
    reg [31:0] r_cfg, r_rate, r_hunt, r_tail, r_times, r_win, r_pulse, r_crccfg;
    reg [31:0] r_crca_poly, r_crca_res, r_crcb, r_match0, r_care0;
    reg [31:0] r_match1, r_care1, r_reply;
    reg [31:0] r_act [0:7];
    reg [31:0] mb0, mb1;

    reg [19:0] txq [0:7];
    reg [2:0]  tx_rd, tx_wr;
    reg [3:0]  tx_cnt;

    reg [24:0] rxq [0:7];
    reg [2:0]  rx_rd, rx_wr;
    reg [3:0]  rx_cnt;
    reg [3:0]  rx_cnt_d, rx_cnt_vis;  // 1.6: the count the bus sees

    // ------------------------------------------------------------------
    // Field aliases of the current clock
    // ------------------------------------------------------------------
    reg [1:0]  code;
    reg [2:0]  stuff;
    reg        stuffany, msb, diffout, idle_a, idle_b, rxen;
    reg [1:0]  endmode;
    reg        chknib, awaitarm, cd;
    reg [7:0]  pattern;
    reg [2:0]  plen;
    reg [3:0]  rsph, wlo, whi, rxlen;
    reg        avg;
    reg [15:0] tail_sym;
    reg [3:0]  tailn;
    reg [7:0]  quiet_t, resetlen;
    reg [9:0]  delay_t;
    reg [5:0]  se0len;
    reg [11:0] window_t;
    reg [6:0]  mblen;
    reg        duplex, clkin, clkpol, clkout;
    reg [15:0] pper;
    reg [3:0]  pw;
    reg [1:0]  psym;
    reg        pen;
    reg [4:0]  caw, crcstart;
    reg        a_init, a_msb;
    reg [3:0]  cbw;
    reg        b_init, b_msb;
    reg [4:0]  toff;
    reg [15:0] rep0, rep1;

    // ------------------------------------------------------------------
    // Transmitter
    // ------------------------------------------------------------------
    reg [23:0] tx_acc;
    reg        tx_active;
    reg        tx_in_tail;
    reg [3:0]  tx_tail_i;
    reg [4:0]  tx_nbits;
    reg [4:0]  tx_bitpos;
    reg [15:0] tx_word;
    reg [3:0]  tx_run;
    reg        tx_run_val;
    reg        tx_stuff_pend;
    reg        tx_level;
    reg        man_half;
    reg        man_bit;
    reg [2:0]  tx_hold_cnt;
    reg        tx_was_armed;
    reg        tx_use_fifo;    // this packet sends the FIFO, not one word
    reg        armed;
    reg        start_pending;
    reg        start_wait;           // a start waiting for the clock (1.5)
    reg        at_safe_d;            // 1.6: at_safe's conditions, held
    reg        wait_armed;           // ... of an armed packet
    reg        wait_word;            // ... of one reply word
    reg [15:0] wait_word_v;
    reg [15:0] start_cycle;
    reg        txl_a, txl_b;
    reg        pulse_on;
    reg [3:0]  pulse_cnt;
    reg [20:0] pper_cnt;

    // ------------------------------------------------------------------
    // Receiver
    // ------------------------------------------------------------------
    reg        qa1, qa2, qb1, qb2, qb2_d;
    reg        qs1, qs2, qs2_d;
    reg        lvl, lvl_d;           // the receiver's level (held on SE0LEN)
    reg [24:0] rx_acc;               // phase, 25 bits: AVG can pull it < 0
    reg [2:0]  av_ticks;             // ticks since the last edge (AVG)
    reg        smp_prev, smp_prev_v;
    reg [7:0]  rx_hist;
    reg [3:0]  rx_hist_n;
    reg        rx_active;
    reg [15:0] ulen;
    reg [23:0] m24;
    reg [31:0] crca;
    reg [15:0] crcb;
    reg        crca_ok, crcb_ok;
    reg        stuff_err;
    reg [3:0]  u_run;
    reg        u_run_val;
    reg [15:0] word_data;
    reg [4:0]  word_bits;
    reg        push_pend;            // a full word waits for its push (1.5)
    reg [15:0] push_data;
    reg        act_pend;             // the first word's action, asked next clock
    reg        man_have;
    reg        man_prev;
    reg [6:0]  se0_cnt;
    reg [7:0]  quiet_cnt;
    reg        saw_edge;
    reg        end_pending;
    reg [1:0]  role;
    reg [63:0] cap64;
    reg        overrun, txovf, busreset, coll, ended, mbfull;
    reg [9:0]  se0_long;
    reg [15:0] tstart, tend;
    reg [11:0] len_u;
    reg [3:0]  type_u;
    reg        pat_u, ca_u, cb_u, arm_u, err_u;
    reg [1:0]  await;
    reg [15:0] win_cnt;
    reg        pending_reply;
    reg [9:0]  delay_cnt;
    reg [15:0] rep_rsel;
    reg        rep_arm_ok;
    reg [15:0] aw_rsel;
    reg [9:0]  aw_delay;

    // ------------------------------------------------------------------
    // Clock-local scratch
    // ------------------------------------------------------------------
    reg        smp, smp_b, edge_q, rx_ena;
    reg        raw_a;                   // rx_a synchronised, before the update
    reg        raw_b;                  // rx_b synchronised, likewise
    reg        raw_s;                   // rx_sel synchronised, likewise
    reg        tick_tx, tick_rx, resync_rx;
    reg        clk_sample, clk_return, sel_fall, sel_rise;
    reg        avg_first, avg_win;
    reg [24:0] avg_move;            // an AVG move, in 1/2^24 symbols
    reg signed [24:0] e25;          // an AVG error, in 1/2^24 symbols
    reg signed [7:0]  e256;         // ... truncated to 1/256
    reg [23:0] e_neg;
    reg [23:0] rx_p24;              // the phase reached this clock, mod 1
    reg        nf_tail, nf_bit, raw_b0;
    reg        rb, rb_valid;
    reg [3:0]  ttype;
    reg [7:0]  nib_v;
    reg        chk_v, pat_v, arm_v, err_v, crc_cond_v, allow_v, aw_ok;
    reg [31:0] aw_v;
    reg [15:0] ew_v;
    reg        cond;
    integer    i;

    assign ev = {mbfull, ended, (tx_cnt < TXD_DEPTH), (rx_cnt_vis != 0)};

    // ------------------------------------------------------------------
    // Helpers
    // ------------------------------------------------------------------
    function [31:0] width_mask;              // W ones, W = 1..32
        input [5:0] w;
        begin
            width_mask = (w >= 6'd32) ? 32'hffff_ffff : ((32'h1 << w) - 32'h1);
        end
    endfunction

    function [31:0] crc_step;                // one bit through a CRC state
        input [31:0] s;
        input        b;
        input        m;
        input [31:0] p;
        input [5:0]  w;
        reg          f;
        begin
            if (m) begin
                f = s[w-1] ^ b;
                crc_step = ((s << 1) ^ (f ? p : 32'h0)) & width_mask(w);
            end else begin
                f = s[0] ^ b;
                crc_step = (s >> 1) ^ (f ? p : 32'h0);
            end
        end
    endfunction

    function [4:0] care_need;                // CARE0's highest set bit + 1
        input [23:0] c;
        integer k;
        begin
            care_need = 5'd0;
            for (k = 0; k < 24; k = k + 1)
                if (c[k]) care_need = k + 1;
        end
    endfunction

    // QUIET of the entry for a type
    function ew_quiet;
        input [3:0] ty;
        reg [31:0] aw;
        reg [15:0] ew;
        begin
            aw = r_act[ty[3:1]];
            ew = ty[0] ? aw[31:16] : aw[15:0];
            ew_quiet = ew[9];
        end
    endfunction

    function [31:0] rd_mux;
        input [4:0] a;
        begin
            case (a)
                5'h00: rd_mux = r_cfg;
                5'h01: rd_mux = r_rate;
                5'h02: rd_mux = r_hunt;
                5'h03: rd_mux = r_tail;
                5'h04: rd_mux = r_times;
                5'h05: rd_mux = r_win;
                5'h06: rd_mux = r_pulse;
                5'h07: rd_mux = r_crccfg;
                5'h08: rd_mux = r_crca_poly;
                5'h09: rd_mux = r_crca_res;
                5'h0a: rd_mux = (FULL != 0) ? r_crcb : 32'h0;
                5'h0b: rd_mux = r_match0;
                5'h0c: rd_mux = r_care0;
                5'h0d: rd_mux = (FULL != 0) ? r_match1 : 32'h0;
                5'h0e: rd_mux = (FULL != 0) ? r_care1 : 32'h0;
                5'h0f: rd_mux = (FULL != 0) ? r_reply : 32'h0;
                5'h10, 5'h11, 5'h12, 5'h13,
                5'h14, 5'h15, 5'h16, 5'h17:
                    rd_mux = (FULL != 0) ? r_act[a[2:0]] : 32'h0;
                5'h18: rd_mux = TXD_DEPTH - tx_cnt;
                5'h19: rd_mux = {30'h0, armed, tx_active};
                5'h1a: rd_mux = (rx_cnt_vis != 4'd0)
                                 ? (32'h8000_0000 | {7'h0, rxq[rx_rd]})
                                 : 32'h0;
                5'h1b: rd_mux = {17'h0, at_safe, (await != AW_NONE), armed,
                                 tx_active, !rx_active, ended, mbfull, coll,
                                 busreset, txovf, overrun, rx_cnt_vis};
                5'h1c: rd_mux = {tend, tstart};
                5'h1d: rd_mux = {11'h0, err_u, arm_u, cb_u, ca_u, pat_u,
                                 type_u, len_u};
                5'h1e: rd_mux = HAS_MBOX ? mb0 : 32'h0;
                5'h1f: rd_mux = HAS_MBOX ? mb1 : 32'h0;
                default: rd_mux = 32'h0;
            endcase
        end
    endfunction

    // ------------------------------------------------------------------
    // Transmitter procedures
    // ------------------------------------------------------------------
    task tx_drive_bit;
        input b;
        begin
            case (code)
                C_NRZ: begin
                    if (clkout) begin
                        // 1.5 CLKOUT: first half of the bit, the clock at
                        // CLKPOL; the second half follows at the next tick
                        txl_a = b;
                        txl_b = clkpol;
                    end else begin
                        txl_a = b;
                        txl_b = diffout ? ~b : idle_b;
                    end
                end
                C_NRZI: begin
                    if (!b) tx_level = ~tx_level;
                    txl_a = tx_level;
                    txl_b = diffout ? ~tx_level : idle_b;
                end
                default: begin                       // Manchester, first half
                    txl_a = ~b;
                    txl_b = b;
                end
            endcase
        end
    endtask

    task tx_drive_man2;
        input b;
        begin
            txl_a = b;
            txl_b = ~b;
        end
    endtask

    task tx_drive_tail;
        input [3:0] k;
        begin
            txl_a = tail_sym[{k, 1'b0}];
            txl_b = tail_sym[{k, 1'b0} + 4'd1];
        end
    endtask

    task tx_fetch;                    // next packet bit, or "tail"
        begin
            nf_tail = 1'b0;
            nf_bit  = 1'b0;
            if (tx_stuff_pend) begin
                nf_bit        = stuffany ? ~tx_run_val : 1'b0;
                tx_stuff_pend = 1'b0;
                tx_run        = stuffany ? 4'd1 : 4'd0;
                tx_run_val    = nf_bit;
            end else begin
                if (tx_bitpos >= tx_nbits) begin
                    if (tx_use_fifo && tx_cnt != 4'd0) begin
                        tx_word   = txq[tx_rd][15:0];
                        tx_nbits  = {1'b0, txq[tx_rd][19:16]} + 5'd1;
                        tx_bitpos = 5'd0;
                        tx_rd     = tx_rd + 3'd1;
                        tx_cnt    = tx_cnt - 4'd1;
                    end else begin
                        nf_tail = 1'b1;
                    end
                end
                if (!nf_tail) begin
                    nf_bit    = msb ? tx_word[tx_nbits - 5'd1 - tx_bitpos]
                                    : tx_word[tx_bitpos[3:0]];
                    tx_bitpos = tx_bitpos + 5'd1;
                    if (stuffany) begin
                        if (tx_run != 4'd0 && nf_bit == tx_run_val) begin
                            tx_run = tx_run + 4'd1;
                        end else begin
                            tx_run     = 4'd1;
                            tx_run_val = nf_bit;
                        end
                    end else begin
                        if (nf_bit) begin
                            tx_run = tx_run + 4'd1;
                        end else begin
                            tx_run     = 4'd0;
                            tx_run_val = 1'b0;
                        end
                    end
                    if (stuff != 4'd0 && tx_run == stuff)
                        tx_stuff_pend = 1'b1;
                end
            end
        end
    endtask

    task tx_enter_tail;
        begin
            if (tailn == 4'd0) begin
                tx_end_packet;
            end else begin
                tx_in_tail = 1'b1;
                tx_tail_i  = 4'd0;
                tx_drive_tail(4'd0);
            end
        end
    endtask

    task tx_first;                    // drive the first symbol of a packet
        begin
            tx_fetch;
            if (nf_tail) begin
                tx_enter_tail;
            end else if (code == C_MAN) begin
                man_bit  = nf_bit;
                man_half = 1'b1;
                tx_drive_bit(nf_bit);
            end else if (code == C_RAW) begin
                raw_b0 = nf_bit;
                tx_fetch;
                txl_a = raw_b0;
                txl_b = nf_tail ? 1'b0 : nf_bit;
            end else begin
                tx_drive_bit(nf_bit);
                if (code == C_NRZ && clkout) man_half = 1'b1;
            end
        end
    endtask

    task tx_start_fifo;
        input was_armed;
        begin
            tx_active     = 1'b1;
            tx_in_tail    = 1'b0;
            tx_nbits      = 5'd0;
            tx_bitpos     = 5'd0;
            tx_stuff_pend = 1'b0;
            tx_run        = 4'd0;
            tx_run_val    = 1'b0;
            tx_level      = idle_a;
            man_half      = 1'b0;
            tx_was_armed  = was_armed;
            tx_use_fifo   = 1'b1;
            tx_acc        = 24'h0;   // becomes RATE: the first symbol's period
            pulse_on      = 1'b0;
            pulse_cnt     = 4'd0;
            pper_cnt      = 21'h0;
            // 1.5: with DUPLEX = 1 a start abandons nothing
            if (!duplex) begin
                rx_active = 1'b0;
                rx_hist_n = 4'd0;
                role      = AW_NONE;
            end
            tx_first;
        end
    endtask

    task tx_start_word;
        input [15:0] w;
        begin
            tx_active     = 1'b1;
            tx_in_tail    = 1'b0;
            tx_nbits      = 5'd16;
            tx_bitpos     = 5'd0;
            tx_word       = w;
            tx_stuff_pend = 1'b0;
            tx_run        = 4'd0;
            tx_run_val    = 1'b0;
            tx_level      = idle_a;
            man_half      = 1'b0;
            tx_was_armed  = 1'b0;
            tx_use_fifo   = 1'b0;
            tx_acc        = 24'h0;   // becomes RATE: the first symbol's period
            pulse_on      = 1'b0;
            pulse_cnt     = 4'd0;
            pper_cnt      = 21'h0;
            // 1.5: with DUPLEX = 1 a start abandons nothing
            if (!duplex) begin
                rx_active = 1'b0;
                rx_hist_n = 4'd0;
                role      = AW_NONE;
            end
            tx_first;
        end
    endtask

    // 1.5: what every unit start does (a pattern match, or the select
    // fall with ENDMODE 3)
    task unit_start;
        begin
            rx_active = 1'b1;
            tstart    = cycle;
            ulen      = 16'd0;
            m24       = 24'h0;
            cap64     = 64'h0;
            crca      = a_init ? (32'hffff_ffff >>
                                  (5'd31 - caw)) : 32'h0;
            crcb      = b_init ? (16'hffff >> (4'd15 - cbw))
                               : 16'h0;
            crca_ok   = 1'b0;
            crcb_ok   = 1'b0;
            stuff_err = 1'b0;
            u_run     = 4'd0;
            u_run_val = 1'b0;
            word_data = 16'h0;
            word_bits = 5'd0;
            push_pend = 1'b0;
            act_pend  = 1'b0;
            se0_cnt   = 7'd0;
            quiet_cnt = 8'd0;
            if (await == AW_NEXT)   role = AW_NEXT;
            if (await == AW_ACCEPT) role = AW_ACCEPT;
            if (await != AW_NONE)   await = AW_NONE;
        end
    endtask

    task tx_end_packet;
        begin
            tx_active   = 1'b0;
            tx_hold_cnt = 3'd4;
            if (tx_was_armed && awaitarm) begin
                await   = AW_ARM;
                win_cnt = {4'h0, window_t};
            end
            tx_was_armed = 1'b0;
            tx_use_fifo  = 1'b0;
        end
    endtask

    // ------------------------------------------------------------------
    // The machine
    // ------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            r_cfg = 32'h0; r_rate = 32'h0; r_hunt = 32'h0; r_tail = 32'h0;
            r_times = 32'h0; r_win = 32'h0; r_pulse = 32'h0;
            r_crccfg = 32'h0; r_crca_poly = 32'h0; r_crca_res = 32'h0;
            r_crcb = 32'h0; r_match0 = 32'h0; r_care0 = 32'h0;
            r_match1 = 32'h0; r_care1 = 32'h0; r_reply = 32'h0;
            for (i = 0; i < 8; i = i + 1) r_act[i] = 32'h0;
            mb0 = 32'h0; mb1 = 32'h0;
            tx_rd = 3'd0; tx_wr = 3'd0; tx_cnt = 4'd0;
            rx_rd = 3'd0; rx_wr = 3'd0; rx_cnt = 4'd0;
            code = 2'd0; stuff = 3'd0; stuffany = 1'b0; msb = 1'b0;
            diffout = 1'b0; idle_a = 1'b0; idle_b = 1'b0; rxen = 1'b0;
            endmode = 2'd0; chknib = 1'b0; awaitarm = 1'b0; cd = 1'b0;
            pattern = 8'h0; plen = 3'd0; rsph = 4'd0; wlo = 4'd0;
            whi = 4'd0; rxlen = 4'd0; avg = 1'b0; tail_sym = 16'h0;
            tailn = 4'd0; se0len = 6'd0;
            quiet_t = 8'd0; resetlen = 8'd0; delay_t = 10'd0;
            window_t = 12'd0; mblen = 7'd0; duplex = 1'b0;
            clkin = 1'b0; clkpol = 1'b0; clkout = 1'b0;
            pper = 16'h0; pw = 4'd0;
            psym = 2'd0; pen = 1'b0; caw = 5'd0; crcstart = 5'd0;
            a_init = 1'b0; a_msb = 1'b0; cbw = 4'd0; b_init = 1'b0;
            b_msb = 1'b0; toff = 4'd0; rep0 = 16'h0; rep1 = 16'h0;
            tx_acc = 24'h0; tx_active = 1'b0; tx_in_tail = 1'b0;
            tx_tail_i = 4'd0; tx_nbits = 5'd0; tx_bitpos = 5'd0;
            tx_word = 16'h0; tx_run = 4'd0; tx_run_val = 1'b0;
            tx_stuff_pend = 1'b0; tx_level = 1'b0; man_half = 1'b0;
            man_bit = 1'b0; tx_hold_cnt = 3'd0; tx_was_armed = 1'b0;
            armed = 1'b0; start_pending = 1'b0; start_wait = 1'b0;
            wait_armed = 1'b0; wait_word = 1'b0; wait_word_v = 16'h0;
            start_cycle = 16'h0;
            txl_a = 1'b0; txl_b = 1'b0; pulse_on = 1'b0; pulse_cnt = 4'd0;
            pper_cnt = 21'h0;
            rx_cnt_d = 4'd0; rx_cnt_vis = 4'd0;
            qa1 = 1'b0; qa2 = 1'b0; qb1 = 1'b0; qb2 = 1'b0;
            qb2_d = 1'b0; qs1 = 1'b0; qs2 = 1'b0; qs2_d = 1'b0;
            lvl = 1'b0; lvl_d = 1'b0; av_ticks = 3'd0;
            rx_acc = 25'h0; smp_prev = 1'b0; smp_prev_v = 1'b0;
            rx_hist = 8'h0; rx_hist_n = 4'd0; rx_active = 1'b0;
            ulen = 16'd0; m24 = 24'h0; crca = 32'h0; crcb = 16'h0;
            crca_ok = 1'b0; crcb_ok = 1'b0; stuff_err = 1'b0;
            u_run = 4'd0; u_run_val = 1'b0; word_data = 16'h0;
            word_bits = 5'd0; push_pend = 1'b0; push_data = 16'h0;
            act_pend = 1'b0; man_have = 1'b0; man_prev = 1'b0;
            se0_cnt = 7'd0; quiet_cnt = 8'd0; saw_edge = 1'b0;
            end_pending = 1'b0; role = AW_NONE; cap64 = 64'h0;
            overrun = 1'b0; txovf = 1'b0; busreset = 1'b0; coll = 1'b0;
            ended = 1'b0; mbfull = 1'b0; se0_long = 10'd0;
            tstart = 16'h0; tend = 16'h0; len_u = 12'd0; type_u = 4'd0;
            pat_u = 1'b0; ca_u = 1'b0; cb_u = 1'b0; arm_u = 1'b0;
            err_u = 1'b0; await = AW_NONE; win_cnt = 16'd0;
            pending_reply = 1'b0; delay_cnt = 10'd0; rep_rsel = 16'h0;
            rep_arm_ok = 1'b0; aw_rsel = 16'h0; aw_delay = 10'd0;
            at_safe = 1'b0; at_safe_d = 1'b0; trig = 1'b0;
            rdata = 32'h0;
            tx_a = 1'b0; tx_b = 1'b0; tx_oe = 1'b0;
        end else begin
            // ----------------------------------------------------------
            // Register fields as they stood at this edge
            // ----------------------------------------------------------
            code      = r_cfg[1:0];
            stuff     = r_cfg[4:2];
            stuffany  = r_cfg[5];
            msb       = r_cfg[6];
            diffout   = r_cfg[7];
            idle_a    = r_cfg[8];
            idle_b    = r_cfg[9];
            rxen      = r_cfg[10];
            endmode   = r_cfg[12:11];
            chknib    = r_cfg[13];
            awaitarm  = r_cfg[14];
            cd        = r_cfg[15];
            pattern   = r_hunt[7:0];
            plen      = r_hunt[10:8];
            rsph      = r_hunt[15:12];
            wlo       = r_hunt[19:16];
            whi       = r_hunt[23:20];
            rxlen     = r_hunt[27:24];
            avg       = r_hunt[28];
            tail_sym  = r_tail[15:0];
            tailn     = r_tail[19:16];
            quiet_t   = r_times[7:0];
            resetlen  = r_times[15:8];
            delay_t   = r_times[25:16];
            se0len    = r_times[31:26];
            window_t  = r_win[11:0];
            mblen     = r_win[22:16];
            duplex    = r_win[28];
            clkin     = r_win[29];
            clkpol    = r_win[30];
            clkout    = r_win[31];
            pper      = r_pulse[15:0];
            pw        = r_pulse[19:16];
            psym      = r_pulse[21:20];
            pen       = r_pulse[22];
            caw       = r_crccfg[4:0];
            a_init    = r_crccfg[5];
            a_msb     = r_crccfg[6];
            cbw       = r_crccfg[11:8];
            b_init    = r_crccfg[12];
            b_msb     = r_crccfg[13];
            crcstart  = r_crccfg[20:16];
            toff      = r_care0[28:24];
            rep0      = r_reply[15:0];
            rep1      = r_reply[31:16];

            // 1.6: a pushed entry shows in ev, STAT and RXD two
            // clocks after its push: the count the bus sees is the
            // count as it stood at the end of the previous clock
            rx_cnt_vis = rx_cnt_d;

            // ----------------------------------------------------------
            // Input synchronisers, the sample the receiver sees, the edge,
            // and the tick/resync decisions, all from the state that held
            // during the clock just ended.  1.5: with SE0LEN != 0 the
            // receiver's level follows rx_a only while the lines differ
            // and holds while they are equal; select has its own pair of
            // synchronisers; with CLKIN the ticks come from rx_b's edges.
            // ----------------------------------------------------------
            raw_a = qa2;
            raw_b = qb2;
            raw_s = qs2;
            smp   = (se0len != 6'd0 && qa2 == qb2) ? lvl : qa2;
            smp_b = qb2;
            edge_q = smp ^ lvl_d;
            lvl    = smp;
            lvl_d  = smp;
            clk_sample = clkin && (qb2 == ~clkpol) && (qb2_d == clkpol);
            clk_return = clkin && (qb2 == clkpol) && (qb2_d != clkpol);
            sel_fall   = qs2_d && !qs2;
            sel_rise   = qs2 && !qs2_d;
            qa2    = qa1;
            qa1    = rx_a;
            qb2_d  = qb2;
            qb2    = qb1;
            qb1    = rx_b;
            qs2_d  = qs2;
            qs2    = qs1;
            qs1    = rx_sel;

            // 1.5: DUPLEX keeps RX running through a transmission
            rx_ena  = rxen && (duplex ||
                               (!tx_active && tx_hold_cnt == 3'd0));
            tick_tx = clkin && !clkout ? clk_return
                      : ({1'b0, tx_acc} + {1'b0, r_rate[23:0]}) >=
                        25'h1_000000;
            tick_rx = clkin ? clk_sample
                      : (!rx_acc[24] &&
                         ({1'b0, rx_acc} + {1'b0, r_rate[23:0]}) >=
                         25'h1_000000);
            // 1.5 AVG: only the first edge after a pause restarts the
            // phase, and only while hunting; every other edge inside the
            // window moves it by a fraction of its error
            avg_first = rx_ena && edge_q && !rx_active && av_ticks >= 3'd4;
            avg_win   = rx_ena && edge_q &&
                        (rx_acc[23:20] >= wlo && rx_acc[23:20] <= whi);
            resync_rx = !clkin && rx_ena && edge_q && !avg &&
                        (!rx_active ||
                         (rx_acc[23:20] >= wlo && rx_acc[23:20] <= whi));

            trig = 1'b0;

            // ----------------------------------------------------------
            // Bus reset: both inputs 0 for RESETLEN x 4 consecutive clocks
            // (the lines themselves, not the held level of SE0LEN)
            // ----------------------------------------------------------
            if (resetlen != 8'd0 && !raw_a && !smp_b) begin
                if (se0_long + 10'd1 >= resetlen * 4) busreset = 1'b1;
                else se0_long = se0_long + 10'd1;
            end else begin
                se0_long = 10'd0;
            end

            // ----------------------------------------------------------
            // X-stage read consumed in W: pop RXD, if X saw an entry
            // ----------------------------------------------------------
            if (re && addr == 5'h1a && rdata[31] && rx_cnt != 4'd0) begin
                rx_rd  = rx_rd + 3'd1;
                rx_cnt = rx_cnt - 4'd1;
                rx_cnt_d = rx_cnt_d - 4'd1;   // the visible copy follows
            end

            // ----------------------------------------------------------
            // End event: one clock after the end condition, from the unit's
            // registered state.
            // ----------------------------------------------------------
            if (end_pending) begin
                end_pending = 1'b0;
                ttype = (m24 >> toff) & 4'hf;
                nib_v = (m24 >> toff) & 8'hff;
                chk_v = chknib ? (nib_v[3:0] == ~nib_v[7:4]) : 1'b1;
                pat_v = (((m24 ^ r_match0) & r_care0[23:0]) == 24'h0)
                     && (ulen >= {11'h0, care_need(r_care0[23:0])})
                     && chk_v;
                arm_v = (FULL == 0) ? 1'b1
                      : (((m24 ^ r_match1) & r_care1[23:0]) == 24'h0);
                // 1.5: with SE0LEN != 0 one extra bit is not an error
                err_v = stuff_err ||
                        (endmode == 2'd1 && ulen[2:0] != 3'd0 &&
                         !(se0len != 6'd0 && ulen[2:0] == 3'd1));
                aw_v  = r_act[ttype[3:1]];
                ew_v  = ttype[0] ? aw_v[31:16] : aw_v[15:0];
                crc_cond_v = !ew_v[8] || (ew_v[7] ? crcb_ok : crca_ok);

                if (role == AW_NONE) begin
                    if (FULL == 0) begin
                        // 1.4: no action table; the match alone pulses trig
                        trig = pat_v && !stuff_err;
                    end else if (endmode == 2'd3) begin
                        // 1.5: ENDMODE 3 asked the action table once, one
                        // clock after the unit's first word; the end event
                        // does not ask again
                    end else begin
                    cond = (!ew_v[6] || pat_v) && crc_cond_v && !stuff_err;
                    if (cond) begin
                        trig = ew_v[10];
                        case (parked ? ew_v[4:3] : ew_v[1:0])
                            ACT_REPLY: begin
                                pending_reply = 1'b1;
                                // 1.6: asked at E, the reply starts at
                                // E + DELAY + 1 at the earliest
                                delay_cnt     = delay_t + 10'd1;
                                rep_rsel      = parked ? ew_v[5] : ew_v[2];
                                // parked replies are always the word
                                rep_arm_ok    = arm_v && !parked;
                            end
                            ACT_NEXT: begin
                                await    = AW_NEXT;
                                win_cnt  = {4'h0, window_t};
                                aw_rsel  = parked ? ew_v[5] : ew_v[2];
                                aw_delay = delay_t;
                            end
                            ACT_ACCEPT: begin
                                await    = AW_ACCEPT;
                                win_cnt  = {4'h0, window_t};
                                aw_rsel  = parked ? ew_v[5] : ew_v[2];
                                aw_delay = delay_t;
                            end
                            default: ;
                        endcase
                    end
                    end
                end else begin
                    // the awaited unit: its own entry's CRC condition
                    // decides, and its own action does not run.  ACCEPT
                    // needs the length too (MBLEN+1, or one more with
                    // SE0LEN): "if the condition fails, nothing is
                    // stored and nothing is sent"
                    aw_ok = (role == AW_NEXT) ||
                            (ulen == ({9'h0, mblen} + 16'd1)) ||
                            (se0len != 6'd0 &&
                             ulen == ({9'h0, mblen} + 16'd2));
                    if (crc_cond_v && aw_ok) begin
                        pending_reply = 1'b1;
                        delay_cnt     = aw_delay + 10'd1;   // 1.6 as REPLY
                        rep_rsel      = aw_rsel;
                        rep_arm_ok    = 1'b0;
                        if (role == AW_ACCEPT) begin
                            // byte k is unit bits 8+8k..15+8k with the
                            // first of them the byte's LSB; cap64 shifted
                            // the first of the 64 in to bit 63
                            mb0 = {cap64[32], cap64[33], cap64[34],
                                   cap64[35], cap64[36], cap64[37],
                                   cap64[38], cap64[39],
                                   cap64[40], cap64[41], cap64[42],
                                   cap64[43], cap64[44], cap64[45],
                                   cap64[46], cap64[47],
                                   cap64[48], cap64[49], cap64[50],
                                   cap64[51], cap64[52], cap64[53],
                                   cap64[54], cap64[55],
                                   cap64[56], cap64[57], cap64[58],
                                   cap64[59], cap64[60], cap64[61],
                                   cap64[62], cap64[63]};
                            mb1 = {cap64[0], cap64[1], cap64[2],
                                   cap64[3], cap64[4], cap64[5],
                                   cap64[6], cap64[7],
                                   cap64[8], cap64[9], cap64[10],
                                   cap64[11], cap64[12], cap64[13],
                                   cap64[14], cap64[15],
                                   cap64[16], cap64[17], cap64[18],
                                   cap64[19], cap64[20], cap64[21],
                                   cap64[22], cap64[23],
                                   cap64[24], cap64[25], cap64[26],
                                   cap64[27], cap64[28], cap64[29],
                                   cap64[30], cap64[31]};
                            mbfull = 1'b1;
                        end
                    end
                end

                // the unit's last (or only) word
                if (word_bits != 5'd0) begin
                    allow_v = !parked && (role != AW_ACCEPT) &&
                              (FULL == 0 || !ew_v[9]);
                    if (allow_v) begin
                        if (rx_cnt < RXD_DEPTH) begin
                            rxq[rx_wr] = {err_v, crcb_ok, crca_ok, pat_v,
                                          1'b1, word_bits[3:0] - 4'd1,
                                          word_data};
                            rx_wr  = rx_wr + 3'd1;
                            rx_cnt = rx_cnt + 4'd1;
                        end else begin
                            overrun = 1'b1;
                        end
                    end
                end else if (endmode == 2'd3 && push_pend) begin
                    // 1.5: a full word that completed in the clock select
                    // rose is the unit's last word
                    allow_v = !parked && (role != AW_ACCEPT) &&
                              (FULL == 0 || !ew_v[9]);
                    if (allow_v) begin
                        if (rx_cnt < RXD_DEPTH) begin
                            rxq[rx_wr] = {err_v, crcb_ok, crca_ok, pat_v,
                                          1'b1, rxlen, push_data};
                            rx_wr  = rx_wr + 3'd1;
                            rx_cnt = rx_cnt + 4'd1;
                        end else begin
                            overrun = 1'b1;
                        end
                    end
                end
                if (endmode == 2'd3) push_pend = 1'b0;

                tend      = cycle;
                ended     = 1'b1;
                len_u     = (ulen > 16'd4095) ? 12'hfff : ulen[11:0];
                type_u    = ttype;
                pat_u     = pat_v;
                ca_u      = crca_ok;
                cb_u      = crcb_ok;
                arm_u     = arm_v;
                err_u     = err_v;
                rx_active = 1'b0;
                rx_hist_n = 4'd0;
                rx_hist   = 8'h0;
                role      = AW_NONE;
                push_pend = 1'b0;
                act_pend  = 1'b0;
            end

            // ----------------------------------------------------------
            // 1.5 ENDMODE 3: the action table is asked once, one clock
            // after the unit's first word is complete.  type, pat_ok and
            // the CRC flags are those of the bits so far; REPLY works as
            // in section 6, with DELAY counting from here; REPLY_NEXT and
            // ACCEPT do nothing; TRIG pulses here too.
            // ----------------------------------------------------------
            if (act_pend) begin
                act_pend = 1'b0;
                if (FULL != 0) begin
                    ttype = (m24 >> toff) & 4'hf;
                    nib_v = (m24 >> toff) & 8'hff;
                    chk_v = chknib ? (nib_v[3:0] == ~nib_v[7:4]) : 1'b1;
                    pat_v = (((m24 ^ r_match0) & r_care0[23:0]) == 24'h0)
                         && (ulen >= {11'h0, care_need(r_care0[23:0])})
                         && chk_v;
                    arm_v = (((m24 ^ r_match1) & r_care1[23:0]) == 24'h0);
                    aw_v  = r_act[ttype[3:1]];
                    ew_v  = ttype[0] ? aw_v[31:16] : aw_v[15:0];
                    crc_cond_v = !ew_v[8] || (ew_v[7] ? crcb_ok : crca_ok);
                    cond = (!ew_v[6] || pat_v) && crc_cond_v && !stuff_err;
                    if (cond) begin
                        trig = ew_v[10];
                        case (parked ? ew_v[4:3] : ew_v[1:0])
                            ACT_REPLY: begin
                                pending_reply = 1'b1;
                                delay_cnt     = delay_t + 10'd1;
                                rep_rsel      = parked ? ew_v[5] : ew_v[2];
                                // parked replies are always the word
                                rep_arm_ok    = arm_v && !parked;
                            end
                            default: ;   // REPLY_NEXT and ACCEPT do nothing
                        endcase
                    end
                end
            end

            // ----------------------------------------------------------
            // 1.5 ENDMODE 3: a full word is pushed one clock after its
            // last bit, with no flags and last clear (the unit of whole
            // words ends with no entry of its own; ENDED and UNIT tell
            // the end)
            // ----------------------------------------------------------
            if (!end_pending && push_pend) begin
                push_pend = 1'b0;
                allow_v = !parked && (role != AW_ACCEPT) &&
                          (FULL == 0 ||
                           !ew_quiet((m24 >> toff) & 4'hf));
                if (allow_v) begin
                    if (rx_cnt < RXD_DEPTH) begin
                        rxq[rx_wr] = {5'h0, rxlen, push_data};
                        rx_wr  = rx_wr + 3'd1;
                        rx_cnt = rx_cnt + 4'd1;
                    end else begin
                        overrun = 1'b1;
                    end
                end
            end

            // ----------------------------------------------------------
            // 1.5: with CLKIN and ENDMODE 3, select rising stops the
            // transmitter at once, with no tail, drops an owed reply and
            // a start that waits, and empties the TX FIFO unless a
            // packet is still armed.  Words for the next unit are written
            // after it, and TXGO then waits for the next select.
            // ----------------------------------------------------------
            if (clkin && !clkout && endmode == 2'd3 && sel_rise) begin
                if (tx_active) begin
                    tx_active   = 1'b0;
                    tx_in_tail  = 1'b0;
                    tx_use_fifo = 1'b0;
                end
                pending_reply = 1'b0;
                start_wait    = 1'b0;
                if (!armed) begin
                    tx_rd  = 3'd0;
                    tx_wr  = 3'd0;
                    tx_cnt = 4'd0;
                end
            end

            // ----------------------------------------------------------
            // Transmitter: one symbol per tick
            // ----------------------------------------------------------
            if (tx_active && tick_tx) begin
                if (tx_in_tail) begin
                    if (tx_tail_i + 4'd1 >= tailn) begin
                        tx_end_packet;
                    end else begin
                        tx_tail_i = tx_tail_i + 4'd1;
                        tx_drive_tail(tx_tail_i);
                    end
                end else if (code == C_NRZ && clkout) begin
                    // 1.5 CLKOUT: two ticks per bit, the clock CLKPOL in
                    // the first half and ~CLKPOL in the second, so the
                    // peer samples at the middle of the bit
                    if (man_half) begin
                        txl_a   = man_bit;
                        txl_b   = ~clkpol;
                        man_half = 1'b0;
                    end else begin
                        tx_fetch;
                        if (nf_tail) begin
                            tx_enter_tail;
                        end else begin
                            man_bit  = nf_bit;
                            man_half = 1'b1;
                            txl_a = nf_bit;
                            txl_b = clkpol;
                        end
                    end
                end else if (code == C_MAN) begin
                    if (!man_half) begin
                        tx_fetch;
                        if (nf_tail) begin
                            tx_enter_tail;
                        end else begin
                            man_bit  = nf_bit;
                            man_half = 1'b1;
                            tx_drive_bit(nf_bit);
                        end
                    end else begin
                        tx_drive_man2(man_bit);
                        man_half = 1'b0;
                    end
                end else if (code == C_RAW) begin
                    tx_fetch;
                    if (nf_tail) begin
                        tx_enter_tail;
                    end else begin
                        raw_b0 = nf_bit;
                        tx_fetch;
                        txl_a = raw_b0;
                        txl_b = nf_tail ? 1'b0 : nf_bit;
                    end
                end else begin
                    tx_fetch;
                    if (nf_tail) begin
                        tx_enter_tail;
                    end else begin
                        tx_drive_bit(nf_bit);
                    end
                end
            end

            // ----------------------------------------------------------
            // Bus write (W stage)
            // ----------------------------------------------------------
            if (we) begin
                // section 9: bits outside a register's named fields are
                // not stored and read 0
                case (addr)
                    5'h00: r_cfg       = wdata & 32'h0000_ffff;
                    5'h01: r_rate      = wdata & 32'h00ff_ffff;
                    5'h02: r_hunt      = wdata & 32'h1fff_ffff;
                    5'h03: r_tail      = wdata & 32'h000f_ffff;
                    5'h04: r_times     = wdata;   // 1.5: [31:26] SE0LEN
                    5'h05: r_win       = wdata & 32'hf07f_0fff;
                    5'h06: r_pulse     = wdata & 32'h007f_ffff;
                    5'h07: r_crccfg    = wdata & 32'h001f_3f7f;
                    5'h08: r_crca_poly = wdata;
                    5'h09: r_crca_res  = wdata;
                    5'h0a: if (FULL != 0) r_crcb = wdata;
                    5'h0b: r_match0    = wdata & 32'h00ff_ffff;
                    5'h0c: r_care0     = wdata & 32'h1fff_ffff;
                    5'h0d: if (FULL != 0) r_match1 = wdata & 32'h00ff_ffff;
                    5'h0e: if (FULL != 0) r_care1 = wdata & 32'h00ff_ffff;
                    5'h0f: if (FULL != 0) r_reply = wdata;
                    5'h10, 5'h11, 5'h12, 5'h13,
                    5'h14, 5'h15, 5'h16, 5'h17:
                        if (FULL != 0) r_act[addr[2:0]] = wdata;
                    5'h18: begin
                        if (tx_cnt < TXD_DEPTH) begin
                            txq[tx_wr] = wdata[19:0];
                            tx_wr  = tx_wr + 3'd1;
                            tx_cnt = tx_cnt + 4'd1;
                        end else begin
                            txovf = 1'b1;
                        end
                    end
                    5'h19: begin
                        // 1.1: bit 19 flushes the FIFO unless transmitting,
                        // bit 18 disarms (the two together replace an armed
                        // packet); only a write with none of 19, 18, 17 set
                        // starts a packet
                        if (wdata[19] && !tx_active) begin
                            tx_rd  = 3'd0;
                            tx_wr  = 3'd0;
                            tx_cnt = 4'd0;
                        end
                        if (wdata[18]) armed = 1'b0;
                        if (wdata[17]) begin
                            if (!wdata[18] && !wdata[19] && FULL != 0)
                                armed = 1'b1;
                        end else if (!wdata[18] && !wdata[19] && !armed) begin
                            if (wdata[16]) begin
                                start_pending = 1'b1;
                                start_cycle   = wdata[15:0];
                            end else if (clkin && !clkout) begin
                                // 1.5: the start waits for the peer's
                                // clock (and, with ENDMODE 3, select)
                                start_wait = 1'b1;
                            end else begin
                                tx_start_fifo(1'b0);
                            end
                        end
                    end
                    5'h1b: begin
                        if (wdata[4]) overrun  = 1'b0;
                        if (wdata[5]) txovf    = 1'b0;
                        if (wdata[6]) busreset = 1'b0;
                        if (wdata[7]) coll     = 1'b0;
                        if (wdata[9]) ended    = 1'b0;
                    end
                    5'h1f: if (HAS_MBOX) mbfull = 1'b0;
                    default: ;
                endcase
            end

            if (start_pending && cycle == start_cycle) begin
                start_pending = 1'b0;
                if (!armed) begin
                    if (clkin && !clkout) start_wait = 1'b1;
                    else                  tx_start_fifo(1'b0);
                end
            end

            // ----------------------------------------------------------
            // 1.5 CLKIN: a start that waits goes out at once when the
            // synchronised clock is at CLKPOL and, with ENDMODE 3, the
            // chip is selected
            // ----------------------------------------------------------
            if (start_wait && raw_b == clkpol &&
                (endmode != 2'd3 || !raw_s)) begin
                start_wait = 1'b0;
                tx_start_fifo(1'b0);
            end

            // ----------------------------------------------------------
            // Replies and awaits
            // ----------------------------------------------------------
            if (pending_reply) begin
                if (delay_cnt != 10'd0) begin
                    delay_cnt = delay_cnt - 10'd1;
                end else if (clkin && !clkout && !tx_active &&
                             raw_b == clkpol &&
                             (endmode != 2'd3 || !raw_s)) begin
                    // 1.5: an owed reply waits for the peer's clock (and,
                    // with ENDMODE 3, for select) after its delay
                    pending_reply = 1'b0;
                    if (rep_arm_ok && armed) begin
                        armed = 1'b0;
                        tx_start_fifo(1'b1);
                    end else begin
                        tx_start_word(rep_rsel ? rep1 : rep0);
                    end
                end else if (!clkin && !tx_active) begin
                    pending_reply = 1'b0;
                    if (rep_arm_ok && armed) begin
                        armed = 1'b0;
                        tx_start_fifo(1'b1);
                    end else begin
                        tx_start_word(rep_rsel ? rep1 : rep0);
                    end
                end
            end

            if (await != AW_NONE) begin
                if (win_cnt != 16'd0) win_cnt = win_cnt - 16'd1;
                else await = AW_NONE;
            end

            // ----------------------------------------------------------
            // Phase accumulators.  1.5: the RX accumulator is 25 bits, a
            // tick subtracts 2^24, and an AVG move can pull the phase
            // below 0 just after a tick (it then does not tick again until
            // it passes 1); with CLKIN it does not run at all.
            // ----------------------------------------------------------
            tx_acc = tx_acc + r_rate[23:0];   // wraps by itself on a tick

            if (!clkin) begin
                if (resync_rx || (avg && avg_first)) begin
                    // a hunting edge restarts the phase at RSPH; 1.5 with
                    // AVG, only the first edge after a pause does
                    rx_acc = {1'b0, rsph, 20'h0};
                end else begin
                    if (rx_acc[24])
                        rx_acc = rx_acc + {1'b0, r_rate[23:0]};
                    else if (tick_rx)
                        rx_acc = rx_acc + {1'b0, r_rate[23:0]}
                                 - 25'h100_0000;
                    else
                        rx_acc = rx_acc + {1'b0, r_rate[23:0]};
                    // 1.6 AVG: an edge inside the window that is not
                    // the first after a pause moves the phase by a
                    // fraction of its error: RSPH/16 minus the phase
                    // this clock reaches, that phase cut down to a
                    // whole number of 1/256 symbols first; the
                    // difference modulo 1 into [-1/2, 1/2), and the
                    // phase moves by 1/8 of it while hunting and
                    // 1/64 inside a unit
                    if (avg && avg_win && !avg_first) begin
                        rx_p24 = rx_acc[23:0] & 24'hff0000;
                        e25 = $signed({1'b0, rsph, 20'h0}) -
                              $signed({1'b0, rx_p24[23:0]});
                        if (e25 >= 25'sd8388608)
                            e25 = e25 - 25'sd16777216;
                        else if (e25 < -25'sd8388608)
                            e25 = e25 + 25'sd16777216;
                        e256 = e25[23:16];
                        // 1/8 of the error while hunting, 1/64 inside
                        if (!rx_active)
                            avg_move = {{17{e256[7]}}, e256} <<< 13;
                        else
                            avg_move = {{19{e256[7]}}, e256} <<< 10;
                        rx_acc = rx_acc + avg_move;
                    end
                end
            end

            // ----------------------------------------------------------
            // Receiver: hunt and units
            // ----------------------------------------------------------
            // 1.5 ENDMODE 3: there is no start pattern; a unit starts
            // when the synchronised select falls, and the next bit
            // received is its bit 0 (a lane enabled while select is
            // already low waits for the next fall)
            if (rx_ena && endmode == 2'd3 && !rx_active && sel_fall)
                unit_start;

            rb       = 1'b0;
            rb_valid = 1'b0;

            if (rx_ena && edge_q) saw_edge = 1'b1;

            if (tick_rx && rx_ena) begin
                case (code)
                    C_NRZ: begin
                        rb       = smp;
                        rb_valid = 1'b1;
                    end
                    C_NRZI: begin
                        if (smp_prev_v) begin
                            rb       = (smp == smp_prev) ? 1'b1 : 1'b0;
                            rb_valid = 1'b1;
                        end
                        smp_prev   = smp;
                        smp_prev_v = 1'b1;
                    end
                    C_MAN: begin
                        if (!man_have) begin
                            man_prev = smp;
                            man_have = 1'b1;
                        end else if (smp == man_prev) begin
                            man_prev = smp;              // shift the pairing
                        end else begin
                            rb       = smp;
                            rb_valid = 1'b1;
                            man_have = 1'b0;
                        end
                    end
                    default: ;
                endcase
            end

            if (rb_valid) begin
                if (!rx_active) begin
                    rx_hist = {rb, rx_hist[7:1]};
                    if (rx_hist_n < 4'd8) rx_hist_n = rx_hist_n + 4'd1;
                    // the last PLEN+1 bits, oldest first, against
                    // PATTERN's low bits (oldest in PATTERN's bit 0)
                    if (endmode != 2'd3 &&
                        rx_hist_n >= {1'b0, plen} + 4'd1 &&
                        (((rx_hist >> (3'd7 - plen)) ^
                          (pattern >> (3'd7 - plen))) &
                         (8'hff >> (3'd7 - plen))) == 8'h00) begin
                        unit_start;
                    end
                end else begin
                    if (stuff != 4'd0 && u_run == stuff) begin
                        // a stuffed bit: removed, and it must carry the
                        // value the rule gives it
                        if (rb != (stuffany ? ~u_run_val : 1'b0))
                            stuff_err = 1'b1;
                        u_run     = stuffany ? 4'd1 : 4'd0;
                        u_run_val = rb;
                    end else begin
                        // a unit bit
                        if (endmode != 2'd3 &&
                            word_bits == {1'b0, rxlen} + 5'd1) begin
                            allow_v = !parked && (role != AW_ACCEPT) &&
                                      (FULL == 0 ||
                                       !ew_quiet((m24 >> toff) & 4'hf));
                            if (allow_v) begin
                                if (rx_cnt < RXD_DEPTH) begin
                                    rxq[rx_wr] = {1'b0, 1'b0, 1'b0, 1'b0,
                                                  1'b0,
                                                  word_bits[3:0] - 4'd1,
                                                  word_data};
                                    rx_wr  = rx_wr + 3'd1;
                                    rx_cnt = rx_cnt + 4'd1;
                                end else begin
                                    overrun = 1'b1;
                                end
                            end
                            word_data = 16'h0;
                            word_bits = 5'd0;
                        end
                        if (msb) word_data = {word_data[14:0], rb};
                        else     word_data[word_bits[3:0]] = rb;
                        word_bits = word_bits + 5'd1;

                        // 1.5 ENDMODE 3: the word just completed; it is
                        // pushed one clock after its last bit, and the
                        // first word asks the action table then too
                        if (endmode == 2'd3 &&
                            word_bits == {1'b0, rxlen} + 5'd1) begin
                            push_pend = 1'b1;
                            push_data = word_data;
                            word_data = 16'h0;
                            word_bits = 5'd0;
                            if (ulen == {11'h0, rxlen}) act_pend = 1'b1;
                        end

                        if (ulen < 16'd24) m24[ulen[4:0]] = rb;
                        if (ulen >= 16'd8 && ulen < 16'd72)
                            cap64 = {cap64[62:0], rb};
                        if (ulen >= {11'h0, crcstart}) begin
                            crca = crc_step(crca, rb, a_msb, r_crca_poly,
                                            {1'b0, caw} + 6'd1);
                            if (((ulen + 16'd1) & 16'h7) == 16'h0)
                                crca_ok = (crca == r_crca_res);
                            if (FULL != 0) begin
                                crcb = crc_step({16'h0, crcb}, rb, b_msb,
                                                {16'h0, r_crcb[15:0]},
                                                {2'b0, cbw} + 6'd1);
                                if (((ulen + 16'd1) & 16'h7) == 16'h0)
                                    crcb_ok = ({16'h0, crcb} ==
                                               r_crcb[31:16]);
                            end
                        end
                        if (stuffany) begin
                            if (u_run != 4'd0 && rb == u_run_val)
                                u_run = u_run + 4'd1;
                            else begin
                                u_run     = 4'd1;
                                u_run_val = rb;
                            end
                        end else begin
                            if (rb) u_run = u_run + 4'd1;
                            else begin
                                u_run     = 4'd0;
                                u_run_val = 1'b0;
                            end
                        end
                        if (ulen < 16'hffff) ulen = ulen + 16'd1;
                    end
                    if (endmode == 2'd0 && ulen == {8'h0, rxlen} + 16'd1)
                        end_pending = 1'b1;
                end
            end

            // end rule 2: QUIET ticks with no edge on rx_a
            if (tick_rx && rx_ena && rx_active && endmode == 2'd2) begin
                if (saw_edge) quiet_cnt = 8'd0;
                else if (quiet_cnt + 8'd1 >= quiet_t) end_pending = 1'b1;
                else quiet_cnt = quiet_cnt + 8'd1;
            end
            if (tick_rx) saw_edge = 1'b0;

            // end rule 3: the synchronised select is high (1.5), as it
            // stood during the clock just ended
            if (rx_active && endmode == 2'd3 && raw_s)
                end_pending = 1'b1;

            // end rule 1: both lines low for SE0LEN+1 consecutive clocks,
            // or two if SE0LEN < 2 (1.5); any other line state restarts
            // the count, so separate crossovers do not add up
            if (rx_active && endmode == 2'd1) begin
                if (!raw_a && !smp_b) begin
                    if (se0_cnt + 7'd1 >=
                        ((se0len >= 6'd2) ? {1'b0, se0len} + 7'd1
                                          : 7'd2))
                        end_pending = 1'b1;
                    else se0_cnt = se0_cnt + 7'd1;
                end else begin
                    se0_cnt = 7'd0;
                end
            end else begin
                se0_cnt = 7'd0;
            end

            // 1.5: ticks since the last edge, the AVG pause
            if (rx_ena && edge_q) av_ticks = 3'd0;
            else if (tick_rx && rx_ena && av_ticks != 3'd7)
                av_ticks = av_ticks + 3'd1;

            // half duplex and collision
            if (tx_hold_cnt != 3'd0) tx_hold_cnt = tx_hold_cnt - 3'd1;
            if (cd && tx_active && edge_q) coll = 1'b1;

            // ----------------------------------------------------------
            // Pulse generator
            // ----------------------------------------------------------
            if (!pen) begin
                pper_cnt  = 21'h0;
                pulse_cnt = 4'd0;
            end else if (tx_active) begin
                pper_cnt  = 21'h0;
                pulse_cnt = 4'd0;
            end else begin
                if (pulse_cnt != 4'd0) pulse_cnt = pulse_cnt - 4'd1;
                if (pper_cnt + 21'h1 >= ({5'h0, pper} + 21'h1) << 4) begin
                    pper_cnt = 21'h0;
                    if (pulse_cnt == 4'd0) pulse_cnt = {1'b0, pw} + 4'd1;
                end else begin
                    pper_cnt = pper_cnt + 21'h1;
                end
            end
            pulse_on = (pulse_cnt != 4'd0) && pen && !tx_active;

            // ----------------------------------------------------------
            // at_safe, line outputs, read data
            // ----------------------------------------------------------
            // 1.3: a start scheduled by TXGO bit 16 counts; an armed packet
            // does not, it waits for its IN.  1.5: a start waiting for a
            // peer's clock counts too.  1.6: a register, one clock
            // behind those conditions
            at_safe = at_safe_d;
            at_safe_d = !rx_active && !tx_active && !pending_reply &&
                        (delay_cnt == 10'd0) && !start_pending &&
                        !start_wait && (await == AW_NONE);

            if (tx_active) begin
                tx_a  = txl_a;
                tx_b  = txl_b;
                tx_oe = 1'b1;
            end else if (pulse_on) begin
                tx_a  = psym[0];
                tx_b  = psym[1];
                tx_oe = 1'b1;
            end else begin
                tx_a  = idle_a;
                tx_b  = idle_b;
                tx_oe = 1'b0;
            end

            rx_cnt_d = rx_cnt;

            rdata = rd_mux(raddr);
        end
    end

endmodule
`default_nettype wire
