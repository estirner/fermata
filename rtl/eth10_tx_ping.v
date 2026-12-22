// Reference 10BASE-T transmitter for the harness: sends one fixed ICMP echo
// request (eth_frame_rom.vh) a few times, with the preamble, the SFD and a
// CRC32 frame check sequence it computes itself, as differential Manchester on
// td_p/td_n. Between frames the line idles at zero volts with a normal link
// pulse (100 ns positive) every 16 ms. HB is the number of clocks in half a bit
// (50 ns): 3 at 60 MHz.
`default_nettype none

module eth10_tx_ping #(parameter HB = 3, parameter CLK_HZ = 60_000_000,
                       parameter FIRST_US = 200, parameter GAP_US = 2000, parameter COUNT = 3) (
    input  wire       clk,
    input  wire       rst_n,
    output reg        td_p,
    output reg        td_n,
    output reg  [7:0] frames_sent
);
    `include "eth_frame_rom.vh"

    localparam integer US = CLK_HZ / 1_000_000;
    localparam integer NLP_CYCLES = 16_000 * US;     // 16 ms
    localparam integer IDL_HALVES = 6;               // 300 ns high to end a frame (TP_IDL)
    localparam S_IDLE = 2'd0, S_FRAME = 2'd1, S_TPIDL = 2'd2;

    reg [1:0]  state;
    reg [31:0] wait_cnt, nlp_cnt;
    reg [7:0]  hcnt;          // clocks within the half bit
    reg        half;          // 0: first half, 1: second half
    reg [7:0]  byte_idx;      // 0-7 preamble and SFD, then the frame, then 4 FCS bytes
    reg [2:0]  bit_idx;
    reg [31:0] crc;
    reg [3:0]  idl;
    reg [7:0]  pulse;

    wire [7:0] n_frame = FRAME_BYTES;
    wire [7:0] cur_byte = (byte_idx < 8'd7) ? 8'h55 :
                          (byte_idx == 8'd7) ? 8'hD5 :
                          (byte_idx < 8'd8 + n_frame) ? frame_byte(byte_idx[6:0] - 7'd8) :
                          ~crc[8 * (byte_idx - 8'd8 - n_frame) +: 8];
    wire       in_fcs = (byte_idx >= 8'd8 + n_frame);
    wire       bit_v = cur_byte[bit_idx];

    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            state <= S_IDLE; wait_cnt <= FIRST_US * US; nlp_cnt <= 0; hcnt <= 0; half <= 1'b0;
            byte_idx <= 0; bit_idx <= 0; crc <= 32'hFFFFFFFF; idl <= 0; pulse <= 0;
            td_p <= 1'b0; td_n <= 1'b0; frames_sent <= 0;
        end else case (state)
            S_IDLE: begin
                td_p <= (pulse != 0); td_n <= 1'b0;
                if (pulse != 0) pulse <= pulse - 8'd1;
                if (nlp_cnt == NLP_CYCLES - 1) begin nlp_cnt <= 0; pulse <= 2 * HB; end
                else nlp_cnt <= nlp_cnt + 32'd1;
                if (wait_cnt != 0) wait_cnt <= wait_cnt - 32'd1;
                else if (frames_sent != COUNT && pulse == 0) begin
                    state <= S_FRAME; byte_idx <= 0; bit_idx <= 0; half <= 1'b0; hcnt <= 0;
                    crc <= 32'hFFFFFFFF;
                end
            end
            S_FRAME: begin
                td_p <= half ? bit_v : ~bit_v;
                td_n <= half ? ~bit_v : bit_v;
                if (hcnt != HB - 1) hcnt <= hcnt + 8'd1;
                else begin
                    hcnt <= 0;
                    half <= ~half;
                    if (half) begin                                   // end of the bit
                        if (byte_idx >= 8'd8 && !in_fcs)
                            crc <= (crc[0] ^ bit_v) ? ((crc >> 1) ^ 32'hEDB88320) : (crc >> 1);
                        bit_idx <= bit_idx + 3'd1;
                        if (bit_idx == 3'd7) begin
                            if (byte_idx == 8'd8 + n_frame + 8'd3) begin state <= S_TPIDL; idl <= 0; end
                            byte_idx <= byte_idx + 8'd1;
                        end
                    end
                end
            end
            default: begin                                            // TP_IDL, then idle
                td_p <= 1'b1; td_n <= 1'b0;
                if (hcnt != HB - 1) hcnt <= hcnt + 8'd1;
                else begin
                    hcnt <= 0;
                    idl <= idl + 4'd1;
                    if (idl == IDL_HALVES - 1) begin
                        state <= S_IDLE; td_p <= 1'b0; frames_sent <= frames_sent + 8'd1;
                        wait_cnt <= GAP_US * US;
                    end
                end
            end
        endcase
endmodule

`default_nettype wire
