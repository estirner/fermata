// Testbench for fermata_rvc: PASS/FAIL lines in the format of README.md.
//
// Checks:
//   rvc_pass_through  32-bit words (in[1:0] == 2'b11) pass through untouched
//   rvc_all16         every 16-bit value, two random upper halves each
//   rvc_llvm_oracle   every compressed value against llvm-mc's answer
`timescale 1ns/1ps
`default_nettype none

module tb_rvc;

    reg  [31:0] in;
    wire [31:0] out;
    wire        compressed;
    wire        illegal;

    fermata_rvc dut (
        .in(in), .out(out), .compressed(compressed), .illegal(illegal));

    reg [1023:0] vecdir;
    reg [1023:0] fname;
    reg [1023:0] check_name;

    integer checks_passed;
    integer fails;
    integer fd;
    integer count;
    integer exp_ill;

    reg [15:0] code;
    reg [15:0] up_a;
    reg [15:0] up_b;
    reg [31:0] exp_out;
    reg [31:0] word;

    task check_value;
        input [31:0] expected;
        input [31:0] actual;
        input [1023:0] signal;
        begin
            if (actual !== expected) begin
                if (fails < 20)
                    $display("FAIL %0s: in=%08x %0s expected=%08x got=%08x",
                             check_name, in, signal, expected, actual);
                fails = fails + 1;
            end
        end
    endtask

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

    task check_all16_case;
        begin
            in = {up_a, code};
            #1;
            check_value((code[1:0] != 2'b11), compressed, "compressed");
            check_value(exp_ill, illegal, "illegal");
            if (exp_ill == 0) begin
                if (code[1:0] == 2'b11)
                    check_value(in, out, "out");
                else
                    check_value(exp_out, out, "out");
            end

            in = {up_b, code};
            #1;
            check_value((code[1:0] != 2'b11), compressed, "compressed");
            check_value(exp_ill, illegal, "illegal");
            if (exp_ill == 0) begin
                if (code[1:0] == 2'b11)
                    check_value(in, out, "out");
                else
                    check_value(exp_out, out, "out");
            end
        end
    endtask

    initial begin
        checks_passed = 0;
        fails = 0;
        if (!$value$plusargs("VECDIR=%s", vecdir))
            vecdir = "tests/vectors";

        // ------------------------------------------------------------------
        check_name = "rvc_pass_through";
        open_vectors("vec_rvc_pass.txt");
        if (fd == 0) begin
            $display("FAIL %0s: cannot open vector file", check_name);
        end else begin
            count = 0;
            while ($fscanf(fd, "%h\n", word) == 1) begin
                in = word;
                #1;
                check_value(32'b0, compressed, "compressed");
                check_value(32'b0, illegal, "illegal");
                check_value(word, out, "out");
                count = count + 1;
            end
            $fclose(fd);
            if (count < 10000)
                check_value(10000, count, "vector_count");
            finish_check;
        end

        // ------------------------------------------------------------------
        check_name = "rvc_all16";
        open_vectors("vec_rvc_all.txt");
        if (fd == 0) begin
            $display("FAIL %0s: cannot open vector file", check_name);
        end else begin
            count = 0;
            while ($fscanf(fd, "%h %h %h %h %d\n",
                           code, up_a, up_b, exp_out, exp_ill) == 5) begin
                check_all16_case;
                count = count + 1;
            end
            $fclose(fd);
            if (count != 65536)
                check_value(65536, count, "vector_count");
            finish_check;
        end

        // ------------------------------------------------------------------
        check_name = "rvc_llvm_oracle";
        open_vectors("vec_rvc_llvm.txt");
        if (fd == 0) begin
            $display("FAIL %0s: cannot open vector file", check_name);
        end else begin
            count = 0;
            while ($fscanf(fd, "%h %h %h %h %d\n",
                           code, up_a, up_b, exp_out, exp_ill) == 5) begin
                check_all16_case;
                count = count + 1;
            end
            $fclose(fd);
            if (count < 49152)
                check_value(49152, count, "vector_count");
            finish_check;
        end
    end

endmodule
`default_nettype wire
