// Plays a batch of JTAG pin commands into the chip, so that Python touches
// the simulator once per batch instead of once per TCK edge. Each command is
// 4 bits: {sample, tck, tms, tdi}. A sample command stores TDO in the next
// result bit and takes one clock; any other command drives the pins and,
// when it changes TCK, holds them for HALF clocks. A toggle on `go` starts a
// batch of `ncmds` commands; `done` toggles when it ends.
`default_nettype none

module jtag_player #(parameter HALF = 8, parameter N = 2048, parameter W = 12) (
    input  wire           clk,
    input  wire [4*N-1:0] cmds,
    input  wire [W-1:0]   ncmds,
    input  wire           go,
    output reg            done,
    output reg  [N-1:0]   results,
    output reg  [W-1:0]   nresults,
    output reg            tck,
    output reg            tms,
    output reg            tdi,
    input  wire           tdo
);
    reg          go_seen, busy;
    reg [W-1:0]  idx;
    reg [7:0]    hold;
    wire [3:0]   c = cmds[idx * 4 +: 4];

    initial begin
        done = 1'b0; go_seen = 1'b0; busy = 1'b0; idx = 0; hold = 0; nresults = 0;
        results = {N{1'b0}}; tck = 1'b0; tms = 1'b1; tdi = 1'b0;
    end

    always @(posedge clk) begin
        if (!busy) begin
            if (go != go_seen) begin
                go_seen <= go;
                busy <= 1'b1;
                idx <= 0;
                nresults <= 0;
            end
        end else if (hold != 0) begin
            hold <= hold - 8'd1;
        end else if (idx == ncmds) begin
            busy <= 1'b0;
            done <= ~done;
        end else begin
            if (c[3]) begin
                results[nresults] <= tdo;
                nresults <= nresults + 1'b1;
            end else begin
                tms <= c[1];
                tdi <= c[0];
                tck <= c[2];
                if (c[2] != tck) hold <= HALF - 1;
            end
            idx <= idx + 1'b1;
        end
    end
endmodule

`default_nettype wire
