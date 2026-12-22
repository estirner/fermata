// The I/O block with accesses in W (fermata_io) against the one before it,
// which saw each access in X. The old block gets a stream of accesses, one
// per cycle at most, as the core before gave it; the new block gets the same
// accesses one cycle later, and as its read address the old access's address
// whenever the old access is a read (anything at other times). The read data
// must match in the cycle after every read, and the new block's pins must
// follow the old ones by one cycle. Proved for all time (k-induction).
module io_eq (
    input wire        clk,
    input wire [8:0]  addr, raddr_other,
    input wire        re, we,
    input wire [3:0]  be,
    input wire [31:0] wdata
);
    reg [1:0] cnt = 2'd0;
    always @(posedge clk) if (cnt != 2'd3) cnt <= cnt + 2'd1;
    wire rst_n = cnt != 2'd0;
    always @* assume (!(re && we));

    // The block before (fermata_soc.v at bd15365)
    reg [7:0]  o_gpio;
    reg [31:0] o_q;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            o_gpio <= 8'd0;
            o_q <= 32'd0;
        end else begin
            if (we && addr == 9'd0 && be[0]) o_gpio <= wdata[7:0];
            if (re) o_q <= addr == 9'd0 ? {24'd0, o_gpio} : 32'd0;
        end

    // The access one cycle later, and the old pins one cycle ago
    reg d_re = 1'b0, d_we = 1'b0;
    reg [8:0] d_addr = 9'd0; reg [3:0] d_be = 4'd0; reg [31:0] d_wdata = 32'd0;
    reg [7:0] d_gpio = 8'd0;
    always @(posedge clk) begin
        d_re <= rst_n && re;
        d_we <= rst_n && we;
        d_addr <= addr; d_be <= be; d_wdata <= wdata;
        d_gpio <= rst_n ? o_gpio : 8'd0;
    end

    wire [31:0] n_rdata;
    wire [7:0]  n_gpio;
    fermata_io io (
        .clk(clk), .rst_n(rst_n), .raddr(re ? addr : raddr_other), .addr(d_addr), .re(d_re), .we(d_we),
        .be(d_be), .wdata(d_wdata), .rdata(n_rdata), .gpio_out(n_gpio)
    );

    always @* if (rst_n) begin
        if (d_re) assert (n_rdata == o_q);
        assert (n_gpio == d_gpio);
    end
endmodule
