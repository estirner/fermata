// Generic testbench for fermata_lane: it runs one scenario from a command
// file, instantiates both lanes of the stub, checks the bus reads the
// generator expects and writes a per-cycle capture of both lanes for the
// protocol checker.
//
//   vvp tb_lane.vvp +STIM=<file> +CAP=<file> +NAME=<check name>
//
// Command file, one per line, six fields always present:
//
//   W <lane> <cycle> <addr> <data> 0       write (W stage at <cycle>)
//   R <lane> <cycle> <addr> <exp> <mask>   read: raddr at <cycle>, re the
//                                          next clock, rdata compared the
//                                          clock after
//   Q <lane> <cycle> <addr> <exp> <mask>   the same without the read strobe
//                                          (so no RXD pop)
//   X <lane> <cycle> <a> <b> 0         drive the line inputs from <cycle>
//   S <lane> <cycle> <sel> 0 0         drive rx_sel from <cycle> (1 = high)
//   L <lane> <cycle> <on> 0 0          from <cycle>, rx_b follows the
//                                      lane's own tx_b (a master routes its
//                                      clock pad back to its clock input)
//   K <lane> <cycle> <parked> 0 0      drive parked from <cycle>
//   P <lane> <cycle> <addr> <data> 0   queue a write to <addr>; the
//                                      testbench polls TXD (0x18) and issues
//                                      it as soon as it reports room, the way
//                                      firmware streams a long packet
//   T <lane> <cycle> 0 0 0             stop after <cycle>
//
// Capture, one line per cycle and lane: <cycle> <hex, lane 0> <hex, lane 1>,
// bits {rx_sel, parked, rx_b, rx_a, tx_oe, tx_a, tx_b, at_safe, trig,
// ev[3:0]}.
`timescale 1ns/1ps
`default_nettype none

