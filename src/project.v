// Tiny Tapeout top for Fermata. Pins as in docs/architecture.md section 3.5:
// JTAG on ui[0-2] and uo[7]; every other pin through fermata_pins
// (docs/blocks/pins.md).
`default_nettype none

module tt_um_estirner_fermata #(
    parameter [3:0] BOOT_HALTED = 4'b1111
) (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);
    wire       tdo;
    wire [6:0] uo;

    fermata_soc #(.BOOT_HALTED(BOOT_HALTED)) soc (
        .clk(clk), .rst_n_in(rst_n),
        .tck(ui_in[0]), .tms(ui_in[1]), .tdi(ui_in[2]), .tdo(tdo),
        .ui_in(ui_in), .uio_in(uio_in), .uo_out(uo), .uio_out(uio_out), .uio_oe(uio_oe)
    );

    assign uo_out = {tdo, uo};

    wire _unused = &{ena, 1'b0};
endmodule

`default_nettype wire
