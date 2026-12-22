// Reference low-speed USB device: a vendor-defined HID with one interrupt IN
// endpoint, built in plain RTL as the test device for the verification
// harness (the contest design does USB in firmware later; this device stays
// as the reference the harness is proven against).
//
// usb_ls_rx  recovers bits from D+/D- (edge-aligned counter, CPB clocks per
//            bit), undoes NRZI and bit stuffing, and emits packet bytes.
// usb_ls_tx  sends SYNC, a PID, optional payload and CRC16, then EOP.
// usb_ls_hid answers tokens: control transfers on endpoint 0 (descriptors
//            from usb_desc_rom.vh, SET_ADDRESS, SET_CONFIGURATION, class
//            requests) and an 8-byte report on endpoint 1 IN.
//
// Low speed: J = (dp, dm) = 01, K = 10, SE0 = 00. Bytes go LSB first.

`default_nettype none

module usb_ls_rx #(parameter CPB = 40) (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       dp,
    input  wire       dm,
    input  wire       hold,          // our own transmitter is driving the line
    output reg        pkt_start,
    output reg  [7:0] byte_out,
    output reg        byte_valid,
    output reg        pkt_end,
    output reg        pkt_err,
    output reg        bus_reset
);
    localparam [1:0] J = 2'b01, K = 2'b10, SE0 = 2'b00;
    reg [1:0] s1, s2, last;
    always @(posedge clk) begin
        s1 <= {dp, dm};
        s2 <= s1;
    end

    // bit clock: restart at every edge, sample half a bit later
    reg [7:0] cnt;
    reg       strobe;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            cnt <= 0; last <= J; strobe <= 1'b0;
        end else begin
            last <= s2;
            strobe <= 1'b0;
            if (s2 != last) cnt <= 0;
            else begin
                cnt <= (cnt == CPB - 1) ? 8'd0 : cnt + 8'd1;
                if (cnt == CPB / 2 - 1) strobe <= 1'b1;
            end
        end

    // bus reset: SE0 for more than four bit times (an EOP holds it for two)
    reg [15:0] se0_cnt;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            se0_cnt <= 0; bus_reset <= 1'b0;
        end else if (s2 == SE0 && !hold) begin
            if (se0_cnt != 16'hFFFF) se0_cnt <= se0_cnt + 16'd1;
            bus_reset <= (se0_cnt > 4 * CPB);
        end else begin
            se0_cnt <= 0; bus_reset <= 1'b0;
        end

    localparam IDLE = 2'd0, SYNC = 2'd1, DATA = 2'd2, EOP = 2'd3;
    reg [1:0] mode, prev;
    reg [2:0] ones, nbit;
    reg [7:0] sh;
    reg       err;
    wire      b = (s2 == prev);       // NRZI: no change is a 1
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            mode <= IDLE; prev <= J; ones <= 0; nbit <= 0; sh <= 0; err <= 1'b0;
            pkt_start <= 1'b0; byte_valid <= 1'b0; pkt_end <= 1'b0; pkt_err <= 1'b0; byte_out <= 0;
        end else begin
            pkt_start <= 1'b0; byte_valid <= 1'b0; pkt_end <= 1'b0;
            if (hold) mode <= IDLE;
            else if (strobe) case (mode)
                IDLE: if (s2 == K) begin mode <= SYNC; prev <= K; end
                SYNC: if (s2 == SE0 || s2 == 2'b11) mode <= EOP;
                      else begin
                          prev <= s2;
                          if (b) begin            // the 1 that ends SYNC
                              mode <= DATA; nbit <= 0; ones <= 3'd1; err <= 1'b0; pkt_start <= 1'b1;
                          end
                      end
                DATA: if (s2 == SE0) begin
                          pkt_end <= 1'b1; pkt_err <= err | (nbit != 0); mode <= EOP;
                      end else begin
                          prev <= s2;
                          if (s2 == 2'b11) err <= 1'b1;
                          if (ones == 3'd6) begin   // stuffed bit: must be a 0, dropped
                              if (b) err <= 1'b1;
                              ones <= 0;
                          end else begin
                              ones <= b ? ones + 3'd1 : 3'd0;
                              sh <= {b, sh[7:1]};
                              nbit <= nbit + 3'd1;
                              if (nbit == 3'd7) begin byte_out <= {b, sh[7:1]}; byte_valid <= 1'b1; end
                          end
                      end
                EOP:  if (s2 == J) mode <= IDLE;
            endcase
        end
endmodule

module usb_ls_tx #(parameter CPB = 40) (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       start,
    input  wire [7:0] pid,
    input  wire       with_data,     // data packet: nbytes of payload, then CRC16
    input  wire [3:0] nbytes,
    output reg  [3:0] idx,           // payload byte wanted now
    input  wire [7:0] data_byte,     // payload[idx], from the caller
    output reg        busy,
    output reg        dp,
    output reg        dm,
    output reg        oe
);
    function [15:0] crc16_upd(input [15:0] c, input [7:0] d);
        integer i;
        reg [15:0] x;
        begin
            x = c ^ {8'h00, d};
            for (i = 0; i < 8; i = i + 1) x = x[0] ? ((x >> 1) ^ 16'hA001) : (x >> 1);
            crc16_upd = x;
        end
    endfunction

    localparam P_SYNC = 3'd0, P_PID = 3'd1, P_DATA = 3'd2, P_CRCL = 3'd3, P_CRCH = 3'd4, P_EOP = 3'd5;
    reg [2:0]  phase, bi, ones;
    reg [1:0]  eopn;
    reg [7:0]  cur, cnt;
    reg [15:0] crc;

    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            busy <= 1'b0; oe <= 1'b0; dp <= 1'b0; dm <= 1'b1;
            phase <= P_SYNC; bi <= 0; ones <= 0; eopn <= 0; cur <= 0; cnt <= 0; crc <= 16'hFFFF; idx <= 0;
        end else if (!busy) begin
            if (start) begin
                busy <= 1'b1; oe <= 1'b1; dp <= 1'b0; dm <= 1'b1;   // drive J for one bit first
                phase <= P_SYNC; cur <= 8'h80; bi <= 0; ones <= 0; eopn <= 0; cnt <= 0;
                crc <= 16'hFFFF; idx <= 0;
            end
        end else if (cnt != CPB - 1) begin
            cnt <= cnt + 8'd1;
        end else begin
            cnt <= 0;
            if (ones == 3'd6) begin                  // stuffed 0: a change of state
                {dp, dm} <= {dm, dp};
                ones <= 0;
            end else if (phase == P_EOP) begin
                case (eopn)
                    2'd0, 2'd1: {dp, dm} <= 2'b00;
                    2'd2:       {dp, dm} <= 2'b01;
                    2'd3:       begin oe <= 1'b0; busy <= 1'b0; end
                endcase
                eopn <= eopn + 2'd1;
            end else begin
                if (!cur[bi]) begin {dp, dm} <= {dm, dp}; ones <= 0; end
                else ones <= ones + 3'd1;
                bi <= bi + 3'd1;
                if (bi == 3'd7) case (phase)
                    P_SYNC: begin phase <= P_PID; cur <= pid; end
                    P_PID:  if (!with_data) phase <= P_EOP;
                            else if (nbytes == 0) begin phase <= P_CRCL; cur <= ~crc[7:0]; end
                            else begin phase <= P_DATA; cur <= data_byte; crc <= crc16_upd(crc, data_byte); idx <= 4'd1; end
                    P_DATA: if (idx == nbytes) begin phase <= P_CRCL; cur <= ~crc[7:0]; end
                            else begin cur <= data_byte; crc <= crc16_upd(crc, data_byte); idx <= idx + 4'd1; end
                    P_CRCL: begin phase <= P_CRCH; cur <= ~crc[15:8]; end
                    default: phase <= P_EOP;
                endcase
            end
        end
endmodule

module usb_ls_hid #(parameter CPB = 40) (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       dp_i,
    input  wire       dm_i,
    output wire       dp_o,
    output wire       dm_o,
    output wire       oe,
    output reg  [6:0] address,
    output reg        configured
);
    `include "usb_desc_rom.vh"

    localparam [7:0] PID_OUT = 8'hE1, PID_IN = 8'h69, PID_SETUP = 8'h2D, PID_DATA0 = 8'hC3,
                     PID_DATA1 = 8'h4B, PID_ACK = 8'hD2, PID_NAK = 8'h5A, PID_STALL = 8'h1E;

    function [4:0] crc5(input [10:0] v);
        integer i;
        reg [4:0] c;
        begin
            c = 5'h1F;
            for (i = 0; i < 11; i = i + 1) c = (c[0] ^ v[i]) ? ((c >> 1) ^ 5'h14) : (c >> 1);
            crc5 = c ^ 5'h1F;
        end
    endfunction

    function [15:0] crc16_upd(input [15:0] c, input [7:0] d);
        integer i;
        reg [15:0] x;
        begin
            x = c ^ {8'h00, d};
            for (i = 0; i < 8; i = i + 1) x = x[0] ? ((x >> 1) ^ 16'hA001) : (x >> 1);
            crc16_upd = x;
        end
    endfunction

    // ---- receiver and packet buffer ----
    wire       rx_start, rx_valid, rx_end, rx_err, bus_reset;
    wire [7:0] rx_byte;
    wire       tx_busy;
    usb_ls_rx #(.CPB(CPB)) rx (.clk(clk), .rst_n(rst_n), .dp(dp_i), .dm(dm_i), .hold(tx_busy),
        .pkt_start(rx_start), .byte_out(rx_byte), .byte_valid(rx_valid), .pkt_end(rx_end),
        .pkt_err(rx_err), .bus_reset(bus_reset));

    reg [7:0]  pb [0:10];
    reg [3:0]  plen;
    reg        povf;
    reg [15:0] rcrc;          // CRC16 over everything after the PID; 0xB001 when intact
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            plen <= 0; povf <= 1'b0; rcrc <= 16'hFFFF;
        end else if (rx_start) begin
            plen <= 0; povf <= 1'b0; rcrc <= 16'hFFFF;
        end else if (rx_valid) begin
            if (plen == 4'd11) povf <= 1'b1;
            else begin pb[plen] <= rx_byte; plen <= plen + 4'd1; end
            if (plen != 0) rcrc <= crc16_upd(rcrc, rx_byte);
        end

    wire [7:0]  pid = pb[0];
    wire        pid_ok = (pid[3:0] == ~pid[7:4]);
    wire [15:0] tokv = {pb[2], pb[1]};
    wire        tok_ok = (plen == 4'd3) && (crc5(tokv[10:0]) == tokv[15:11]);
    wire [6:0]  tok_addr = tokv[6:0];
    wire [3:0]  tok_ep = tokv[10:7];
    wire        data_ok = (plen >= 4'd3) && (rcrc == 16'hB001);
    wire [3:0]  data_len = plen - 4'd3;

    // ---- transmitter and what it sends ----
    reg        tx_start, resp_go;
    reg [7:0]  resp_pid;
    reg [9:0]  tdelay;
    reg        resp_data;
    reg [3:0]  resp_n;
    reg [1:0]  resp_src;      // 0 descriptor ROM, 1 constant, 2 report
    reg [7:0]  const_byte;
    wire [3:0] tx_idx;
    reg [7:0]  d_off, d_sent;
    reg [15:0] d_len, wlen;
    reg [31:0] rpt_cnt;
    reg [7:0]  tx_byte;
    always @(*) begin
        case (resp_src)
            2'd0: tx_byte = rom_byte(d_off + d_sent + {4'd0, tx_idx});
            2'd1: tx_byte = (tx_idx == 0) ? const_byte : 8'h00;
            default: case (tx_idx)
                4'd0: tx_byte = rpt_cnt[7:0];
                4'd1: tx_byte = rpt_cnt[15:8];
                4'd2: tx_byte = rpt_cnt[23:16];
                4'd3: tx_byte = rpt_cnt[31:24];
                4'd4: tx_byte = 8'h50;   // "PE!\n"
                4'd5: tx_byte = 8'h45;
                4'd6: tx_byte = 8'h21;
                default: tx_byte = 8'h0A;
            endcase
        endcase
    end
    usb_ls_tx #(.CPB(CPB)) tx (.clk(clk), .rst_n(rst_n), .start(tx_start), .pid(resp_pid),
        .with_data(resp_data), .nbytes(resp_n), .idx(tx_idx), .data_byte(tx_byte), .busy(tx_busy),
        .dp(dp_o), .dm(dm_o), .oe(oe));

    // ---- protocol engine ----
    localparam S_IDLE = 3'd0, S_DIN = 3'd1, S_DOUT = 3'd2, S_SIN = 3'd3, S_SOUT = 3'd4;
    localparam W_NONE = 2'd0, W_EP0DATA = 2'd1, W_EP0STATUS = 2'd2, W_EP1 = 2'd3;
    reg [2:0] stage;
    reg [1:0] tok;            // 0 none, 1 OUT, 3 SETUP
    reg [3:0] tok_endp;
    reg [7:0] su [0:7];
    reg       stall0, toggle0, toggle1, setup_new, set_addr_pending;
    reg [6:0] new_addr;
    reg [1:0] wait_kind;
    reg [3:0] pending_n;

    wire [15:0] remaining = d_len - {8'd0, d_sent};
    wire [3:0]  next_n = (remaining > 16'd8) ? 4'd8 : remaining[3:0];

    reg        found;
    reg [7:0]  doff, dlen;
    integer    k;

    task respond(input [7:0] p, input withd, input [3:0] n, input [1:0] src);
        begin
            resp_pid <= p; resp_data <= withd; resp_n <= n; resp_src <= src;
            // rx_end comes half a bit into the EOP's SE0, which lasts two bits and is
            // followed by a bit of J: start 3.5 bits later, so the line is ours at least
            // two bits after the EOP ends, as USB asks
            resp_go <= 1'b1; tdelay <= (7 * CPB) / 2;
        end
    endtask

    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            address <= 0; configured <= 1'b0; stage <= S_IDLE; tok <= 0; tok_endp <= 0;
            stall0 <= 1'b0; toggle0 <= 1'b0; toggle1 <= 1'b0; setup_new <= 1'b0;
            set_addr_pending <= 1'b0; new_addr <= 0; wait_kind <= W_NONE; pending_n <= 0;
            tx_start <= 1'b0; resp_go <= 1'b0; resp_pid <= 0; resp_data <= 1'b0; resp_n <= 0;
            resp_src <= 0; tdelay <= 0; const_byte <= 0; d_off <= 0; d_sent <= 0; d_len <= 0;
            wlen <= 0; rpt_cnt <= 0;
            for (k = 0; k < 8; k = k + 1) su[k] <= 0;
        end else begin
            tx_start <= 1'b0;
            if (resp_go) begin
                if (tdelay == 0) begin tx_start <= 1'b1; resp_go <= 1'b0; end
                else tdelay <= tdelay - 10'd1;
            end

            if (bus_reset) begin
                address <= 0; configured <= 1'b0; stage <= S_IDLE; tok <= 0; stall0 <= 1'b0;
                toggle0 <= 1'b0; toggle1 <= 1'b0; set_addr_pending <= 1'b0; wait_kind <= W_NONE;
                resp_go <= 1'b0;
            end else if (setup_new) begin
                // decode the request stored by the SETUP stage
                setup_new <= 1'b0;
                d_sent <= 0;
                set_addr_pending <= 1'b0;
                if (su[0][7]) begin                                  // device to host
                    stage <= S_DIN;
                    if (su[1] == 8'h06) begin                        // GET_DESCRIPTOR
                        desc_lookup(su[3], su[2], found, doff, dlen);
                        if (found) begin
                            resp_src <= 2'd0; d_off <= doff;
                            d_len <= (wlen < {8'd0, dlen}) ? wlen : {8'd0, dlen};
                        end else stall0 <= 1'b1;
                    end else if (su[1] == 8'h00) begin               // GET_STATUS: two zero bytes
                        resp_src <= 2'd1; const_byte <= 8'h00; d_len <= (wlen < 16'd2) ? wlen : 16'd2;
                    end else if (su[1] == 8'h08 && su[0] == 8'h80) begin   // GET_CONFIGURATION
                        resp_src <= 2'd1; const_byte <= {7'd0, configured}; d_len <= (wlen < 16'd1) ? wlen : 16'd1;
                    end else stall0 <= 1'b1;
                end else if (wlen == 0) begin                        // no data stage
                    stage <= S_SIN;
                    if (su[0] == 8'h00 && su[1] == 8'h05) begin set_addr_pending <= 1'b1; new_addr <= su[2][6:0]; end
                    if (su[0] == 8'h00 && su[1] == 8'h09) begin configured <= (su[2] != 0); toggle1 <= 1'b0; end
                end else begin                                       // host to device data (SET_REPORT)
                    stage <= S_DOUT; d_len <= wlen;
                end
            end else if (rx_end && !rx_err && !povf && pid_ok) begin
                if (pid == PID_IN || pid == PID_OUT || pid == PID_SETUP) begin
                    tok <= 0;
                    if (tok_ok && tok_addr == address) begin
                        if (pid == PID_IN) begin
                            if (tok_ep == 0) begin
                                if (stall0) respond(PID_STALL, 1'b0, 0, resp_src);
                                else if (stage == S_DIN) begin
                                    respond(toggle0 ? PID_DATA1 : PID_DATA0, 1'b1, next_n, resp_src);
                                    wait_kind <= W_EP0DATA; pending_n <= next_n;
                                end else if (stage == S_SIN) begin
                                    respond(PID_DATA1, 1'b1, 0, resp_src);
                                    wait_kind <= W_EP0STATUS;
                                end else respond(PID_NAK, 1'b0, 0, resp_src);
                            end else if (tok_ep == 1 && configured) begin
                                respond(toggle1 ? PID_DATA1 : PID_DATA0, 1'b1, 4'd8, 2'd2);
                                wait_kind <= W_EP1;
                            end else respond(PID_STALL, 1'b0, 0, resp_src);
                        end else begin
                            tok <= (pid == PID_SETUP) ? 2'd3 : 2'd1;
                            tok_endp <= tok_ep;
                        end
                    end
                end else if ((pid == PID_DATA0 || pid == PID_DATA1) && tok != 0) begin
                    tok <= 0;
                    if (data_ok) begin
                        if (tok == 2'd3) begin                       // SETUP stage
                            if (tok_endp == 0 && pid == PID_DATA0 && data_len == 4'd8) begin
                                for (k = 0; k < 8; k = k + 1) su[k] <= pb[k + 1];
                                wlen <= {pb[8], pb[7]};
                                stall0 <= 1'b0; toggle0 <= 1'b1; wait_kind <= W_NONE;
                                setup_new <= 1'b1;
                                respond(PID_ACK, 1'b0, 0, resp_src);
                            end
                        end else if (tok_endp == 0) begin            // OUT on endpoint 0
                            if (stall0) respond(PID_STALL, 1'b0, 0, resp_src);
                            else begin
                                respond(PID_ACK, 1'b0, 0, resp_src);
                                if (stage == S_DIN || stage == S_SOUT) stage <= S_IDLE;   // status stage
                                else if (stage == S_DOUT) begin
                                    d_sent <= d_sent + {4'd0, data_len};
                                    if ({8'd0, d_sent} + {12'd0, data_len} >= d_len) stage <= S_SIN;
                                end
                            end
                        end else respond(PID_STALL, 1'b0, 0, resp_src);
                    end
                end else if (pid == PID_ACK) begin
                    case (wait_kind)
                        W_EP0DATA: begin
                            d_sent <= d_sent + {4'd0, pending_n};
                            toggle0 <= ~toggle0;
                            if (pending_n != 4'd8 || ({8'd0, d_sent} + {12'd0, pending_n}) == wlen) stage <= S_SOUT;
                        end
                        W_EP0STATUS: begin
                            if (set_addr_pending) begin address <= new_addr; set_addr_pending <= 1'b0; end
                            stage <= S_IDLE;
                        end
                        W_EP1: begin toggle1 <= ~toggle1; rpt_cnt <= rpt_cnt + 32'd1; end
                        default: ;
                    endcase
                    wait_kind <= W_NONE;
                end
                // anything but an ACK after our data packet leaves d_sent and the toggle
                // alone, so the next IN gets the same packet again
            end
        end
endmodule

`default_nettype wire
