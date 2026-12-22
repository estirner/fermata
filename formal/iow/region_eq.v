// fermata_core's region bits against bits 31 and 16 of rs1 + sext(off), for
// every rs1 and off
module region_eq (input wire [31:0] a, input wire [11:0] off, output wire ok);
    wire [12:0] addr_lo = {1'b0, a[11:0]} + {1'b0, off};
    wire up31, dn31, up16, dn16;
    fermata_region region (.hi(a[31:12]), .up31(up31), .dn31(dn31), .up16(up16), .dn16(dn16));
    wire hi_same = addr_lo[12] == off[11];
    wire a31 = hi_same ? a[31] : addr_lo[12] ? up31 : dn31;
    wire a16 = hi_same ? a[16] : addr_lo[12] ? up16 : dn16;
    wire [31:0] addr = a + {{20{off[11]}}, off};
    assign ok = a31 == addr[31] && a16 == addr[16];
endmodule
