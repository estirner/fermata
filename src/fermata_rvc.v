// RV32C expander: turns a 16-bit compressed instruction into the 32-bit
// instruction it stands for. A 32-bit instruction passes through unchanged.
// `illegal` flags encodings that RV32EC does not define (the floating-point
// loads and stores, the reserved and zero-immediate forms, the all-zero
// halfword). Register numbers above x15 are left for the decoder's E check.
`default_nettype none

module fermata_rvc (
    input  wire [31:0] in,
    output reg  [31:0] out,
    output wire        compressed,
    output reg         illegal
);
    wire [15:0] c = in[15:0];
    assign compressed = c[1:0] != 2'b11;

    wire [4:0] rd  = c[11:7];          // full register fields
    wire [4:0] rs2 = c[6:2];
    wire [4:0] rdp = {2'b01, c[4:2]};  // x8-x15 fields
    wire [4:0] rsp = {2'b01, c[9:7]};

    localparam [6:0] OP_IMM = 7'b0010011, OP = 7'b0110011, LOAD = 7'b0000011, STORE = 7'b0100011,
                     LUI = 7'b0110111, JAL = 7'b1101111, JALR = 7'b1100111, BRANCH = 7'b1100011,
                     SYSTEM = 7'b1110011;

    wire [11:0] imm6   = {{6{c[12]}}, c[12], c[6:2]};                              // c.addi, c.li, c.andi
    wire [11:0] lw_off = {5'd0, c[5], c[12:10], c[6], 2'b00};                      // c.lw, c.sw
    wire [11:0] sp4n   = {2'd0, c[10:7], c[12:11], c[5], c[6], 2'b00};             // c.addi4spn
    wire [11:0] sp16   = {{3{c[12]}}, c[4:3], c[5], c[2], c[6], 4'd0};             // c.addi16sp
    wire [11:0] lwsp   = {4'd0, c[3:2], c[12], c[6:4], 2'b00};                     // c.lwsp
    wire [11:0] swsp   = {4'd0, c[8:7], c[12:9], 2'b00};                           // c.swsp
    wire [20:0] joff   = {{10{c[12]}}, c[8], c[10:9], c[6], c[7], c[2], c[11], c[5:3], 1'b0};
    wire [12:0] boff   = {{5{c[12]}}, c[6:5], c[2], c[11:10], c[4:3], 1'b0};

    function [31:0] itype(input [11:0] imm, input [4:0] rs1, input [2:0] f3, input [4:0] rdx, input [6:0] op);
        itype = {imm, rs1, f3, rdx, op};
    endfunction
    function [31:0] stype(input [11:0] imm, input [4:0] rs2x, input [4:0] rs1, input [2:0] f3);
        stype = {imm[11:5], rs2x, rs1, f3, imm[4:0], STORE};
    endfunction
    function [31:0] rtype(input [6:0] f7, input [4:0] rs2x, input [4:0] rs1, input [2:0] f3, input [4:0] rdx);
        rtype = {f7, rs2x, rs1, f3, rdx, OP};
    endfunction
    function [31:0] jtype(input [20:0] off, input [4:0] rdx);
        jtype = {off[20], off[10:1], off[11], off[19:12], rdx, JAL};
    endfunction
    function [31:0] btype(input [12:0] off, input [4:0] rs1, input [2:0] f3);
        btype = {off[12], off[10:5], 5'd0, rs1, f3, off[4:1], off[11], BRANCH};
    endfunction

    always @* begin
        out = in;
        illegal = 1'b0;
        if (compressed) begin
            out = 32'h0000_0013;
            case ({c[1:0], c[15:13]})
                5'b00_000: begin                                                   // c.addi4spn
                    out = itype(sp4n, 5'd2, 3'd0, rdp, OP_IMM);
                    illegal = sp4n == 12'd0;
                end
                5'b00_010: out = itype(lw_off, rsp, 3'd2, rdp, LOAD);              // c.lw
                5'b00_110: out = stype(lw_off, rdp, rsp, 3'd2);                     // c.sw
                5'b01_000: out = itype(imm6, rd, 3'd0, rd, OP_IMM);                 // c.addi, c.nop
                5'b01_001: out = jtype(joff, 5'd1);                                 // c.jal
                5'b01_010: out = itype(imm6, 5'd0, 3'd0, rd, OP_IMM);               // c.li
                5'b01_011:
                    if (rd == 5'd2) begin                                           // c.addi16sp
                        out = itype(sp16, 5'd2, 3'd0, 5'd2, OP_IMM);
                        illegal = sp16 == 12'd0;
                    end else begin                                                  // c.lui
                        out = {{15{c[12]}}, c[6:2], rd, LUI};
                        illegal = {c[12], c[6:2]} == 6'd0;
                    end
                5'b01_100:
                    case (c[11:10])
                        2'b00: begin out = {7'b0000000, c[6:2], rsp, 3'd5, rsp, OP_IMM}; illegal = c[12]; end  // c.srli
                        2'b01: begin out = {7'b0100000, c[6:2], rsp, 3'd5, rsp, OP_IMM}; illegal = c[12]; end  // c.srai
                        2'b10: out = itype(imm6, rsp, 3'd7, rsp, OP_IMM);                                     // c.andi
                        default: begin
                            illegal = c[12];
                            case (c[6:5])
                                2'b00: out = rtype(7'b0100000, rdp, rsp, 3'd0, rsp);  // c.sub
                                2'b01: out = rtype(7'b0000000, rdp, rsp, 3'd4, rsp);  // c.xor
                                2'b10: out = rtype(7'b0000000, rdp, rsp, 3'd6, rsp);  // c.or
                                default: out = rtype(7'b0000000, rdp, rsp, 3'd7, rsp); // c.and
                            endcase
                        end
                    endcase
                5'b01_101: out = jtype(joff, 5'd0);                                 // c.j
                5'b01_110: out = btype(boff, rsp, 3'd0);                            // c.beqz
                5'b01_111: out = btype(boff, rsp, 3'd1);                            // c.bnez
                5'b10_000: begin                                                    // c.slli
                    out = {7'b0000000, c[6:2], rd, 3'd1, rd, OP_IMM};
                    illegal = c[12];
                end
                5'b10_010: begin                                                    // c.lwsp
                    out = itype(lwsp, 5'd2, 3'd2, rd, LOAD);
                    illegal = rd == 5'd0;
                end
                5'b10_100:
                    if (!c[12]) begin
                        if (rs2 == 5'd0) begin                                      // c.jr
                            out = itype(12'd0, rd, 3'd0, 5'd0, JALR);
                            illegal = rd == 5'd0;
                        end else
                            out = rtype(7'd0, rs2, 5'd0, 3'd0, rd);                 // c.mv
                    end else begin
                        if (rs2 == 5'd0 && rd == 5'd0)
                            out = 32'h0010_0073;                                    // c.ebreak
                        else if (rs2 == 5'd0)
                            out = itype(12'd0, rd, 3'd0, 5'd1, JALR);               // c.jalr
                        else
                            out = rtype(7'd0, rs2, rd, 3'd0, rd);                   // c.add
                    end
                5'b10_110: out = stype(swsp, rs2, 5'd2, 3'd2);                      // c.swsp
                default: illegal = 1'b1;
            endcase
            if (c == 16'h0000) illegal = 1'b1;
        end
    end
endmodule

`default_nettype wire
