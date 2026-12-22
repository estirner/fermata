// Fermata without its pads: the core, its five SRAM macros, Hazard3's debug
// module and JTAG transport, and the I/O block (pins, two lanes).
`default_nettype none

module fermata_soc #(
    parameter [3:0]  BOOT_HALTED = 4'b1111,
    parameter [31:0] IDCODE = 32'h1fe4_a001
) (
    input  wire        clk,
    input  wire        rst_n_in,       // asynchronous: a pad
    input  wire        tck,
    input  wire        tms,
    input  wire        tdi,
    output wire        tdo,
    input  wire [7:0]  ui_in,
    input  wire [7:0]  uio_in,
    output wire [6:0]  uo_out,
    output wire [7:0]  uio_out,
    output wire [7:0]  uio_oe
);
    // ------------------------------------------------------------------
    // Reset: asserted at once, released on a clock edge of each domain, so that
    // no two flops of a domain can leave reset in different clocks

    wire rst_n, trst_n;
    hazard3_reset_sync rst_clk (.clk(clk), .rst_n_in(rst_n_in), .rst_n_out(rst_n));
    hazard3_reset_sync rst_tck (.clk(tck), .rst_n_in(rst_n_in), .rst_n_out(trst_n));

    // ------------------------------------------------------------------
    // Core

    // The SRAMs' byte-address widths: the chip's 4 KB and 2 KB, or 64 KB each
    // for the architecture tests in simulation (FERMATA_ARCH_MEM, sim/run.py arch)
`ifdef FERMATA_ARCH_MEM
    localparam integer IAW = 16, DAW = 16;
`else
    localparam integer IAW = 12, DAW = 11;
`endif
    wire [IAW-3:0] ie_addr, io_bank_addr;
    wire        ie_wen, io_bank_wen;
    wire [15:0] ie_din, ie_bm, ie_dout, io_bank_din, io_bank_bm, io_bank_dout;
    wire [5:0]  rf_raddr1, rf_raddr2, rf_waddr;
    wire [31:0] rf_rdata1, rf_rdata2, rf_wdata;
    wire        rf_wen;
    wire [DAW-3:0] dm_addr;
    wire        dm_ren, dm_wen;
    wire [31:0] dm_din, dm_bm, dm_dout;
    wire [8:0]  per_raddr, per_addr;
    wire        per_re, per_we;
    wire [3:0]  per_be;
    wire [31:0] per_wdata, per_rdata;
    wire [1:0]  per_rhart, per_hart;
    wire [31:0] cycle;
    wire [3:0]  res_safe;
    wire [7:0]  ext_trig;
    wire [15:0] events;

    wire [3:0]   req_halt, req_halt_on_reset, req_resume, halted, running;
    wire         sys_reset_req, sys_reset_done;
    wire [3:0]   hart_reset_req, hart_reset_done;
    wire [127:0] data0_rdata, data0_wdata;
    wire [3:0]   data0_wen;
    wire [127:0] instr_data;     // the same word for every hart
    wire [3:0]   instr_vld, instr_rdy, instr_exc, instr_ebreak;

    fermata_core #(.BOOT_HALTED(BOOT_HALTED), .IAW(IAW), .DAW(DAW)) core (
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
        .dbg_req_halt(req_halt), .dbg_req_halt_on_reset(req_halt_on_reset), .dbg_req_resume(req_resume),
        .dbg_halted(halted), .dbg_running(running),
        .dbg_sys_reset_req(sys_reset_req), .dbg_hart_reset_req(hart_reset_req),
        .dbg_sys_reset_done(sys_reset_done), .dbg_hart_reset_done(hart_reset_done),
        .dbg_data0_rdata(data0_rdata), .dbg_data0_wdata(data0_wdata), .dbg_data0_wen(data0_wen),
        .dbg_instr_data(instr_data[31:0]), .dbg_instr_data_vld(instr_vld), .dbg_instr_data_rdy(instr_rdy),
        .dbg_instr_caught_exception(instr_exc), .dbg_instr_caught_ebreak(instr_ebreak)
    );

    // ------------------------------------------------------------------
    // Memories. A_DLY must be tied high; the BIST ports are unused.

