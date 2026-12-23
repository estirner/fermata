// Fermata on an ECPIX-5 (LambdaConcept; Lattice ECP5-5G, speed grade 8): the
// chip's Verilog as it is, with fpga/sram.v for its SRAMs, at 60 MHz from the
// board's 100. The first three Pmod headers are Tiny Tapeout's three: ui, uo,
// uio (fpga/ecpix5.lpf). JTAG is on ui[0-2] and uo[7], as on the chip.
`default_nettype none
module ecpix5 (
    input  wire       clk100,
    input  wire       rst_button_n,
    input  wire [7:0] ui,
    output wire [7:0] uo,
    inout  wire [7:0] uio
);
    wire clk, locked;
    (* FREQUENCY_PIN_CLKI="100" *) (* FREQUENCY_PIN_CLKOP="60" *)
    (* ICP_CURRENT="12" *) (* LPF_RESISTOR="8" *) (* MFG_ENABLE_FILTEROPAMP="1" *) (* MFG_GMCREF_SEL="2" *)
    EHXPLLL #(                          // 100 MHz / 5 * 3 = 60 MHz (ecppll -i 100 -o 60)
        .PLLRST_ENA("DISABLED"), .INTFB_WAKE("DISABLED"), .STDBY_ENABLE("DISABLED"), .DPHASE_SOURCE("DISABLED"),
        .OUTDIVIDER_MUXA("DIVA"), .OUTDIVIDER_MUXB("DIVB"), .OUTDIVIDER_MUXC("DIVC"), .OUTDIVIDER_MUXD("DIVD"),
        .CLKI_DIV(5), .CLKOP_ENABLE("ENABLED"), .CLKOP_DIV(10), .CLKOP_CPHASE(4), .CLKOP_FPHASE(0),
        .FEEDBK_PATH("CLKOP"), .CLKFB_DIV(3)
    ) pll (
        .RST(1'b0), .STDBY(1'b0), .CLKI(clk100), .CLKOP(clk), .CLKFB(clk), .LOCK(locked),
        .PHASESEL0(1'b0), .PHASESEL1(1'b0), .PHASEDIR(1'b1), .PHASESTEP(1'b1), .PHASELOADREG(1'b1),
        .PLLWAKESYNC(1'b0), .ENCLKOP(1'b0)
    );

    // Reset must start high and fall: some flip-flops see no clock while it is low
    reg [9:0] up = 10'd0;
    always @(posedge clk or negedge locked)
        if (!locked) up <= 10'd0;
        else if (!rst_button_n) up <= 10'd512;
        else if (!(&up)) up <= up + 10'd1;
    reg rst_n = 1'b1;
    always @(posedge clk) rst_n <= up < 10'd256 || &up;

    wire [7:0] uio_out, uio_oe, uio_in;
    tt_um_estirner_fermata chip (
        .ui_in(ui), .uo_out(uo),
        .uio_in(uio_in), .uio_out(uio_out), .uio_oe(uio_oe),
        .ena(1'b1), .clk(clk), .rst_n(rst_n)
    );
    genvar i;
    generate for (i = 0; i < 8; i = i + 1) begin : pad
        BB io (.I(uio_out[i]), .T(!uio_oe[i]), .O(uio_in[i]), .B(uio[i]));
    end endgenerate
endmodule
`default_nettype wire