module tb_lane;

    reg clk = 1'b0;
    always #5 clk = ~clk;

    reg         rst_n;
    reg  [31:0] cyc;

    reg  [15:0] cycle_i;

    // ---------------------------------------------------------------- lane 0
    reg  [4:0]  l0_raddr, l0_addr;
    reg         l0_re, l0_we;
    reg  [31:0] l0_wdata;
    wire [31:0] l0_rdata;
    reg         l0_rxa, l0_rxb, l0_rxs, l0_parked;
    reg         l0_loop;
    wire        l0_txa, l0_txb, l0_txoe, l0_at_safe, l0_trig;
    wire        l0_rxb_eff = l0_loop ? l0_txb : l0_rxb;
    wire [3:0]  l0_ev;

    fermata_lane #(.TXD_DEPTH(6), .RXD_DEPTH(8), .HAS_MBOX(1), .FULL(1))
    lane0 (
        .clk(clk), .rst_n(rst_n), .cycle(cycle_i),
        .raddr(l0_raddr), .addr(l0_addr), .re(l0_re), .we(l0_we),
        .wdata(l0_wdata), .rdata(l0_rdata),
        .rx_a(l0_rxa), .rx_b(l0_rxb_eff), .rx_sel(l0_rxs),
        .tx_a(l0_txa), .tx_b(l0_txb), .tx_oe(l0_txoe),
        .parked(l0_parked), .at_safe(l0_at_safe), .trig(l0_trig),
        .ev(l0_ev));

    // ---------------------------------------------------------------- lane 1
    reg  [4:0]  l1_raddr, l1_addr;
    reg         l1_re, l1_we;
    reg  [31:0] l1_wdata;
    wire [31:0] l1_rdata;
    reg         l1_rxa, l1_rxb, l1_rxs, l1_parked;
    reg         l1_loop;
    wire        l1_txa, l1_txb, l1_txoe, l1_at_safe, l1_trig;
    wire        l1_rxb_eff = l1_loop ? l1_txb : l1_rxb;
    wire [3:0]  l1_ev;

    fermata_lane #(.TXD_DEPTH(2), .RXD_DEPTH(2), .HAS_MBOX(0), .FULL(0))
    lane1 (
        .clk(clk), .rst_n(rst_n), .cycle(cycle_i),
        .raddr(l1_raddr), .addr(l1_addr), .re(l1_re), .we(l1_we),
        .wdata(l1_wdata), .rdata(l1_rdata),
        .rx_a(l1_rxa), .rx_b(l1_rxb_eff), .rx_sel(l1_rxs),
        .tx_a(l1_txa), .tx_b(l1_txb), .tx_oe(l1_txoe),
        .parked(l1_parked), .at_safe(l1_at_safe), .trig(l1_trig),
        .ev(l1_ev));

    // ------------------------------------------------------------- commands
    localparam MAXCMD = 40000;
    reg [7:0]   c_op   [0:MAXCMD-1];
    integer     c_lane [0:MAXCMD-1];
    integer     c_cyc  [0:MAXCMD-1];
    reg [31:0]  c_a    [0:MAXCMD-1];
    reg [31:0]  c_b    [0:MAXCMD-1];
    reg [31:0]  c_mask [0:MAXCMD-1];
    integer     ncmd, ptr;

    integer      nfail, nreport;
    reg [1023:0] name, stim, capfile, regfile;
    integer      sfd, cfd, rfd;
    integer      cap_lo, cap_hi;

    // pending "write when TXD reports room" queues
    localparam PQ = 8;
    reg [4:0]   l0_pq_addr [0:PQ-1];
    reg [31:0]  l0_pq_data [0:PQ-1];
    integer     l0_pq_rd, l0_pq_wr, l0_pq_n;
    reg [1:0]   l0_pst;
    reg [4:0]   l1_pq_addr [0:PQ-1];
    reg [31:0]  l1_pq_data [0:PQ-1];
    integer     l1_pq_rd, l1_pq_wr, l1_pq_n;
    reg [1:0]   l1_pst;

    reg [1:0]   l0_stage, l1_stage;
    reg         l0_peek, l1_peek;
    reg [4:0]   l0_rd_addr, l1_rd_addr;
    reg [31:0]  l0_rd_exp, l1_rd_exp, l0_rd_mask, l1_rd_mask;
    integer     k;

    task fail_read;
        input integer lane_n;
        input [4:0]   a;
        input [31:0]  exp;
        input [31:0]  msk;
        input [31:0]  val;
        begin
            nfail = nfail + 1;
            if (nreport < 20) begin
                $display("FAIL %0s: lane %0d cycle %0d read %02x expected=%08x got=%08x mask=%08x",
                         name, lane_n, cyc - 2, a, exp, val, msk);
                nreport = nreport + 1;
            end
        end
    endtask

    initial begin
        rst_n = 1'b0;
        cyc   = 32'd0;
        ptr   = 0;
        ncmd  = 0;
        nfail = 0;
        nreport = 0;
        k = 0;
        l0_raddr = 0; l0_addr = 0; l0_re = 0; l0_we = 0; l0_wdata = 0;
        l0_rxa = 0; l0_rxb = 0; l0_rxs = 1; l0_parked = 0; l0_loop = 0;
        l1_raddr = 0; l1_addr = 0; l1_re = 0; l1_we = 0; l1_wdata = 0;
        l1_rxa = 0; l1_rxb = 0; l1_rxs = 1; l1_parked = 0; l1_loop = 0;
        l0_stage = 2'd0; l1_stage = 2'd0;
        l0_peek = 1'b0; l1_peek = 1'b0;
        l0_pq_rd = 0; l0_pq_wr = 0; l0_pq_n = 0; l0_pst = 2'd0;
        l1_pq_rd = 0; l1_pq_wr = 0; l1_pq_n = 0; l1_pst = 2'd0;
        l0_rd_addr = 0; l1_rd_addr = 0;
        l0_rd_exp = 0; l1_rd_exp = 0; l0_rd_mask = 0; l1_rd_mask = 0;
        cfd = 0;
        rfd = 0;
        cycle_i = 0;
        if (!$value$plusargs("NAME=%s", name)) name = "lane";
        if (!$value$plusargs("STIM=%s", stim)) begin
            $display("FAIL %0s: no stimulus file", name);
            $finish;
        end
        if (!$value$plusargs("CAP=%s", capfile)) capfile = "capture.txt";
        if (!$value$plusargs("REGS=%s", regfile)) regfile = "regs.txt";
        if (!$value$plusargs("CLO=%d", cap_lo)) cap_lo = 0;
        if (!$value$plusargs("CHI=%d", cap_hi)) cap_hi = 2147483647;
        sfd = $fopen(stim, "r");
        if (sfd == 0) begin
            $display("FAIL %0s: cannot open %0s", name, stim);
            $finish;
        end
        while (ncmd < MAXCMD &&
               $fscanf(sfd, "%s %d %d %h %h %h\n",
                       c_op[ncmd], c_lane[ncmd], c_cyc[ncmd],
                       c_a[ncmd], c_b[ncmd], c_mask[ncmd]) == 6)
            ncmd = ncmd + 1;
        $fclose(sfd);
        cfd = $fopen(capfile, "w");
        rfd = $fopen(regfile, "w");
        if (ncmd == 0) begin
            $display("FAIL %0s: empty stimulus", name);
            $finish;
        end
    end

    always @(posedge clk) begin
        cyc = cyc + 1;
        cycle_i <= cyc[15:0];

        // one-clock strobes
        l0_we <= 1'b0; l1_we <= 1'b0;
        l0_re <= 1'b0; l1_re <= 1'b0;

        // read pipeline
        if (l0_stage == 2'd2) begin
            if (!l0_peek) begin
                l0_re    <= 1'b1;
                l0_addr  <= l0_rd_addr;
            end
            l0_stage <= 2'd1;
        end else if (l0_stage == 2'd1) begin
            if ((l0_rdata & l0_rd_mask) !== (l0_rd_exp & l0_rd_mask))
                fail_read(0, l0_rd_addr, l0_rd_exp, l0_rd_mask, l0_rdata);
            if (rfd != 0)
                $fdisplay(rfd, "%0d %0d %02x %08x", cyc, 0, l0_rd_addr,
                          l0_rdata);
            l0_stage <= 2'd0;
        end
        if (l1_stage == 2'd2) begin
            if (!l1_peek) begin
                l1_re    <= 1'b1;
                l1_addr  <= l1_rd_addr;
            end
            l1_stage <= 2'd1;
        end else if (l1_stage == 2'd1) begin
            if ((l1_rdata & l1_rd_mask) !== (l1_rd_exp & l1_rd_mask))
                fail_read(1, l1_rd_addr, l1_rd_exp, l1_rd_mask, l1_rdata);
            if (rfd != 0)
                $fdisplay(rfd, "%0d %0d %02x %08x", cyc, 1, l1_rd_addr,
                          l1_rdata);
            l1_stage <= 2'd0;
        end

        // poll TXD and push the queued entry once it reports room
        if (l0_pq_n != 0) begin
            case (l0_pst)
                2'd0: begin
                    l0_raddr <= 5'h18;
                    l0_pst   <= 2'd1;
                end
                2'd1: l0_pst <= 2'd2;
                default: begin
                    if (l0_rdata[3:0] != 4'd0) begin
                        l0_we    <= 1'b1;
                        l0_addr  <= l0_pq_addr[l0_pq_rd];
                        l0_wdata <= l0_pq_data[l0_pq_rd];
                        l0_pq_rd = (l0_pq_rd + 1) % PQ;
                        l0_pq_n  = l0_pq_n - 1;
                    end
                    l0_pst <= 2'd0;
                end
            endcase
        end
        if (l1_pq_n != 0) begin
            case (l1_pst)
                2'd0: begin
                    l1_raddr <= 5'h18;
                    l1_pst   <= 2'd1;
                end
                2'd1: l1_pst <= 2'd2;
                default: begin
                    if (l1_rdata[3:0] != 4'd0) begin
                        l1_we    <= 1'b1;
                        l1_addr  <= l1_pq_addr[l1_pq_rd];
                        l1_wdata <= l1_pq_data[l1_pq_rd];
                        l1_pq_rd = (l1_pq_rd + 1) % PQ;
                        l1_pq_n  = l1_pq_n - 1;
                    end
                    l1_pst <= 2'd0;
                end
            endcase
        end

        if (cyc == 32'd4) rst_n <= 1'b1;

        while (ptr < ncmd && c_cyc[ptr] <= cyc) begin
            case (c_op[ptr])
                "W": begin
                    if (c_lane[ptr] == 0) begin
                        l0_we    <= 1'b1;
                        l0_addr  <= c_a[ptr][4:0];
                        l0_wdata <= c_b[ptr];
                    end else begin
                        l1_we    <= 1'b1;
                        l1_addr  <= c_a[ptr][4:0];
                        l1_wdata <= c_b[ptr];
                    end
                end
                "R", "Q": begin
                    if (c_lane[ptr] == 0) begin
                        l0_raddr   <= c_a[ptr][4:0];
                        l0_rd_addr <= c_a[ptr][4:0];
                        l0_rd_exp  <= c_b[ptr];
                        l0_rd_mask <= c_mask[ptr];
                        l0_peek    <= (c_op[ptr] == "Q");
                        l0_stage   <= 2'd2;
                    end else begin
                        l1_raddr   <= c_a[ptr][4:0];
                        l1_rd_addr <= c_a[ptr][4:0];
                        l1_rd_exp  <= c_b[ptr];
                        l1_rd_mask <= c_mask[ptr];
                        l1_peek    <= (c_op[ptr] == "Q");
                        l1_stage   <= 2'd2;
                    end
                end
                "X": begin
                    if (c_lane[ptr] == 0) begin
                        l0_rxa <= c_a[ptr][0];
                        l0_rxb <= c_b[ptr][0];
                    end else begin
                        l1_rxa <= c_a[ptr][0];
                        l1_rxb <= c_b[ptr][0];
                    end
                end
                "S": begin
                    if (c_lane[ptr] == 0) begin
                        l0_rxs <= c_a[ptr][0];
                    end else begin
                        l1_rxs <= c_a[ptr][0];
                    end
                end
                "L": begin
                    if (c_lane[ptr] == 0) begin
                        l0_loop <= c_a[ptr][0];
                    end else begin
                        l1_loop <= c_a[ptr][0];
                    end
                end
                "P": begin
                    if (c_lane[ptr] == 0) begin
                        l0_pq_addr[l0_pq_wr] = c_a[ptr][4:0];
                        l0_pq_data[l0_pq_wr] = c_b[ptr];
                        l0_pq_wr = (l0_pq_wr + 1) % PQ;
                        l0_pq_n  = l0_pq_n + 1;
                        l0_pst   = 2'd0;
                    end else begin
                        l1_pq_addr[l1_pq_wr] = c_a[ptr][4:0];
                        l1_pq_data[l1_pq_wr] = c_b[ptr];
                        l1_pq_wr = (l1_pq_wr + 1) % PQ;
                        l1_pq_n  = l1_pq_n + 1;
                        l1_pst   = 2'd0;
                    end
                end
                "K": begin
                    if (c_lane[ptr] == 0) l0_parked <= c_a[ptr][0];
                    else                 l1_parked <= c_a[ptr][0];
                end
                "T": begin
                    if (cfd != 0) $fclose(cfd);
                    if (rfd != 0) $fclose(rfd);
                    cfd = 0;
                    rfd = 0;
                    $display("LANE_TB_DONE %0d", nfail);
                    $finish;
                end
                default: begin
                    $display("FAIL %0s: bad command", name);
                    nfail = nfail + 1;
                end
            endcase
            ptr = ptr + 1;
        end
    end

        always @(negedge clk) begin
        if (cfd != 0 && cyc >= cap_lo && cyc <= cap_hi) begin
            $fdisplay(cfd, "%0d %04x %04x",
                      cyc,
                      {l0_rxs, l0_parked, l0_rxb_eff, l0_rxa, l0_txoe,
                       l0_txa, l0_txb, l0_at_safe, l0_trig, l0_ev},
                      {l1_rxs, l1_parked, l1_rxb_eff, l1_rxa, l1_txoe,
                       l1_txa, l1_txb, l1_at_safe, l1_trig, l1_ev});
        end
    end

endmodule
`default_nettype wire
