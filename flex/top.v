// The chip exactly as built (every hart boots halted), its pads, and two debug
// signals for the log. No device models: the benches in p/*/t.py are the peers.
`default_nettype none
module flex_top (
    input  wire clk, rst_n,
    input  wire [7:0] ui, uio_in,
    output wire [7:0] uo, uio_out, uio_oe,
    output wire [3:0] halted, req_halt
);
    tt_um_estirner_fermata chip (.ui_in(ui), .uo_out(uo), .uio_in(uio_in), .uio_out(uio_out),
                                 .uio_oe(uio_oe), .ena(1'b1), .clk(clk), .rst_n(rst_n));
    assign halted = chip.soc.halted;
    assign req_halt = chip.soc.req_halt;
endmodule
`default_nettype wire
