// fermata_crc -- CRC step unit for the pe.crc instruction.
//
// Contract: specs/crc.md.  Combinational: apply 1, 2, 4 or 8 single-bit
// steps to the CRC register.  msb = 0 shifts right (reflected, LSB first),
// msb = 1 shifts left (MSB first).  All shifts are 32-bit logical shifts;
// the bit shifted out is dropped and the polynomial is xored in when that
// bit is set.  Data bits never reach this block: firmware xors them into
// `state` before stepping.
`default_nettype none
module fermata_crc (
    input  wire [31:0] state,
    input  wire [31:0] poly,
    input  wire [1:0]  nsel,
    input  wire        msb,
    output wire [31:0] out
);

    function [31:0] crc_step;
        input [31:0] s;
        input [31:0] p;
        input        up;
        begin
            crc_step = up ? ((s << 1) ^ ({32{s[31]}} & p))
                          : ((s >> 1) ^ ({32{s[0]}}  & p));
        end
    endfunction

    wire [31:0] s1 = crc_step(state, poly, msb);
    wire [31:0] s2 = crc_step(s1, poly, msb);
    wire [31:0] s3 = crc_step(s2, poly, msb);
    wire [31:0] s4 = crc_step(s3, poly, msb);
    wire [31:0] s5 = crc_step(s4, poly, msb);
    wire [31:0] s6 = crc_step(s5, poly, msb);
    wire [31:0] s7 = crc_step(s6, poly, msb);
    wire [31:0] s8 = crc_step(s7, poly, msb);

    assign out = (nsel == 2'd0) ? s1 :
                 (nsel == 2'd1) ? s2 :
                 (nsel == 2'd2) ? s4 : s8;

endmodule
`default_nettype wire
