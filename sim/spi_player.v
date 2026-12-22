// A SPI host that plays one transaction at a time, mode 0, on its own time
// base (no relation to the chip's clock): chip select low, NTX bytes out, NRX
// bytes in, chip select high. sim/test_gallery3.py drives it from serprog
// requests, so flashrom talks to the simulated chip.
`timescale 1ns / 1ps
`default_nettype none

module spi_player #(parameter N = 520) (
    input  wire go,                      // a change from 0 to 1 starts one
    input  wire [8*N-1:0] tx,            // byte k in bits 8k+7..8k
    input  wire [15:0] ntx,
    input  wire [15:0] nrx,
    input  wire [31:0] half_ns,          // half an SCK period
    output reg  done,
    output reg  [8*N-1:0] rx,
    output reg  sck,
    output reg  mosi,
    output reg  cs_n,
    input  wire miso
);
    initial begin done = 1'b1; rx = 0; sck = 1'b0; mosi = 1'b0; cs_n = 1'b1; end
    integer k, b;
    reg [7:0] sh;
    always @(posedge go) begin
        done = 1'b0;
        cs_n = 1'b0;
        for (k = 0; k < ntx + nrx; k = k + 1) begin
            sh = 8'd0;
            for (b = 7; b >= 0; b = b - 1) begin
                mosi = k < ntx ? tx[8*k + b] : 1'b0;
                #(half_ns);
                sh = {sh[6:0], miso};    // sampled just before the edge rises
                sck = 1'b1;
                #(half_ns);
                sck = 1'b0;
            end
            if (k >= ntx) rx[8*(k - ntx) +: 8] = sh;
        end
        #(half_ns);
        cs_n = 1'b1;
        mosi = 1'b0;
        #(2 * half_ns);
        done = 1'b1;
    end
endmodule

`default_nettype wire
