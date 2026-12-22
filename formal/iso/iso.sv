// Isolation: whatever the other three harts run, and whatever the debugger
// does to them (halt, step, resume, reset, registers, instruction memory), a
// hart does the same thing in every clock. Two copies of the core, A and B,
// get the same inputs where they concern hart h (any of the four: its own
// fetched words, registers, loads, events and safepoint inputs, and the
// debugger's requests to it) and unrelated inputs everywhere else. Then every
// fetch, register access, load, store and I/O access of h is the same in A and
// B, in the same clock, for ever (k-induction: h's own state is equal in both).
//
// Outside the claim is what reaches h through something harts share: memory
// that another hart writes, and events, triggers or registers of a lane or pin
// that is not h's (pins.sv and lane_iso.v cover h's own). So are the debugger
// running instructions on h itself and a reset of the whole system.
module iso (
    input wire         clk,
    input wire [15:0]  a_ie, a_io, b_ie, b_io,                 // instruction SRAM words
    input wire [31:0]  a_r1, a_r2, b_r1, b_r2,                 // registers
    input wire [31:0]  a_dm, a_per, b_dm, b_per,               // load data
    input wire [15:0]  a_ev, b_ev,
    input wire [3:0]   a_safe, b_safe,
    input wire [7:0]   a_trig, b_trig,
    input wire [3:0]   a_halt, a_hor, a_resume, a_hrst, a_vld, b_halt, b_hor, b_resume, b_hrst, b_vld,
    input wire [127:0] a_d0, b_d0,
    input wire [31:0]  a_instr, b_instr
);
    reg [1:0] cnt = 2'd0;
    always @(posedge clk) if (cnt != 2'd3) cnt <= cnt + 2'd1;
    wire rst_n = cnt != 2'd0;

    (* anyconst *) reg [1:0] h;

`define CORE(P) \
    wire [9:0] P``ie_addr, P``io_bank_addr; wire P``ie_wen, P``io_bank_wen; \
    wire [15:0] P``ie_din, P``ie_bm, P``io_bank_din, P``io_bank_bm; \
    wire [5:0] P``rf_raddr1, P``rf_raddr2, P``rf_waddr; wire P``rf_wen; wire [31:0] P``rf_wdata; \
    wire [8:0] P``dm_addr; wire P``dm_ren, P``dm_wen; wire [31:0] P``dm_din, P``dm_bm; \
    wire [8:0] P``per_raddr, P``per_addr; wire [1:0] P``per_rhart, P``per_hart; \
    wire P``per_re, P``per_we; wire [3:0] P``per_be; wire [31:0] P``per_wdata, P``cycle; \
    wire [3:0] P``halted, P``running, P``hrd, P``d0wen, P``rdy, P``cex, P``ceb; wire P``srd; \
    wire [127:0] P``d0wd; wire [424:0] P``own; wire [1:0] P``slot; wire [3:0] P``at; wire P``injected; \
    fermata_core #(.BOOT_HALTED(4'b0000)) P``core ( \
        .clk(clk), .rst_n(rst_n), \
        .ie_addr(P``ie_addr), .ie_wen(P``ie_wen), .ie_din(P``ie_din), .ie_bm(P``ie_bm), .ie_dout(P``ie), \
        .io_bank_addr(P``io_bank_addr), .io_bank_wen(P``io_bank_wen), .io_bank_din(P``io_bank_din), \
        .io_bank_bm(P``io_bank_bm), .io_bank_dout(P``io), \
        .rf_raddr1(P``rf_raddr1), .rf_raddr2(P``rf_raddr2), .rf_rdata1(P``r1), .rf_rdata2(P``r2), \
        .rf_wen(P``rf_wen), .rf_waddr(P``rf_waddr), .rf_wdata(P``rf_wdata), \
        .dm_addr(P``dm_addr), .dm_ren(P``dm_ren), .dm_wen(P``dm_wen), .dm_din(P``dm_din), .dm_bm(P``dm_bm), \
        .dm_dout(P``dm), .per_raddr(P``per_raddr), .per_rhart(P``per_rhart), .per_addr(P``per_addr), \
        .per_hart(P``per_hart), .per_re(P``per_re), .per_we(P``per_we), .per_be(P``per_be), \
        .per_wdata(P``per_wdata), .per_rdata(P``per), .events(P``ev), .cycle(P``cycle), \
        .res_safe(P``safe), .ext_trig(P``trig), .dbg_req_halt(P``halt), .dbg_req_halt_on_reset(P``hor), \
        .dbg_req_resume(P``resume), .dbg_halted(P``halted), .dbg_running(P``running), \
        .dbg_sys_reset_req(1'b0), .dbg_hart_reset_req(P``hrst), .dbg_sys_reset_done(P``srd), \
        .dbg_hart_reset_done(P``hrd), .dbg_data0_rdata(P``d0), .dbg_data0_wdata(P``d0wd), \
        .dbg_data0_wen(P``d0wen), .dbg_instr_data(P``instr), .dbg_instr_data_vld(P``vld), \
        .dbg_instr_data_rdy(P``rdy), .dbg_instr_caught_exception(P``cex), .dbg_instr_caught_ebreak(P``ceb), \
        .fv_h(h), .fv_own(P``own), .fv_slot(P``slot), .fv_at(P``at), .fv_injected(P``injected));

    `CORE(a_)
    `CORE(b_)

    // Which stage of the pipeline holds h's instruction
    wire f = a_at[0], d = a_at[1], x = a_at[2], w = a_at[3];
    reg [1:0] slot = 2'd0;
    always @(posedge clk) slot <= rst_n ? slot + 2'd1 : 2'd0;

    wire [7:0] t_sel = a_own[351:344];              // the wire events its trigger selects (fv_own in fermata_core.v)

    // What concerns h is the same in A and B
    always @* begin
        if (d) assume (a_ie == b_ie && a_io == b_io);
        if (x) assume (a_r1 == b_r1 && a_r2 == b_r2);
        if (x) assume (((a_ev ^ b_ev) & a_r1[15:0]) == 16'd0);     // the events its pe.wait selects
        if (w) assume (a_dm == b_dm && a_per == b_per);
        assume (a_safe[h] == b_safe[h] && ((a_trig ^ b_trig) & t_sel) == 8'd0);
        assume (a_halt[h] == b_halt[h] && a_hor[h] == b_hor[h] && a_resume[h] == b_resume[h] && a_hrst[h] == b_hrst[h]);
        assume (a_d0[32 * h +: 32] == b_d0[32 * h +: 32]);
        assume (!a_vld[h] && !b_vld[h]);
    end

    // Then so is everything h does, and its state (which makes the induction close)
    reg started = 1'b0;                             // after the first clock of reset
    always @(posedge clk) started <= 1'b1;
    always @* if (started) begin
        assert (a_own == b_own && a_at == b_at);
        assert (a_slot == slot && b_slot == slot);  // it fetches every fourth clock
        assert (!a_injected && !b_injected);
        assert (a_halted[h] == b_halted[h] && a_cycle == b_cycle && a_hrd[h] == b_hrd[h]);
        if (rst_n) begin
            if (f) assert (a_ie_addr == b_ie_addr && a_io_bank_addr == b_io_bank_addr);
            if (f) assert (!a_ie_wen && !a_io_bank_wen && !b_ie_wen && !b_io_bank_wen);
            if (d) assert (a_rf_raddr1 == b_rf_raddr1 && a_rf_raddr2 == b_rf_raddr2);
            if (d) assert (a_rf_raddr1[5:4] == h && a_rf_raddr2[5:4] == h);
            if (x) assert (a_dm_ren == b_dm_ren && a_dm_wen == b_dm_wen && a_dm_addr == b_dm_addr);
            if (x) assert (a_dm_din == b_dm_din && a_dm_bm == b_dm_bm);
            if (x) assert (a_per_raddr == b_per_raddr && a_per_rhart == h && b_per_rhart == h);
            if (w) assert (a_per_re == b_per_re && a_per_we == b_per_we && a_per_addr == b_per_addr);
            if (w) assert (a_per_wdata == b_per_wdata && a_per_be == b_per_be && a_per_hart == h && b_per_hart == h);
            if (w) assert (a_rf_wen == b_rf_wen && a_rf_waddr == b_rf_waddr && a_rf_wdata == b_rf_wdata);
            // and no other hart writes its registers
            if (!w) assert (!(a_rf_wen && a_rf_waddr[5:4] == h) && !(b_rf_wen && b_rf_waddr[5:4] == h));
        end
    end

    // Not vacuous: h stores to I/O while another hart is halted in A and runs
    // in B, and while the debugger writes instruction memory in A only
    wire [1:0] o = h + 2'd1;
    reg wrote = 1'b0;
    always @(posedge clk) if (rst_n && a_ie_wen && !b_ie_wen && a_halted[o] && !b_halted[o]) wrote <= 1'b1;
    always @* if (rst_n) cover (wrote && w && a_per_we && a_halted[o] && !b_halted[o]);
endmodule
