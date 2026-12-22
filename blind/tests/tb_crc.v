// Testbench for fermata_crc: PASS/FAIL lines in the format of README.md.
//
// Checks:
//   crc_random             random state/poly/nsel/msb against a bit model
//   crc_catalogue_8step    the five catalogue check values over "123456789"
//   crc_catalogue_4step    with 8/4/2/1 block steps per call
//   crc_catalogue_2step
//   crc_catalogue_1step
//
// Catalogue vectors carry init, the poly laid out for the direction, msb,
// xorout, the final right shift and the published check value; the testbench
// applies init, the data, the steps and the final xor itself.
`timescale 1ns/1ps
`default_nettype none

module tb_crc;

    reg  [31:0] state;
    reg  [31:0] poly;
    reg  [1:0]  nsel;
    reg         msb;
    wire [31:0] out;

    fermata_crc dut (
        .state(state), .poly(poly), .nsel(nsel), .msb(msb), .out(out));

    reg [1023:0] vecdir;
    reg [1023:0] fname;
    reg [1023:0] check_name;
    reg [1023:0] algname;

    integer checks_passed;
    integer fails;
    integer fd;
    integer count;
    integer m;
    integer k;
    integer j;
    integer mode;
    integer nsteps;
    integer nsel_v;
    integer calls;
    integer msb_i;
    integer shift;

    reg [31:0] exp_out;
    reg [31:0] init;
    reg [31:0] xorout;
    reg [31:0] check;
    reg [31:0] value;
    reg [31:0] s;
    reg [7:0]  msg [0:8];

    task finish_check;
        begin
            if (fails == 0) begin
                $display("PASS %0s", check_name);
                checks_passed = checks_passed + 1;
            end else begin
                $display("FAIL %0s: %0d failing vectors", check_name, fails);
            end
            fails = 0;
        end
    endtask

    task open_vectors;
        input [1023:0] base;
        begin
            $sformat(fname, "%0s/%0s", vecdir, base);
            fd = $fopen(fname, "r");
        end
    endtask

    initial begin
        checks_passed = 0;
        fails = 0;

        msg[0] = "1"; msg[1] = "2"; msg[2] = "3";
        msg[3] = "4"; msg[4] = "5"; msg[5] = "6";
        msg[6] = "7"; msg[7] = "8"; msg[8] = "9";

        if (!$value$plusargs("VECDIR=%s", vecdir))
            vecdir = "tests/vectors";

        // ------------------------------------------------------------------
        check_name = "crc_random";
        open_vectors("vec_crc_random.txt");
        if (fd == 0) begin
            $display("FAIL %0s: cannot open vector file", check_name);
        end else begin
            count = 0;
            while ($fscanf(fd, "%h %h %d %d %h\n",
                           state, poly, nsel, msb, exp_out) == 5) begin
                #1;
                if (out !== exp_out) begin
                    if (fails < 20)
                        $display("FAIL %0s: state=%08x poly=%08x nsel=%0d msb=%0d expected=%08x got=%08x",
                                 check_name, state, poly, nsel, msb, exp_out, out);
                    fails = fails + 1;
                end
                count = count + 1;
            end
            $fclose(fd);
            if (count != 20000) begin
                $display("FAIL %0s: read %0d vectors, expected 20000",
                         check_name, count);
                fails = fails + 1;
            end
            finish_check;
        end

        // ------------------------------------------------------------------
        // The catalogue checks: one row per algorithm, driven 8 bits per
        // byte with 8, 4, 2 or 1 steps per block call.
        for (mode = 0; mode < 4; mode = mode + 1) begin
            case (mode)
                0: begin nsteps = 8; nsel_v = 3; end
                1: begin nsteps = 4; nsel_v = 2; end
                2: begin nsteps = 2; nsel_v = 1; end
                default: begin nsteps = 1; nsel_v = 0; end
            endcase
            calls = 8 / nsteps;
            $sformat(check_name, "crc_catalogue_%0dstep", nsteps);
            $sformat(fname, "%0s/vec_crc_check_%0d.txt", vecdir, nsteps);
            fd = $fopen(fname, "r");
            if (fd == 0) begin
                $display("FAIL %0s: cannot open vector file", check_name);
            end else begin
                count = 0;
                while ($fscanf(fd, "%s %h %h %d %h %d %h\n",
                               algname, init, poly, msb_i, xorout, shift,
                               check) == 7) begin
                    nsel = nsel_v[1:0];
                    msb  = msb_i[0];
                    s = init;
                    for (k = 0; k < 9; k = k + 1) begin
                        if (msb)
                            s = s ^ ({24'b0, msg[k]} << 24);
                        else
                            s = s ^ {24'b0, msg[k]};
                        for (j = 0; j < calls; j = j + 1) begin
                            state = s;
                            #1;
                            s = out;
                        end
                    end
                    value = msb ? ((s >> shift) ^ xorout)
                                : (s ^ xorout);
                    if (value !== check) begin
                        if (fails < 20)
                            $display("FAIL %0s: algo=%0s expected=%08x got=%08x",
                                     check_name, algname, check, value);
                        fails = fails + 1;
                    end
                    count = count + 1;
                end
                $fclose(fd);
                if (count != 5) begin
                    $display("FAIL %0s: read %0d vectors, expected 5",
                             check_name, count);
                    fails = fails + 1;
                end
                finish_check;
            end
        end
    end

endmodule
`default_nettype wire
