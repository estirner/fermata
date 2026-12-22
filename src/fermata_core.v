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
//   X  operands arrive; the load/store address goes to the data SRAM, and
//      to I/O as a read address; CSR reads, pe.wait's event sample and the
//      first four CRC steps; the operands and the address are registered
//      for W
//   W  the ALU, branch compares, the rest of the CRC and CSR writes; all
//      of the hart's architectural decisions (faults, debug entry, the next
//      PC); I/O writes and read strobes; load data arrives; the register
//      file is written
//
// The register-file SRAMs answer late in X (5.6 ns after the clock in the
// slow corner), so X does only what the data SRAM needs in X: its address,
// and write and read enables qualified by the few faults that can stop a
// data access (illegal, misaligned, a halt request). I/O gets only a read
// address in X, and registers that address's data for W with no side
// effects; it sees the access itself in W, decided, so a write or a read
// with a side effect (a FIFO pop) happens only for an instruction that
// completes. Every other decision waits for W, which starts from registers.
// The hart's next fetch is one cycle after its W, so nothing is lost.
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
// Safepoints (docs/blocks/safepoint.md): a halt from the debugger, a wire
// trigger or a safe step is polite. It takes the hart's instruction in X only
// when every lane and pin the hart owns is between units (res_safe, from the
// I/O block) or the hart's bound has expired, and, with MSAFE.FW, only at
// pe.safe or pe.wait. One trigger per hart: an execute-address match (an exact
// halt) or tmexttrigger on the wire events in ext_trig (a polite one).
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
    parameter [3:0] BOOT_HALTED = 4'b1111,   // harts that leave power-on reset halted
    // Byte-address widths of the instruction and data SRAMs: 12 (4 KB) and 11
    // (2 KB) on the chip. Simulation may raise both to 16 (64 KB each; the
    // architecture tests, sim/run.py arch); nothing else changes.
    parameter integer IAW = 12,
    parameter integer DAW = 11
) (
    input  wire        clk,
    input  wire        rst_n,

    // Instruction SRAM, two 1024 x 16 banks (even and odd halfwords)
    output wire [IAW-3:0] ie_addr,
    output wire        ie_wen,
    output wire [15:0] ie_din,
    output wire [15:0] ie_bm,
    input  wire [15:0] ie_dout,
    output wire [IAW-3:0] io_bank_addr,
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
    output wire [DAW-3:0] dm_addr,
    output wire        dm_ren,
    output wire        dm_wen,
    output wire [31:0] dm_din,
    output wire [31:0] dm_bm,
    input  wire [31:0] dm_dout,

    // I/O: a read address in X, whose data the I/O block registers for W
    // with no side effects; the access in W, decided: address, strobes and
    // write data. An X read and a W access to one register in the same cycle
    // must see the W access's effect, a write's value or a pop's next entry
    // (the W access is the older instruction's).
    output wire [8:0]  per_raddr,    // X
    output wire [1:0]  per_rhart,    // X
    output wire [8:0]  per_addr,     // W, and the rest
    output wire [1:0]  per_hart,
    output wire        per_re,
    output wire        per_we,
    output wire [3:0]  per_be,
    output wire [31:0] per_wdata,
    input  wire [31:0] per_rdata,    // W: the data for X's per_raddr

    input  wire [15:0] events,
    output reg  [31:0] cycle,

    // Safepoints and wire events (docs/blocks/safepoint.md)
    input  wire [3:0]  res_safe,     // per hart: everything it owns is between units
    input  wire [7:0]  ext_trig,     // wire-event pulses for tmexttrigger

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
`ifdef FORMAL
    ,
    output wire        fv_new_csr,       // X holds a CSR instruction on a CSR this block added (formal/sp)
    output wire [3:0]  fv_pend,          // per hart: a halt is pending (formal/halt)
    output wire [3:0]  fv_bexp           // per hart: its bound has expired
`endif
`ifdef FORMAL_ISO
    ,
    input  wire [1:0]  fv_h,             // one hart (formal/iso)
    output wire [424:0] fv_own,          // all the state that hart's behaviour depends on
    output wire [1:0]  fv_slot,          // the hart in F
    output wire [3:0]  fv_at,            // fv_h's instruction is in W, X, D, F
    output wire        fv_injected       // the debugger is running an instruction or a memory access on it
`endif
);
    localparam [31:0] IMEM_BASE = 32'h0001_0000;
    localparam [IAW-1:0] RESET_PC = {IAW{1'b0}};

    localparam [2:0] CAUSE_EBREAK = 3'd1, CAUSE_TRIGGER = 3'd2, CAUSE_HALTREQ = 3'd3,
                     CAUSE_STEP = 3'd4, CAUSE_RESETHALT = 3'd5, CAUSE_OTHER = 3'd7;

    // ------------------------------------------------------------------
    // Per-hart state

    reg [1:0]  slot;                 // the hart in F
    reg [IAW-1:0] pc [0:3];          // byte address within the instruction SRAM
    reg [3:0]  dbg;                  // in debug mode
    reg [3:0]  stepping;             // resumed with dcsr.step: halt after one instruction
    reg [IAW-1:0] dpc [0:3];
    reg [2:0]  dcause [0:3];
    reg [3:0]  dstep;                // dcsr.step
    reg [3:0]  debreakm;             // dcsr.ebreakm
    wire [3:0] hart_rst = {4{dbg_sys_reset_req}} | dbg_hart_reset_req;

    // Safepoints: MSAFE (CSR 0x7c0), the bound counter, pending causes
    reg [3:0]  ms_fw, ms_ss, ms_forced;
    reg [15:0] ms_bound [0:3];
    reg [15:0] bcnt [0:3];
    reg [3:0]  bexp;                 // the bound has expired (registered)
    reg [3:0]  trig_pend;            // a wire trigger fired since the last halt
    reg [3:0]  sstep_pend;           // a safe step executed its instruction
    wire [3:0] pend = dbg_req_halt | trig_pend | sstep_pend;

    // The trigger: type 2 (execute address) or type 7 (tmexttrigger)
    reg [3:0]  t_ext, t_exec, t_m, t_hit;
    reg [7:0]  t_sel [0:3];
    reg [31:0] tdata2 [0:3];

    function [31:0] rev(input [31:0] x);
        integer k;
        for (k = 0; k < 32; k = k + 1) rev[k] = x[31 - k];
    endfunction

    // The debug buffer: one instruction-SRAM access by a halted hart
    reg        buf_v;
    reg [1:0]  buf_hart;
    reg        buf_we;
    reg [IAW-1:0] buf_addr;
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
    wire [IAW-1:0] f_pc = f_resume ? dpc[slot] : pc[slot];
    wire [IAW-1:0] f_addr = f_buf ? buf_addr : f_pc;

    assign dbg_instr_data_rdy = {3'd0, f_inj} << slot;

    // Odd halfwords at word index a[11:2]; even halfwords at the same index,
    // or the next one when the access starts on an odd halfword.
    assign io_bank_addr = f_addr[IAW-1:2];
    assign ie_addr = f_addr[IAW-1:2] + {{(IAW-3){1'b0}}, f_addr[1] & ~f_buf};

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
    reg [IAW-1:0] d_pc;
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
    reg [IAW-1:0] x_pc;
    reg [31:0] x_ir;         // the expanded instruction, or the raw SRAM word for a buffer load

    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            slot <= 2'd0;
            cycle <= 32'd0;
            d_hart <= 2'd0; d_fetch <= 1'b0; d_inj <= 1'b0; d_buf <= 1'b0; d_alt <= 1'b0;
            d_pc <= {IAW{1'b0}}; d_inj_ir <= 32'd0;
            x_hart <= 2'd0; x_fetch <= 1'b0; x_inj <= 1'b0; x_buf <= 1'b0; x_c <= 1'b0; x_c_ill <= 1'b0;
            x_pc <= {IAW{1'b0}}; x_ir <= 32'd0;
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
    // X: decode. W decodes its own copy of the instruction with the same
    // module.

    wire        x_live = x_fetch || x_inj;     // an instruction (not a bubble or buffer slot)
    wire        x_hdbg = dbg[x_hart];
    wire [2:0]  f3 = x_ir[14:12];
    wire        msb_x = x_ir[29];               // pe.crc: funct7[4], MSB first
    wire [4:0]  rs1_5 = x_ir[19:15], rs2_5 = x_ir[24:20];
    wire [3:0]  rd = x_ir[10:7];
    wire [11:0] csr_a = x_ir[31:20];
    wire is_lui, is_auipc, is_jal, is_jalr, is_ld, is_st, is_csr, is_wait, is_safe, x_illegal;
    /* verilator lint_off PINCONNECTEMPTY */
    fermata_decode dec_x (
        .ir(x_ir), .c_ill(x_c_ill), .hdbg(x_hdbg),
        .is_lui(is_lui), .is_auipc(is_auipc), .is_jal(is_jal), .is_jalr(is_jalr), .is_br(), .is_ld(is_ld),
        .is_st(is_st), .is_opi(), .is_op(), .is_csr(is_csr), .is_ecall(), .is_ebreak(), .is_wait(is_wait),
        .is_crc(), .is_safe(is_safe), .illegal(x_illegal), .csr_wr(), .csr_bad()
    );
    /* verilator lint_on PINCONNECTEMPTY */

    // ------------------------------------------------------------------
    // X: operands, the load/store address, the data SRAM and I/O

    wire [31:0] a = rs1_5 == 5'd0 ? 32'd0 : rf_rdata1;
    wire [31:0] b = rs2_5 == 5'd0 ? 32'd0 : rf_rdata2;
    wire [31:0] imm_u = {x_ir[31:12], 12'd0};

    wire [31:0] pc_full = IMEM_BASE | {{(32-IAW){1'b0}}, x_pc};
    wire [IAW-1:0] pc_next = x_pc + (x_c ? 2 : 4);

    // The load/store address, rs1 plus a sign-extended 12-bit offset, as a
    // carry-select: only the low 12 bits ripple, and their carry with the
    // offset's sign picks the high 20 bits from rs1, rs1 + 1 and rs1 - 1
    // (a + sext(off) = (hi + carry - sign) * 4096 + low 12 bits)
    wire [1:0]  msize = f3[1:0];
    wire [11:0] off = is_st ? {x_ir[31:25], x_ir[11:7]} : x_ir[31:20];
    wire [12:0] addr_lo = {1'b0, a[11:0]} + {1'b0, off};
    wire [19:0] addr_hi = addr_lo[12] == off[11] ? a[31:12] : addr_lo[12] ? a[31:12] + 20'd1 : a[31:12] - 20'd1;
    wire [31:0] addr = {addr_hi, addr_lo[11:0]};
    wire misaligned = (msize == 2'd2 && addr[1:0] != 2'd0) || (msize == 2'd1 && addr[0]);
    // The region (address bits 31 and 16) without waiting for the high half:
    // fermata_region gives those bits of rs1[31:12] + 1 and - 1 from rs1
    // alone, synthesized as its own module (SYNTH_KEEP_HIERARCHY_MODULES), so
    // the low carry only picks among them at the end
    wire up31, dn31, up16, dn16;
    fermata_region region (.hi(a[31:12]), .up31(up31), .dn31(dn31), .up16(up16), .dn16(dn16));
    wire hi_same = addr_lo[12] == off[11];
    wire a31 = hi_same ? a[31] : addr_lo[12] ? up31 : dn31;
    wire a16 = hi_same ? a[16] : addr_lo[12] ? up16 : dn16;
    wire a_io = a31;
    wire a_dmem = !a31 && !a16;
    wire [3:0] be = msize == 2'd2 ? 4'b1111 : msize == 2'd1 ? (4'b0011 << {addr[1], 1'b0}) :
                    (4'b0001 << addr[1:0]);
    wire [31:0] st_data = msize == 2'd2 ? b : msize == 2'd1 ? {2{b[15:0]}} : {4{b[7:0]}};

    // A halt is decided here and takes this instruction: a polite halt when
    // the hart's resources agree (or its bound expired), or an execute-address
    // trigger. Of the faults, only an illegal encoding and a misaligned
    // address can stop an access to the data SRAM (the others need another
    // opcode or the instruction SRAM), so these enables equal W's do_exec for
    // such an access without waiting for it. Every input here is a register
    // or decodes x_ir, nothing from the register file.
    wire x_run = x_fetch && !x_hdbg;
    wire x_bexp = bexp[x_hart];
    wire x_polite = x_run && pend[x_hart] && (res_safe[x_hart] || x_bexp) &&
                    (!ms_fw[x_hart] || is_safe || is_wait || x_bexp);
    wire x_tmatch = x_run && !t_ext[x_hart] && t_exec[x_hart] && t_m[x_hart] &&
                    tdata2[x_hart] == (IMEM_BASE | {{(32-IAW){1'b0}}, x_pc});
    wire x_halt = x_polite || x_tmatch;
    wire [2:0] x_hcause = (x_tmatch || trig_pend[x_hart]) ? CAUSE_TRIGGER : sstep_pend[x_hart] ? CAUSE_STEP
                                                          : CAUSE_HALTREQ;
    wire mem_go = x_live && !x_illegal && !misaligned && !x_halt;

    assign dm_addr = addr[DAW-1:2];
    assign dm_ren = mem_go && is_ld && a_dmem;
    assign dm_wen = mem_go && is_st && a_dmem;
    assign dm_din = st_data;
    assign dm_bm = {{8{be[3]}}, {8{be[2]}}, {8{be[1]}}, {8{be[0]}}};
    assign per_raddr = addr[10:2];
    assign per_rhart = x_hart;

    // pe.crc: four steps of the right-shifting engine, on the reversed state
    // and polynomial for an MSB-first CRC as fermata_crc does inside. W
    // takes four more when n = 8.
    wire [31:0] crc_s4;
    fermata_crc crc_x (.state(msb_x ? rev(a) : a), .poly(msb_x ? rev(b) : b), .nsel(2'd2), .msb(1'b0),
                       .out(crc_s4));
    wire [15:0] fired = events & a[15:0];

    // ------------------------------------------------------------------
    // X: CSR reads

    wire [31:0] data0 = dbg_data0_rdata[x_hart * 32 +: 32];
    wire [31:0] tdata1 = t_ext[x_hart] ? {4'd7, 1'b1, t_hit[x_hart], 12'd0, t_sel[x_hart], 6'd1}
                                       : {4'd2, 1'b1, 6'd0, t_hit[x_hart], 4'd0, 4'd1, 5'd0, t_m[x_hart], 3'd0,
                                          t_exec[x_hart], 2'd0};
    wire [31:0] msafe = {ms_bound[x_hart], 13'd0, ms_forced[x_hart], ms_ss[x_hart], ms_fw[x_hart]};
    wire [31:0] dcsr = {4'd4, 12'd0, debreakm[x_hart], 6'd0, dcause[x_hart], 3'd0, dstep[x_hart], 2'd3};
    reg  [31:0] csr_r;
    always @* begin
        csr_r = 32'd0;
        case (csr_a)
            12'h301: csr_r = 32'h4080_0014;                                  // misa: RV32, C, E, X
            12'h300: csr_r = 32'h0000_1800;                                  // mstatus: MPP = M
            12'hf14: csr_r = {30'd0, x_hart};                                // mhartid
            12'hc00, 12'hb00: csr_r = cycle;                                 // cycle, mcycle
            12'h7b0: csr_r = dcsr;
            12'h7b1: csr_r = IMEM_BASE | {{(32-IAW){1'b0}}, dpc[x_hart]};
            12'hbff: csr_r = data0;
            12'h7a1: csr_r = tdata1;
            12'h7a2: csr_r = tdata2[x_hart];
            12'h7a4: csr_r = 32'h0000_0084;                                  // tinfo: types 2 and 7
            12'h7c0: csr_r = msafe;
            default: ;                                                       // the rest read 0
        endcase
    end

`ifdef FORMAL
    assign fv_new_csr = x_live && is_csr && (csr_a == 12'h7a1 || csr_a == 12'h7a2 || csr_a == 12'h7a4 ||
                                             csr_a == 12'h7c0);
    assign fv_pend = pend;
    assign fv_bexp = bexp;
`endif

    // The result of every instruction W does not compute itself
    wire [31:0] xres = is_lui ? imm_u : is_auipc ? pc_full + imm_u :
                       (is_jal || is_jalr) ? IMEM_BASE | {{(32-IAW){1'b0}}, pc_next} :
                       is_csr ? csr_r : is_wait ? {16'd0, fired} : 32'd0;

    // ------------------------------------------------------------------
    // X -> W. An instruction in X while the debugger resets its hart is
    // dropped here, so its W cannot undo the reset.

    reg        w_wb_ok, w_ld, w_io, w_buf, w_uns;     // w_wb_ok: the buffer slot's load writes a register
    reg [1:0]  w_hart, w_size, w_off;
    reg [3:0]  w_rd;
    reg [31:0] w_res;
    reg        w_fetch, w_inj, w_hdbg, w_halt, w_c_ill, w_c, w_forced, w_tmatch;
    reg [2:0]  w_hcause;
    reg [IAW-1:0] w_pc;
    reg [31:0] w_ir, w_a, w_b, w_s4;
    reg [IAW-1:0] w_addr;
    // The rest of the address, for W: bits 31 and 16 (the region), and how
    // the high 20 bits follow from w_a's (the same, + 1 or - 1)
    reg        w_a31, w_a16, w_same, w_up;
    wire       x_keep = !hart_rst[x_hart];
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            w_wb_ok <= 1'b0; w_ld <= 1'b0; w_io <= 1'b0; w_buf <= 1'b0; w_uns <= 1'b0;
            w_hart <= 2'd0; w_size <= 2'd0; w_off <= 2'd0; w_rd <= 4'd0; w_res <= 32'd0;
            w_fetch <= 1'b0; w_inj <= 1'b0; w_hdbg <= 1'b0; w_halt <= 1'b0; w_c_ill <= 1'b0; w_c <= 1'b0;
            w_forced <= 1'b0; w_tmatch <= 1'b0; w_hcause <= CAUSE_HALTREQ;
            w_pc <= {IAW{1'b0}}; w_ir <= 32'd0; w_a <= 32'd0; w_b <= 32'd0; w_addr <= {IAW{1'b0}}; w_s4 <= 32'd0;
            w_a31 <= 1'b0; w_a16 <= 1'b0; w_same <= 1'b1; w_up <= 1'b0;
        end else begin
            w_hart <= x_hart;
            w_buf <= x_buf && !buf_we;
            w_wb_ok <= x_buf && !buf_we && buf_rd != 4'd0;
            w_ld <= is_ld || x_buf;
            w_io <= a_io && !x_buf;
            w_uns <= x_buf ? buf_uns : f3[2];
            w_size <= x_buf ? buf_size : msize;
            w_off <= x_buf ? buf_addr[1:0] : addr[1:0];
            w_rd <= x_buf ? buf_rd : rd;
            w_res <= x_buf ? x_ir : xres;
            w_fetch <= x_fetch && x_keep;
            w_inj <= x_inj && x_keep;
            w_hdbg <= x_hdbg;
            w_halt <= x_halt && x_keep;
            w_forced <= x_polite && !x_tmatch && !res_safe[x_hart];
            w_tmatch <= x_tmatch;
            w_hcause <= x_hcause;
            w_c_ill <= x_c_ill;
            w_c <= x_c;
            w_pc <= x_pc;
            w_ir <= x_ir;
            w_a <= a;
            w_b <= b;
            w_addr <= addr[IAW-1:0];
            w_a31 <= a31;
            w_a16 <= a16;
            w_same <= hi_same;
            w_up <= addr_lo[12];
            w_s4 <= crc_s4;
        end

    // ------------------------------------------------------------------
    // W: decode

    wire [2:0]  wf3 = w_ir[14:12];
    wire [6:0]  wf7 = w_ir[31:25];
    wire [4:0]  wrs1_5 = w_ir[19:15];
    wire [3:0]  wrd = w_ir[10:7];
    wire [11:0] wcsr_a = w_ir[31:20];
    wire [1:0]  wmsize = wf3[1:0];
    wire [31:0] wimm_i = {{20{w_ir[31]}}, w_ir[31:20]};
    wire [31:0] wimm_b = {{19{w_ir[31]}}, w_ir[31], w_ir[7], w_ir[30:25], w_ir[11:8], 1'b0};
    wire [31:0] wimm_j = {{11{w_ir[31]}}, w_ir[31], w_ir[19:12], w_ir[20], w_ir[30:21], 1'b0};
    wire w_is_lui, w_is_auipc, w_is_jal, w_is_jalr, w_is_br, w_is_ld, w_is_st, w_is_opi, w_is_op;
    wire w_is_csr, w_is_ecall, w_is_ebreak, w_is_wait, w_is_crc, w_illegal, w_csr_wr, w_csr_bad;
    fermata_decode dec_w (
        .ir(w_ir), .c_ill(w_c_ill), .hdbg(w_hdbg),
        .is_lui(w_is_lui), .is_auipc(w_is_auipc), .is_jal(w_is_jal), .is_jalr(w_is_jalr), .is_br(w_is_br),
        .is_ld(w_is_ld), .is_st(w_is_st), .is_opi(w_is_opi), .is_op(w_is_op), .is_csr(w_is_csr),
        .is_ecall(w_is_ecall), .is_ebreak(w_is_ebreak), .is_wait(w_is_wait), .is_crc(w_is_crc), .is_safe(),
        .illegal(w_illegal), .csr_wr(w_csr_wr), .csr_bad(w_csr_bad)
    );
    wire w_mem = w_is_ld || w_is_st;

    // ------------------------------------------------------------------
    // W: ALU, branch compares, CRC, pe.wait's deadline, CSR write value

    wire [31:0] y = w_is_opi ? wimm_i : w_b;
    wire sub = w_is_op && wf7[5] && wf3 == 3'd0;
    wire [31:0] sum = w_a + (sub ? ~y : y) + {31'd0, sub};
    wire lt = $signed(w_a) < $signed(y), ltu = w_a < y;
    wire [4:0] sh = y[4:0];
    wire [31:0] sra = $signed(w_a) >>> sh;
    reg  [31:0] alu;
    always @*
        case (wf3)
            3'd0: alu = sum;
            3'd1: alu = w_a << sh;
            3'd2: alu = {31'd0, lt};
            3'd3: alu = {31'd0, ltu};
            3'd4: alu = w_a ^ y;
            3'd5: alu = wf7[5] ? sra : w_a >> sh;
            3'd6: alu = w_a | y;
            default: alu = w_a & y;
        endcase

    reg take;
    always @*
        case (wf3)
            3'd0: take = w_a == w_b;
            3'd1: take = w_a != w_b;
            3'd4: take = $signed(w_a) < $signed(w_b);
            3'd5: take = $signed(w_a) >= $signed(w_b);
            3'd6: take = w_a < w_b;
            default: take = w_a >= w_b;
        endcase

    // pe.crc: n = 1 or 2 steps from the operands, or n = 4 or 8 from X's four
    wire        msb = wf7[4];
    wire [31:0] crc_p = msb ? rev(w_b) : w_b;
    wire [31:0] crc_lo, crc_s8;
    fermata_crc crc_wl (.state(msb ? rev(w_a) : w_a), .poly(crc_p), .nsel({1'b0, wf7[0]}), .msb(1'b0),
                        .out(crc_lo));
    fermata_crc crc_wh (.state(w_s4), .poly(crc_p), .nsel(2'd2), .msb(1'b0), .out(crc_s8));
    wire [31:0] crc_r = wf7[1] ? (wf7[0] ? crc_s8 : w_s4) : crc_lo;
    wire [31:0] crc = msb ? rev(crc_r) : crc_r;

    wire [31:0] res = (w_is_op || w_is_opi) ? alu : w_is_crc ? crc : w_res;

    // pe.wait: the deadline against the cycle count X saw, which is one less
    // than now: cycle - 1 - rs2 = cycle + ~rs2
    wire [31:0] dt = cycle + ~w_b;
    wire wait_hold = w_is_wait && w_res[15:0] == 16'd0 && (w_ir[24:20] == 5'd0 || dt[31]);

    wire [31:0] csr_src = wf3[2] ? {27'd0, wrs1_5} : w_a;
    wire [31:0] csr_w = wf3[1:0] == 2'd1 ? csr_src : wf3[1:0] == 2'd2 ? w_res | csr_src : w_res & ~csr_src;
    wire [31:0] st_w = wmsize == 2'd2 ? w_b : wmsize == 2'd1 ? {2{w_b[15:0]}} : {4{w_b[7:0]}};

    wire [IAW-1:0] pc_next_w = w_pc + (w_c ? 2 : 4);
    wire misaligned_w = (wmsize == 2'd2 && w_addr[1:0] != 2'd0) || (wmsize == 2'd1 && w_addr[0]);
    wire a_imem_w = !w_a31 && w_a16;
    // A jalr must land in the instruction SRAM: the target's high bits,
    // compared here from rs1 (compared after a 20-bit add in X they were the
    // chip's slowest path). formal/addr proves this and a_imem_w equal to
    // the full address's.
    wire jalr_bad;
    generate
        if (IAW == 12) begin : jb
            localparam [19:0] BASE = IMEM_BASE[31:12];
            assign jalr_bad = w_same ? w_a[31:12] != BASE : w_up ? w_a[31:12] != BASE - 20'd1 : w_a[31:12] != BASE + 20'd1;
        end else begin : jb
            wire [19:0] hi = w_same ? w_a[31:12] : w_up ? w_a[31:12] + 20'd1 : w_a[31:12] - 20'd1;
            assign jalr_bad = hi[19:IAW-12] != IMEM_BASE[31:IAW];
        end
    endgenerate
`ifdef FORMAL
    reg [31:0] fv_addr;                       // the whole address in W, as the core kept it before
    always @(posedge clk or negedge rst_n)
        if (!rst_n) fv_addr <= 32'd0;
        else fv_addr <= addr;
    reg fv_ok = 1'b0;                         // from the first clock on: before it every register is arbitrary
    always @(posedge clk) fv_ok <= 1'b1;
    always @* if (fv_ok) begin
        assert (jalr_bad == (fv_addr[31:IAW] != IMEM_BASE[31:IAW]));
        assert (a_imem_w == (!fv_addr[31] && fv_addr[16]));
        assert (w_addr == fv_addr[IAW-1:0]);
    end
`endif
    wire [IAW-1:0] target = w_is_jal ? w_pc + wimm_j[IAW-1:0] : w_is_jalr ? {w_addr[IAW-1:1], 1'b0} :
                            (w_is_br && take) ? w_pc + wimm_b[IAW-1:0] : pc_next_w;

    // ------------------------------------------------------------------
    // W: what happens to this instruction

    wire w_live = w_fetch || w_inj;
    wire fault = w_illegal || w_csr_bad || (w_mem && misaligned_w) || (w_mem && a_imem_w && !w_hdbg) ||
                 (w_is_jalr && jalr_bad) || w_is_ecall || (w_is_ebreak && !w_hdbg && !debreakm[w_hart]);
    // Injected instructions may not change the PC or wait
    wire inj_bad = w_inj && (fault || w_is_jal || w_is_jalr || w_is_br || w_is_wait);
    wire exec = w_live && !(w_inj ? inj_bad || w_is_ebreak : fault || w_is_ebreak);

    // Entry to debug mode from a running hart, at this instruction
    wire w_run = w_fetch && !w_hdbg;
    wire enter_ebreak = w_run && w_is_ebreak && debreakm[w_hart] && !w_illegal;
    wire enter_fault = w_run && fault;
    wire enter_halt = w_halt && !enter_ebreak && !enter_fault;
    wire do_exec = exec && !enter_halt;                     // a halt request squashes the instruction
    wire step_done = w_run && do_exec && stepping[w_hart];
    wire enter_step = step_done && !ms_ss[w_hart];          // a default step halts here
    wire sstep_set = step_done && ms_ss[w_hart];             // a safe step halts at the next safepoint
    wire hold = do_exec && wait_hold;

    assign dbg_instr_caught_ebreak = {3'd0, w_inj && w_is_ebreak && !w_illegal} << w_hart;
    assign dbg_instr_caught_exception = {3'd0, inj_bad} << w_hart;
    assign dbg_data0_wen = {3'd0, do_exec && w_inj && w_is_csr && wcsr_a == 12'hbff && w_csr_wr} << w_hart;
    assign dbg_data0_wdata = {4{csr_w}};

    wire buf_post = do_exec && w_inj && w_mem && a_imem_w;

    // I/O, decided: only an instruction that completes reaches it
    assign per_addr = w_addr[10:2];
    assign per_hart = w_hart;
    assign per_re = do_exec && w_is_ld && w_io;
    assign per_we = do_exec && w_is_st && w_io;
    assign per_be = wmsize == 2'd2 ? 4'b1111 : wmsize == 2'd1 ? (4'b0011 << {w_addr[1], 1'b0}) :
                    (4'b0001 << w_addr[1:0]);
    assign per_wdata = st_w;

    // ------------------------------------------------------------------
    // Per-hart state updates (F and W)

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
            buf_v <= 1'b0; buf_hart <= 2'd0; buf_we <= 1'b0; buf_addr <= {IAW{1'b0}}; buf_size <= 2'd0;
            buf_uns <= 1'b0; buf_rd <= 4'd0; buf_data <= 32'd0;
            dbg_sys_reset_done <= 1'b0;
            dbg_hart_reset_done <= 4'd0;
            ms_fw <= 4'd0; ms_ss <= 4'd0; ms_forced <= 4'd0; bexp <= 4'd0; trig_pend <= 4'd0; sstep_pend <= 4'd0;
            t_ext <= 4'd0; t_exec <= 4'd0; t_m <= 4'd0; t_hit <= 4'd0;
            for (h = 0; h < 4; h = h + 1) begin
                ms_bound[h] <= 16'd1875;
                bcnt[h] <= 16'd0;
                t_sel[h] <= 8'd0;
                tdata2[h] <= 32'd0;
            end
        end else begin
            // The bound: 64-clock steps while a halt is pending and the hart runs
            for (h = 0; h < 4; h = h + 1) begin
                if (!pend[h] || dbg[h])
                    bcnt[h] <= 16'd0;
                else if (cycle[5:0] == 6'h3f && bcnt[h] != 16'hffff)
                    bcnt[h] <= bcnt[h] + 16'd1;
                bexp[h] <= bcnt[h] >= ms_bound[h];
                // tmexttrigger: a wire event fires it while the hart runs
                if (t_ext[h] && !dbg[h] && (ext_trig & t_sel[h]) != 8'd0) begin
                    trig_pend[h] <= 1'b1;
                    t_hit[h] <= 1'b1;
                end
            end

            dbg_sys_reset_done <= !dbg_sys_reset_req;
            dbg_hart_reset_done <= ~hart_rst;

            // Resume in F: the fetch already uses dpc
            if (f_resume) begin
                dbg[slot] <= 1'b0;
                stepping[slot] <= dstep[slot];
                pc[slot] <= dpc[slot];
            end

            // W
            if (w_run) begin
                if (enter_ebreak || enter_fault || enter_halt) begin
                    dbg[w_hart] <= 1'b1;
                    dpc[w_hart] <= w_pc;
                    dcause[w_hart] <= enter_ebreak ? CAUSE_EBREAK : enter_fault ? CAUSE_OTHER : w_hcause;
                    stepping[w_hart] <= 1'b0;
                    trig_pend[w_hart] <= 1'b0;
                    sstep_pend[w_hart] <= 1'b0;
                    if (enter_halt && w_forced) ms_forced[w_hart] <= 1'b1;
                    if (enter_halt && w_tmatch) t_hit[w_hart] <= 1'b1;
                end else if (do_exec) begin
                    pc[w_hart] <= hold ? w_pc : target;
                    if (enter_step) begin
                        dbg[w_hart] <= 1'b1;
                        dpc[w_hart] <= hold ? w_pc : target;
                        dcause[w_hart] <= CAUSE_STEP;
                        stepping[w_hart] <= 1'b0;
                    end
                    if (sstep_set) begin
                        stepping[w_hart] <= 1'b0;
                        sstep_pend[w_hart] <= 1'b1;
                    end
                end
            end

            // MSAFE, from firmware or the debugger
            if (do_exec && w_is_csr && w_csr_wr && wcsr_a == 12'h7c0) begin
                ms_fw[w_hart] <= csr_w[0];
                ms_ss[w_hart] <= csr_w[1];
                if (!csr_w[2]) ms_forced[w_hart] <= 1'b0;
                ms_bound[w_hart] <= csr_w[31:16];
            end

            // CSR writes from injected instructions
            if (do_exec && w_inj && w_is_csr && w_csr_wr) begin
                if (wcsr_a == 12'h7a1) begin
                    t_ext[w_hart] <= csr_w[31:28] == 4'd7;
                    t_exec[w_hart] <= csr_w[31:28] == 4'd2 && csr_w[2];
                    t_m[w_hart] <= csr_w[31:28] == 4'd2 && csr_w[6];
                    t_sel[w_hart] <= csr_w[31:28] == 4'd7 ? csr_w[13:6] : 8'd0;
                    t_hit[w_hart] <= csr_w[31:28] == 4'd7 ? csr_w[26] : csr_w[31:28] == 4'd2 && csr_w[20];
                end
                if (wcsr_a == 12'h7a2)
                    tdata2[w_hart] <= csr_w;
                if (wcsr_a == 12'h7b0) begin
                    dstep[w_hart] <= csr_w[2];
                    debreakm[w_hart] <= csr_w[15];
                end
                if (wcsr_a == 12'h7b1)
                    dpc[w_hart] <= {csr_w[IAW-1:1], 1'b0};
            end

            // The debug buffer: posted in W, run in the hart's next F slot, retired in its X
            if (buf_post) begin
                buf_v <= 1'b1;
                buf_hart <= w_hart;
                buf_we <= w_is_st;
                buf_addr <= w_addr[IAW-1:0];
                buf_size <= wmsize;
                buf_uns <= wf3[2];
                buf_rd <= wrd;
                buf_data <= st_w;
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
                    trig_pend[h] <= 1'b0;
                    sstep_pend[h] <= 1'b0;
                end
        end

    assign dbg_halted = dbg;
    assign dbg_running = ~dbg;

`ifdef FORMAL_ISO
    // Hart fv_h's state, and the pipeline registers while they hold its
    // instruction (0 otherwise)
    wire fv_d = d_hart == fv_h, fv_x = x_hart == fv_h, fv_w = w_hart == fv_h;
    assign fv_slot = slot;
    assign fv_at = {fv_w, fv_x, fv_d, slot == fv_h};
    assign fv_injected = (buf_v && buf_hart == fv_h) || (fv_d && (d_inj || d_buf)) || (fv_x && (x_inj || x_buf)) ||
                         (fv_w && (w_inj || w_buf || w_wb_ok));
    wire [154:0] fv_hart = {pc[fv_h], dpc[fv_h], dcause[fv_h], dbg[fv_h], stepping[fv_h], dstep[fv_h],
        debreakm[fv_h], ms_fw[fv_h], ms_ss[fv_h], ms_forced[fv_h], ms_bound[fv_h], bcnt[fv_h], bexp[fv_h],
        trig_pend[fv_h], sstep_pend[fv_h], t_ext[fv_h], t_exec[fv_h], t_m[fv_h], t_hit[fv_h], t_sel[fv_h],
        tdata2[fv_h], cycle, slot, d_hart, x_hart, w_hart, dbg_hart_reset_done[fv_h], dbg_sys_reset_done};
    wire [13:0]  fv_dreg = {d_fetch, d_alt, d_pc};
    wire [46:0]  fv_xreg = {x_fetch, x_c, x_c_ill, x_pc, x_ir};
    wire [208:0] fv_wreg = {w_ld, w_io, w_uns, w_size, w_off, w_rd, w_res, w_fetch, w_hdbg, w_halt, w_c_ill, w_c,
        w_forced, w_tmatch, w_hcause, w_pc, w_ir, w_a, w_b, w_s4, w_addr, w_a31, w_a16, w_same, w_up};
    assign fv_own = {fv_hart, fv_d ? fv_dreg : 14'd0, fv_x ? fv_xreg : 47'd0, fv_w ? fv_wreg : 209'd0};
`endif

    // ------------------------------------------------------------------
    // W: align loads. A buffer load reads the two banks at one index, which
    // is the aligned word around its address, as the data SRAM gives.

    wire [31:0] raw = w_buf ? w_res : w_io ? per_rdata : dm_dout;
    wire [31:0] shifted = raw >> {w_off, 3'd0};
    wire [31:0] ld = w_size == 2'd0 ? {{24{shifted[7] & ~w_uns}}, shifted[7:0]} :
                     w_size == 2'd1 ? {{16{shifted[15] & ~w_uns}}, shifted[15:0]} : raw;

    wire w_writes = w_is_lui || w_is_auipc || w_is_jal || w_is_jalr || w_is_opi || w_is_op || w_is_csr ||
                    w_is_wait || w_is_crc || (w_is_ld && !(a_imem_w && w_inj));
    assign rf_wen = (do_exec && !hold && wrd != 4'd0 && w_writes) || w_wb_ok;
    assign rf_waddr = {w_hart, w_rd};
    assign rf_wdata = w_ld ? ld : res;
endmodule

// Bits 19 and 4 of hi + 1 and hi - 1: address bits 31 and 16 when the high
// half of an address is rs1[31:12] + 1 or - 1. Its own module in synthesis
// (SYNTH_KEEP_HIERARCHY_MODULES), where ABC would otherwise fold it into the
// high half's carry chain.
module fermata_region (
    input  wire [19:0] hi,
    output wire        up31, dn31, up16, dn16
);
    assign up31 = hi[19] ^ &hi[18:0];
    assign dn31 = hi[19] ^ ~|hi[18:0];
    assign up16 = hi[4] ^ &hi[3:0];
    assign dn16 = hi[4] ^ ~|hi[3:0];
endmodule

// Decodes one instruction, for fermata_core's X and W stages
module fermata_decode (
    input  wire [31:0] ir,
    input  wire        c_ill,      // a reserved or unsupported compressed encoding
    input  wire        hdbg,       // the hart is in debug mode
    output wire        is_lui, is_auipc, is_jal, is_jalr, is_br, is_ld, is_st, is_opi, is_op,
    output wire        is_csr, is_ecall, is_ebreak, is_wait, is_crc, is_safe,
    output wire        illegal,
    output wire        csr_wr,     // the CSR instruction writes its CSR
    output wire        csr_bad     // its CSR is missing, needs debug mode, or is read-only and written
);
    wire [6:0]  op = ir[6:0];
    wire [2:0]  f3 = ir[14:12];
    wire [6:0]  f7 = ir[31:25];
    wire [4:0]  rd5 = ir[11:7], rs1_5 = ir[19:15], rs2_5 = ir[24:20];
    wire [11:0] csr_a = ir[31:20];

    assign is_lui = op == 7'b0110111;
    assign is_auipc = op == 7'b0010111;
    assign is_jal = op == 7'b1101111;
    assign is_jalr = op == 7'b1100111;
    assign is_br = op == 7'b1100011;
    assign is_ld = op == 7'b0000011;
    assign is_st = op == 7'b0100011;
    assign is_opi = op == 7'b0010011;
    assign is_op = op == 7'b0110011;
    wire is_fence = op == 7'b0001111, is_sys = op == 7'b1110011, is_pe = op == 7'b0001011;
    assign is_csr = is_sys && f3 != 3'd0 && f3 != 3'd4;
    wire is_priv = is_sys && f3 == 3'd0;
    assign is_ecall = is_priv && ir[31:7] == 25'h0000000;
    assign is_ebreak = is_priv && ir[31:7] == 25'h0002000;
    wire is_wfi = is_priv && ir[31:7] == 25'h020a000;
    assign is_wait = is_pe && f3 == 3'd0;
    assign is_crc = is_pe && f3 == 3'd1;
    assign is_safe = is_pe && f3 == 3'd2;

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
    assign illegal = c_ill || !known || e_bad;

    // The CSRs that exist (fermata_core reads them in X); writes to misa,
    // mstatus and mcycle are ignored
    reg csr_ok;
    always @*
        case (csr_a)
            12'h301, 12'h300: csr_ok = 1'b1;                     // misa, mstatus
            12'hf11, 12'hf12, 12'hf13, 12'hf14: csr_ok = 1'b1;   // mvendorid, marchid, mimpid, mhartid
            12'hc00, 12'hb00, 12'hc80, 12'hb80: csr_ok = 1'b1;   // cycle, mcycle, cycleh, mcycleh (0)
            12'h7a0, 12'h7a1, 12'h7a2, 12'h7a4: csr_ok = 1'b1;   // tselect, tdata1, tdata2, tinfo: one trigger
            12'h7c0: csr_ok = 1'b1;                              // MSAFE
            12'h7b0, 12'h7b1, 12'hbff: csr_ok = hdbg;            // dcsr, dpc, the debug module's data0
            default: csr_ok = 1'b0;
        endcase
    assign csr_wr = f3[1:0] == 2'd1 || rs1_5 != 5'd0;      // csrrw always writes; csrrs/c only with rs1 != 0
    assign csr_bad = is_csr && (!csr_ok || (csr_wr && csr_a[11:10] == 2'b11));
endmodule

`default_nettype wire
