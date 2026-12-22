// The RISC-V architecture tests (ACT4, built in fermata-verif/arch) on the
// chip's RTL with 64 KB SRAMs (FERMATA_ARCH_MEM). Hart 0 runs the test; harts
// 1-3 stay halted. A test ends with ebreak, which halts the hart (the chip
// has no trap vector), after writing 1 (pass) or another value to data
// address 0xfff0. sim/arch_run.py builds this once and runs every ELF.
`timescale 1ns / 1ps
`default_nettype none

module tb_arch;
    reg clk = 1'b0;
    always #8.333 clk = ~clk;
    reg rst_n = 1'b1;
    wire [7:0] uo_out, uio_out, uio_oe;
    tt_um_estirner_fermata #(.BOOT_HALTED(4'b1110)) chip (
        .ui_in(8'b0000_0010), .uo_out(uo_out), .uio_in(8'd0), .uio_out(uio_out), .uio_oe(uio_oe),
        .ena(1'b1), .clk(clk), .rst_n(rst_n));       // JTAG idle: TCK 0, TMS 1

    string f;
    integer maxcyc = 20_000_000, n = 0;
    initial begin
        if ($value$plusargs("imem_even=%s", f)) $readmemh(f, chip.soc.imem_even.memory);
        if ($value$plusargs("imem_odd=%s", f)) $readmemh(f, chip.soc.imem_odd.memory);
        if ($value$plusargs("dmem=%s", f)) $readmemh(f, chip.soc.dmem.memory);
        if (!$value$plusargs("maxcyc=%d", maxcyc)) maxcyc = 20_000_000;
        #1 rst_n = 1'b0;               // a real falling edge
        #1000 rst_n = 1'b1;
    end
    always @(posedge clk) if (rst_n) begin
        n <= n + 1;
        if (chip.soc.halted[0] && n > 100) begin
            $display("ARCH result=%08x detail=%08x cycles=%0d pc=%05x", chip.soc.dmem.memory[16'hfff0 >> 2],
                     chip.soc.dmem.memory[16'hfff4 >> 2], n, chip.soc.core.dpc[0]);
            $finish;
        end
        if (n >= maxcyc) begin
            $display("ARCH timeout cycles=%0d", n);
            $finish;
        end
    end
endmodule
`default_nettype wire