`ifdef FERMATA_ARCH_MEM
    // IHP's behavioural SRAM core, as inside the macros, at 64 KB
    SRAM_1P_behavioral_bm_bist #(.P_DATA_WIDTH(16), .P_ADDR_WIDTH(IAW - 2)) imem_even (
        .A_CLK(clk), .A_MEN(1'b1), .A_WEN(ie_wen), .A_REN(1'b1), .A_ADDR(ie_addr), .A_DIN(ie_din),
        .A_DLY(1'b1), .A_DOUT(ie_dout), .A_BM(ie_bm),
        .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0), .A_BIST_REN(1'b0),
        .A_BIST_ADDR({(IAW - 2){1'b0}}), .A_BIST_DIN(16'd0), .A_BIST_BM(16'd0)
    );
    SRAM_1P_behavioral_bm_bist #(.P_DATA_WIDTH(16), .P_ADDR_WIDTH(IAW - 2)) imem_odd (
        .A_CLK(clk), .A_MEN(1'b1), .A_WEN(io_bank_wen), .A_REN(1'b1), .A_ADDR(io_bank_addr),
        .A_DIN(io_bank_din), .A_DLY(1'b1), .A_DOUT(io_bank_dout), .A_BM(io_bank_bm),
        .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0), .A_BIST_REN(1'b0),
        .A_BIST_ADDR({(IAW - 2){1'b0}}), .A_BIST_DIN(16'd0), .A_BIST_BM(16'd0)
    );
    SRAM_1P_behavioral_bm_bist #(.P_DATA_WIDTH(32), .P_ADDR_WIDTH(DAW - 2)) dmem (
        .A_CLK(clk), .A_MEN(1'b1), .A_WEN(dm_wen), .A_REN(dm_ren), .A_ADDR(dm_addr), .A_DIN(dm_din),
        .A_DLY(1'b1), .A_DOUT(dm_dout), .A_BM(dm_bm),
        .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0), .A_BIST_REN(1'b0),
        .A_BIST_ADDR({(DAW - 2){1'b0}}), .A_BIST_DIN(32'd0), .A_BIST_BM(32'd0)
    );
`else
    RM_IHPSG13_1P_1024x16_c2_bm_bist imem_even (
        .A_CLK(clk), .A_MEN(1'b1), .A_WEN(ie_wen), .A_REN(1'b1), .A_ADDR(ie_addr), .A_DIN(ie_din),
        .A_DLY(1'b1), .A_DOUT(ie_dout), .A_BM(ie_bm),
        .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0), .A_BIST_REN(1'b0),
        .A_BIST_ADDR(10'd0), .A_BIST_DIN(16'd0), .A_BIST_BM(16'd0)
    );
    RM_IHPSG13_1P_1024x16_c2_bm_bist imem_odd (
        .A_CLK(clk), .A_MEN(1'b1), .A_WEN(io_bank_wen), .A_REN(1'b1), .A_ADDR(io_bank_addr),
        .A_DIN(io_bank_din), .A_DLY(1'b1), .A_DOUT(io_bank_dout), .A_BM(io_bank_bm),
        .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0), .A_BIST_REN(1'b0),
        .A_BIST_ADDR(10'd0), .A_BIST_DIN(16'd0), .A_BIST_BM(16'd0)
    );
    RM_IHPSG13_1P_512x32_c2_bm_bist dmem (
        .A_CLK(clk), .A_MEN(1'b1), .A_WEN(dm_wen), .A_REN(dm_ren), .A_ADDR(dm_addr), .A_DIN(dm_din),
        .A_DLY(1'b1), .A_DOUT(dm_dout), .A_BM(dm_bm),
        .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0), .A_BIST_REN(1'b0),
        .A_BIST_ADDR(9'd0), .A_BIST_DIN(32'd0), .A_BIST_BM(32'd0)
    );
`endif
    // Register file: port A writes both copies, port B reads one operand each
    RM_IHPSG13_2P_64x32_c2 regs1 (
        .A_CLK(clk), .A_MEN(1'b1), .A_WEN(rf_wen), .A_REN(1'b0), .A_ADDR(rf_waddr), .A_DIN(rf_wdata),
        .A_DLY(1'b1), .A_DOUT(),
        .B_CLK(clk), .B_MEN(1'b1), .B_WEN(1'b0), .B_REN(1'b1), .B_ADDR(rf_raddr1), .B_DIN(32'd0),
        .B_DLY(1'b1), .B_DOUT(rf_rdata1)
    );
    RM_IHPSG13_2P_64x32_c2 regs2 (
        .A_CLK(clk), .A_MEN(1'b1), .A_WEN(rf_wen), .A_REN(1'b0), .A_ADDR(rf_waddr), .A_DIN(rf_wdata),
        .A_DLY(1'b1), .A_DOUT(),
        .B_CLK(clk), .B_MEN(1'b1), .B_WEN(1'b0), .B_REN(1'b1), .B_ADDR(rf_raddr2), .B_DIN(32'd0),
        .B_DLY(1'b1), .B_DOUT(rf_rdata2)
    );

    // ------------------------------------------------------------------
    // Debug: JTAG transport (clocked by TCK) and the debug module

    wire        dmi_psel, dmi_penable, dmi_pwrite, dmi_pready, dmi_pslverr;
    wire [8:0]  dmi_paddr;
    wire [31:0] dmi_pwdata, dmi_prdata;

    hazard3_jtag_dtm #(.IDCODE(IDCODE)) dtm (
        .tck(tck), .trst_n(trst_n), .tms(tms), .tdi(tdi), .tdo(tdo), .dmihardreset_req(),
        .clk_dmi(clk), .rst_n_dmi(rst_n),
        .dmi_psel(dmi_psel), .dmi_penable(dmi_penable), .dmi_pwrite(dmi_pwrite), .dmi_paddr(dmi_paddr),
        .dmi_pwdata(dmi_pwdata), .dmi_prdata(dmi_prdata), .dmi_pready(dmi_pready), .dmi_pslverr(dmi_pslverr)
    );

    hazard3_dm #(.N_HARTS(4), .HAVE_SBA(0)) dm (
        .clk(clk), .rst_n(rst_n),
        .dmi_psel(dmi_psel), .dmi_penable(dmi_penable), .dmi_pwrite(dmi_pwrite), .dmi_paddr(dmi_paddr),
        .dmi_pwdata(dmi_pwdata), .dmi_prdata(dmi_prdata), .dmi_pready(dmi_pready), .dmi_pslverr(dmi_pslverr),
        .sys_reset_req(sys_reset_req), .sys_reset_done(sys_reset_done),
        .hart_reset_req(hart_reset_req), .hart_reset_done(hart_reset_done),
        .hart_req_halt(req_halt), .hart_req_halt_on_reset(req_halt_on_reset), .hart_req_resume(req_resume),
        .hart_halted(halted), .hart_running(running),
        .hart_data0_rdata(data0_rdata), .hart_data0_wdata(data0_wdata), .hart_data0_wen(data0_wen),
        .hart_instr_data(instr_data), .hart_instr_data_vld(instr_vld), .hart_instr_data_rdy(instr_rdy),
        .hart_instr_caught_exception(instr_exc), .hart_instr_caught_ebreak(instr_ebreak),
        .sbus_addr(), .sbus_write(), .sbus_size(), .sbus_vld(), .sbus_rdy(1'b0), .sbus_err(1'b0),
        .sbus_wdata(), .sbus_rdata(32'd0)
    );

    // ------------------------------------------------------------------
    // I/O: pins and ownership, lane 0 (USB), lane 1 (10BASE-T)

    fermata_io io (
        .clk(clk), .rst_n(rst_n), .cycle(cycle[15:0]),
        .raddr(per_raddr), .rhart(per_rhart), .addr(per_addr), .hart(per_hart), .re(per_re), .we(per_we),
        .be(per_be), .wdata(per_wdata), .rdata(per_rdata),
        .ui_in(ui_in), .uio_in(uio_in), .uo_out(uo_out), .uio_out(uio_out), .uio_oe(uio_oe),
        .halted(halted), .res_safe(res_safe), .ext_trig(ext_trig), .events(events)
    );
endmodule

`default_nettype wire
