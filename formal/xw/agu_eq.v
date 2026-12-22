// The carry-select address against a + sext(off), for every a and off
module agu_eq (input wire [31:0] a, input wire [11:0] off, output wire ok);
    wire [12:0] addr_lo = {1'b0, a[11:0]} + {1'b0, off};
    wire [19:0] addr_hi = addr_lo[12] == off[11] ? a[31:12] : addr_lo[12] ? a[31:12] + 20'd1 : a[31:12] - 20'd1;
    wire [31:0] addr = {addr_hi, addr_lo[11:0]};
    assign ok = addr == a + {{20{off[11]}}, off};
endmodule
