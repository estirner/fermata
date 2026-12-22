// fermata_rvc -- compressed-instruction expander for RV32EC with Zicsr.
//
// Contract: specs/rvc.md.  Reference: RISC-V unprivileged manual 20240411,
// chapter 26 (RVC).  Fermata has no F/D and no Zc* extension, so every
// floating-point load/store and every RV64/RV128-only encoding traps.
//
// Combinational.  When in[1:0] != 2'b11 the result depends only on in[15:0];
// otherwise the word passes through.
`default_nettype none
module fermata_rvc (
    input  wire [31:0] in,
    output reg  [31:0] out,
    output wire        compressed,
    output reg         illegal
);

    wire [15:0] ci     = in[15:0];
    wire [1:0]  op     = ci[1:0];
    wire [2:0]  funct3 = ci[15:13];

    // Register fields.
    wire [4:0] rd    = ci[11:7];                    // CI/CR/CSS destination
    wire [4:0] rs2   = ci[6:2];                     // CR/CSS second source
    wire [4:0] reg97 = {2'b01, ci[9:7]};             // rd'/rs1' field  (x8..x15)
    wire [4:0] reg42 = {2'b01, ci[4:2]};             // rd'/rs2' field  (x8..x15)

    // Immediates.
    wire [11:0] imm_i     = {{6{ci[12]}}, ci[12], ci[6:2]};   // CI: 6-bit signed
    wire [5:0]  imm6      = {ci[12], ci[6:2]};
    wire [11:0] imm_cj    = {ci[12], ci[8], ci[10:9], ci[6], ci[7],
                             ci[2], ci[11], ci[5:3], 1'b0};
    wire [12:0] imm_cb    = {{5{ci[12]}}, ci[6:5], ci[2], ci[11:10],
                             ci[4:3], 1'b0};
    wire [11:0] imm_lw    = {5'b0, ci[5], ci[12:10], ci[6], 2'b00};
    wire [11:0] imm_lwsp  = {4'b0, ci[3:2], ci[12], ci[6:4], 2'b00};
    wire [11:0] imm_swsp  = {4'b0, ci[8:7], ci[12:9], 2'b00};
    wire [11:0] imm_asp   = {2'b0, ci[10:7], ci[12:11], ci[5], ci[6], 2'b00};
    wire [11:0] imm_sp    = {{3{ci[12]}}, ci[4:3], ci[5], ci[2], ci[6],
                             4'b0000};
    wire [19:0] imm_lui   = {{14{ci[12]}}, ci[12], ci[6:2]};

    // 12-bit sign extension of the CJ offset, used by C.JAL and C.J.
    wire [20:0] imm_j     = {{9{imm_cj[11]}}, imm_cj};

    assign compressed = (op != 2'b11);

    // 32-bit instruction encoders.
    function [31:0] enc_i;   // I-type: imm[11:0] rs1 funct3 rd opcode
        input [11:0] imm;
        input [4:0]  rs1;
        input [2:0]  f3;
        input [4:0]  dst;
        input [6:0]  opcode;
        begin
            enc_i = {imm, rs1, f3, dst, opcode};
        end
    endfunction

    function [31:0] enc_s;   // S-type: imm[11:5] rs2 rs1 funct3 imm[4:0] 0100011
        input [11:0] imm;
        input [4:0]  src;
        input [4:0]  base;
        begin
            enc_s = {imm[11:5], src, base, 3'b010, imm[4:0], 7'b0100011};
        end
    endfunction

    function [31:0] enc_b;   // B-type
        input [12:0] imm;
        input [4:0]  rs1;
        input [2:0]  f3;
        begin
            enc_b = {imm[12], imm[10:5], 5'd0, rs1, f3, imm[4:1],
                     imm[11], 7'b1100011};
        end
    endfunction

    function [31:0] enc_j;   // J-type
        input [20:0] imm;
        input [4:0]  dst;
        begin
            enc_j = {imm[20], imm[10:1], imm[11], imm[19:12], dst,
                     7'b1101111};
        end
    endfunction

    always @* begin
        out     = 32'b0;
        illegal = 1'b0;

        if (op == 2'b11) begin
            // Rule 1: 32-bit instruction passes through untouched.
            out = in;
        end else begin
            case (op)
            2'b00: begin
                case (funct3)
                3'b000: begin                       // C.ADDI4SPN
                    if (ci[12:5] == 8'd0)
                        illegal = 1'b1;             // nzuimm = 0 is reserved
                    else
                        out = enc_i(imm_asp, 5'd2, 3'b000, reg42, 7'b0010011);
                end
                3'b010:                             // C.LW
                    out = enc_i(imm_lw, reg97, 3'b010, reg42, 7'b0000011);
                3'b110:                             // C.SW
                    out = enc_s(imm_lw, reg42, reg97);
                default:                            // C.FLD/C.FLW/C.FSD/C.FSW,
                    illegal = 1'b1;                 // reserved and RV64-only
                endcase
            end
            2'b01: begin
                case (funct3)
                3'b000:                             // C.NOP / C.ADDI (HINTs too)
                    out = enc_i(imm_i, rd, 3'b000, rd, 7'b0010011);
                3'b001:                             // C.JAL (RV32 only)
                    out = enc_j(imm_j, 5'd1);
                3'b010:                             // C.LI (rd = x0 is a HINT)
                    out = enc_i(imm_i, 5'd0, 3'b000, rd, 7'b0010011);
                3'b011: begin
                    if (imm6 == 6'd0)
                        illegal = 1'b1;             // reserved for both forms
                    else if (rd == 5'd2)            // C.ADDI16SP
                        out = enc_i(imm_sp, 5'd2, 3'b000, 5'd2, 7'b0010011);
                    else                            // C.LUI (rd = x0 is a HINT)
                        out = {imm_lui, rd, 7'b0110111};
                end
                3'b100: begin
                    case (ci[11:10])
                    2'b00: begin                    // C.SRLI
                        if (ci[12])
                            illegal = 1'b1;         // custom extension in RV32
                        else
                            out = enc_i({7'b0000000, ci[6:2]}, reg97,
                                        3'b101, reg97, 7'b0010011);
                    end
                    2'b01: begin                    // C.SRAI
                        if (ci[12])
                            illegal = 1'b1;         // custom extension in RV32
                        else
                            out = enc_i({7'b0100000, ci[6:2]}, reg97,
                                        3'b101, reg97, 7'b0010011);
                    end
                    2'b10:                          // C.ANDI
                        out = enc_i(imm_i, reg97, 3'b111, reg97, 7'b0010011);
                    default: begin
                        if (ci[12])
                            illegal = 1'b1;         // C.SUBW/C.ADDW, reserved
                        else case (ci[6:5])
                            2'b00: out = {7'b0100000, reg42, reg97, 3'b000,
                                          reg97, 7'b0110011};   // C.SUB
                            2'b01: out = {7'b0000000, reg42, reg97, 3'b100,
                                          reg97, 7'b0110011};   // C.XOR
                            2'b10: out = {7'b0000000, reg42, reg97, 3'b110,
                                          reg97, 7'b0110011};   // C.OR
                            default: out = {7'b0000000, reg42, reg97, 3'b111,
                                            reg97, 7'b0110011}; // C.AND
                        endcase
                    end
                    endcase
                end
                3'b101:                             // C.J
                    out = enc_j(imm_j, 5'd0);
                3'b110:                             // C.BEQZ
                    out = enc_b(imm_cb, reg97, 3'b000);
                default:                            // 3'b111: C.BNEZ
                    out = enc_b(imm_cb, reg97, 3'b001);
                endcase
            end
            default: begin                          // op == 2'b10
                case (funct3)
                3'b000: begin                       // C.SLLI
                    if (ci[12])
                        illegal = 1'b1;             // custom extension in RV32
                    else
                        out = enc_i({7'b0000000, ci[6:2]}, rd,
                                    3'b001, rd, 7'b0010011);
                end
                3'b010: begin                       // C.LWSP
                    if (rd == 5'd0)
                        illegal = 1'b1;             // reserved
                    else
                        out = enc_i(imm_lwsp, 5'd2, 3'b010, rd, 7'b0000011);
                end
                3'b100: begin
                    if (!ci[12]) begin
                        if (rs2 == 5'd0) begin
                            if (rd == 5'd0)
                                illegal = 1'b1;     // C.JR with rs1 = x0
                            else                    // C.JR
                                out = enc_i(12'd0, rd, 3'b000, 5'd0,
                                            7'b1100111);
                        end else                    // C.MV (rd = x0 is a HINT)
                            out = {7'b0000000, rs2, 5'd0, 3'b000, rd,
                                   7'b0110011};
                    end else begin
                        if (rs2 == 5'd0) begin
                            if (rd == 5'd0)         // C.EBREAK
                                out = 32'h00100073;
                            else                    // C.JALR
                                out = enc_i(12'd0, rd, 3'b000, 5'd1,
                                            7'b1100111);
                        end else                    // C.ADD (rd = x0 is a HINT)
                            out = {7'b0000000, rs2, rd, 3'b000, rd,
                                   7'b0110011};
                    end
                end
                3'b110:                             // C.SWSP
                    out = enc_s(imm_swsp, rs2, 5'd2);
                default:                            // C.FLDSP/C.FLWSP/C.FSDSP/
                    illegal = 1'b1;                 // C.FSWSP and RV64-only
                endcase
            end
            endcase
        end
    end

endmodule
`default_nettype wire
