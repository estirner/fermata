// pe.crc: n = 1, 2, 4 or 8 steps of a CRC. Only a right-shifting (reflected)
// engine exists; MSB-first CRCs reverse the state and polynomial on the way in
// and the result on the way out, which is wiring plus three 32-bit muxes.
// Firmware XORs data bits into the state before stepping.
`default_nettype none
module fermata_crc (
    input  wire [31:0] state,
    input  wire [31:0] poly,
    input  wire [1:0]  nsel,
    input  wire        msb,
    output wire [31:0] out
);
    function [31:0] rev(input [31:0] x);
        integer k;
        for (k = 0; k < 32; k = k + 1) rev[k] = x[31 - k];
    endfunction
    wire [31:0] s0 = msb ? rev(state) : state;
    wire [31:0] p = msb ? rev(poly) : poly;
    wire [31:0] s [0:8];
    assign s[0] = s0;
    genvar i;
    generate
        for (i = 0; i < 8; i = i + 1) begin : g
            assign s[i + 1] = {1'b0, s[i][31:1]} ^ (s[i][0] ? p : 32'd0);
        end
    endgenerate
    wire [31:0] r = nsel == 2'd0 ? s[1] : nsel == 2'd1 ? s[2] : nsel == 2'd2 ? s[4] : s[8];
    assign out = msb ? rev(r) : r;
endmodule
`default_nettype wire
