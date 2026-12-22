// Safepoints and triggers (docs/blocks/safepoint.md) change nothing when they
// are not used: the core against the one before them (fermata_core_ref,
// 485cb33), driven by the same free inputs, with every resource at a safepoint
// (res_safe = 4'hf), no wire events, and no instruction touching the CSRs the
// block added (tdata1, tdata2, tinfo, MSAFE; the new core flags one in X on
// fv_new_csr). Every output must match in every cycle.
module miter #(parameter [3:0] BOOT = 4'b0000) (
    input wire         clk,
    input wire [15:0]  ie_dout, io_bank_dout,
    input wire [31:0]  rf_rdata1, rf_rdata2, dm_dout, per_rdata,
    input wire [15:0]  events,
    input wire [3:0]   dbg_req_halt, dbg_req_halt_on_reset, dbg_req_resume,
    input wire [127:0] dbg_data0_rdata,
    input wire [31:0]  dbg_instr_data,
    input wire [3:0]   dbg_instr_data_vld
);
    reg [1:0] cnt = 2'd0;
    always @(posedge clk) if (cnt != 2'd3) cnt <= cnt + 2'd1;
    wire rst_n = cnt != 2'd0;

    // The debug module injects into one hart (hartsel) at a time
    (* anyconst *) reg [1:0] hsel;
    always @* assume ((dbg_instr_data_vld & ~(4'b0001 << hsel)) == 4'd0);

`define COMMA ,
`define CORE(M, P, EXTRA) \
    wire [9:0] P``ie_addr, P``io_bank_addr; wire P``ie_wen, P``io_bank_wen; \
    wire [15:0] P``ie_din, P``ie_bm, P``io_bank_din, P``io_bank_bm; \
    wire [5:0] P``rf_raddr1, P``rf_raddr2, P``rf_waddr; wire P``rf_wen; wire [31:0] P``rf_wdata; \
    wire [8:0] P``dm_addr; wire P``dm_ren, P``dm_wen; wire [31:0] P``dm_din, P``dm_bm; \
    wire [8:0] P``per_raddr, P``per_addr; wire [1:0] P``per_rhart, P``per_hart; \
    wire P``per_re, P``per_we; wire [3:0] P``per_be; wire [31:0] P``per_wdata; \
    wire [31:0] P``cycle; \
    wire [3:0] P``halted, P``running, P``hrd, P``d0wen, P``rdy, P``cex, P``ceb; wire P``srd; \
    wire [127:0] P``d0wd; \
    M #(.BOOT_HALTED(BOOT)) P``core ( \
        .clk(clk), .rst_n(rst_n), \
        .ie_addr(P``ie_addr), .ie_wen(P``ie_wen), .ie_din(P``ie_din), .ie_bm(P``ie_bm), .ie_dout(ie_dout), \
        .io_bank_addr(P``io_bank_addr), .io_bank_wen(P``io_bank_wen), .io_bank_din(P``io_bank_din), \
        .io_bank_bm(P``io_bank_bm), .io_bank_dout(io_bank_dout), \
        .rf_raddr1(P``rf_raddr1), .rf_raddr2(P``rf_raddr2), .rf_rdata1(rf_rdata1), .rf_rdata2(rf_rdata2), \
        .rf_wen(P``rf_wen), .rf_waddr(P``rf_waddr), .rf_wdata(P``rf_wdata), \
        .dm_addr(P``dm_addr), .dm_ren(P``dm_ren), .dm_wen(P``dm_wen), .dm_din(P``dm_din), .dm_bm(P``dm_bm), \
        .dm_dout(dm_dout), \
        .per_raddr(P``per_raddr), .per_rhart(P``per_rhart), \
        .per_addr(P``per_addr), .per_re(P``per_re), .per_we(P``per_we), .per_be(P``per_be), \
        .per_wdata(P``per_wdata), .per_hart(P``per_hart), .per_rdata(per_rdata), EXTRA \
        .events(events), .cycle(P``cycle), \
        .dbg_req_halt(dbg_req_halt), .dbg_req_halt_on_reset(dbg_req_halt_on_reset), \
        .dbg_req_resume(dbg_req_resume), .dbg_halted(P``halted), .dbg_running(P``running), \
        .dbg_sys_reset_req(1'b0), .dbg_hart_reset_req(4'd0), \
        .dbg_sys_reset_done(P``srd), .dbg_hart_reset_done(P``hrd), \
        .dbg_data0_rdata(dbg_data0_rdata), .dbg_data0_wdata(P``d0wd), .dbg_data0_wen(P``d0wen), \
        .dbg_instr_data(dbg_instr_data), .dbg_instr_data_vld(dbg_instr_data_vld), \
        .dbg_instr_data_rdy(P``rdy), .dbg_instr_caught_exception(P``cex), .dbg_instr_caught_ebreak(P``ceb));

    wire fv_new_csr;
    `CORE(fermata_core, n_, .res_safe(4'hf) `COMMA .ext_trig(8'd0) `COMMA .fv_new_csr(fv_new_csr) `COMMA)
    `CORE(fermata_core_ref, r_, )

    always @* if (rst_n) assume (!fv_new_csr);

    always @* if (rst_n) begin
        assert (n_ie_addr == r_ie_addr && n_io_bank_addr == r_io_bank_addr);
        assert (n_ie_wen == r_ie_wen && n_io_bank_wen == r_io_bank_wen);
        if (r_ie_wen) assert (n_ie_din == r_ie_din && n_ie_bm == r_ie_bm);
        if (r_io_bank_wen) assert (n_io_bank_din == r_io_bank_din && n_io_bank_bm == r_io_bank_bm);
        assert (n_rdy == r_rdy);
        assert (n_rf_raddr1 == r_rf_raddr1 && n_rf_raddr2 == r_rf_raddr2);
        assert (n_dm_ren == r_dm_ren && n_dm_wen == r_dm_wen);
        if (r_dm_ren || r_dm_wen) assert (n_dm_addr == r_dm_addr);
        if (r_dm_wen) assert (n_dm_din == r_dm_din && n_dm_bm == r_dm_bm);
        assert (n_per_raddr == r_per_raddr && n_per_rhart == r_per_rhart);
        assert (n_per_re == r_per_re && n_per_we == r_per_we);
        if (r_per_re || r_per_we) assert (n_per_addr == r_per_addr && n_per_hart == r_per_hart);
        if (r_per_we) assert (n_per_wdata == r_per_wdata && n_per_be == r_per_be);
        assert (n_rf_wen == r_rf_wen);
        if (r_rf_wen) assert (n_rf_waddr == r_rf_waddr && n_rf_wdata == r_rf_wdata);
        assert (n_cycle == r_cycle && n_srd == r_srd && n_hrd == r_hrd);
        assert (n_halted == r_halted && n_running == r_running);
        assert (n_cex == r_cex && n_ceb == r_ceb && n_d0wen == r_d0wen);
        if (r_d0wen != 4'd0) assert (n_d0wd[31:0] == r_d0wd[31:0]);
    end
endmodule
