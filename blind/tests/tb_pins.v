// Self-checking testbench for fermata_pins (specs/pins.md, version 1.1).
//
//   vvp tb_pins.vvp +NAME=<check>
//
// One named check per run; the testbench drives the bus (raddr/rhart in X,
// addr/hart/we/wdata in W), the raw pads, the lanes' outputs and halted, and
// checks the pins, the lane inputs, l_parked, res_safe, the event pulses and
// EVSTAT against the spec.  The uio pads are modelled as a wired bus with
// external pull-ups: uio_in = pull-up & ~external-low & ~(uio_oe & ~uio_out).
// A failing check prints at most 20 FAIL lines, then a count.
`timescale 1ns/1ps
`default_nettype none

module tb_pins;

    reg clk = 1'b0;
    always #5 clk = ~clk;

    reg         rst_n;
    reg  [4:0]  raddr, addr;
    reg  [1:0]  rhart, hart;
    reg         we;
    reg  [31:0] wdata;
    wire [31:0] rdata;

    reg  [7:0]  ui_drv;
    reg  [7:0]  uio_pu;        // external pull-ups (1 = pull high)
    reg  [7:0]  uio_ext;       // external open-drain pulls (1 = pull low)
    wire [7:0]  uio_in;
    wire [6:0]  uo_out;
    wire [7:0]  uio_out, uio_oe;

    reg  [1:0]  l_tx_a, l_tx_b, l_tx_oe;
    wire [1:0]  l_rx_a, l_rx_b, l_rx_sel;
    reg  [1:0]  l_at_safe;
    wire [1:0]  l_parked;
    reg  [3:0]  halted;
    wire [3:0]  res_safe;
    wire [5:0]  ev_pulse, evstat;

    assign uio_in = uio_pu & ~uio_ext & ~(uio_oe & ~uio_out);

    fermata_pins dut (
        .clk(clk), .rst_n(rst_n),
        .raddr(raddr), .rhart(rhart),
        .addr(addr), .hart(hart), .we(we), .wdata(wdata),
        .rdata(rdata),
        .ui_in(ui_drv), .uio_in(uio_in),
        .uo_out(uo_out), .uio_out(uio_out), .uio_oe(uio_oe),
        .l_tx_a(l_tx_a), .l_tx_b(l_tx_b), .l_tx_oe(l_tx_oe),
        .l_rx_a(l_rx_a), .l_rx_b(l_rx_b), .l_rx_sel(l_rx_sel),
        .l_at_safe(l_at_safe), .l_parked(l_parked),
        .halted(halted), .res_safe(res_safe),
        .ev_pulse(ev_pulse), .evstat(evstat));

    // ------------------------------------------------------------------
    // Result tally
    // ------------------------------------------------------------------
    integer      nfail, nreport;
    reg [1023:0] chk_name;
    reg [1023:0] plus_name;

    task chk32;
        input [255:0] what;
        input [31:0]  got;
        input [31:0]  exp;
        input [31:0]  msk;
        begin
            if ((got & msk) !== (exp & msk)) begin
                nfail = nfail + 1;
                if (nreport < 20) begin
                    $display("FAIL %0s: %0s expected=%08x got=%08x mask=%08x",
                             chk_name, what, exp, got, msk);
                    nreport = nreport + 1;
                end
            end
        end
    endtask

    task chkbit;
        input [255:0] what;
        input         got;
        input         exp;
        begin
            chk32(what, {31'b0, got}, {31'b0, exp}, 32'h1);
        end
    endtask

    task finish_check;
        begin
            if (nfail == 0)
                $display("PASS %0s", chk_name);
            else if (nfail > 20)
                $display("FAIL %0s: %0d more failures", chk_name, nfail - 20);
            $finish;
        end
    endtask

    // ------------------------------------------------------------------
    // Clock and bus helpers
    // ------------------------------------------------------------------
    task tick;
        begin
            @(posedge clk); #1;
        end
    endtask

    task step;
        input integer n;
        begin
            repeat (n) @(posedge clk);
            #1;
        end
    endtask

    task do_reset;
        begin
            rst_n   = 1'b0;
            ui_drv  = 8'h00;
            uio_pu  = 8'hff;
            uio_ext = 8'h00;
            halted  = 4'h0;
            l_tx_a  = 2'b00;
            l_tx_b  = 2'b00;
            l_tx_oe = 2'b00;
            l_at_safe = 2'b00;
            we      = 1'b0;
            raddr   = 5'h00;
            rhart   = 2'b00;
            addr    = 5'h00;
            hart    = 2'b00;
            wdata   = 32'b0;
            repeat (3) @(posedge clk);
            @(negedge clk);
            rst_n = 1'b1;
            repeat (3) @(posedge clk);
            #1;
        end
    endtask

    task wr;
        input [4:0]  a;
        input [1:0]  h;
        input [31:0] d;
        begin
            @(negedge clk);
            addr  = a;
            hart  = h;
            we    = 1'b1;
            wdata = d;
            @(posedge clk);
            #1;
            we = 1'b0;
        end
    endtask

    task rd;
        input [4:0]   a;
        input [1:0]   h;
        input [31:0]  exp;
        input [31:0]  msk;
        input [255:0] what;
        begin
            @(negedge clk);
            raddr = a;
            rhart = h;
            @(posedge clk);
            #1;
            chk32(what, rdata, exp, msk);
        end
    endtask

    // A W write and an X read in the same clock.
    task wr_rd;
        input [4:0]   wa;
        input [1:0]   wh;
        input [31:0]  wd;
        input [4:0]   ra;
        input [1:0]   rh;
        input [31:0]  exp;
        input [31:0]  msk;
        input [255:0] what;
        begin
            @(negedge clk);
            addr  = wa;
            hart  = wh;
            we    = 1'b1;
            wdata = wd;
            raddr = ra;
            rhart = rh;
            @(posedge clk);
            #1;
            we = 1'b0;
            chk32(what, rdata, exp, msk);
        end
    endtask

    // ------------------------------------------------------------------
    // Configuration helpers
    // ------------------------------------------------------------------
    task cfg_pin;
        input [3:0] p;
        input [2:0] src;
        input       od, dir, en;
        input [1:0] oh;
        input [1:0] park;
        input       pl;
        input [1:0] safe;
        reg [31:0] v;
        begin
            v = {19'b0, safe, pl, park, en, oh, dir, od, src};
            wr(5'h10 + p, 2'd0, v);
        end
    endtask

    task cfg_ev;
        input [2:0] k;
        input [3:0] p;
        input [1:0] edg;
        input [3:0] qp;
        input       qlvl, qen;
        reg [31:0] v;
        begin
            v = {20'b0, qen, qlvl, qp, edg, p};
            wr(5'h05 + k, 2'd0, v);
        end
    endtask

    task clr_ev;
        input [5:0] m;
        begin
            wr(5'h04, 2'd0, {26'b0, m});
        end
    endtask

    task set_ui;
        input [7:0] v;
        begin
            @(negedge clk);
            ui_drv = v;
            repeat (3) @(posedge clk);
            #1;
        end
    endtask

    // One pulse window: the caller changed the raw input at the preceding
    // negedge; the synchronised value is two edges later and the event pulse
    // one edge after that.
    task pulse_window;
        input [5:0]   exp;
        input [255:0] what;
        begin
            tick;
            chk32(what, ev_pulse, 6'b0, 6'h3f);
            tick;
            chk32(what, ev_pulse, 6'b0, 6'h3f);
            tick;
            chk32(what, ev_pulse, exp, 6'h3f);
            tick;
            chk32(what, ev_pulse, 6'b0, 6'h3f);
        end
    endtask

    // ==================================================================
    // pins_reset
    // ==================================================================
    task check_reset;
        integer i;
        reg [4:0] a;
        begin
            do_reset;
            chk32("uo_out reset", {25'b0, uo_out}, 0, 32'h7f);
            chk32("uio_oe reset", {24'b0, uio_oe}, 0, 32'hff);
            chk32("l_parked reset", {30'b0, l_parked}, 0, 32'h3);
            chk32("res_safe reset", {28'b0, res_safe}, 4'hf, 32'hf);
            chk32("ev_pulse reset", {26'b0, ev_pulse}, 0, 32'h3f);
            chk32("evstat reset", {26'b0, evstat}, 0, 32'h3f);
            for (i = 0; i < 4; i = i + 1)
                rd(5'h00, i[1:0], 32'b0, 32'hffff_ffff, "OUT reset");
            rd(5'h01, 2'd0, 32'h0000_ff00, 32'hffff_ffff, "IN reset");
            rd(5'h02, 2'd0, 32'h0000_0f00, 32'hffff_ffff, "OWN reset");
            // 1.3: lane 0 on 8/9 with select on 13, lane 1 on 3/4 with
            // select on 5
            rd(5'h03, 2'd0, 32'h005d_4398, 32'hffff_ffff, "LANEIN reset");
            rd(5'h04, 2'd0, 32'b0, 32'hffff_ffff, "EVSTAT reset");
            for (i = 0; i < 6; i = i + 1) begin
                a = 5'h05 + i[4:0];
                rd(a, 2'd0, 32'b0, 32'hffff_ffff, "EV reset");
            end
            for (i = 0; i < 16; i = i + 1) begin
                a = 5'h10 + i[4:0];
                rd(a, 2'd0, 32'b0, 32'hffff_ffff, "PIN reset");
            end

            // IN after the two synchroniser flops.
            ui_drv  = 8'hA5;
            uio_pu  = 8'hff;
            uio_ext = ~8'hC3;
            step(3);
            rd(5'h01, 2'd0, 32'h0000_C3A5, 32'hffff_ffff, "IN ui/uio");
            finish_check;
        end
    endtask

    // ==================================================================
    // pins_bus
    // ==================================================================
    task check_bus;
        integer i;
        reg [4:0] a;
        begin
            do_reset;
            // Per-hart OUT: write and read each hart's own word.
            wr(5'h00, 2'd0, 32'h0000_1101);
            wr(5'h00, 2'd1, 32'h0000_2202);
            wr(5'h00, 2'd2, 32'h0000_3303);
            wr(5'h00, 2'd3, 32'h0000_4404);
            rd(5'h00, 2'd0, 32'h0000_1101, 32'hffff_ffff, "OUT hart0");
            rd(5'h00, 2'd1, 32'h0000_2202, 32'hffff_ffff, "OUT hart1");
            rd(5'h00, 2'd2, 32'h0000_3303, 32'hffff_ffff, "OUT hart2");
            rd(5'h00, 2'd3, 32'h0000_4404, 32'hffff_ffff, "OUT hart3");
            // Only the named fields are stored.
            wr(5'h00, 2'd0, 32'hffff_ffff);
            rd(5'h00, 2'd0, 32'h0000_ff7f, 32'hffff_ffff, "OUT fields");
            rd(5'h00, 2'd1, 32'h0000_2202, 32'hffff_ffff, "OUT other hart");

            // The bus rule: a W write is visible to an X read in the same
            // clock, and OUT stays per-hart.
            wdata = 32'b0;
            wr(5'h00, 2'd0, 32'h0000_0001);
            wr(5'h00, 2'd1, 32'h0000_0002);
            wr(5'h00, 2'd2, 32'h0000_0003);
            wr(5'h00, 2'd3, 32'h0000_0004);
            wr_rd(5'h00, 2'd2, 32'h0000_1234, 5'h00, 2'd2,
                  32'h0000_1234, 32'hffff_ffff, "same-clock OUT read");
            wr_rd(5'h00, 2'd1, 32'h0000_0005, 5'h00, 2'd2,
                  32'h0000_1234, 32'hffff_ffff, "OUT rhart isolation");

            // OWN stores [6:0]; res_safe bits are status.  l_at_safe = 1
            // keeps res_safe at F with no pin owners.
            l_at_safe = 2'b11;
            wr(5'h02, 2'd0, 32'h0000_0077);
            rd(5'h02, 2'd0, 32'h0000_0077, 32'h0000_007f, "OWN fields");
            wr(5'h02, 2'd0, 32'h0000_0f77);
            rd(5'h02, 2'd0, 32'h0000_0077, 32'h0000_007f, "OWN res_safe w");
            wr_rd(5'h02, 2'd0, 32'h0000_0065, 5'h02, 2'd0,
                  32'h0000_0f65, 32'h0000_0f7f, "same-clock OWN read");
            wr(5'h02, 2'd0, 32'hffff_ffff);
            rd(5'h02, 2'd0, 32'b0, 32'hffff_f000, "OWN high bits");
            rd(5'h02, 2'd0, 32'b0, 32'h0000_0088, "OWN holes");
            wr(5'h02, 2'd0, 32'b0);

            // LANEIN (1.3: [19:16]/[23:20] the lanes' selects).
            wr(5'h03, 2'd0, 32'h00ab_cd12);
            rd(5'h03, 2'd0, 32'h00ab_cd12, 32'hffff_ffff, "LANEIN fields");
            wr(5'h03, 2'd0, 32'hffff_ffff);
            rd(5'h03, 2'd0, 32'h00ff_ffff, 32'hffff_ffff, "LANEIN mask");
            wr(5'h03, 2'd0, 32'b0);

            // EVSTAT is write-1-to-clear and starts clear.
            wr(5'h04, 2'd0, 32'h0000_003f);
            rd(5'h04, 2'd0, 32'b0, 32'hffff_ffff, "EVSTAT write 1");
            wr(5'h04, 2'd0, 32'hffff_ffff);
            rd(5'h04, 2'd0, 32'b0, 32'hffff_ffff, "EVSTAT mask");

            // EV0-EV5 store [11:0].
            for (i = 0; i < 6; i = i + 1) begin
                a = 5'h05 + i[4:0];
                wr(a, 2'd0, 32'h0000_0abc);
                rd(a, 2'd0, 32'h0000_0abc, 32'hffff_ffff, "EV fields");
                wr(a, 2'd0, 32'hffff_ffff);
                rd(a, 2'd0, 32'h0000_0fff, 32'hffff_ffff, "EV mask");
                wr(a, 2'd0, 32'b0);
            end
            wr_rd(5'h05, 2'd0, 32'h0000_0123, 5'h05, 2'd0,
                  32'h0000_0123, 32'hffff_ffff, "same-clock EV read");

            // PIN0-PIN15 store [12:0]; PIN7 is not configurable.
            for (i = 0; i < 16; i = i + 1) begin
                a = 5'h10 + i[4:0];
                wr(a, 2'd0, 32'h0000_1fff);
                if (i == 7)
                    rd(a, 2'd0, 32'b0, 32'hffff_ffff, "PIN7 reads 0");
                else begin
                    rd(a, 2'd0, 32'h0000_1fff, 32'hffff_ffff, "PIN fields");
                    wr_rd(5'h10 + i[4:0], 2'd0, 32'hffff_ffff,
                          5'h10 + i[4:0], 2'd0,
                          32'h0000_1fff, 32'hffff_ffff, "PIN mask/same clk");
                    wr(a, 2'd0, 32'b0);
                end
            end
            wr(5'h17, 2'd0, 32'h0000_1fff);
            rd(5'h17, 2'd0, 32'b0, 32'hffff_ffff, "PIN7 write ignored");

            // IN reads the synchronised raw pads; writes are ignored.
            ui_drv  = 8'h5a;
            uio_pu  = 8'hff;
            uio_ext = ~8'h3c;
            step(3);
            rd(5'h01, 2'd0, 32'h0000_3c5a, 32'hffff_ffff, "IN pattern");
            wr_rd(5'h01, 2'd0, 32'hffff_ffff, 5'h01, 2'd0,
                  32'h0000_3c5a, 32'hffff_ffff, "IN write ignored");
            finish_check;
        end
    endtask

    // ==================================================================
    // pins_src
    // ==================================================================
    task check_src;
        integer i;
        reg [2:0] s;
        begin
            do_reset;
            // ------------------------------------------------ SRC 0, OD 0
            cfg_pin(4'd0, 3'd0, 1'b0, 1'b1, 1'b0, 2'd0, 2'd0, 1'b0, 2'd0);
            cfg_pin(4'd8, 3'd0, 1'b0, 1'b1, 1'b0, 2'd0, 2'd0, 1'b0, 2'd0);
            step(2);
            wr(5'h00, 2'd0, 32'h0000_0101);
            step(2);
            chkbit("src0 od0 uo", uo_out[0], 1'b1);
            chkbit("src0 od0 uio lvl", uio_out[0], 1'b1);
            chkbit("src0 od0 uio oe", uio_oe[0], 1'b1);
            wr(5'h00, 2'd0, 32'h0000_0000);
            step(2);
            chkbit("src0 od0 uo 0", uo_out[0], 1'b0);
            chkbit("src0 od0 uio 0", uio_out[0], 1'b0);
            chkbit("src0 od0 uio oe 0", uio_oe[0], 1'b1);
            // The owner hart, not the writer, supplies a push-pull level.
            wr(5'h00, 2'd1, 32'h0000_0101);
            step(2);
            chkbit("src0 owner hart", uo_out[0], 1'b0);
            wr(5'h00, 2'd1, 32'h0000_0000);
            // DIR 0 makes a firmware uio pin an input.
            cfg_pin(4'd8, 3'd0, 1'b0, 1'b0, 1'b0, 2'd0, 2'd0, 1'b0, 2'd0);
            wr(5'h00, 2'd0, 32'h0000_0100);
            step(2);
            chkbit("src0 dir0 uio oe", uio_oe[0], 1'b0);
            cfg_pin(4'd8, 3'd0, 1'b0, 1'b1, 1'b0, 2'd0, 2'd0, 1'b0, 2'd0);
            step(2);
            chkbit("src0 dir1 uio oe", uio_oe[0], 1'b1);
            wr(5'h00, 2'd0, 32'b0);

            // ------------------------------------------------ SRC 0, OD 1
            cfg_pin(4'd0, 3'd0, 1'b1, 1'b0, 1'b0, 2'd0, 2'd0, 1'b0, 2'd0);
            cfg_pin(4'd8, 3'd0, 1'b1, 1'b0, 1'b0, 2'd0, 2'd0, 1'b0, 2'd0);
            wr(5'h00, 2'd0, 32'b0);
            wr(5'h00, 2'd1, 32'b0);
            step(2);
            chkbit("src0 od1 uo release", uo_out[0], 1'b1);
            chkbit("src0 od1 uio release oe", uio_oe[0], 1'b0);
            chkbit("src0 od1 uio release pad", uio_in[0], 1'b1);
            wr(5'h00, 2'd0, 32'h0000_0101);
            step(2);
            chkbit("src0 od1 uo pull", uo_out[0], 1'b0);
            chkbit("src0 od1 uio pull", uio_oe[0], 1'b1);
            chkbit("src0 od1 uio pull lvl", uio_out[0], 1'b0);
            chkbit("src0 od1 uio pull pad", uio_in[0], 1'b0);
            wr(5'h00, 2'd0, 32'b0);
            wr(5'h00, 2'd1, 32'h0000_0101);
            step(2);
            chkbit("src0 od1 other hart uo", uo_out[0], 1'b0);
            chkbit("src0 od1 other hart uio", uio_oe[0], 1'b1);
            wr(5'h00, 2'd1, 32'b0);
            step(2);
            chkbit("src0 od1 all release uo", uo_out[0], 1'b1);
            chkbit("src0 od1 all release oe", uio_oe[0], 1'b0);

            // ---------------------------------------- SRC 1-4, OD 0 and 1
            for (i = 1; i < 5; i = i + 1) begin
                s = i[2:0];
                // OD 0 (DIR 0: 1.3's always-drive rule is pins_lanedir's)
                cfg_pin(4'd0, s, 1'b0, 1'b0, 1'b0, 2'd0, 2'd0, 1'b0, 2'd0);
                cfg_pin(4'd8, s, 1'b0, 1'b0, 1'b0, 2'd0, 2'd0, 1'b0, 2'd0);
                l_tx_a  = 2'b00;
                l_tx_b  = 2'b00;
                l_tx_oe = 2'b00;
                step(2);
                chkbit("lane od0 uo idle", uo_out[0], 1'b0);
                chkbit("lane od0 uio idle oe", uio_oe[0], 1'b0);
                if (i == 1) begin
                    l_tx_a[0] = 1'b1; l_tx_oe[0] = 1'b1;
                end else if (i == 2) begin
                    l_tx_b[0] = 1'b1; l_tx_oe[0] = 1'b1;
                end else if (i == 3) begin
                    l_tx_a[1] = 1'b1; l_tx_oe[1] = 1'b1;
                end else begin
                    l_tx_b[1] = 1'b1; l_tx_oe[1] = 1'b1;
                end
                tick;
                chkbit("lane od0 uo 1", uo_out[0], 1'b1);
                chkbit("lane od0 uio 1", uio_out[0], 1'b1);
                chkbit("lane od0 uio oe 1", uio_oe[0], 1'b1);
                // The level is the lane's even when tx_oe is low; a uio pin
                // stops driving and the other lane's tx_oe does not matter.
                if (i == 1) begin
                    l_tx_a[0] = 1'b1; l_tx_oe[0] = 1'b0;
                    l_tx_oe[1] = 1'b1;
                end else if (i == 2) begin
                    l_tx_b[0] = 1'b1; l_tx_oe[0] = 1'b0;
                    l_tx_oe[1] = 1'b1;
                end else if (i == 3) begin
                    l_tx_a[1] = 1'b1; l_tx_oe[1] = 1'b0;
                    l_tx_oe[0] = 1'b1;
                end else begin
                    l_tx_b[1] = 1'b1; l_tx_oe[1] = 1'b0;
                    l_tx_oe[0] = 1'b1;
                end
                tick;
                chkbit("lane od0 uo level", uo_out[0], 1'b1);
                chkbit("lane od0 uio other oe", uio_oe[0], 1'b0);

                // OD 1
                cfg_pin(4'd0, s, 1'b1, 1'b0, 1'b0, 2'd0, 2'd0, 1'b0, 2'd0);
                cfg_pin(4'd8, s, 1'b1, 1'b0, 1'b0, 2'd0, 2'd0, 1'b0, 2'd0);
                l_tx_a  = 2'b00;
                l_tx_b  = 2'b00;
                l_tx_oe = 2'b00;
                step(2);
                chkbit("lane od1 uo release", uo_out[0], 1'b1);
                chkbit("lane od1 uio release", uio_oe[0], 1'b0);
                if (i == 1) begin
                    l_tx_a[0] = 1'b0; l_tx_oe[0] = 1'b1;
                end else if (i == 2) begin
                    l_tx_b[0] = 1'b0; l_tx_oe[0] = 1'b1;
                end else if (i == 3) begin
                    l_tx_a[1] = 1'b0; l_tx_oe[1] = 1'b1;
                end else begin
                    l_tx_b[1] = 1'b0; l_tx_oe[1] = 1'b1;
                end
                tick;
                chkbit("lane od1 uo pull", uo_out[0], 1'b0);
                chkbit("lane od1 uio pull", uio_oe[0], 1'b1);
                chkbit("lane od1 uio pull lvl", uio_out[0], 1'b0);
                chkbit("lane od1 uio pull pad", uio_in[0], 1'b0);
                if (i == 1) begin
                    l_tx_a[0] = 1'b1; l_tx_oe[0] = 1'b1;
                end else if (i == 2) begin
                    l_tx_b[0] = 1'b1; l_tx_oe[0] = 1'b1;
                end else if (i == 3) begin
                    l_tx_a[1] = 1'b1; l_tx_oe[1] = 1'b1;
                end else begin
                    l_tx_b[1] = 1'b1; l_tx_oe[1] = 1'b1;
                end
                tick;
                chkbit("lane od1 uo level1", uo_out[0], 1'b1);
                chkbit("lane od1 uio oe0", uio_oe[0], 1'b0);
                chkbit("lane od1 uio pad1", uio_in[0], 1'b1);
                l_tx_a  = 2'b00;
                l_tx_b  = 2'b00;
                l_tx_oe = 2'b00;
            end
            finish_check;
        end
    endtask

    // ==================================================================
    // pins_open_drain
    // ==================================================================
    task check_open_drain;
        integer i;
        begin
            do_reset;
            cfg_pin(4'd0, 3'd0, 1'b1, 1'b0, 1'b0, 2'd0, 2'd0, 1'b0, 2'd0);
            cfg_pin(4'd8, 3'd0, 1'b1, 1'b0, 1'b0, 2'd0, 2'd0, 1'b0, 2'd0);
            cfg_pin(4'd9, 3'd0, 1'b1, 1'b0, 1'b0, 2'd0, 2'd0, 1'b0, 2'd0);
            step(2);
            chkbit("idle uo", uo_out[0], 1'b1);
            chkbit("idle uio0 oe", uio_oe[0], 1'b0);
            chkbit("idle uio1 oe", uio_oe[1], 1'b0);
            chkbit("idle uio0 pad", uio_in[0], 1'b1);
            chkbit("idle uio1 pad", uio_in[1], 1'b1);

            // Four harts pulling one uo pin.
            for (i = 0; i < 4; i = i + 1)
                wr(5'h00, i[1:0], 32'h0000_0001);
            step(2);
            chkbit("od uo 4 pulls", uo_out[0], 1'b0);
            wr(5'h00, 2'd0, 32'b0);
            step(2);
            chkbit("od uo 3 pulls", uo_out[0], 1'b0);
            wr(5'h00, 2'd1, 32'b0);
            step(2);
            chkbit("od uo 2 pulls", uo_out[0], 1'b0);
            wr(5'h00, 2'd2, 32'b0);
            step(2);
            chkbit("od uo 1 pull", uo_out[0], 1'b0);
            wr(5'h00, 2'd3, 32'b0);
            step(2);
            chkbit("od uo released", uo_out[0], 1'b1);

            // Four harts pulling one uio pin.
            wr(5'h00, 2'd0, 32'h0000_0100);
            wr(5'h00, 2'd1, 32'h0000_0100);
            wr(5'h00, 2'd2, 32'h0000_0100);
            wr(5'h00, 2'd3, 32'h0000_0100);
            step(2);
            chkbit("od uio 4 pulls oe", uio_oe[0], 1'b1);
            chkbit("od uio 4 pulls lvl", uio_out[0], 1'b0);
            chkbit("od uio 4 pulls pad", uio_in[0], 1'b0);
            wr(5'h00, 2'd0, 32'b0);
            step(2);
            chkbit("od uio 3 pulls pad", uio_in[0], 1'b0);
            wr(5'h00, 2'd1, 32'b0);
            step(2);
            chkbit("od uio 2 pulls pad", uio_in[0], 1'b0);
            wr(5'h00, 2'd2, 32'b0);
            step(2);
            chkbit("od uio 1 pull pad", uio_in[0], 1'b0);
            wr(5'h00, 2'd3, 32'b0);
            step(2);
            chkbit("od uio none oe", uio_oe[0], 1'b0);
            chkbit("od uio none pad", uio_in[0], 1'b1);

            // The two pins are independent: a hart's OUT bit p drives pin p.
            wr(5'h00, 2'd0, 32'h0000_0100);
            wr(5'h00, 2'd1, 32'b0);
            step(2);
            chkbit("indep pin8 low", uio_in[0], 1'b0);
            chkbit("indep pin9 high", uio_in[1], 1'b1);
            wr(5'h00, 2'd0, 32'b0);
            wr(5'h00, 2'd1, 32'h0000_0200);
            step(2);
            chkbit("indep pin8 high", uio_in[0], 1'b1);
            chkbit("indep pin9 low", uio_in[1], 1'b0);
            wr(5'h00, 2'd0, 32'b0);
            wr(5'h00, 2'd1, 32'b0);
            step(2);

            // A lane source with OD only pulls from the lane, not from OUT.
            cfg_pin(4'd8, 3'd1, 1'b1, 1'b0, 1'b0, 2'd0, 2'd0, 1'b0, 2'd0);
            wr(5'h00, 2'd0, 32'h0000_0100);
            wr(5'h00, 2'd1, 32'h0000_0100);
            l_tx_a[0] = 1'b1;
            l_tx_oe[0] = 1'b0;
            step(2);
            chkbit("lane od no out pull", uio_oe[0], 1'b0);
            chkbit("lane od pad high", uio_in[0], 1'b1);
            l_tx_a[0] = 1'b0;
            l_tx_oe[0] = 1'b1;
            tick;
            chkbit("lane od pull", uio_oe[0], 1'b1);
            chkbit("lane od pad low", uio_in[0], 1'b0);
            finish_check;
        end
    endtask

    // ==================================================================
    // pins_i2c
    // ==================================================================
    task check_i2c;
        integer i;
        reg [7:0] pat;
        begin
            do_reset;
            cfg_pin(4'd8, 3'd0, 1'b1, 1'b0, 1'b0, 2'd0, 2'd0, 1'b0, 2'd0);
            cfg_pin(4'd9, 3'd0, 1'b1, 1'b0, 1'b0, 2'd0, 2'd0, 1'b0, 2'd0);
            wr(5'h00, 2'd0, 32'b0);
            wr(5'h00, 2'd1, 32'b0);
            step(2);
            chkbit("i2c idle scl", uio_in[0], 1'b1);
            chkbit("i2c idle sda", uio_in[1], 1'b1);
            chkbit("i2c idle oe", uio_oe[0], 1'b0);
            chkbit("i2c idle oe b", uio_oe[1], 1'b0);

            // START: SDA falls while SCL is high.
            wr(5'h00, 2'd0, 32'h0000_0200);
            step(2);
            chkbit("i2c start scl", uio_in[0], 1'b1);
            chkbit("i2c start sda", uio_in[1], 1'b0);
            chkbit("i2c start oe sda", uio_oe[1], 1'b1);
            step(1);
            rd(5'h01, 2'd0, 32'h0000_0100, 32'h0000_0300, "i2c start IN");
            // SCL low.
            wr(5'h00, 2'd0, 32'h0000_0300);
            step(2);
            chkbit("i2c scl low", uio_in[0], 1'b0);
            chkbit("i2c sda low", uio_in[1], 1'b0);
            step(1);
            rd(5'h01, 2'd0, 32'h0000_0000, 32'h0000_0300, "i2c both low IN");
            // Release SDA while SCL low.
            wr(5'h00, 2'd0, 32'h0000_0100);
            step(2);
            chkbit("i2c sda release", uio_in[1], 1'b1);
            // Release SCL.
            wr(5'h00, 2'd0, 32'b0);
            step(2);
            chkbit("i2c idle again scl", uio_in[0], 1'b1);
            chkbit("i2c idle again sda", uio_in[1], 1'b1);

            // Eight data bits, MSB first; SDA changes while SCL is low.
            pat = 8'hA5;
            for (i = 7; i >= 0; i = i - 1) begin
                // SCL low, SDA = bit (pull low for a 0).
                wr(5'h00, 2'd0, pat[i] ? 32'h0000_0100 : 32'h0000_0300);
                step(2);
                chkbit("i2c data scl low", uio_in[0], 1'b0);
                // Release SCL and check the level on the bus.
                wr(5'h00, 2'd0, pat[i] ? 32'b0 : 32'h0000_0200);
                step(2);
                chkbit("i2c data scl high", uio_in[0], 1'b1);
                chkbit("i2c data sda", uio_in[1], pat[i]);
                step(1);
                rd(5'h01, 2'd0, pat[i] ? 32'h0000_0300 : 32'h0000_0100,
                   32'h0000_0300, "i2c data IN");
            end

            // ACK: the slave (hart 1) pulls SDA low while SCL is low.
            wr(5'h00, 2'd0, 32'h0000_0100);
            wr(5'h00, 2'd1, 32'b0);
            step(2);
            chkbit("i2c ack scl low", uio_in[0], 1'b0);
            wr(5'h00, 2'd1, 32'h0000_0200);
            step(2);
            chkbit("i2c ack sda low", uio_in[1], 1'b0);
            wr(5'h00, 2'd0, 32'b0);
            step(2);
            chkbit("i2c ack scl high", uio_in[0], 1'b1);
            chkbit("i2c ack sda low b", uio_in[1], 1'b0);
            step(1);
            rd(5'h01, 2'd0, 32'h0000_0100, 32'h0000_0300, "i2c ack IN");
            // Finish the ACK and STOP.
            wr(5'h00, 2'd0, 32'h0000_0100);
            wr(5'h00, 2'd1, 32'b0);
            step(2);
            chkbit("i2c ack done sda", uio_in[1], 1'b1);
            // SDA low while SCL low, then SCL high, then SDA high.
            wr(5'h00, 2'd0, 32'h0000_0300);
            step(2);
            chkbit("i2c stop sda low", uio_in[1], 1'b0);
            wr(5'h00, 2'd0, 32'h0000_0200);
            step(2);
            chkbit("i2c stop scl high", uio_in[0], 1'b1);
            chkbit("i2c stop sda held", uio_in[1], 1'b0);
            wr(5'h00, 2'd0, 32'b0);
            step(2);
            chkbit("i2c stop scl", uio_in[0], 1'b1);
            chkbit("i2c stop sda rise", uio_in[1], 1'b1);

            // Two harts on the same pin: the pull is ORed.
            wr(5'h00, 2'd0, 32'h0000_0200);
            wr(5'h00, 2'd1, 32'h0000_0200);
            step(2);
            chkbit("i2c or both oe", uio_oe[1], 1'b1);
            chkbit("i2c or both pad", uio_in[1], 1'b0);
            wr(5'h00, 2'd0, 32'b0);
            step(2);
            chkbit("i2c or one pad", uio_in[1], 1'b0);
            wr(5'h00, 2'd1, 32'b0);
            step(2);
            chkbit("i2c or none pad", uio_in[1], 1'b1);
            chkbit("i2c or none oe", uio_oe[1], 1'b0);
            finish_check;
        end
    endtask

    // ==================================================================
    // pins_park
    // ==================================================================
    task check_park;
        begin
            do_reset;
            // A uo push-pull pin: park replaces hart 1's OUT bit.
            wr(5'h00, 2'd1, 32'h0000_0001);
            cfg_pin(4'd0, 3'd0, 1'b0, 1'b1, 1'b1, 2'd1, 2'd0, 1'b0, 2'd0);
            step(2);
            chkbit("park0 uo run", uo_out[0], 1'b1);
            halted[1] = 1'b1;
            tick;
            chkbit("park0 uo halt", uo_out[0], 1'b1);
            halted[1] = 1'b0;
            tick;
            chkbit("park0 uo resume", uo_out[0], 1'b1);
            cfg_pin(4'd0, 3'd0, 1'b0, 1'b1, 1'b1, 2'd1, 2'd1, 1'b0, 2'd0);
            step(2);
            halted[1] = 1'b1;
            tick;
            chkbit("park1 uo hold 0", uo_out[0], 1'b0);
            halted[1] = 1'b0;
            tick;
            chkbit("park1 uo resume", uo_out[0], 1'b1);
            cfg_pin(4'd0, 3'd0, 1'b0, 1'b1, 1'b1, 2'd1, 2'd1, 1'b1, 2'd0);
            step(2);
            halted[1] = 1'b1;
            tick;
            chkbit("park1 uo hold 1", uo_out[0], 1'b1);
            halted[1] = 1'b0;
            tick;
            cfg_pin(4'd0, 3'd0, 1'b0, 1'b1, 1'b1, 2'd1, 2'd3, 1'b0, 2'd0);
            step(2);
            halted[1] = 1'b1;
            tick;
            chkbit("park3 uo pl0", uo_out[0], 1'b0);
            halted[1] = 1'b0;
            tick;
            chkbit("park3 uo resume", uo_out[0], 1'b1);
            cfg_pin(4'd0, 3'd0, 1'b0, 1'b1, 1'b1, 2'd1, 2'd3, 1'b1, 2'd0);
            step(2);
            halted[1] = 1'b1;
            tick;
            chkbit("park3 uo pl1", uo_out[0], 1'b1);
            halted[1] = 1'b0;
            tick;
            // An owner that is not enabled is never parked.
            cfg_pin(4'd0, 3'd0, 1'b0, 1'b1, 1'b0, 2'd1, 2'd1, 1'b0, 2'd0);
            step(2);
            halted[1] = 1'b1;
            tick;
            chkbit("park disabled owner", uo_out[0], 1'b1);
            halted[1] = 1'b0;
            tick;

            // A uo open-drain pin: hold pulls when PL is 0.  Release means
            // no pull, and a uo pin cannot release, so it shows 1 unless
            // another hart pulls; PL is not used by release (spec 1.1).
            wr(5'h00, 2'd1, 32'b0);
            cfg_pin(4'd0, 3'd0, 1'b1, 1'b0, 1'b1, 2'd1, 2'd1, 1'b0, 2'd0);
            step(2);
            chkbit("park1 uo od run", uo_out[0], 1'b1);
            halted[1] = 1'b1;
            tick;
            chkbit("park1 uo od hold 0", uo_out[0], 1'b0);
            halted[1] = 1'b0;
            tick;
            chkbit("park1 uo od resume", uo_out[0], 1'b1);
            cfg_pin(4'd0, 3'd0, 1'b1, 1'b0, 1'b1, 2'd1, 2'd1, 1'b1, 2'd0);
            step(2);
            halted[1] = 1'b1;
            tick;
            chkbit("park1 uo od hold 1", uo_out[0], 1'b1);
            halted[1] = 1'b0;
            tick;

            // Release while the owner was pulling: normal is 0, released 1.
            wr(5'h00, 2'd1, 32'h0000_0001);
            cfg_pin(4'd0, 3'd0, 1'b1, 1'b0, 1'b1, 2'd1, 2'd3, 1'b0, 2'd0);
            step(2);
            chkbit("park3 uo od run", uo_out[0], 1'b0);
            halted[1] = 1'b1;
            tick;
            chkbit("park3 uo od release", uo_out[0], 1'b1);
            halted[1] = 1'b0;
            tick;
            chkbit("park3 uo od resume", uo_out[0], 1'b0);
            // PL makes no difference on an open-drain release.
            cfg_pin(4'd0, 3'd0, 1'b1, 1'b0, 1'b1, 2'd1, 2'd3, 1'b1, 2'd0);
            step(2);
            halted[1] = 1'b1;
            tick;
            chkbit("park3 uo od pl1", uo_out[0], 1'b1);
            halted[1] = 1'b0;
            tick;
            chkbit("park3 uo od pl1 resume", uo_out[0], 1'b0);
            // Another hart's pull still counts on a released uo pin.
            wr(5'h00, 2'd1, 32'h0000_0001);
            wr(5'h00, 2'd2, 32'h0000_0001);
            cfg_pin(4'd0, 3'd0, 1'b1, 1'b0, 1'b1, 2'd1, 2'd3, 1'b1, 2'd0);
            step(2);
            halted[1] = 1'b1;
            tick;
            chkbit("park3 uo od other pull", uo_out[0], 1'b0);
            halted[1] = 1'b0;
            wr(5'h00, 2'd2, 32'b0);
            wr(5'h00, 2'd1, 32'b0);
            step(2);
            cfg_pin(4'd0, 3'd0, 1'b0, 1'b1, 1'b1, 2'd1, 2'd0, 1'b0, 2'd0);
            step(2);

            // A uio push-pull pin.
            wr(5'h00, 2'd1, 32'h0000_0100);
            cfg_pin(4'd8, 3'd0, 1'b0, 1'b1, 1'b1, 2'd1, 2'd0, 1'b0, 2'd0);
            step(2);
            chkbit("park0 uio run lvl", uio_out[0], 1'b1);
            chkbit("park0 uio run oe", uio_oe[0], 1'b1);
            halted[1] = 1'b1;
            tick;
            chkbit("park0 uio halt lvl", uio_out[0], 1'b1);
            chkbit("park0 uio halt oe", uio_oe[0], 1'b1);
            halted[1] = 1'b0;
            tick;
            cfg_pin(4'd8, 3'd0, 1'b0, 1'b1, 1'b1, 2'd1, 2'd1, 1'b0, 2'd0);
            step(2);
            halted[1] = 1'b1;
            tick;
            chkbit("park1 uio hold 0", uio_out[0], 1'b0);
            chkbit("park1 uio hold 0 oe", uio_oe[0], 1'b1);
            halted[1] = 1'b0;
            tick;
            chkbit("park1 uio resume", uio_out[0], 1'b1);
            cfg_pin(4'd8, 3'd0, 1'b0, 1'b1, 1'b1, 2'd1, 2'd1, 1'b1, 2'd0);
            step(2);
            halted[1] = 1'b1;
            tick;
            chkbit("park1 uio hold 1", uio_out[0], 1'b1);
            chkbit("park1 uio hold 1 oe", uio_oe[0], 1'b1);
            halted[1] = 1'b0;
            tick;
            // Release stops driving even though the level is 0.
            wr(5'h00, 2'd1, 32'h0000_0000);
            cfg_pin(4'd8, 3'd0, 1'b0, 1'b1, 1'b1, 2'd1, 2'd3, 1'b1, 2'd0);
            step(2);
            chkbit("park3 uio run 0", uio_out[0], 1'b0);
            chkbit("park3 uio run oe", uio_oe[0], 1'b1);
            halted[1] = 1'b1;
            tick;
            chkbit("park3 uio halt oe", uio_oe[0], 1'b0);
            chkbit("park3 uio halt pad", uio_in[0], 1'b1);
            halted[1] = 1'b0;
            tick;
            chkbit("park3 uio resume oe", uio_oe[0], 1'b1);
            chkbit("park3 uio resume lvl", uio_out[0], 1'b0);

            // A uio open-drain pin.
            cfg_pin(4'd9, 3'd0, 1'b1, 1'b0, 1'b1, 2'd1, 2'd0, 1'b0, 2'd0);
            wr(5'h00, 2'd1, 32'h0000_0200);
            step(2);
            chkbit("park0 od run", uio_oe[1], 1'b1);
            chkbit("park0 od run pad", uio_in[1], 1'b0);
            halted[1] = 1'b1;
            tick;
            chkbit("park0 od halt", uio_oe[1], 1'b1);
            wr(5'h00, 2'd1, 32'h0000_0000);
            step(2);
            chkbit("park0 od follows out", uio_oe[1], 1'b0);
            wr(5'h00, 2'd1, 32'h0000_0200);
            step(2);
            halted[1] = 1'b0;
            tick;
            chkbit("park0 od resume", uio_oe[1], 1'b1);

            cfg_pin(4'd9, 3'd0, 1'b1, 1'b0, 1'b1, 2'd1, 2'd1, 1'b1, 2'd0);
            step(2);
            halted[1] = 1'b1;
            tick;
            chkbit("park1 od pl1", uio_oe[1], 1'b0);
            chkbit("park1 od pl1 pad", uio_in[1], 1'b1);
            halted[1] = 1'b0;
            tick;
            chkbit("park1 od resume", uio_oe[1], 1'b1);
            cfg_pin(4'd9, 3'd0, 1'b1, 1'b0, 1'b1, 2'd1, 2'd1, 1'b0, 2'd0);
            step(2);
            halted[1] = 1'b1;
            tick;
            chkbit("park1 od pl0", uio_oe[1], 1'b1);
            chkbit("park1 od pl0 pad", uio_in[1], 1'b0);
            halted[1] = 1'b0;
            tick;

            // PARK 2: wait for the pin to read low, then hold it low.
            cfg_pin(4'd9, 3'd0, 1'b1, 1'b0, 1'b1, 2'd1, 2'd2, 1'b0, 2'd0);
            wr(5'h00, 2'd1, 32'h0000_0000);
            step(4);
            chkbit("park2 pre pad", uio_in[1], 1'b1);
            halted[1] = 1'b1;
            tick;
            chkbit("park2 wait oe", uio_oe[1], 1'b0);
            chkbit("park2 wait pad", uio_in[1], 1'b1);
            @(negedge clk);
            uio_ext[1] = 1'b1;
            tick;
            chkbit("park2 sync1 oe", uio_oe[1], 1'b0);
            tick;
            chkbit("park2 sync2 oe", uio_oe[1], 1'b0);
            tick;
            chkbit("park2 engaged", uio_oe[1], 1'b1);
            chkbit("park2 engaged pad", uio_in[1], 1'b0);
            @(negedge clk);
            uio_ext[1] = 1'b0;
            step(4);
            chkbit("park2 holds low", uio_oe[1], 1'b1);
            chkbit("park2 holds pad", uio_in[1], 1'b0);
            halted[1] = 1'b0;
            tick;
            chkbit("park2 resume", uio_oe[1], 1'b0);
            chkbit("park2 resume pad", uio_in[1], 1'b1);
            // Halting again waits for a new low phase.
            step(3);
            halted[1] = 1'b1;
            tick;
            chkbit("park2 rearm oe", uio_oe[1], 1'b0);
            @(negedge clk);
            uio_ext[1] = 1'b1;
            step(3);
            chkbit("park2 rearm low", uio_oe[1], 1'b1);
            @(negedge clk);
            uio_ext[1] = 1'b0;
            step(4);
            chkbit("park2 rearm hold", uio_oe[1], 1'b1);
            halted[1] = 1'b0;
            tick;

            // Halting while the pin already reads low holds that low phase:
            // the owner starts pulling at once and keeps the pin low after
            // the other hart lets go.
            cfg_pin(4'd9, 3'd0, 1'b1, 1'b0, 1'b1, 2'd1, 2'd2, 1'b0, 2'd0);
            wr(5'h00, 2'd1, 32'b0);
            wr(5'h00, 2'd2, 32'h0000_0200);
            step(4);
            chkbit("park2 low before", uio_in[1], 1'b0);
            halted[1] = 1'b1;
            tick;
            chkbit("park2 low engage", uio_oe[1], 1'b1);
            wr(5'h00, 2'd2, 32'b0);
            step(2);
            chkbit("park2 low hold", uio_oe[1], 1'b1);
            chkbit("park2 low hold pad", uio_in[1], 1'b0);
            halted[1] = 1'b0;
            tick;
            chkbit("park2 low resume", uio_oe[1], 1'b0);
            chkbit("park2 low resume pad", uio_in[1], 1'b1);

            // PARK 2 on a uo open-drain pin: another hart's pull is the low
            // phase the owner holds.
            cfg_pin(4'd0, 3'd0, 1'b1, 1'b0, 1'b1, 2'd1, 2'd2, 1'b0, 2'd0);
            wr(5'h00, 2'd1, 32'b0);
            wr(5'h00, 2'd2, 32'h0000_0001);
            step(4);
            chkbit("park2 uo od low before", uo_out[0], 1'b0);
            halted[1] = 1'b1;
            tick;
            chkbit("park2 uo od engage", uo_out[0], 1'b0);
            wr(5'h00, 2'd2, 32'b0);
            step(4);
            chkbit("park2 uo od hold", uo_out[0], 1'b0);
            halted[1] = 1'b0;
            tick;
            chkbit("park2 uo od resume", uo_out[0], 1'b1);

            // PARK 3 on open drain: no pull, other harts still count.
            cfg_pin(4'd9, 3'd0, 1'b1, 1'b0, 1'b1, 2'd1, 2'd3, 1'b0, 2'd0);
            wr(5'h00, 2'd1, 32'h0000_0200);
            wr(5'h00, 2'd2, 32'b0);
            step(2);
            halted[1] = 1'b1;
            tick;
            chkbit("park3 od release", uio_oe[1], 1'b0);
            chkbit("park3 od release pad", uio_in[1], 1'b1);
            halted[1] = 1'b0;
            tick;
            chkbit("park3 od resume", uio_oe[1], 1'b1);
            halted[1] = 1'b1;
            wr(5'h00, 2'd1, 32'b0);
            wr(5'h00, 2'd2, 32'h0000_0200);
            step(2);
            chkbit("park3 other hart pull", uio_oe[1], 1'b1);
            chkbit("park3 other hart pad", uio_in[1], 1'b0);
            halted[1] = 1'b0;
            wr(5'h00, 2'd2, 32'b0);
            step(2);

            // A lane pin (SRC 1-4) always follows its lane; its PARK field
            // is ignored (spec 1.1).
            wr(5'h00, 2'd1, 32'b0);
            // Push-pull uio: PARK 1 / PL 0 while halted must not force 0
            // (DIR 0, so the pin drives with the lane's tx_oe alone).
            cfg_pin(4'd10, 3'd1, 1'b0, 1'b0, 1'b1, 2'd1, 2'd1, 1'b0, 2'd0);
            l_tx_a[0]  = 1'b1;
            l_tx_oe[0] = 1'b1;
            step(2);
            chkbit("lane park1 ignored run", uio_out[2], 1'b1);
            chkbit("lane park1 ignored run oe", uio_oe[2], 1'b1);
            halted[1] = 1'b1;
            tick;
            chkbit("lane park1 ignored halt", uio_out[2], 1'b1);
            chkbit("lane park1 ignored halt oe", uio_oe[2], 1'b1);
            // While halted the lane goes idle: the pin stops driving; it is
            // not held at PL.
            l_tx_oe[0] = 1'b0;
            tick;
            chkbit("lane idle ignored hold oe", uio_oe[2], 1'b0);
            halted[1] = 1'b0;
            tick;
            // PARK 3 / PL 1 while halted and the lane drives 0: the pin
            // still drives 0; release is not applied.
            cfg_pin(4'd10, 3'd1, 1'b0, 1'b1, 1'b1, 2'd1, 2'd3, 1'b1, 2'd0);
            step(2);
            l_tx_a[0]  = 1'b0;
            l_tx_oe[0] = 1'b1;
            step(2);
            halted[1] = 1'b1;
            tick;
            chkbit("lane park3 ignored lvl", uio_out[2], 1'b0);
            chkbit("lane park3 ignored oe", uio_oe[2], 1'b1);
            halted[1] = 1'b0;
            tick;
            chkbit("lane park3 ignored resume", uio_oe[2], 1'b1);
            // PARK 2 on a lane pin is ignored: an external low does not make
            // the lane pin hold it.
            cfg_pin(4'd10, 3'd1, 1'b1, 1'b0, 1'b1, 2'd1, 2'd2, 1'b0, 2'd0);
            l_tx_a[0]  = 1'b1;
            l_tx_oe[0] = 1'b1;
            step(2);
            halted[1] = 1'b1;
            tick;
            chkbit("lane park2 ignored oe", uio_oe[2], 1'b0);
            @(negedge clk);
            uio_ext[2] = 1'b1;
            step(3);
            @(negedge clk);
            uio_ext[2] = 1'b0;
            step(3);
            chkbit("lane park2 ignored hold oe", uio_oe[2], 1'b0);
            chkbit("lane park2 ignored hold pad", uio_in[2], 1'b1);
            halted[1] = 1'b0;
            tick;
            // A uo lane pin also ignores PARK: it drives the lane level.
            cfg_pin(4'd0, 3'd1, 1'b0, 1'b1, 1'b1, 2'd1, 2'd3, 1'b0, 2'd0);
            l_tx_a[0]  = 1'b1;
            l_tx_oe[0] = 1'b1;
            step(2);
            halted[1] = 1'b1;
            tick;
            chkbit("lane uo park3 ignored 1", uo_out[0], 1'b1);
            l_tx_a[0] = 1'b0;
            tick;
            chkbit("lane uo park3 ignored 0", uo_out[0], 1'b0);
            halted[1] = 1'b0;
            tick;
            // An open-drain lane pin ignores PARK: it pulls while the lane
            // drives 0 and releases when the lane does not.
            cfg_pin(4'd10, 3'd1, 1'b1, 1'b0, 1'b1, 2'd1, 2'd3, 1'b1, 2'd0);
            step(2);
            l_tx_a[0]  = 1'b0;
            l_tx_oe[0] = 1'b1;
            step(2);
            halted[1] = 1'b1;
            tick;
            chkbit("lane od park3 ignored pull", uio_oe[2], 1'b1);
            chkbit("lane od park3 ignored pad", uio_in[2], 1'b0);
            l_tx_a[0] = 1'b1;
            tick;
            chkbit("lane od park3 ignored release", uio_oe[2], 1'b0);
            chkbit("lane od park3 ignored high", uio_in[2], 1'b1);
            halted[1] = 1'b0;
            tick;
            l_tx_a[0]  = 1'b0;
            l_tx_oe[0] = 1'b0;
            step(2);
            cfg_pin(4'd0, 3'd0, 1'b0, 1'b1, 1'b1, 2'd1, 2'd0, 1'b0, 2'd0);
            step(2);
            finish_check;
        end
    endtask

    // ==================================================================
    // pins_safe
    // ==================================================================
    task check_safe;
        begin
            do_reset;
            chk32("own nothing reset", {28'b0, res_safe}, 4'hf, 32'hf);
            wr(5'h00, 2'd0, 32'b0);
            wr(5'h00, 2'd1, 32'b0);
            wr(5'h00, 2'd2, 32'b0);
            wr(5'h00, 2'd3, 32'b0);
            // lane 0 -> hart 0, lane 1 -> hart 2; lane 0 safe, lane 1 not.
            wr(5'h02, 2'd0, 32'h0000_0064);
            l_at_safe = 2'b01;
            // pin 8 -> hart 0, SAFE 1; pin 9 -> hart 1, SAFE 2;
            // pin 0 -> hart 2, SAFE 1; pins 1, 2 -> hart 3, SAFE 0/2.
            cfg_pin(4'd8, 3'd0, 1'b0, 1'b0, 1'b1, 2'd0, 2'd0, 1'b0, 2'd1);
            cfg_pin(4'd9, 3'd0, 1'b0, 1'b0, 1'b1, 2'd1, 2'd0, 1'b0, 2'd2);
            cfg_pin(4'd0, 3'd0, 1'b0, 1'b1, 1'b1, 2'd2, 2'd0, 1'b0, 2'd1);
            cfg_pin(4'd1, 3'd0, 1'b0, 1'b1, 1'b1, 2'd3, 2'd0, 1'b0, 2'd0);
            cfg_pin(4'd2, 3'd0, 1'b0, 1'b1, 1'b1, 2'd3, 2'd0, 1'b0, 2'd2);
            wr(5'h00, 2'd2, 32'b0);          // pin 0 low
            wr(5'h00, 2'd3, 32'h0000_0004);  // pin 2 high, pin 1 low
            step(4);
            chk32("safe initial", {28'b0, res_safe}, 4'ha, 32'hf);
            rd(5'h02, 2'd0, 32'h0000_0a64, 32'h0000_0f7f, "OWN res_safe");

            // pin 8 reads low: hart 0 becomes safe.
            @(negedge clk);
            uio_ext[0] = 1'b1;
            step(3);
            chk32("safe pin8 low", {28'b0, res_safe}, 4'hb, 32'hf);
            // pin 9 reads low: SAFE 2 fails for hart 1.
            @(negedge clk);
            uio_ext[1] = 1'b1;
            step(3);
            chk32("safe pin9 low", {28'b0, res_safe}, 4'h9, 32'hf);
            @(negedge clk);
            uio_ext[0] = 1'b0;
            step(3);
            chk32("safe pin8 high", {28'b0, res_safe}, 4'h8, 32'hf);
            @(negedge clk);
            uio_ext[1] = 1'b0;
            step(3);
            chk32("safe pins high", {28'b0, res_safe}, 4'ha, 32'hf);

            // Lane 1 and pin 0 for hart 2: both must hold.
            @(negedge clk);
            l_at_safe[1] = 1'b1;
            tick;
            chk32("safe lane1", {28'b0, res_safe}, 4'he, 32'hf);
            wr(5'h00, 2'd2, 32'h0000_0001);
            step(2);
            chk32("safe pin0 high", {28'b0, res_safe}, 4'ha, 32'hf);
            wr(5'h00, 2'd2, 32'b0);
            step(2);
            chk32("safe pin0 low", {28'b0, res_safe}, 4'he, 32'hf);

            // Pin 2's SAFE 2 for hart 3 (pin 1's SAFE 0 always holds).
            wr(5'h00, 2'd3, 32'h0000_0000);
            step(2);
            chk32("safe pin2 low", {28'b0, res_safe}, 4'h6, 32'hf);
            wr(5'h00, 2'd3, 32'h0000_0004);
            step(2);
            chk32("safe pin2 high", {28'b0, res_safe}, 4'he, 32'hf);

            // A hart that owns nothing is safe, whatever its halted state.
            cfg_pin(4'd9, 3'd0, 1'b0, 1'b0, 1'b0, 2'd1, 2'd0, 1'b0, 2'd2);
            halted[1] = 1'b1;
            step(2);
            chk32("safe owns nothing", {28'b0, res_safe}, 4'he, 32'hf);
            halted[1] = 1'b0;
            cfg_pin(4'd9, 3'd0, 1'b0, 1'b0, 1'b1, 2'd1, 2'd0, 1'b0, 2'd2);
            step(2);

            // Two pins for one hart: hart 0 also owns pin 9 with SAFE 2.
            cfg_pin(4'd9, 3'd0, 1'b0, 1'b0, 1'b1, 2'd0, 2'd0, 1'b0, 2'd2);
            step(3);
            chk32("safe two pins high", {28'b0, res_safe}, 4'he, 32'hf);
            @(negedge clk);
            uio_ext[0] = 1'b1;
            step(3);
            chk32("safe two pins low", {28'b0, res_safe}, 4'hf, 32'hf);
            @(negedge clk);
            uio_ext[1] = 1'b1;
            step(3);
            chk32("safe two pins one low", {28'b0, res_safe}, 4'he, 32'hf);
            @(negedge clk);
            uio_ext[0] = 1'b0;
            uio_ext[1] = 1'b0;
            step(3);

            // The res_safe bits of OWN are read-only.
            wr(5'h02, 2'd0, 32'h0000_0f64);
            step(2);
            rd(5'h02, 2'd0, 32'h0000_0e64, 32'h0000_0f7f, "OWN res_safe ro");
            cfg_pin(4'd9, 3'd0, 1'b0, 1'b0, 1'b1, 2'd1, 2'd0, 1'b0, 2'd2);
            step(3);

            // l_parked: lane 0 -> hart 0, lane 1 -> hart 2.
            halted = 4'h0;
            #1;
            chk32("l_parked idle", {30'b0, l_parked}, 2'b00, 32'h3);
            @(negedge clk);
            halted[0] = 1'b1;
            #1;
            chk32("l_parked lane0", {30'b0, l_parked}, 2'b01, 32'h3);
            @(negedge clk);
            halted[2] = 1'b1;
            #1;
            chk32("l_parked both", {30'b0, l_parked}, 2'b11, 32'h3);
            @(negedge clk);
            halted[3] = 1'b1;
            #1;
            chk32("l_parked no lane1 hart3", {30'b0, l_parked}, 2'b11, 32'h3);
            wr(5'h02, 2'd0, 32'h0000_0024);   // lane 1 disabled
            #1;
            chk32("l_parked disabled", {30'b0, l_parked}, 2'b01, 32'h3);
            wr(5'h02, 2'd0, 32'h0000_0064);
            halted = 4'h0;
            finish_check;
        end
    endtask

    // ==================================================================
    // pins_lanein
    // ==================================================================
    task check_lanein;
        integer i;
        integer f;
        reg [23:0] v;
        reg [15:0] rawv;
        begin
            do_reset;
            ui_drv  = 8'hAC;
            uio_pu  = 8'hff;
            uio_ext = ~8'h93;
            step(3);
            rawv = {8'h93, 8'hAC};
            // Reset selection (1.3): lane 0 on 8/9 with select on 13,
            // lane 1 on 3/4 with select on 5.
            chk32("lanein reset a", {30'b0, l_rx_a}, 2'b11, 32'h3);
            chk32("lanein reset b", {30'b0, l_rx_b}, 2'b01, 32'h3);
            // lane 0's select reads uio[5] (raw 0x93, bit 5 = 0);
            // lane 1's reads ui[5] (raw 0xAC, bit 5 = 1)
            chkbit("lanein reset sel0", l_rx_sel[0], 1'b0);
            chkbit("lanein reset sel1", l_rx_sel[1], 1'b1);
            // the select fields read back, and bits 31:24 do not store
            wr(5'h03, 2'd0, 32'h005A_0000);
            rd(5'h03, 2'd0, 32'h005A_0000, 32'hffff_ffff, "LANEIN sel");
            wr(5'h03, 2'd0, 32'hFF00_0000);
            rd(5'h03, 2'd0, 32'h0000_0000, 32'hffff_ffff, "LANEIN 31:24");
            wr(5'h03, 2'd0, 32'h0000_0000);
            for (i = 0; i < 16; i = i + 1) begin
                for (f = 0; f < 6; f = f + 1) begin
                    v = 24'b0;
                    v[f*4 + 3 -: 4] = i[3:0];
                    wr(5'h03, 2'd0, {8'b0, v});
                    case (f)
                        0: chkbit("lanein l0 rxa", l_rx_a[0], rawv[i]);
                        1: chkbit("lanein l0 rxb", l_rx_b[0], rawv[i]);
                        2: chkbit("lanein l1 rxa", l_rx_a[1], rawv[i]);
                        3: chkbit("lanein l1 rxb", l_rx_b[1], rawv[i]);
                        4: chkbit("lanein l0 sel", l_rx_sel[0], rawv[i]);
                        5: chkbit("lanein l1 sel", l_rx_sel[1], rawv[i]);
                    endcase
                end
            end
            wr(5'h03, 2'd0, 32'h0000_ffff);
            chkbit("lanein all 15 a0", l_rx_a[0], rawv[15]);
            chkbit("lanein all 15 b0", l_rx_b[0], rawv[15]);
            chkbit("lanein all 15 a1", l_rx_a[1], rawv[15]);
            chkbit("lanein all 15 b1", l_rx_b[1], rawv[15]);
            wr(5'h03, 2'd0, 32'b0);
            chkbit("lanein all 0 a0", l_rx_a[0], rawv[0]);
            chkbit("lanein all 0 b0", l_rx_b[0], rawv[0]);
            chkbit("lanein all 0 a1", l_rx_a[1], rawv[0]);
            chkbit("lanein all 0 b1", l_rx_b[1], rawv[0]);
            // The lane inputs are raw pads, not synchronised.
            @(negedge clk);
            ui_drv[0] = 1'b1;
            #1;
            chkbit("lanein raw pad", l_rx_a[0], 1'b1);
            @(negedge clk);
            ui_drv = 8'hAC;
            finish_check;
        end
    endtask

    // ==================================================================
    // pins_events
    // ==================================================================
    task check_events;
        begin
            do_reset;
            cfg_ev(3'd0, 4'd0, 2'd1, 4'd0, 1'b0, 1'b0);
            cfg_ev(3'd1, 4'd1, 2'd2, 4'd0, 1'b0, 1'b0);
            cfg_ev(3'd2, 4'd2, 2'd3, 4'd0, 1'b0, 1'b0);
            cfg_ev(3'd3, 4'd3, 2'd2, 4'd4, 1'b1, 1'b1);
            cfg_ev(3'd4, 4'd5, 2'd1, 4'd6, 1'b0, 1'b1);
            cfg_ev(3'd5, 4'd7, 2'd3, 4'd0, 1'b0, 1'b0);
            step(2);

            // EV0: rising edge of ui[0].
            set_ui(8'h00);
            clr_ev(6'h3f);
            @(negedge clk);
            ui_drv = 8'h01;
            pulse_window(6'h01, "EV0 rise");
            chk32("EV0 evstat", {26'b0, evstat}, 6'h01, 6'h3f);
            step(3);
            chk32("EV0 sticky", {26'b0, evstat}, 6'h01, 6'h3f);
            clr_ev(6'h01);
            rd(5'h04, 2'd0, 32'b0, 32'h3f, "EV0 clear");
            set_ui(8'h00);
            @(negedge clk);
            ui_drv = 8'h00;
            pulse_window(6'h00, "EV0 no fall");
            chk32("EV0 no fall stat", {26'b0, evstat}, 6'h00, 6'h3f);

            // EV1: falling edge of ui[1].
            set_ui(8'h02);
            clr_ev(6'h3f);
            @(negedge clk);
            ui_drv = 8'h00;
            pulse_window(6'h02, "EV1 fall");
            chk32("EV1 evstat", {26'b0, evstat}, 6'h02, 6'h3f);
            clr_ev(6'h02);
            set_ui(8'h02);
            @(negedge clk);
            ui_drv = 8'h02;
            pulse_window(6'h00, "EV1 no rise");
            chk32("EV1 no rise stat", {26'b0, evstat}, 6'h00, 6'h3f);

            // EV2: either edge of ui[2].
            set_ui(8'h00);
            clr_ev(6'h3f);
            @(negedge clk);
            ui_drv = 8'h04;
            pulse_window(6'h04, "EV2 rise");
            clr_ev(6'h04);
            @(negedge clk);
            ui_drv = 8'h00;
            pulse_window(6'h04, "EV2 fall");
            chk32("EV2 evstat", {26'b0, evstat}, 6'h04, 6'h3f);

            // EV3: falling ui[3] only while qualifier ui[4] is high.
            set_ui(8'h00);
            clr_ev(6'h3f);
            @(negedge clk);
            ui_drv = 8'h08;
            pulse_window(6'h00, "EV3 qual low rise");
            @(negedge clk);
            ui_drv = 8'h00;
            pulse_window(6'h00, "EV3 qual low fall");
            set_ui(8'h10);
            clr_ev(6'h3f);
            @(negedge clk);
            ui_drv = 8'h18;
            pulse_window(6'h00, "EV3 qual high rise");
            @(negedge clk);
            ui_drv = 8'h10;
            pulse_window(6'h08, "EV3 qual high fall");
            chk32("EV3 evstat", {26'b0, evstat}, 6'h08, 6'h3f);

            // EV4: rising ui[5] only while qualifier ui[6] is low.
            set_ui(8'h40);
            clr_ev(6'h3f);
            @(negedge clk);
            ui_drv = 8'h60;
            pulse_window(6'h00, "EV4 qual high rise");
            @(negedge clk);
            ui_drv = 8'h40;
            pulse_window(6'h00, "EV4 qual high fall");
            set_ui(8'h00);
            clr_ev(6'h3f);
            @(negedge clk);
            ui_drv = 8'h20;
            pulse_window(6'h10, "EV4 qual low rise");
            chk32("EV4 evstat", {26'b0, evstat}, 6'h10, 6'h3f);

            // EV5: either edge of ui[7].
            set_ui(8'h00);
            clr_ev(6'h3f);
            @(negedge clk);
            ui_drv = 8'h80;
            pulse_window(6'h20, "EV5 rise");
            clr_ev(6'h20);
            @(negedge clk);
            ui_drv = 8'h00;
            pulse_window(6'h20, "EV5 fall");
            chk32("EV5 evstat", {26'b0, evstat}, 6'h20, 6'h3f);

            // All six at once, then write-1-to-clear.
            set_ui(8'h1a);
            clr_ev(6'h3f);
            @(negedge clk);
            ui_drv = 8'hB5;
            pulse_window(6'h3f, "all six");
            chk32("all six evstat", {26'b0, evstat}, 6'h3f, 6'h3f);
            step(3);
            chk32("all six sticky", {26'b0, evstat}, 6'h3f, 6'h3f);
            wr_rd(5'h04, 2'd0, 32'h0000_0015, 5'h04, 2'd0,
                  32'h0000_002a, 32'h0000_003f, "same-clock W1C");
            rd(5'h04, 2'd0, 32'h0000_002a, 32'h0000_003f, "W1C partial");
            wr(5'h04, 2'd0, 32'h0000_0000);
            rd(5'h04, 2'd0, 32'h0000_002a, 32'h0000_003f, "W1C zero");
            wr(5'h04, 2'd0, 32'h0000_003f);
            rd(5'h04, 2'd0, 32'b0, 32'h0000_003f, "W1C all");
            // Set two bits again and clear with all ones.
            @(negedge clk);
            ui_drv = 8'h00;
            step(4);
            chk32("edges after all", {26'b0, evstat}, 6'h24, 6'h3f);
            wr(5'h04, 2'd0, 32'hffff_ffff);
            rd(5'h04, 2'd0, 32'b0, 32'h0000_003f, "W1C ffffffff");

            // Edge 0 is off.
            cfg_ev(3'd5, 4'd7, 2'd0, 4'd0, 1'b0, 1'b0);
            set_ui(8'h00);
            clr_ev(6'h3f);
            @(negedge clk);
            ui_drv = 8'h80;
            pulse_window(6'h00, "edge0 off");
            @(negedge clk);
            ui_drv = 8'h00;
            pulse_window(6'h00, "edge0 off fall");

            // An I2C START on the uio bus: SDA (pin 8) falls while SCL
            // (pin 9) is high.  The write to OUT reaches the pad after the
            // output flop, the pad is synchronised two flops later, and the
            // event pulse is one more flop.
            do_reset;
            cfg_pin(4'd8, 3'd0, 1'b1, 1'b0, 1'b0, 2'd0, 2'd0, 1'b0, 2'd0);
            cfg_pin(4'd9, 3'd0, 1'b1, 1'b0, 1'b0, 2'd0, 2'd0, 1'b0, 2'd0);
            cfg_ev(3'd0, 4'd8, 2'd2, 4'd9, 1'b1, 1'b1);
            step(2);
            // SCL low then high, so the qualifier is settled high.
            wr(5'h00, 2'd0, 32'h0000_0200);
            step(2);
            wr(5'h00, 2'd0, 32'b0);
            step(2);
            chkbit("start qual high", uio_in[1], 1'b1);
            clr_ev(6'h3f);
            @(negedge clk);
            addr  = 5'h00;
            hart  = 2'd0;
            we    = 1'b1;
            wdata = 32'h0000_0100;
            @(posedge clk);
            #1;
            we = 1'b0;
            tick;
            chk32("start e1", {26'b0, ev_pulse}, 6'b0, 6'h3f);
            tick;
            chk32("start e2", {26'b0, ev_pulse}, 6'b0, 6'h3f);
            tick;
            chk32("start e3", {26'b0, ev_pulse}, 6'b0, 6'h3f);
            tick;
            chk32("start e4", {26'b0, ev_pulse}, 6'h01, 6'h3f);
            tick;
            chk32("start e5", {26'b0, ev_pulse}, 6'b0, 6'h3f);
            chkbit("start sda low", uio_in[0], 1'b0);
            chkbit("start scl high", uio_in[1], 1'b1);
            chk32("start evstat", {26'b0, evstat}, 6'h01, 6'h3f);
            finish_check;
        end
    endtask

    // ==================================================================
    // pins_reserved (spec 1.2: SRC 5-7 act as 0, SAFE 3 never safe, edge 0 off)
    // ==================================================================
    task check_reserved;
        integer s;
        reg [2:0]  sv;
        reg [255:0] lab;
        begin
            do_reset;
            // SRC 5, 6 and 7 must behave exactly as SRC 0.  The lanes drive
            // a level/oe that would show if a reserved code selected one.
            l_tx_a  = 2'b11;
            l_tx_b  = 2'b00;
            l_tx_oe = 2'b11;
            for (s = 0; s < 4; s = s + 1) begin
                case (s)
                    0: sv = 3'd0;
                    1: sv = 3'd5;
                    2: sv = 3'd6;
                    default: sv = 3'd7;
                endcase
                wr(5'h00, 2'd0, 32'b0);
                wr(5'h00, 2'd1, 32'b0);
                wr(5'h00, 2'd2, 32'b0);
                wr(5'h00, 2'd3, 32'b0);

                // push-pull uo pin 0, owner hart 1
                cfg_pin(4'd0, sv, 1'b0, 1'b1, 1'b1, 2'd1, 2'd0, 1'b0, 2'd0);
                step(2);
                $sformat(lab, "src%0d pp uo 0", sv);
                chkbit(lab, uo_out[0], 1'b0);
                wr(5'h00, 2'd1, 32'h0000_0001);
                step(2);
                $sformat(lab, "src%0d pp uo 1", sv);
                chkbit(lab, uo_out[0], 1'b1);
                // another hart's OUT bit does not drive a push-pull pin
                wr(5'h00, 2'd0, 32'h0000_0001);
                step(2);
                $sformat(lab, "src%0d pp uo owner", sv);
                chkbit(lab, uo_out[0], 1'b1);
                wr(5'h00, 2'd0, 32'b0);

                // push-pull uio pin 8, owner hart 1, DIR 1
                cfg_pin(4'd8, sv, 1'b0, 1'b1, 1'b1, 2'd1, 2'd0, 1'b0, 2'd0);
                wr(5'h00, 2'd1, 32'b0);
                step(2);
                $sformat(lab, "src%0d pp uio 0", sv);
                chkbit(lab, uio_out[0], 1'b0);
                chkbit("reserved pp uio oe", uio_oe[0], 1'b1);
                wr(5'h00, 2'd1, 32'h0000_0100);
                step(2);
                $sformat(lab, "src%0d pp uio 1", sv);
                chkbit(lab, uio_out[0], 1'b1);
                // DIR 0: a firmware uio pin is an input
                cfg_pin(4'd8, sv, 1'b0, 1'b0, 1'b1, 2'd1, 2'd0, 1'b0, 2'd0);
                step(2);
                $sformat(lab, "src%0d pp uio dir0", sv);
                chkbit(lab, uio_oe[0], 1'b0);

                // open drain: the lanes drive 0 with tx_oe 1, so a lane
                // mapping would pull; SRC 0 releases.
                l_tx_a  = 2'b00;
                l_tx_b  = 2'b00;
                l_tx_oe = 2'b11;
                wr(5'h00, 2'd1, 32'b0);
                wr(5'h00, 2'd2, 32'b0);
                cfg_pin(4'd0, sv, 1'b1, 1'b0, 1'b1, 2'd1, 2'd0, 1'b0, 2'd0);
                step(2);
                $sformat(lab, "src%0d od uo release", sv);
                chkbit(lab, uo_out[0], 1'b1);
                wr(5'h00, 2'd2, 32'h0000_0001);
                step(2);
                $sformat(lab, "src%0d od uo pull", sv);
                chkbit(lab, uo_out[0], 1'b0);
                wr(5'h00, 2'd2, 32'b0);
                step(2);
                $sformat(lab, "src%0d od uo release2", sv);
                chkbit(lab, uo_out[0], 1'b1);

                // open-drain uio pin 8
                cfg_pin(4'd8, sv, 1'b1, 1'b0, 1'b1, 2'd1, 2'd0, 1'b0, 2'd0);
                step(2);
                $sformat(lab, "src%0d od uio release", sv);
                chkbit(lab, uio_oe[0], 1'b0);
                chkbit("reserved od uio pad", uio_in[0], 1'b1);
                wr(5'h00, 2'd2, 32'h0000_0100);
                step(2);
                $sformat(lab, "src%0d od uio pull", sv);
                chkbit(lab, uio_oe[0], 1'b1);
                chkbit("reserved od uio pull pad", uio_in[0], 1'b0);
                wr(5'h00, 2'd2, 32'b0);
                step(2);
                $sformat(lab, "src%0d od uio release2", sv);
                chkbit(lab, uio_oe[0], 1'b0);

                l_tx_a  = 2'b11;
                l_tx_b  = 2'b00;
                l_tx_oe = 2'b11;
            end

            // SAFE 3 is reserved and never safe for its owner; a hart that
            // owns nothing stays safe.
            do_reset;
            l_at_safe = 2'b11;
            wr(5'h02, 2'd0, 32'h0000_0064);  // lane 0 hart0, lane 1 hart2
            step(2);
            // uo pin 0 -> hart 0, SAFE 3
            cfg_pin(4'd0, 3'd0, 1'b0, 1'b1, 1'b1, 2'd0, 2'd0, 1'b0, 2'd3);
            wr(5'h00, 2'd0, 32'b0);
            step(3);
            chk32("reserved safe3 uo low", {28'b0, res_safe}, 4'he, 32'hf);
            wr(5'h00, 2'd0, 32'h0000_0001);
            step(2);
            chk32("reserved safe3 uo high", {28'b0, res_safe}, 4'he, 32'hf);
            // Move the pin to hart 1: hart 0 now owns only its safe lane.
            cfg_pin(4'd0, 3'd0, 1'b0, 1'b1, 1'b1, 2'd1, 2'd0, 1'b0, 2'd3);
            step(3);
            chk32("reserved safe3 moved", {28'b0, res_safe}, 4'hd, 32'hf);
            wr(5'h00, 2'd1, 32'b0);
            step(2);
            chk32("reserved safe3 moved low", {28'b0, res_safe}, 4'hd, 32'hf);
            wr(5'h00, 2'd1, 32'h0000_0001);
            step(2);
            chk32("reserved safe3 moved high", {28'b0, res_safe}, 4'hd, 32'hf);
            // uio pin 8 -> hart 2, SAFE 3, read through its synchroniser
            cfg_pin(4'd8, 3'd0, 1'b0, 1'b0, 1'b1, 2'd2, 2'd0, 1'b0, 2'd3);
            step(3);
            chk32("reserved safe3 uio high", {28'b0, res_safe}, 4'h9, 32'hf);
            @(negedge clk);
            uio_ext[0] = 1'b1;
            step(3);
            chk32("reserved safe3 uio low", {28'b0, res_safe}, 4'h9, 32'hf);
            @(negedge clk);
            uio_ext[0] = 1'b0;
            step(3);
            chk32("reserved safe3 uio high2", {28'b0, res_safe}, 4'h9, 32'hf);
            chkbit("reserved owns nothing", res_safe[3], 1'b1);

            // Edge code 0 is off: no pulse and no EVSTAT on any pad change,
            // with the qualifier off and on (both levels).
            do_reset;
            cfg_ev(3'd0, 4'd0, 2'd0, 4'd0, 1'b0, 1'b0);
            cfg_ev(3'd1, 4'd8, 2'd0, 4'd9, 1'b1, 1'b1);
            step(2);
            set_ui(8'h00);
            clr_ev(6'h3f);
            @(negedge clk);
            ui_drv = 8'h01;
            pulse_window(6'h00, "edge0 off ui rise");
            chk32("edge0 off ui rise stat", {26'b0, evstat}, 6'h00, 6'h3f);
            @(negedge clk);
            ui_drv = 8'h00;
            pulse_window(6'h00, "edge0 off ui fall");
            chk32("edge0 off ui fall stat", {26'b0, evstat}, 6'h00, 6'h3f);

            // uio pin 8, qualifier pin 9 high
            uio_ext[1] = 1'b0;
            step(3);
            clr_ev(6'h3f);
            @(negedge clk);
            uio_ext[0] = 1'b1;
            pulse_window(6'h00, "edge0 off uio fall");
            chk32("edge0 off uio fall stat", {26'b0, evstat}, 6'h00, 6'h3f);
            @(negedge clk);
            uio_ext[0] = 1'b0;
            pulse_window(6'h00, "edge0 off uio rise");
            chk32("edge0 off uio rise stat", {26'b0, evstat}, 6'h00, 6'h3f);

            // qualifier pin 9 low, then the qualifier itself changes
            @(negedge clk);
            uio_ext[1] = 1'b1;
            step(3);
            clr_ev(6'h3f);
            @(negedge clk);
            uio_ext[0] = 1'b1;
            pulse_window(6'h00, "edge0 off qlow fall");
            @(negedge clk);
            uio_ext[0] = 1'b0;
            pulse_window(6'h00, "edge0 off qlow rise");
            @(negedge clk);
            uio_ext[1] = 1'b0;
            pulse_window(6'h00, "edge0 off qual toggle");
            chk32("edge0 off evstat", {26'b0, evstat}, 6'h00, 6'h3f);
            step(4);
            chk32("edge0 off sticky", {26'b0, evstat}, 6'h00, 6'h3f);
            finish_check;
        end
    endtask

    // ==================================================================
    // pins_sync
    // ==================================================================
    task check_sync;
        begin
            do_reset;
            // IN is two synchroniser flops plus the registered read.
            @(negedge clk);
            raddr = 5'h01;
            rhart = 2'd0;
            we    = 1'b0;
            @(negedge clk);
            ui_drv[0] = 1'b1;
            tick;
            chkbit("sync in e1", rdata[0], 1'b0);
            tick;
            chkbit("sync in e2", rdata[0], 1'b0);
            tick;
            chkbit("sync in e3", rdata[0], 1'b1);
            tick;
            chkbit("sync in e4", rdata[0], 1'b1);
            @(negedge clk);
            ui_drv[0] = 1'b0;
            tick;
            chkbit("sync in fall e1", rdata[0], 1'b1);
            tick;
            chkbit("sync in fall e2", rdata[0], 1'b1);
            tick;
            chkbit("sync in fall e3", rdata[0], 1'b0);

            // A uio pad takes the same two flops.
            @(negedge clk);
            uio_ext[0] = 1'b1;
            tick;
            chkbit("sync uio e1", rdata[8], 1'b1);
            tick;
            chkbit("sync uio e2", rdata[8], 1'b1);
            tick;
            chkbit("sync uio e3", rdata[8], 1'b0);
            @(negedge clk);
            uio_ext[0] = 1'b0;
            step(3);

            // An output flop sits between OUT and uo[0].
            cfg_pin(4'd0, 3'd0, 1'b0, 1'b1, 1'b1, 2'd0, 2'd0, 1'b0, 2'd0);
            step(2);
            @(negedge clk);
            addr  = 5'h00;
            hart  = 2'd0;
            we    = 1'b1;
            wdata = 32'h0000_0001;
            @(posedge clk);
            #1;
            we = 1'b0;
            chkbit("out flop e0", uo_out[0], 1'b0);
            tick;
            chkbit("out flop e1", uo_out[0], 1'b1);

            // uio_oe has the same flop: a lane's tx_oe reaches the pad one
            // edge later (DIR 0: with DIR 1 the pin would always drive).
            cfg_pin(4'd8, 3'd1, 1'b0, 1'b0, 1'b0, 2'd0, 2'd0, 1'b0, 2'd0);
            l_tx_a[0]  = 1'b0;
            l_tx_oe[0] = 1'b0;
            step(2);
            chkbit("oe flop before", uio_oe[0], 1'b0);
            @(negedge clk);
            l_tx_oe[0] = 1'b1;
            #1;
            chkbit("oe flop hold", uio_oe[0], 1'b0);
            tick;
            chkbit("oe flop after", uio_oe[0], 1'b1);

            // Open-drain release: OUT -> uio_oe one edge later.
            cfg_pin(4'd9, 3'd0, 1'b1, 1'b0, 1'b0, 2'd0, 2'd0, 1'b0, 2'd0);
            wr(5'h00, 2'd0, 32'b0);
            step(2);
            chkbit("od oe flop before", uio_oe[1], 1'b0);
            @(negedge clk);
            addr  = 5'h00;
            hart  = 2'd0;
            we    = 1'b1;
            wdata = 32'h0000_0200;
            @(posedge clk);
            #1;
            we = 1'b0;
            chkbit("od oe flop e0", uio_oe[1], 1'b0);
            tick;
            chkbit("od oe flop e1", uio_oe[1], 1'b1);

            // res_safe is registered: l_at_safe directly, a uo pin after the
            // output flop, a uio pin after its two synchroniser flops.
            do_reset;
            wr(5'h02, 2'd0, 32'h0000_0004);   // lane 0 -> hart 0
            l_at_safe = 2'b00;
            step(2);
            chkbit("res lane unsafe", res_safe[0], 1'b0);
            @(negedge clk);
            l_at_safe[0] = 1'b1;
            tick;
            chkbit("res lane safe", res_safe[0], 1'b1);

            cfg_pin(4'd0, 3'd0, 1'b0, 1'b1, 1'b1, 2'd0, 2'd0, 1'b0, 2'd1);
            wr(5'h00, 2'd0, 32'b0);
            step(2);
            chkbit("res uo low", res_safe[0], 1'b1);
            @(negedge clk);
            addr  = 5'h00;
            hart  = 2'd0;
            we    = 1'b1;
            wdata = 32'h0000_0001;
            @(posedge clk);
            #1;
            we = 1'b0;
            chkbit("res uo e0", res_safe[0], 1'b1);
            chkbit("res uo out e0", uo_out[0], 1'b0);
            tick;
            chkbit("res uo e1", res_safe[0], 1'b1);
            chkbit("res uo out e1", uo_out[0], 1'b1);
            tick;
            chkbit("res uo e2", res_safe[0], 1'b0);
            wr(5'h00, 2'd0, 32'b0);
            step(2);

            cfg_pin(4'd8, 3'd0, 1'b0, 1'b0, 1'b1, 2'd0, 2'd0, 1'b0, 2'd1);
            step(3);
            chkbit("res uio high", res_safe[0], 1'b0);
            @(negedge clk);
            uio_ext[0] = 1'b1;
            tick;
            chkbit("res uio e1", res_safe[0], 1'b0);
            tick;
            chkbit("res uio e2", res_safe[0], 1'b0);
            tick;
            chkbit("res uio e3", res_safe[0], 1'b1);
            finish_check;
        end
    endtask

    // ==================================================================
    // pins_lanedir: 1.3, a lane uio pin with OD 0 drives when the
    // lane's tx_oe is 1, or always with DIR = 1; OD 1 ignores DIR
    // ==================================================================
    task check_lanedir;
        integer i;
        begin
            do_reset;
            // every lane source, one pin each: the clock a lane makes
            // must rest at its idle level between packets
            for (i = 1; i < 5; i = i + 1) begin
                // DIR 0: the pin drives with tx_oe alone
                cfg_pin(4'd8, i[2:0], 1'b0, 1'b0, 1'b0, 2'd0, 2'd0,
                        1'b0, 2'd0);
                l_tx_a  = 2'b00;
                l_tx_b  = 2'b00;
                l_tx_oe = 2'b00;
                step(2);
                chkbit("lanedir dir0 idle oe", uio_oe[0], 1'b0);
                chkbit("lanedir dir0 idle pad", uio_in[0], 1'b1);
                // transmitting: it drives the lane's level
                if (i == 1) begin l_tx_a[0] = 1'b1; l_tx_oe[0] = 1'b1; end
                else if (i == 2) begin l_tx_b[0] = 1'b1; l_tx_oe[0] = 1'b1; end
                else if (i == 3) begin l_tx_a[1] = 1'b1; l_tx_oe[1] = 1'b1; end
                else begin l_tx_b[1] = 1'b1; l_tx_oe[1] = 1'b1; end
                tick;
                chkbit("lanedir dir0 tx oe", uio_oe[0], 1'b1);
                chkbit("lanedir dir0 tx lvl", uio_out[0], 1'b1);
                chkbit("lanedir dir0 tx pad", uio_in[0], 1'b1);
                // idle again with the level still driven on the pin
                if (i == 1) begin l_tx_a[0] = 1'b1; l_tx_oe[0] = 1'b0; end
                else if (i == 2) begin l_tx_b[0] = 1'b1; l_tx_oe[0] = 1'b0; end
                else if (i == 3) begin l_tx_a[1] = 1'b1; l_tx_oe[1] = 1'b0; end
                else begin l_tx_b[1] = 1'b1; l_tx_oe[1] = 1'b0; end
                tick;
                chkbit("lanedir dir0 back oe", uio_oe[0], 1'b0);

                // DIR 1: the pin always drives, idle or not, and the
                // level is the lane's even while it rests
                cfg_pin(4'd8, i[2:0], 1'b0, 1'b1, 1'b0, 2'd0, 2'd0,
                        1'b0, 2'd0);
                step(2);
                chkbit("lanedir dir1 idle oe", uio_oe[0], 1'b1);
                chkbit("lanedir dir1 idle lvl", uio_out[0], 1'b1);
                chkbit("lanedir dir1 idle pad", uio_in[0], 1'b1);
                if (i == 1) begin l_tx_a[0] = 1'b0; l_tx_oe[0] = 1'b1; end
                else if (i == 2) begin l_tx_b[0] = 1'b0; l_tx_oe[0] = 1'b1; end
                else if (i == 3) begin l_tx_a[1] = 1'b0; l_tx_oe[1] = 1'b1; end
                else begin l_tx_b[1] = 1'b0; l_tx_oe[1] = 1'b1; end
                tick;
                chkbit("lanedir dir1 tx oe", uio_oe[0], 1'b1);
                chkbit("lanedir dir1 tx lvl", uio_out[0], 1'b0);
                chkbit("lanedir dir1 tx pad", uio_in[0], 1'b0);
                if (i == 1) begin l_tx_a[0] = 1'b0; l_tx_oe[0] = 1'b0; end
                else if (i == 2) begin l_tx_b[0] = 1'b0; l_tx_oe[0] = 1'b0; end
                else if (i == 3) begin l_tx_a[1] = 1'b0; l_tx_oe[1] = 1'b0; end
                else begin l_tx_b[1] = 1'b0; l_tx_oe[1] = 1'b0; end
                tick;
                chkbit("lanedir dir1 rest oe", uio_oe[0], 1'b1);
                chkbit("lanedir dir1 rest lvl", uio_out[0], 1'b0);

                // OD 1 ignores DIR: the pin pulls low only when the
                // lane drives 0 with tx_oe
                cfg_pin(4'd8, i[2:0], 1'b1, 1'b1, 1'b0, 2'd0, 2'd0,
                        1'b0, 2'd0);
                step(2);
                chkbit("lanedir od idle oe", uio_oe[0], 1'b0);
                chkbit("lanedir od idle pad", uio_in[0], 1'b1);
                if (i == 1) begin l_tx_a[0] = 1'b0; l_tx_oe[0] = 1'b1; end
                else if (i == 2) begin l_tx_b[0] = 1'b0; l_tx_oe[0] = 1'b1; end
                else if (i == 3) begin l_tx_a[1] = 1'b0; l_tx_oe[1] = 1'b1; end
                else begin l_tx_b[1] = 1'b0; l_tx_oe[1] = 1'b1; end
                tick;
                chkbit("lanedir od pull oe", uio_oe[0], 1'b1);
                chkbit("lanedir od pull pad", uio_in[0], 1'b0);
                if (i == 1) begin l_tx_a[0] = 1'b1; l_tx_oe[0] = 1'b1; end
                else if (i == 2) begin l_tx_b[0] = 1'b1; l_tx_oe[0] = 1'b1; end
                else if (i == 3) begin l_tx_a[1] = 1'b1; l_tx_oe[1] = 1'b1; end
                else begin l_tx_b[1] = 1'b1; l_tx_oe[1] = 1'b1; end
                tick;
                chkbit("lanedir od rel oe", uio_oe[0], 1'b0);
                chkbit("lanedir od rel pad", uio_in[0], 1'b1);
                if (i == 1) begin l_tx_a[0] = 1'b0; l_tx_oe[0] = 1'b0; end
                else if (i == 2) begin l_tx_b[0] = 1'b0; l_tx_oe[0] = 1'b0; end
                else if (i == 3) begin l_tx_a[1] = 1'b0; l_tx_oe[1] = 1'b0; end
                else begin l_tx_b[1] = 1'b0; l_tx_oe[1] = 1'b0; end
            end
            // a uo pin always drives; DIR makes no difference there
            cfg_pin(4'd0, 3'd1, 1'b0, 1'b0, 1'b0, 2'd0, 2'd0, 1'b0, 2'd0);
            step(2);
            chkbit("lanedir uo dir0", uo_out[0], 1'b0);
            cfg_pin(4'd0, 3'd1, 1'b0, 1'b1, 1'b0, 2'd0, 2'd0, 1'b0, 2'd0);
            step(2);
            chkbit("lanedir uo dir1", uo_out[0], 1'b0);
            finish_check;
        end
    endtask

    // ==================================================================
    // Dispatch
    // ==================================================================
    initial begin
        nfail   = 0;
        nreport = 0;
        if (!$value$plusargs("NAME=%s", plus_name)) begin
            $display("FAIL none: no +NAME");
            $finish;
        end
        chk_name = plus_name;
        if (plus_name == "pins_reset")
            check_reset;
        else if (plus_name == "pins_bus")
            check_bus;
        else if (plus_name == "pins_src")
            check_src;
        else if (plus_name == "pins_open_drain")
            check_open_drain;
        else if (plus_name == "pins_i2c")
            check_i2c;
        else if (plus_name == "pins_park")
            check_park;
        else if (plus_name == "pins_safe")
            check_safe;
        else if (plus_name == "pins_lanein")
            check_lanein;
        else if (plus_name == "pins_events")
            check_events;
        else if (plus_name == "pins_reserved")
            check_reserved;
        else if (plus_name == "pins_sync")
            check_sync;
        else if (plus_name == "pins_lanedir")
            check_lanedir;
        else begin
            $display("FAIL %0s: unknown check", plus_name);
            $finish;
        end
    end

endmodule
`default_nettype wire
