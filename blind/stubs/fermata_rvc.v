// Port stub for fermata_rvc (specs/rvc.md). Ports only, no behaviour.
`default_nettype none
module fermata_rvc (
    input  wire [31:0] in,
    output reg  [31:0] out,
    output wire        compressed,
    output reg         illegal
);
endmodule
`default_nettype wire
