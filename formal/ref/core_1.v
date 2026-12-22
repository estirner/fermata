// Fermata's core: four RV32EC harts in one pipeline, with RISC-V debug mode.
//
// Hart h fetches in every cycle where cycle % 4 == h. Its instruction spends
// one cycle in each of F, D, X and W and is done before the same hart fetches
// again, so the pipeline has no forwarding, no stalls and no branch
// prediction, and every instruction takes exactly four cycles.
//
//   F  the hart's PC (or the debug buffer's address) goes to the two
//      instruction SRAM banks, which hold even and odd halfwords
//   D  the SRAMs answer; the halfwords are put in order, a compressed
//      instruction is expanded, and the register numbers go to the two
//      register-file SRAMs (one per read port, written together)
//   X  operands arrive; ALU, branches, CSRs, the data SRAM and I/O addresses;
//      all of the hart's architectural decisions are made here
//   W  load data arrives; the register file is written
//
// Debug mode follows the RISC-V debug specification 0.13.2 as Hazard3's
// debug module drives it (hazard3_dm.v): per-hart halt and resume requests,
// and instructions injected one at a time into the halted hart's own fetch
// slot. A halted hart may load and store the instruction SRAM: the access
// waits in a one-entry buffer and runs in the hart's next fetch slot, which
// it does not need while halted. Every fault (illegal instruction, bad
// address, misaligned access, ecall) halts the hart with dcsr.cause = 7 and
// extcause 0, which OpenOCD reports as a critical error: the debugger is the
// trap handler, and a crashed hart parks its pins.
//
// Memory map
//   0x0000_0000 - 0x0000_07ff  data SRAM, 2 KB (reachable from x0)
//   0x0001_0000 - 0x0001_0fff  instruction SRAM, 4 KB; reset PC 0x0001_0000
//   0xffff_f800 - 0xffff_ffff  I/O, 2 KB (reachable from x0)
//
// Custom instructions (opcode custom-0, 0001011)
//   pe.wait rd, rs1, rs2   funct3 0: hold until (events & rs1) != 0, or,
//                          unless rs2 is x0, until cycle - rs2 >= 0 (signed);
//                          rd = events & rs1 (0 when the deadline fired)
//   pe.crc  rd, rs1, rs2   funct3 1: rd = n steps of the CRC with state rs1
//                          and polynomial rs2; n = 1, 2, 4, 8 by funct7[1:0],
//                          funct7[4] = 1 shifts MSB first
//   pe.safe                funct3 2: a safepoint poll
// A held pe.wait is fetched again in the hart's next slot.
`default_nettype none

module fermata_core #(
    parameter [3:0] BOOT_HALTED = 4'b1111    // harts that leave power-on reset halted
) (
    input  wire        clk,
    input  wire        rst_n,

    // Instruction SRAM, two 1024 x 16 banks (even and odd halfwords)
    output wire [9:0]  ie_addr,
    output wire        ie_wen,
    output wire [15:0] ie_din,
    output wire [15:0] ie_bm,
    input  wire [15:0] ie_dout,
    output wire [9:0]  io_bank_addr,
    output wire        io_bank_wen,
    output wire [15:0] io_bank_din,
    output wire [15:0] io_bank_bm,
    input  wire [15:0] io_bank_dout,

    // Register file: two 64 x 32 SRAMs, read in D, written in W
    output wire [5:0]  rf_raddr1,
    output wire [5:0]  rf_raddr2,
    input  wire [31:0] rf_rdata1,
    input  wire [31:0] rf_rdata2,
    output wire        rf_wen,
    output wire [5:0]  rf_waddr,
    output wire [31:0] rf_wdata,

    // Data SRAM, 512 x 32 with a bit mask
    output wire [8:0]  dm_addr,
    output wire        dm_ren,
    output wire        dm_wen,
    output wire [31:0] dm_din,
    output wire [31:0] dm_bm,
    input  wire [31:0] dm_dout,

    // I/O: address, strobes and data in X; read data back in W
    output wire [8:0]  per_addr,
    output wire        per_re,
    output wire        per_we,
    output wire [3:0]  per_be,
    output wire [31:0] per_wdata,
    output wire [1:0]  per_hart,
    input  wire [31:0] per_rdata,

    input  wire [15:0] events,
    output reg  [31:0] cycle,

    // Debug module (hazard3_dm), one bit or word per hart
    input  wire [3:0]  dbg_req_halt,
    input  wire [3:0]  dbg_req_halt_on_reset,
    input  wire [3:0]  dbg_req_resume,
    output wire [3:0]  dbg_halted,
    output wire [3:0]  dbg_running,
    input  wire        dbg_sys_reset_req,
    input  wire [3:0]  dbg_hart_reset_req,
    output reg         dbg_sys_reset_done,
    output reg  [3:0]  dbg_hart_reset_done,
    input  wire [127:0] dbg_data0_rdata,
    output wire [127:0] dbg_data0_wdata,
    output wire [3:0]  dbg_data0_wen,
    input  wire [31:0] dbg_instr_data,
    input  wire [3:0]  dbg_instr_data_vld,
    output wire [3:0]  dbg_instr_data_rdy,
    output wire [3:0]  dbg_instr_caught_exception,
    output wire [3:0]  dbg_instr_caught_ebreak
);
    localparam [31:0] IMEM_BASE = 32'h0001_0000;
    localparam [11:0] RESET_PC = 12'h000;

    localparam [2:0] CAUSE_EBREAK = 3'd1, CAUSE_TRIGGER = 3'd2, CAUSE_HALTREQ = 3'd3,
                     CAUSE_STEP = 3'd4, CAUSE_RESETHALT = 3'd5, CAUSE_OTHER = 3'd7;

    // ------------------------------------------------------------------
    // Per-hart state

    reg [1:0]  slot;                 // the hart in F
    reg [11:0] pc [0:3];             // byte address within the instruction SRAM
    reg [3:0]  dbg;                  // in debug mode
    reg [3:0]  stepping;             // resumed with dcsr.step: halt after one instruction
    reg [11:0] dpc [0:3];
    reg [2:0]  dcause [0:3];
    reg [3:0]  dstep;                // dcsr.step
    reg [3:0]  debreakm;             // dcsr.ebreakm
    wire [3:0] hart_rst = {4{dbg_sys_reset_req}} | dbg_hart_reset_req;

    // The debug buffer: one instruction-SRAM access by a halted hart
    reg        buf_v;
    reg [1:0]  buf_hart;
    reg        buf_we;
    reg [11:0] buf_addr;
    reg [1:0]  buf_size;
    reg        buf_uns;
    reg [3:0]  buf_rd;
    reg [31:0] buf_data;

    // ------------------------------------------------------------------
    // F: choose what the hart in this slot does

    wire f_dbg = dbg[slot];
    wire f_buf = buf_v && buf_hart == slot;
    wire f_resume = f_dbg && !f_buf && dbg_req_resume[slot] && !dbg_req_halt[slot] && !hart_rst[slot];
    wire f_inj = f_dbg && !f_buf && !f_resume && dbg_instr_data_vld[slot] && !hart_rst[slot];
    wire f_fetch = (!f_dbg || f_resume) && !hart_rst[slot];
    wire [11:0] f_pc = f_resume ? dpc[slot] : pc[slot];
    wire [11:0] f_addr = f_buf ? buf_addr : f_pc;

    assign dbg_instr_data_rdy = {3'd0, f_inj} << slot;

    // Odd halfwords at word index a[11:2]; even halfwords at the same index,
    // or the next one when the access starts on an odd halfword.
    assign io_bank_addr = f_addr[11:2];
    assign ie_addr = f_addr[11:2] + {9'd0, f_addr[1] & ~f_buf};

    wire        bw_word = buf_size == 2'd2;
    wire [15:0] bw_bm = buf_size == 2'd0 ? (buf_addr[0] ? 16'hff00 : 16'h00ff) : 16'hffff;
    assign ie_wen = f_buf && buf_we && (bw_word || !buf_addr[1]);
    assign io_bank_wen = f_buf && buf_we && (bw_word || buf_addr[1]);
    assign ie_din = buf_data[15:0];
    assign io_bank_din = bw_word ? buf_data[31:16] : buf_data[15:0];
    assign ie_bm = bw_bm;
    assign io_bank_bm = bw_bm;

    // ------------------------------------------------------------------
    // F -> D

    reg [1:0]  d_hart;
    reg        d_fetch, d_inj, d_buf, d_alt;
    reg [11:0] d_pc;
    reg [31:0] d_inj_ir;

    // D: put the halfwords in order and expand
    wire [31:0] d_raw = d_alt ? {ie_dout, io_bank_dout} : {io_bank_dout, ie_dout};
    wire [31:0] d_word = d_inj ? d_inj_ir : d_raw;
    wire [31:0] d_ir;
    wire        d_c, d_c_ill;
    fermata_rvc rvc (.in(d_word), .out(d_ir), .compressed(d_c), .illegal(d_c_ill));

    assign rf_raddr1 = {d_hart, d_ir[18:15]};
    assign rf_raddr2 = {d_hart, d_ir[23:20]};

    // ------------------------------------------------------------------
    // D -> X

    reg [1:0]  x_hart;
    reg        x_fetch, x_inj, x_buf, x_c, x_c_ill;
    reg [11:0] x_pc;
    reg [31:0] x_ir;         // the expanded instruction, or the raw SRAM word for a buffer load

    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            slot <= 2'd0;
            cycle <= 32'd0;
            d_hart <= 2'd0; d_fetch <= 1'b0; d_inj <= 1'b0; d_buf <= 1'b0; d_alt <= 1'b0;
            d_pc <= 12'd0; d_inj_ir <= 32'd0;
            x_hart <= 2'd0; x_fetch <= 1'b0; x_inj <= 1'b0; x_buf <= 1'b0; x_c <= 1'b0; x_c_ill <= 1'b0;
            x_pc <= 12'd0; x_ir <= 32'd0;
        end else begin
            slot <= slot + 2'd1;
            cycle <= cycle + 32'd1;
            d_hart <= slot;
            d_fetch <= f_fetch;
            d_inj <= f_inj;
            d_buf <= f_buf;
            d_alt <= f_addr[1] && !f_buf;
            d_pc <= f_pc;
            if (f_inj) d_inj_ir <= dbg_instr_data;
            x_hart <= d_hart;
            x_fetch <= d_fetch && !hart_rst[d_hart];
            x_inj <= d_inj;
            x_buf <= d_buf;
            x_c <= d_c && !d_inj;
            x_c_ill <= d_c_ill;
            x_pc <= d_pc;
            x_ir <= d_buf ? d_raw : d_ir;
        end

    // ------------------------------------------------------------------
    // X: decode

    wire        x_live = x_fetch || x_inj;     // an instruction (not a bubble or buffer slot)
    wire        x_hdbg = dbg[x_hart];
    wire [6:0]  op = x_ir[6:0];
    wire [2:0]  f3 = x_ir[14:12];
    wire [6:0]  f7 = x_ir[31:25];
    wire [4:0]  rd5 = x_ir[11:7], rs1_5 = x_ir[19:15], rs2_5 = x_ir[24:20];
    wire [3:0]  rd = rd5[3:0];
    wire [11:0] csr_a = x_ir[31:20];

    wire is_lui = op == 7'b0110111, is_auipc = op == 7'b0010111, is_jal = op == 7'b1101111;
    wire is_jalr = op == 7'b1100111, is_br = op == 7'b1100011, is_ld = op == 7'b0000011;
    wire is_st = op == 7'b0100011, is_opi = op == 7'b0010011, is_op = op == 7'b0110011;
    wire is_fence = op == 7'b0001111, is_sys = op == 7'b1110011, is_pe = op == 7'b0001011;
    wire is_csr = is_sys && f3 != 3'd0 && f3 != 3'd4;
    wire is_priv = is_sys && f3 == 3'd0;
    wire is_ecall = is_priv && x_ir[31:7] == 25'h0000000;
    wire is_ebreak = is_priv && x_ir[31:7] == 25'h0002000;
    wire is_wfi = is_priv && x_ir[31:7] == 25'h020a000;
    wire is_wait = is_pe && f3 == 3'd0, is_crc = is_pe && f3 == 3'd1, is_safe = is_pe && f3 == 3'd2;

    // Which register fields the format uses, for the E check
    wire uses_rd = is_lui || is_auipc || is_jal || is_jalr || is_ld || is_opi || is_op || is_csr ||
                   is_wait || is_crc;
    wire uses_rs1 = is_jalr || is_br || is_ld || is_st || is_opi || is_op || (is_csr && !f3[2]) ||
                    is_wait || is_crc;
    wire uses_rs2 = is_br || is_st || is_op || is_wait || is_crc;
    wire e_bad = (uses_rd && rd5[4]) || (uses_rs1 && rs1_5[4]) || (uses_rs2 && rs2_5[4]);

    wire sh_imm_ok = f3 == 3'd1 ? f7 == 7'd0 : f3 == 3'd5 ? (f7 == 7'd0 || f7 == 7'b0100000) : 1'b1;
    wire op_ok = f7 == 7'd0 || (f7 == 7'b0100000 && (f3 == 3'd0 || f3 == 3'd5));
    wire known = is_lui || is_auipc || is_jal || (is_jalr && f3 == 3'd0) || (is_br && f3[2:1] != 2'b01) ||
                 (is_ld && f3 != 3'd3 && f3[2:1] != 2'b11) || (is_st && f3[2] == 1'b0 && f3 != 3'd3) ||
                 (is_opi && sh_imm_ok) || (is_op && op_ok) || (is_fence && f3[2:1] == 2'b00) ||
                 is_csr || is_ecall || is_ebreak || is_wfi || is_wait || is_crc || is_safe;
    wire x_illegal = x_c_ill || !known || e_bad;

    // ------------------------------------------------------------------
    // X: operands, ALU, branches

    wire [31:0] a = rs1_5 == 5'd0 ? 32'd0 : rf_rdata1;
    wire [31:0] b = rs2_5 == 5'd0 ? 32'd0 : rf_rdata2;
    wire [31:0] imm_i = {{20{x_ir[31]}}, x_ir[31:20]};
    wire [31:0] imm_s = {{20{x_ir[31]}}, x_ir[31:25], x_ir[11:7]};
    wire [31:0] imm_b = {{19{x_ir[31]}}, x_ir[31], x_ir[7], x_ir[30:25], x_ir[11:8], 1'b0};
    wire [31:0] imm_u = {x_ir[31:12], 12'd0};
    wire [31:0] imm_j = {{11{x_ir[31]}}, x_ir[31], x_ir[19:12], x_ir[20], x_ir[30:21], 1'b0};

    wire [31:0] y = is_opi ? imm_i : b;
    wire sub = is_op && f7[5] && f3 == 3'd0;
    wire [31:0] sum = a + (sub ? ~y : y) + {31'd0, sub};
    wire lt = $signed(a) < $signed(y), ltu = a < y;
    wire [4:0] sh = y[4:0];
    wire [31:0] sra = $signed(a) >>> sh;
    reg  [31:0] alu;
    always @*
        case (f3)
            3'd0: alu = sum;
            3'd1: alu = a << sh;
            3'd2: alu = {31'd0, lt};
            3'd3: alu = {31'd0, ltu};
            3'd4: alu = a ^ y;
            3'd5: alu = f7[5] ? sra : a >> sh;
            3'd6: alu = a | y;
            default: alu = a & y;
        endcase

    reg take;
    always @*
        case (f3)
            3'd0: take = a == b;
            3'd1: take = a != b;
            3'd4: take = $signed(a) < $signed(b);
            3'd5: take = $signed(a) >= $signed(b);
            3'd6: take = a < b;
            default: take = a >= b;
        endcase

    wire [31:0] crc;
    fermata_crc crcu (.state(a), .poly(b), .nsel(f7[1:0]), .msb(f7[4]), .out(crc));
    wire [31:0] dt = cycle - b;
    wire [15:0] fired = events & a[15:0];
    wire wait_hold = is_wait && fired == 16'd0 && (rs2_5 == 5'd0 || dt[31]);

    wire [31:0] pc_full = IMEM_BASE | {20'd0, x_pc};
    wire [11:0] pc_next = x_pc + (x_c ? 12'd2 : 12'd4);
    wire [31:0] addr = a + (is_st ? imm_s : imm_i);
    wire jalr_bad = addr[31:12] != IMEM_BASE[31:12];
    wire [11:0] target = is_jal ? x_pc + imm_j[11:0] : is_jalr ? {addr[11:1], 1'b0} :
                         (is_br && take) ? x_pc + imm_b[11:0] : pc_next;

    // Loads and stores
    wire mem = is_ld || is_st;
    wire [1:0] msize = f3[1:0];
    wire misaligned = (msize == 2'd2 && addr[1:0] != 2'd0) || (msize == 2'd1 && addr[0]);
    wire a_io = addr[31];
    wire a_imem = !addr[31] && addr[16];
    wire a_dmem = !addr[31] && !addr[16];
    wire [3:0] be = msize == 2'd2 ? 4'b1111 : msize == 2'd1 ? (4'b0011 << {addr[1], 1'b0}) :
                    (4'b0001 << addr[1:0]);
    wire [31:0] st_data = msize == 2'd2 ? b : msize == 2'd1 ? {2{b[15:0]}} : {4{b[7:0]}};

    // ------------------------------------------------------------------
    // X: CSRs

    wire [31:0] data0 = dbg_data0_rdata[x_hart * 32 +: 32];
    wire [31:0] dcsr = {4'd4, 12'd0, debreakm[x_hart], 6'd0, dcause[x_hart], 3'd0, dstep[x_hart], 2'd3};
    reg  [31:0] csr_r;
    reg         csr_ok;      // exists and is readable here; writes to misa, mstatus and mcycle are ignored
    always @* begin
        csr_ok = 1'b1;
        csr_r = 32'd0;
        case (csr_a)
            12'h301: csr_r = 32'h4080_0014;                                  // misa: RV32, C, E, X
            12'h300: csr_r = 32'h0000_1800;                                  // mstatus: MPP = M
            12'hf11, 12'hf12, 12'hf13: ;                                     // mvendorid, marchid, mimpid
            12'hf14: csr_r = {30'd0, x_hart};                                // mhartid
            12'hc00, 12'hb00: csr_r = cycle;                                 // cycle, mcycle
            12'hc80, 12'hb80: ;                                              // cycleh, mcycleh: 0
            12'h7a0: ;                                                       // tselect: one slot, 0
            12'h7a1: ;                                                       // tdata1: type 0, no trigger
            12'h7b0: begin csr_r = dcsr; csr_ok = x_hdbg; end
            12'h7b1: begin csr_r = IMEM_BASE | {20'd0, dpc[x_hart]}; csr_ok = x_hdbg; end
            12'hbff: begin csr_r = data0; csr_ok = x_hdbg; end
            default: csr_ok = 1'b0;
        endcase
    end
    wire [31:0] csr_src = f3[2] ? {27'd0, rs1_5} : a;
    wire csr_wr = f3[1:0] == 2'd1 || rs1_5 != 5'd0;           // csrrw always writes; csrrs/c only with rs1 != 0
    wire [31:0] csr_w = f3[1:0] == 2'd1 ? csr_src : f3[1:0] == 2'd2 ? csr_r | csr_src : csr_r & ~csr_src;
    wire csr_bad = is_csr && (!csr_ok || (csr_wr && csr_a[11:10] == 2'b11));

    // ------------------------------------------------------------------
    // X: what happens to this instruction

    wire fault = x_illegal || csr_bad || (mem && misaligned) || (mem && a_imem && !x_hdbg) ||
                 (is_jalr && jalr_bad) || is_ecall || (is_ebreak && !x_hdbg && !debreakm[x_hart]);
    // Injected instructions may not change the PC or wait
    wire inj_bad = x_inj && (fault || is_jal || is_jalr || is_br || is_wait);
    wire exec = x_live && !(x_inj ? inj_bad || is_ebreak : fault || is_ebreak);

    // Entry to debug mode from a running hart, at this instruction
    wire run = x_fetch && !x_hdbg;
    wire enter_ebreak = run && is_ebreak && debreakm[x_hart] && !x_illegal;
    wire enter_fault = run && fault;
    wire enter_halt = run && dbg_req_halt[x_hart] && !enter_ebreak && !enter_fault;
    wire do_exec = exec && !enter_halt;                     // a halt request squashes the instruction
    wire enter_step = run && do_exec && stepping[x_hart];
    wire hold = do_exec && is_wait && wait_hold;

    assign dbg_instr_caught_ebreak = {3'd0, x_inj && is_ebreak && !x_illegal} << x_hart;
    assign dbg_instr_caught_exception = {3'd0, inj_bad} << x_hart;
    assign dbg_data0_wen = {3'd0, do_exec && x_inj && is_csr && csr_a == 12'hbff && csr_wr} << x_hart;
    assign dbg_data0_wdata = {4{csr_w}};

    // Data SRAM and I/O
    assign dm_addr = addr[10:2];
    assign dm_ren = do_exec && is_ld && a_dmem && !misaligned;
    assign dm_wen = do_exec && is_st && a_dmem && !misaligned;
    assign dm_din = st_data;
    assign dm_bm = {{8{be[3]}}, {8{be[2]}}, {8{be[1]}}, {8{be[0]}}};
    assign per_addr = addr[10:2];
    assign per_re = do_exec && is_ld && a_io && !misaligned;
    assign per_we = do_exec && is_st && a_io && !misaligned;
    assign per_be = be;
    assign per_wdata = st_data;
    assign per_hart = x_hart;

    wire buf_post = do_exec && x_inj && mem && a_imem;

    wire [31:0] xres = is_lui ? imm_u : is_auipc ? pc_full + imm_u :
                       (is_jal || is_jalr) ? IMEM_BASE | {20'd0, pc_next} :
                       is_csr ? csr_r : is_wait ? {16'd0, fired} : is_crc ? crc : alu;
    wire x_wb = do_exec && !hold && rd != 4'd0 && (is_lui || is_auipc || is_jal || is_jalr || is_opi ||
                is_op || is_csr || is_wait || is_crc || (is_ld && !(a_imem && x_inj)));

    // ------------------------------------------------------------------
    // Per-hart state updates (X)

    integer h;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            for (h = 0; h < 4; h = h + 1) begin
                pc[h] <= RESET_PC;
                dpc[h] <= RESET_PC;
                dcause[h] <= CAUSE_RESETHALT;
            end
            dbg <= BOOT_HALTED;
            stepping <= 4'd0;
            dstep <= 4'd0;
            debreakm <= 4'd0;
            buf_v <= 1'b0; buf_hart <= 2'd0; buf_we <= 1'b0; buf_addr <= 12'd0; buf_size <= 2'd0;
            buf_uns <= 1'b0; buf_rd <= 4'd0; buf_data <= 32'd0;
            dbg_sys_reset_done <= 1'b0;
            dbg_hart_reset_done <= 4'd0;
        end else begin
            dbg_sys_reset_done <= !dbg_sys_reset_req;
            dbg_hart_reset_done <= ~hart_rst;

            // Resume in F: the fetch already uses dpc
            if (f_resume) begin
                dbg[slot] <= 1'b0;
                stepping[slot] <= dstep[slot];
                pc[slot] <= dpc[slot];
            end

            // X
            if (run) begin
                if (enter_ebreak || enter_fault || enter_halt) begin
                    dbg[x_hart] <= 1'b1;
                    dpc[x_hart] <= x_pc;
                    dcause[x_hart] <= enter_ebreak ? CAUSE_EBREAK : enter_fault ? CAUSE_OTHER : CAUSE_HALTREQ;
                    stepping[x_hart] <= 1'b0;
                end else if (do_exec) begin
                    pc[x_hart] <= hold ? x_pc : target;
                    if (enter_step) begin
                        dbg[x_hart] <= 1'b1;
                        dpc[x_hart] <= hold ? x_pc : target;
                        dcause[x_hart] <= CAUSE_STEP;
                        stepping[x_hart] <= 1'b0;
                    end
                end
            end

            // CSR writes from injected instructions
            if (do_exec && x_inj && is_csr && csr_wr) begin
                if (csr_a == 12'h7b0) begin
                    dstep[x_hart] <= csr_w[2];
                    debreakm[x_hart] <= csr_w[15];
                end
                if (csr_a == 12'h7b1)
                    dpc[x_hart] <= {csr_w[11:1], 1'b0};
            end

            // The debug buffer: posted in X, run in the hart's next F slot, retired in its X
            if (buf_post) begin
                buf_v <= 1'b1;
                buf_hart <= x_hart;
                buf_we <= is_st;
                buf_addr <= addr[11:0];
                buf_size <= msize;
                buf_uns <= f3[2];
                buf_rd <= rd;
                buf_data <= st_data;
            end else if (x_buf)
                buf_v <= 1'b0;

            // Reset of single harts or of the whole system, from the debugger
            for (h = 0; h < 4; h = h + 1)
                if (hart_rst[h]) begin
                    pc[h] <= RESET_PC;
                    dpc[h] <= RESET_PC;
                    dbg[h] <= dbg_req_halt_on_reset[h];
                    dcause[h] <= CAUSE_RESETHALT;
                    stepping[h] <= 1'b0;
                    dstep[h] <= 1'b0;
                    debreakm[h] <= 1'b0;
                end
        end

    assign dbg_halted = dbg;
    assign dbg_running = ~dbg;

    // ------------------------------------------------------------------
    // X -> W

    reg        w_wb, w_ld, w_io, w_buf, w_uns;
    reg [1:0]  w_hart, w_size, w_off;
    reg [3:0]  w_rd;
    reg [31:0] w_res;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            w_wb <= 1'b0; w_ld <= 1'b0; w_io <= 1'b0; w_buf <= 1'b0; w_uns <= 1'b0;
            w_hart <= 2'd0; w_size <= 2'd0; w_off <= 2'd0; w_rd <= 4'd0; w_res <= 32'd0;
        end else begin
            w_hart <= x_hart;
            w_buf <= x_buf && !buf_we;
            w_wb <= x_wb || (x_buf && !buf_we && buf_rd != 4'd0);
            w_ld <= is_ld || x_buf;
            w_io <= a_io && !x_buf;
            w_uns <= x_buf ? buf_uns : f3[2];
            w_size <= x_buf ? buf_size : msize;
            w_off <= x_buf ? buf_addr[1:0] : addr[1:0];
            w_rd <= x_buf ? buf_rd : rd;
            w_res <= x_buf ? x_ir : xres;
        end

    // W: align loads. A buffer load reads the two banks at one index, which
    // is the aligned word around its address, as the data SRAM gives.
    wire [31:0] raw = w_buf ? w_res : w_io ? per_rdata : dm_dout;
    wire [31:0] shifted = raw >> {w_off, 3'd0};
    wire [31:0] ld = w_size == 2'd0 ? {{24{shifted[7] & ~w_uns}}, shifted[7:0]} :
                     w_size == 2'd1 ? {{16{shifted[15] & ~w_uns}}, shifted[15:0]} : raw;

    assign rf_wen = w_wb;
    assign rf_waddr = {w_hart, w_rd};
    assign rf_wdata = w_ld ? ld : w_res;
endmodule

`default_nettype wire
