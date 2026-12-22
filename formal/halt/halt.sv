// Proof 1, the core's part (docs/verification.md section 5): once a hart has
// a halt pending and its bound has expired, it is halted within 8 clocks,
// whatever it runs (firmware mode without pe.safe, a held pe.wait, any
// instruction stream) and whatever its resources say (res_safe free), unless
// the request goes away. Free inputs throughout; the debug module injects
// only into halted harts and resets no hart. Unbounded (abc pdr).
module halt (
    input wire         clk,
    input wire [15:0]  ie_dout, io_bank_dout,
    input wire [31:0]  rf_rdata1, rf_rdata2, dm_dout, per_rdata,
    input wire [15:0]  events,
    input wire [3:0]   dbg_req_halt, dbg_req_halt_on_reset, dbg_req_resume,
    input wire [127:0] dbg_data0_rdata,
    input wire [31:0]  dbg_instr_data,
    input wire [3:0]   dbg_instr_data_vld,
    input wire [3:0]   res_safe,
    input wire [7:0]   ext_trig
);
    reg [1:0] cnt = 2'd0;
    always @(posedge clk) if (cnt != 2'd3) cnt <= cnt + 2'd1;
    wire rst_n = cnt != 2'd0;

    wire [9:0] ie_addr, io_bank_addr; wire ie_wen, io_bank_wen;
    wire [15:0] ie_din, ie_bm, io_bank_din, io_bank_bm;
    wire [5:0] rf_raddr1, rf_raddr2, rf_waddr; wire rf_wen; wire [31:0] rf_wdata;
    wire [8:0] dm_addr; wire dm_ren, dm_wen; wire [31:0] dm_din, dm_bm;
    wire [8:0] per_raddr, per_addr; wire [1:0] per_rhart, per_hart;
    wire per_re, per_we; wire [3:0] per_be; wire [31:0] per_wdata, cycle;
    wire [3:0] halted, running, hrd, d0wen, rdy, cex, ceb; wire srd; wire [127:0] d0wd;
    wire fv_new_csr; wire [3:0] pend, bexp;

    fermata_core #(.BOOT_HALTED(4'b0000)) core (
        .clk(clk), .rst_n(rst_n),
        .ie_addr(ie_addr), .ie_wen(ie_wen), .ie_din(ie_din), .ie_bm(ie_bm), .ie_dout(ie_dout),
        .io_bank_addr(io_bank_addr), .io_bank_wen(io_bank_wen), .io_bank_din(io_bank_din),
        .io_bank_bm(io_bank_bm), .io_bank_dout(io_bank_dout),
        .rf_raddr1(rf_raddr1), .rf_raddr2(rf_raddr2), .rf_rdata1(rf_rdata1), .rf_rdata2(rf_rdata2),
        .rf_wen(rf_wen), .rf_waddr(rf_waddr), .rf_wdata(rf_wdata),
        .dm_addr(dm_addr), .dm_ren(dm_ren), .dm_wen(dm_wen), .dm_din(dm_din), .dm_bm(dm_bm), .dm_dout(dm_dout),
        .per_raddr(per_raddr), .per_rhart(per_rhart), .per_addr(per_addr), .per_hart(per_hart),
        .per_re(per_re), .per_we(per_we), .per_be(per_be), .per_wdata(per_wdata), .per_rdata(per_rdata),
        .events(events), .cycle(cycle), .res_safe(res_safe), .ext_trig(ext_trig),
        .dbg_req_halt(dbg_req_halt), .dbg_req_halt_on_reset(dbg_req_halt_on_reset), .dbg_req_resume(dbg_req_resume),
        .dbg_halted(halted), .dbg_running(running),
        .dbg_sys_reset_req(1'b0), .dbg_hart_reset_req(4'd0), .dbg_sys_reset_done(srd), .dbg_hart_reset_done(hrd),
        .dbg_data0_rdata(dbg_data0_rdata), .dbg_data0_wdata(d0wd), .dbg_data0_wen(d0wen),
        .dbg_instr_data(dbg_instr_data), .dbg_instr_data_vld(dbg_instr_data_vld),
        .dbg_instr_data_rdy(rdy), .dbg_instr_caught_exception(cex), .dbg_instr_caught_ebreak(ceb),
        .fv_new_csr(fv_new_csr), .fv_pend(pend), .fv_bexp(bexp));

    // The debug module injects only into halted harts, one at a time
    (* anyconst *) reg [1:0] hsel;
    always @* assume ((dbg_instr_data_vld & ~(4'b0001 << hsel)) == 4'd0);
    always @* if (rst_n) assume ((dbg_instr_data_vld & ~halted) == 4'd0);

    // One hart, any of the four: how long has it been pending, expired and running?
    (* anyconst *) reg [1:0] h;
    reg [3:0] k = 4'd0;
    always @(posedge clk)
        if (!rst_n || !(pend[h] && bexp[h] && !halted[h])) k <= 4'd0;
        else if (k != 4'd15) k <= k + 4'd1;
    always @* if (rst_n) assert (k <= 4'd8);
    always @* if (rst_n) cover (k == 4'd3);       // the condition is reachable: the proof is not vacuous
endmodule
