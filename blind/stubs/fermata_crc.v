// Port stub for fermata_crc (specs/crc.md). Ports only, no behaviour.
`default_nettype none
module fermata_crc (
    input  wire [31:0] state,
    input  wire [31:0] poly,
    input  wire [1:0]  nsel,
    input  wire        msb,
    output wire [31:0] out
);
endmodule
`default_nettype wire
