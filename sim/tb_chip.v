// Fermata as the device: its own USB on uio[0-1] (with the D- pull-up on
// uio[2]) against the harness's host model, its own 10BASE-T on uo[0-1] and
// ui[3], and JTAG through jtag_player as in tb_spike.v. The line idles at J
// only while the chip drives the pull-up; otherwise the host's pull-downs
// give SE0 (detached).
`timescale 1ns / 1ps
`default_nettype none

module tb_chip #(parameter [3:0] BOOT_HALTED = 4'b0000, parameter JTAG_HALF = 8,
                 parameter real CLK_HALF_NS = 8.333, parameter JP_N = 2048) (
    input  wire rst_n,
    input  wire [4*JP_N-1:0] jp_cmds,
    input  wire [11:0] jp_ncmds,
    input  wire jp_go,
    output wire jp_done,
    output wire [JP_N-1:0] jp_results,
    output wire [11:0] jp_nresults,
    output wire tck,
    output wire tms,
    output wire tdi,
    output wire tdo,
    input  wire host_oe,
    input  wire host_dp,
    input  wire host_dm,
    output wire line_dp,
    output wire line_dm,
    output wire contention,
    output wire attached,
    input  wire eth_rx,
    output wire td_p,
    output wire td_n,
    input  wire [3:0] ui_hi,         // ui[7:4]
    output wire [6:0] gpio,
    output wire sda,
    output wire scl,
    output wire req_halt0,           // the debug module's halt request to hart 0 (RTL only; 0 at gate level)
    output wire halted0,
    input  wire [4:0] od_ext,        // the bench's own pulls on the open-drain buses uio[3-7] (1 pulls low)
    input  wire sp_en,               // gallery3: the SPI host (spi_player) holds ui[4-6]
    input  wire sp_go,
    input  wire [8*520-1:0] sp_tx,
    input  wire [15:0] sp_ntx,
    input  wire [15:0] sp_nrx,
    input  wire [31:0] sp_half,
    output wire sp_done,
    output wire [8*520-1:0] sp_rx
);
    reg clk = 1'b0;
    always #(CLK_HALF_NS) clk = ~clk;

    jtag_player #(.HALF(JTAG_HALF), .N(JP_N)) jp (
        .clk(clk), .cmds(jp_cmds), .ncmds(jp_ncmds), .go(jp_go), .done(jp_done),
        .results(jp_results), .nresults(jp_nresults), .tck(tck), .tms(tms), .tdi(tdi), .tdo(tdo));

    wire [7:0] uo_out, uio_out, uio_oe;
    // uio[3-7] are open-drain buses with pull-ups (I2C SDA and SCL on 3 and 4):
    // a pad reads what drives it, else 1
    reg ow_pull = 1'b0;               // the bench's 1-Wire device pulling uio[6] (below)
    wire [4:0] od_bus = (~uio_oe[7:3] | uio_out[7:3]) & ~od_ext & ~{1'b0, ow_pull, 3'b000};
    wire can_bus = od_bus[2];        // uio[5]: the gallery's CAN bus
    wire spi_cs = uo_out[5];

    // A SPI flash that answers its JEDEC ID read (0x9f -> ef 40 18), mode 0:
    // SCK uo[3], MOSI uo[4], CS uo[5], MISO into ui[5] (the gallery image)
    reg [7:0] sf_cmd = 8'd0;
    reg [3:0] sf_n = 4'd0;
    reg [23:0] sf_out = 24'd0;
    reg sf_act = 1'b0;
    always @(posedge uo_out[3] or posedge uo_out[5])
        if (uo_out[5]) sf_n <= 4'd0;
        else begin
            sf_cmd <= {sf_cmd[6:0], uo_out[4]};
            if (sf_n != 4'd15) sf_n <= sf_n + 4'd1;
        end
    always @(negedge uo_out[3] or posedge uo_out[5])
        if (uo_out[5]) sf_act <= 1'b0;
        else if (sf_n == 4'd8 && sf_cmd == 8'h9f) begin sf_out <= 24'hef4018; sf_act <= 1'b1; end
        else if (sf_act) sf_out <= {sf_out[22:0], 1'b0};
    wire sf_miso = sf_act & sf_out[23];

    // gallery3: a SPI host on lane 0 (SCK ui[4], MOSI ui[5], CS ui[6], MISO
    // uo[2]) and a second flash chip for lane 1, the master (SCK uio[5], CS
    // uio[6], MOSI uo[3], MISO ui[7]): 1 KB of a Winbond W25Q128 (ef 40 18)
    // that reads (03), writes enabled (06) pages (02) and reports status (05)
    wire sp_sck, sp_mosi, sp_cs_n;
    spi_player #(.N(520)) sp (.go(sp_go), .tx(sp_tx), .ntx(sp_ntx), .nrx(sp_nrx), .half_ns(sp_half), .done(sp_done),
                              .rx(sp_rx), .sck(sp_sck), .mosi(sp_mosi), .cs_n(sp_cs_n), .miso(uo_out[2]));
    wire fl_sck = od_bus[2], fl_cs = od_bus[3], fl_si = uo_out[3];
    reg [7:0] fl_mem [0:1023];
    reg [7:0] fl_cmd = 8'd0, fl_sh = 8'd0, fl_out = 8'd0;
    reg [23:0] fl_a = 24'd0;
    reg [12:0] fl_n = 13'd0;
    reg fl_wel = 1'b0, fl_drive = 1'b0;
    integer fi;
    initial for (fi = 0; fi < 1024; fi = fi + 1) fl_mem[fi] = fi[7:0] ^ {fi[1:0], 6'h2a} ^ 8'h5c;
    always @(posedge fl_sck or posedge fl_cs)
        if (fl_cs) begin
            if (fl_n == 13'd8 && fl_cmd == 8'h06) fl_wel <= 1'b1;
            if (fl_n > 13'd32 && fl_cmd == 8'h02) fl_wel <= 1'b0;
            fl_n <= 13'd0;
        end else begin
            fl_sh <= {fl_sh[6:0], fl_si};
            fl_n <= fl_n + 13'd1;
            if (fl_n == 13'd7) fl_cmd <= {fl_sh[6:0], fl_si};
            if (fl_n >= 13'd8 && fl_n < 13'd32) fl_a <= {fl_a[22:0], fl_si};
            if (fl_n >= 13'd32 && fl_n[2:0] == 3'd7) begin
                if (fl_cmd == 8'h02 && fl_wel) fl_mem[fl_a[9:0]] <= {fl_sh[6:0], fl_si};
                fl_a <= fl_a + 24'd1;
            end
        end
    always @(negedge fl_sck or posedge fl_cs)
        if (fl_cs) fl_drive <= 1'b0;
        else if (fl_n[2:0] == 3'd0 && fl_n != 13'd0) begin
            fl_drive <= fl_cmd == 8'h9f || fl_cmd == 8'h05 || (fl_cmd == 8'h03 && fl_n >= 13'd32);
            fl_out <= fl_cmd == 8'h9f ? (fl_n == 13'd8 ? 8'hef : fl_n == 13'd16 ? 8'h40 : 8'h18) :
                      fl_cmd == 8'h05 ? {6'd0, fl_wel, 1'b0} : fl_mem[fl_a[9:0]];
        end else fl_out <= {fl_out[6:0], 1'b0};
    wire fl_so = fl_drive & fl_out[7];

    wire spi_host = sp_en === 1'b1;
    wire [7:0] ui_pads = {ui_hi[3] | fl_so, spi_host ? sp_cs_n : ui_hi[2], spi_host ? sp_mosi : ui_hi[1] | sf_miso,
                          spi_host ? sp_sck : ui_hi[0], eth_rx, tdi, tms, tck};

    // A 1-Wire device on uio[6] (gallery2): a presence pulse after a reset
    // (low for 400 us or more), then READ ROM (0x33) answered with a
    // DS18B20-style ROM, LSB first: family 0x28, serial de ad be ef 01 02,
    // Dallas CRC-8 0x72. Clocked at 60 MHz; it samples a written bit 30 us
    // after the master's falling edge and holds a 0 for 30 us in a read slot.
    localparam [63:0] OW_ROM = 64'h720201efbeadde28;
    localparam integer OW_US = 60;
    reg ow_prev = 1'b1;
    reg [2:0] ow_st = 3'd0;             // 0 idle, 1 presence wait, 2 presence, 3 command, 4 ROM
    reg [31:0] ow_low = 32'd0, ow_t = 32'd0;
    reg [6:0] ow_n = 7'd0;
    reg [7:0] ow_cmd = 8'd0;
    reg ow_slot = 1'b0;                 // timing a slot from the master's falling edge
    wire ow_line = od_bus[3];
    always @(posedge clk) begin
        ow_prev <= ow_line;
        ow_low <= ow_line ? 32'd0 : ow_low + 32'd1;
        if (ow_line && !ow_prev && ow_low >= 400 * OW_US && !ow_pull) begin
            ow_st <= 3'd1; ow_t <= 32'd0; ow_slot <= 1'b0;     // a reset ended
        end else case (ow_st)
            3'd1: if (ow_t == 30 * OW_US) begin ow_pull <= 1'b1; ow_st <= 3'd2; ow_t <= 32'd0; end
                  else ow_t <= ow_t + 32'd1;
            3'd2: if (ow_t == 120 * OW_US) begin ow_pull <= 1'b0; ow_st <= 3'd3; ow_n <= 7'd0; end
                  else ow_t <= ow_t + 32'd1;
            3'd3, 3'd4: begin
                if (!ow_slot && !ow_line && ow_prev && !ow_pull) begin
                    ow_slot <= 1'b1; ow_t <= 32'd0;
                    if (ow_st == 3'd4 && !OW_ROM[ow_n[5:0]]) ow_pull <= 1'b1;   // a 0 in a read slot
                end else if (ow_slot) begin
                    ow_t <= ow_t + 32'd1;
                    if (ow_t == 30 * OW_US) begin
                        ow_slot <= 1'b0;
                        ow_pull <= 1'b0;
                        ow_n <= ow_n + 7'd1;
                        if (ow_st == 3'd3) begin
                            ow_cmd <= {ow_line, ow_cmd[7:1]};
                            if (ow_n == 7'd7) begin
                                ow_n <= 7'd0;
                                ow_st <= {ow_line, ow_cmd[7:1]} == 8'h33 ? 3'd4 : 3'd0;
                            end
                        end else if (ow_n == 7'd63) ow_st <= 3'd0;
                    end
                end
            end
            default: ;
        endcase
    end
    wire [7:0] uio_in = {od_bus, uio_out[2], line_dm, line_dp};
`ifdef GL_TEST
    tt_um_estirner_fermata chip (
`else
    tt_um_estirner_fermata #(.BOOT_HALTED(BOOT_HALTED)) chip (
`endif
        .ui_in(ui_pads), .uo_out(uo_out), .uio_in(uio_in), .uio_out(uio_out),
        .uio_oe(uio_oe), .ena(1'b1), .clk(clk), .rst_n(rst_n));
    assign tdo = uo_out[7];
    assign gpio = uo_out[6:0];
    assign td_p = uo_out[0];
    assign td_n = uo_out[1];

    wire dev_oe = uio_oe[0];
    assign attached = uio_oe[2] && uio_out[2];
    assign line_dp = dev_oe ? uio_out[0] : host_oe ? host_dp : 1'b0;
    assign line_dm = dev_oe ? uio_out[1] : host_oe ? host_dm : attached;
    assign contention = dev_oe & host_oe;
    assign sda = od_bus[0];
    assign scl = od_bus[1];
`ifdef GL_TEST
    assign req_halt0 = 1'b0;
    assign halted0 = 1'b0;
`else
    assign req_halt0 = chip.soc.req_halt[0];
    assign halted0 = chip.soc.halted[0];
`endif

    // Firmware images, preloaded into the SRAM models
    string f;
    initial begin
`ifdef GL_TEST
        if ($value$plusargs("imem_even=%s", f)) $readmemh(f, chip.\soc.imem_even .i_SRAM_1P_behavioral_bm_bist.memory);
        if ($value$plusargs("imem_odd=%s", f)) $readmemh(f, chip.\soc.imem_odd .i_SRAM_1P_behavioral_bm_bist.memory);
        if ($value$plusargs("dmem=%s", f)) $readmemh(f, chip.\soc.dmem .i_SRAM_1P_behavioral_bm_bist.memory);
`else
        if ($value$plusargs("imem_even=%s", f)) $readmemh(f, chip.soc.imem_even.i_SRAM_1P_behavioral_bm_bist.memory);
        if ($value$plusargs("imem_odd=%s", f)) $readmemh(f, chip.soc.imem_odd.i_SRAM_1P_behavioral_bm_bist.memory);
        if ($value$plusargs("dmem=%s", f)) $readmemh(f, chip.soc.dmem.i_SRAM_1P_behavioral_bm_bist.memory);
`endif
    end

    // The wire log (+WIRELOG=path): every change of the pads, the halt
    // requests and the halted flags, one line "<ns> <hex>" each, for
    // sim/wirelog.py to turn into a VCD that sigrok's decoders read
    integer wl_fd = 0;
    string wl_name;
    reg [31:0] wl_prev = 32'd0;
`ifdef GL_TEST
    wire [7:0] wl_dbg = 8'd0;
`else
    wire [7:0] wl_dbg = {chip.soc.halted, chip.soc.req_halt};
`endif
    wire [31:0] wl_now = {wl_dbg, ui_pads, uio_in, uo_out};
    initial if ($value$plusargs("WIRELOG=%s", wl_name)) wl_fd = $fopen(wl_name, "w");
    always @(posedge clk)
        if (wl_fd != 0 && wl_now != wl_prev) begin
            $fwrite(wl_fd, "%0d %h\n", $time, wl_now);
            $fflush(wl_fd);              // the test reads it while the simulation runs
            wl_prev <= wl_now;
        end

`ifdef DUMP
    initial begin
        $dumpfile("tb_chip.fst");
        $dumpvars(0, tb_chip);
    end
`endif
endmodule

`default_nettype wire
