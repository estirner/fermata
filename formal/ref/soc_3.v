// Fermata without its pads: the core, its five SRAM macros, Hazard3's debug
// module and JTAG transport, and the I/O block.
`default_nettype none

module fermata_soc #(
    parameter [3:0]  BOOT_HALTED = 4'b1111,
    parameter [31:0] IDCODE = 32'h1fe4_a001
) (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        tck,
    input  wire        tms,
    input  wire        tdi,
    output wire        tdo,
    output wire [7:0]  gpio_out
);
    // ------------------------------------------------------------------
    // Core

    wire [9:0]  ie_addr, io_bank_addr;
    wire        ie_wen, io_bank_wen;
    wire [15:0] ie_din, ie_bm, ie_dout, io_bank_din, io_bank_bm, io_bank_dout;
    wire [5:0]  rf_raddr1, rf_raddr2, rf_waddr;
    wire [31:0] rf_rdata1, rf_rdata2, rf_wdata;
    wire        rf_wen;
    wire [8:0]  dm_addr;
    wire        dm_ren, dm_wen;
    wire [31:0] dm_din, dm_bm, dm_dout;
    wire [8:0]  per_raddr, per_addr;
    wire        per_re, per_we;
    wire [3:0]  per_be;
    wire [31:0] per_wdata, per_rdata;
    wire [1:0]  per_rhart, per_hart;
    wire [31:0] cycle;

    wire [3:0]   req_halt, req_halt_on_reset, req_resume, halted, running;
    wire         sys_reset_req, sys_reset_done;
    wire [3:0]   hart_reset_req, hart_reset_done;
    wire [127:0] data0_rdata, data0_wdata;
    wire [3:0]   data0_wen;
    wire [127:0] instr_data;     // the same word for every hart
    wire [3:0]   instr_vld, instr_rdy, instr_exc, instr_ebreak;

    fermata_core #(.BOOT_HALTED(BOOT_HALTED)) core (
        .clk(clk), .rst_n(rst_n),
        .ie_addr(ie_addr), .ie_wen(ie_wen), .ie_din(ie_din), .ie_bm(ie_bm), .ie_dout(ie_dout),
        .io_bank_addr(io_bank_addr), .io_bank_wen(io_bank_wen), .io_bank_din(io_bank_din),
        .io_bank_bm(io_bank_bm), .io_bank_dout(io_bank_dout),
        .rf_raddr1(rf_raddr1), .rf_raddr2(rf_raddr2), .rf_rdata1(rf_rdata1), .rf_rdata2(rf_rdata2),
        .rf_wen(rf_wen), .rf_waddr(rf_waddr), .rf_wdata(rf_wdata),
        .dm_addr(dm_addr), .dm_ren(dm_ren), .dm_wen(dm_wen), .dm_din(dm_din), .dm_bm(dm_bm), .dm_dout(dm_dout),
        .per_raddr(per_raddr), .per_rhart(per_rhart), .per_addr(per_addr), .per_hart(per_hart),
        .per_re(per_re), .per_we(per_we), .per_be(per_be), .per_wdata(per_wdata), .per_rdata(per_rdata),
        .events(16'd0), .cycle(cycle),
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
        .tck(tck), .trst_n(rst_n), .tms(tms), .tdi(tdi), .tdo(tdo), .dmihardreset_req(),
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
    // I/O

    fermata_io io (
        .clk(clk), .rst_n(rst_n), .raddr(per_raddr), .addr(per_addr), .re(per_re), .we(per_we),
        .be(per_be), .wdata(per_wdata), .rdata(per_rdata), .gpio_out(gpio_out)
    );
endmodule

// The I/O block, for now one register: 0xffff_f800 drives gpio_out.
// The core's bus (fermata_core.v): raddr in X, whose data is registered for
// W with no side effects, and the decided access (addr, re, we, be, wdata)
// in W. A W write and an X read of one register in the same cycle read the
// written value, since the write belongs to the older instruction.
module fermata_io (
    input  wire        clk,
    input  wire        rst_n,
    input  wire [8:0]  raddr,
    input  wire [8:0]  addr,
    input  wire        re,          // no read here has a side effect
    input  wire        we,
    input  wire [3:0]  be,
    input  wire [31:0] wdata,
    output wire [31:0] rdata,
    output wire [7:0]  gpio_out
);
    reg [7:0]  gpio;
    reg [31:0] q;
    wire       gpio_we = we && addr == 9'd0 && be[0];
    wire [7:0] gpio_next = gpio_we ? wdata[7:0] : gpio;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            gpio <= 8'd0;
            q <= 32'd0;
        end else begin
            gpio <= gpio_next;
            q <= raddr == 9'd0 ? {24'd0, gpio_next} : 32'd0;
        end
    assign rdata = q;
    assign gpio_out = gpio;
    wire _unused = &{1'b0, re, be[3:1], wdata[31:8]};
endmodule

`default_nettype wire
