// The core with I/O accesses in W against the core before (fermata_core_ref,
// bd15365, accesses in X), driven by the same free inputs. Every memory and
// register-file access and every debug handshake must match in every cycle;
// the I/O read address must match the old access's address in X, and the
// I/O access (strobes, address, data) must match one cycle later. The new
// core sees the I/O read data only in the cycle after an old read, and a
// free value at every other time, so it cannot depend on it then.
module miter #(parameter [3:0] BOOT = 4'b0000) (
    input wire         clk,
    input wire [15:0]  ie_dout, io_bank_dout,
    input wire [31:0]  rf_rdata1, rf_rdata2, dm_dout, per_rdata, per_rdata_other,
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
`define CORE(M, P, IO) \
    wire [9:0] P``ie_addr, P``io_bank_addr; wire P``ie_wen, P``io_bank_wen; \
    wire [15:0] P``ie_din, P``ie_bm, P``io_bank_din, P``io_bank_bm; \
    wire [5:0] P``rf_raddr1, P``rf_raddr2, P``rf_waddr; wire P``rf_wen; wire [31:0] P``rf_wdata; \
    wire [8:0] P``dm_addr; wire P``dm_ren, P``dm_wen; wire [31:0] P``dm_din, P``dm_bm; \
    wire [8:0] P``per_addr; wire P``per_re, P``per_we; wire [3:0] P``per_be; wire [31:0] P``per_wdata; \
    wire [1:0] P``per_hart; wire [31:0] P``cycle, P``per_rdata; \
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
        .per_addr(P``per_addr), .per_re(P``per_re), .per_we(P``per_we), .per_be(P``per_be), \
        .per_wdata(P``per_wdata), .per_hart(P``per_hart), .per_rdata(P``per_rdata), IO \
        .events(events), .cycle(P``cycle), \
        .dbg_req_halt(dbg_req_halt), .dbg_req_halt_on_reset(dbg_req_halt_on_reset), \
        .dbg_req_resume(dbg_req_resume), .dbg_halted(P``halted), .dbg_running(P``running), \
        .dbg_sys_reset_req(1'b0), .dbg_hart_reset_req(4'd0), \
        .dbg_sys_reset_done(P``srd), .dbg_hart_reset_done(P``hrd), \
        .dbg_data0_rdata(dbg_data0_rdata), .dbg_data0_wdata(P``d0wd), .dbg_data0_wen(P``d0wen), \
        .dbg_instr_data(dbg_instr_data), .dbg_instr_data_vld(dbg_instr_data_vld), \
        .dbg_instr_data_rdy(P``rdy), .dbg_instr_caught_exception(P``cex), .dbg_instr_caught_ebreak(P``ceb));

    wire [8:0] n_per_raddr; wire [1:0] n_per_rhart;
    `CORE(fermata_core, n_, .per_raddr(n_per_raddr) `COMMA .per_rhart(n_per_rhart) `COMMA)
    `CORE(fermata_core_ref, r_, )

    // The old core's I/O access one cycle ago
    reg p_re = 1'b0, p_we = 1'b0;
    reg [8:0] p_addr = 9'd0; reg [1:0] p_hart = 2'd0; reg [3:0] p_be = 4'd0; reg [31:0] p_wdata = 32'd0;
    always @(posedge clk) begin
        p_re <= rst_n && r_per_re;
        p_we <= rst_n && r_per_we;
        p_addr <= r_per_addr; p_hart <= r_per_hart; p_be <= r_per_be; p_wdata <= r_per_wdata;
    end
    assign r_per_rdata = per_rdata;
    assign n_per_rdata = p_re ? per_rdata : per_rdata_other;

    always @* if (rst_n) begin
        // F and D
        assert (n_ie_addr == r_ie_addr && n_io_bank_addr == r_io_bank_addr);
        assert (n_ie_wen == r_ie_wen && n_io_bank_wen == r_io_bank_wen);
        if (r_ie_wen) assert (n_ie_din == r_ie_din && n_ie_bm == r_ie_bm);
        if (r_io_bank_wen) assert (n_io_bank_din == r_io_bank_din && n_io_bank_bm == r_io_bank_bm);
        assert (n_rdy == r_rdy);
        assert (n_rf_raddr1 == r_rf_raddr1 && n_rf_raddr2 == r_rf_raddr2);
        // X
        assert (n_dm_ren == r_dm_ren && n_dm_wen == r_dm_wen);
        if (r_dm_ren || r_dm_wen) assert (n_dm_addr == r_dm_addr);
        if (r_dm_wen) assert (n_dm_din == r_dm_din && n_dm_bm == r_dm_bm);
        if (r_per_re) assert (n_per_raddr == r_per_addr && n_per_rhart == r_per_hart);
        // W
        assert (n_per_re == p_re && n_per_we == p_we);
        if (p_re || p_we) assert (n_per_addr == p_addr && n_per_hart == p_hart);
        if (p_we) assert (n_per_wdata == p_wdata && n_per_be == p_be);
        assert (n_rf_wen == r_rf_wen);
        if (r_rf_wen) assert (n_rf_waddr == r_rf_waddr && n_rf_wdata == r_rf_wdata);
        assert (n_cycle == r_cycle && n_srd == r_srd && n_hrd == r_hrd);
        // Debug handshakes
        assert (n_cex == r_cex && n_ceb == r_ceb && n_d0wen == r_d0wen);
        if (r_d0wen != 4'd0) assert (n_d0wd[31:0] == r_d0wd[31:0]);
    end
endmodule
