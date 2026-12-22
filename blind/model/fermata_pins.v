// fermata_pins: this repo's model of the pin block, written from
// specs/pins.md (version 1.2) for clarity rather than area.
//
// Latencies, chosen from section 1's "every input is synchronised through two
// flops ... every output and output enable leaves through a flop":
//   - a raw input change is visible to the synchronised value (and therefore
//     to firmware via IN, to the event edge detectors and to the safepoint
//     conditions) two clock edges after the edge that first samples it;
//   - an event pulse is one more edge behind the synchronised value;
//   - an output or output enable is one edge behind the configuration and
//     source registers that feed it;
//   - a PARK 2 hold therefore reaches the pad three edges after a
//     synchronised pad first reads low, and at the halt edge if it already
//     reads low.
// The PARK table applies only to firmware pins (SRC 0, with the reserved
// 5-7 acting as 0); a lane pin (SRC 1-4) always follows its lane and its
// PARK field is ignored.
// The register file stores only the bits of each register's named fields.
// The read data is registered from the pre-edge registers, with a bypass for
// a W write in the same clock (the bus rule of section 6).
`default_nettype none
module fermata_pins (
    input  wire        clk,
    input  wire        rst_n,
    input  wire [4:0]  raddr,      // X: read address (I/O words 0x00-0x1f)
    input  wire [1:0]  rhart,      // X: the hart reading (OUT is per hart)
    input  wire [4:0]  addr,       // W: access address
    input  wire [1:0]  hart,       // W: the hart writing
    input  wire        we,
    input  wire [31:0] wdata,
    output reg  [31:0] rdata,      // registered: the value at raddr, one clock after
    input  wire [7:0]  ui_in,
    input  wire [7:0]  uio_in,
    output reg  [6:0]  uo_out,     // uo[0-6] (uo[7] is JTAG TDO, outside this block)
    output reg  [7:0]  uio_out,
    output reg  [7:0]  uio_oe,
    input  wire [1:0]  l_tx_a,     // the lanes' line outputs
    input  wire [1:0]  l_tx_b,
    input  wire [1:0]  l_tx_oe,
    output wire [1:0]  l_rx_a,     // the lanes' line inputs: raw pads, chosen by LANEIN
    output wire [1:0]  l_rx_b,
    output wire [1:0]  l_rx_sel,   // the lanes' chip selects: raw pads (spec 1.3)
    input  wire [1:0]  l_at_safe,
    output wire [1:0]  l_parked,
    input  wire [3:0]  halted,     // per hart, from the core
    output reg  [3:0]  res_safe,
    output reg  [5:0]  ev_pulse,   // one-clock pulses of the six event slots
    output reg  [5:0]  evstat      // EVSTAT
);

    // ------------------------------------------------------------------
    // Register file
    // ------------------------------------------------------------------
    reg [31:0] out_r [0:3];        // OUT, only bits [6:0] and [15:8]
    reg [12:0] pin_r [0:15];       // PIN0-PIN15, 13 bits (PIN7 is held at 0)
    reg [23:0] lanein_r;           // LANEIN (1.3: [19:16]/[23:20] the selects)
    reg [6:0]  own_r;              // OWN, only [6:0]
    reg [11:0] ev_r [0:5];         // EV0-EV5, only [11:0]
    reg [5:0]  evstat_r;

    // ------------------------------------------------------------------
    // Input synchroniser and its delayed copy (for the edge detectors)
    // ------------------------------------------------------------------
    reg [15:0] sync1, sync2, sync2_d;
    wire [15:0] raw = {uio_in, ui_in};

    // ------------------------------------------------------------------
    // Output flops and registered status
    // ------------------------------------------------------------------
    reg [15:0] low_hold;           // PARK 2 has seen its pin read low
    reg [3:0]  res_safe_r;
    reg [5:0]  ev_pulse_r;

    // ------------------------------------------------------------------
    // Lane inputs: raw pads through the LANEIN mux (lanes synchronise their
    // own inputs), and the lanes' parked flags from OWN and halted.
    // ------------------------------------------------------------------
    assign l_rx_a = {raw[lanein_r[11:8]], raw[lanein_r[3:0]]};
    assign l_rx_b = {raw[lanein_r[15:12]], raw[lanein_r[7:4]]};
    assign l_rx_sel = {raw[lanein_r[23:20]], raw[lanein_r[19:16]]};

    wire lane0_en = own_r[2];
    wire lane1_en = own_r[6];
    wire lane0_parked = lane0_en & halted[own_r[1:0]];
    wire lane1_parked = lane1_en & halted[own_r[5:4]];
    assign l_parked = {lane1_parked, lane0_parked};

    // ------------------------------------------------------------------
    // Helpers
    // ------------------------------------------------------------------
    // What a pin reads: a uo pin reads its own output, a uio pin its
    // synchronised pad input, and PIN7 is not configurable.
    function pin_low;
        input [3:0] p;
        begin
            if (p < 4'd7)
                pin_low = ~uo_out[p];
            else if (p == 4'd7)
                pin_low = 1'b0;
            else
                pin_low = ~sync2[p];
        end
    endfunction

    // The pin's safepoint condition, for the owner's res_safe.
    function safe_pin;
        input [3:0] p;
        input [1:0] safe;
        begin
            case (safe)
                2'd0: safe_pin = 1'b1;
                2'd1: safe_pin = pin_low(p);
                2'd2: safe_pin = ~pin_low(p);
                default: safe_pin = 1'b0;   // SAFE 3 reserved: never safe
            endcase
        end
    endfunction

    // The level and drive enable a pin's output flop should take, from the
    // current configuration, sources and (for firmware pins) park state.
    // Bit 1 is the drive enable a uio pin needs; bit 0 is the driven level.
    // SRC 5-7 are reserved and act as 0 (firmware), the reset value.  A
    // lane pin ignores PARK altogether.
    function [1:0] pin_drive;
        input [3:0] p;
        reg [2:0]  src;
        reg        od, dir, en, pl, parked, pull, own, oth;
        reg [1:0]  oh, park;
        reg        lvl, oe, lane_lvl, lane_oe;
        reg [31:0] h;
        begin
            if (p == 4'd7) begin
                pin_drive = 2'b00;      // uo[7] is TDO, outside this block
            end else begin
                src  = pin_r[p][2:0];
                od   = pin_r[p][3];
                dir  = pin_r[p][4];
                en   = pin_r[p][7];
                oh   = pin_r[p][6:5];
                park = pin_r[p][9:8];
                pl   = pin_r[p][10];
                parked = en & halted[oh];

                lane_lvl = 1'b0;
                lane_oe  = 1'b0;
                case (src)
                    3'd1: begin lane_lvl = l_tx_a[0]; lane_oe = l_tx_oe[0]; end
                    3'd2: begin lane_lvl = l_tx_b[0]; lane_oe = l_tx_oe[0]; end
                    3'd3: begin lane_lvl = l_tx_a[1]; lane_oe = l_tx_oe[1]; end
                    3'd4: begin lane_lvl = l_tx_b[1]; lane_oe = l_tx_oe[1]; end
                    default: ;
                endcase

                if (src == 3'd0 || src > 3'd4) begin
                    // ---------------------------------------- firmware
                    if (!od) begin
                        // push-pull: the owner hart's OUT bit; a uio pin
                        // drives when DIR is set.
                        lvl = out_r[oh][p];
                        oe  = (p < 4'd8) ? 1'b1 : dir;
                        if (parked) begin
                            case (park)
                                2'd1: lvl = pl;
                                2'd2: if (low_hold[p] || pin_low(p)) lvl = 1'b0;
                                2'd3: begin
                                    if (p < 4'd8) begin
                                        lvl = pl;
                                        oe  = 1'b1;
                                    end else begin
                                        lvl = 1'b1;
                                        oe  = 1'b0;
                                    end
                                end
                                default: ;
                            endcase
                        end
                    end else begin
                        // open-drain: any hart's OUT bit pulls low; while
                        // parked the owner's own contribution follows the
                        // park rule and the other harts' pulls still count.
                        oth = 1'b0;
                        for (h = 0; h < 4; h = h + 1)
                            if (h[1:0] != oh)
                                oth = oth | out_r[h[1:0]][p];
                        own = out_r[oh][p];
                        if (parked) begin
                            case (park)
                                2'd1: own = ~pl;
                                2'd2: own = (low_hold[p] || pin_low(p)) ?
                                            1'b1 : out_r[oh][p];
                                2'd3: own = 1'b0;
                                default: ;
                            endcase
                        end
                        pull = oth | own;
                        if (p < 4'd8) begin
                            // A uo pin cannot release: it shows 1 unless
                            // another hart pulls.
                            lvl = ~pull;
                            oe  = 1'b1;
                        end else begin
                            lvl = pull ? 1'b0 : 1'b1;
                            oe  = pull;
                        end
                    end
                end else begin
                    // ---------------------------------------- lane source:
                    // the pin follows its lane; PARK is ignored.  1.3: a
                    // uio pin drives when the lane's tx_oe is 1, or
                    // always with DIR = 1; OD 1 ignores DIR.
                    if (!od) begin
                        lvl = lane_lvl;
                        oe  = (p < 4'd8) ? 1'b1 : (lane_oe | dir);
                    end else begin
                        pull = lane_oe & ~lane_lvl;
                        if (p < 4'd8) begin
                            lvl = ~pull;   // a uo pin cannot release
                            oe  = 1'b1;
                        end else begin
                            lvl = pull ? 1'b0 : 1'b1;
                            oe  = pull;
                        end
                    end
                end
                pin_drive = {(p < 4'd8) ? 1'b1 : oe, lvl};
            end
        end
    endfunction

    // res_safe's combinational next value: the AND of every lane's at_safe
    // and every pin's SAFE condition owned by the hart; 1 owns nothing.
    function [3:0] res_safe_next;
        reg        s;
        reg [31:0] h, p;
        begin
            for (h = 0; h < 4; h = h + 1) begin
                s = 1'b1;
                if (lane0_en && own_r[1:0] == h[1:0])
                    s = s & l_at_safe[0];
                if (lane1_en && own_r[5:4] == h[1:0])
                    s = s & l_at_safe[1];
                for (p = 0; p < 16; p = p + 1)
                    if (pin_r[p[3:0]][7] &&
                        pin_r[p[3:0]][6:5] == h[1:0])
                        s = s & safe_pin(p[3:0], pin_r[p[3:0]][12:11]);
                res_safe_next[h[1:0]] = s;
            end
        end
    endfunction

    // One event slot's edge and qualifier test, from the synchronised
    // inputs and their delayed copy.
    function ev_hit;
        input [2:0] k;
        reg [3:0] p, qp;
        reg [1:0] edg;
        reg       qen, qlvl, hit;
        begin
            p    = ev_r[k][3:0];
            edg = ev_r[k][5:4];
            qp   = ev_r[k][9:6];
            qlvl = ev_r[k][10];
            qen  = ev_r[k][11];
            case (edg)
                2'd1: hit =  sync2[p] & ~sync2_d[p];
                2'd2: hit = ~sync2[p] &  sync2_d[p];
                2'd3: hit =  sync2[p] ^  sync2_d[p];
                default: hit = 1'b0;    // edge 0: events off
            endcase
            if (qen)
                hit = hit & (sync2[qp] == qlvl);
            ev_hit = hit;
        end
    endfunction

    // Read mux over the pre-edge registers.
    function [31:0] read_pre;
        input [4:0] a;
        input [1:0] r;
        reg [4:0] p;
        begin
            case (a)
                5'h00: read_pre = out_r[r];
                5'h01: read_pre = {16'b0, sync2};
                5'h02: read_pre = {20'b0, res_safe_r, 1'b0,
                                   own_r[6:4], 1'b0, own_r[2:0]};
                5'h03: read_pre = {8'b0, lanein_r};
                5'h04: read_pre = {26'b0, evstat_r};
                5'h05, 5'h06, 5'h07,
                5'h08, 5'h09, 5'h0a:
                       read_pre = {20'b0, ev_r[a - 5'h05]};
                5'h0b, 5'h0c, 5'h0d,
                5'h0e, 5'h0f:
                       read_pre = 32'b0;
                default: begin
                    p = a - 5'h10;
                    read_pre = {19'b0, pin_r[p]};
                end
            endcase
        end
    endfunction

    function [31:0] out_mask;
        input [31:0] d;
        begin
            out_mask = {16'b0, d[15:8], 1'b0, d[6:0]};
        end
    endfunction

    function [31:0] pin_mask;
        input [31:0] d;
        begin
            pin_mask = {19'b0, d[12:0]};
        end
    endfunction

    // ------------------------------------------------------------------
    // The one clocked block.  Blocking assignments are deliberate: state
    // updates happen in program order, after the pre-edge values have been
    // sampled for the outputs, the edge detectors and the read mux.
    // ------------------------------------------------------------------
    integer    i;
    reg [3:0]  p;
    reg [1:0]  d;
    reg [31:0] rd;
    reg [5:0]  clear;
    reg [5:0]  ev_now;
    reg [15:0] low_now;
    reg [3:0]  safe_now;
    reg [6:0]  uo_n;
    reg [7:0]  uio_n, oe_n;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            for (i = 0; i < 4; i = i + 1)
                out_r[i] = 32'b0;
            for (i = 0; i < 16; i = i + 1)
                pin_r[i] = 13'b0;
            // 1.3: lane 0 on 8/9 with select on 13 (uio[5]), lane 1 on
            // 3/4 with select on 5 (ui[5])
            lanein_r = 24'h5D4398;
            own_r    = 7'b0;
            for (i = 0; i < 6; i = i + 1)
                ev_r[i] = 12'b0;
            evstat_r  = 6'b0;
            sync1     = 16'b0;
            sync2     = 16'b0;
            sync2_d   = 16'b0;
            low_hold  = 16'b0;
            res_safe_r = 4'b1111;
            ev_pulse_r = 6'b0;
            uo_out    = 7'b0;
            uio_out   = 8'b0;
            uio_oe    = 8'b0;
            rdata     = 32'b0;
        end else begin
            // ------------- values sampled before this clock's changes
            safe_now = res_safe_next();
            ev_now = 6'b0;
            for (i = 0; i < 6; i = i + 1)
                ev_now[i] = ev_hit(i[2:0]);

            low_now = 16'b0;
            for (i = 0; i < 16; i = i + 1) begin
                if ((pin_r[i][2:0] == 3'd0 || pin_r[i][2:0] > 3'd4) &&
                    pin_r[i][7] && halted[pin_r[i][6:5]] &&
                    pin_r[i][9:8] == 2'd2 &&
                    (low_hold[i] || pin_low(i[3:0])))
                    low_now[i] = 1'b1;
            end

            // ------------- output flop values, sampled from the pre-edge
            // registers (they are assigned to the ports after the
            // synchroniser has sampled the pre-edge pads)
            for (i = 0; i < 7; i = i + 1) begin
                d = pin_drive(i[3:0]);
                uo_n[i] = d[0];
            end
            for (i = 8; i < 16; i = i + 1) begin
                d = pin_drive(i[3:0]);
                uio_n[i - 8] = d[0];
                oe_n[i - 8]  = d[1];
            end

            // ------------- read data: pre-edge registers, with the W
            // write of this clock bypassed in (section 6)
            rd = read_pre(raddr, rhart);
            if (we && addr == raddr) begin
                case (addr)
                    5'h00: if (hart == rhart) rd = out_mask(wdata);
                    5'h02: rd = {20'b0, res_safe_r, 1'b0,
                                 wdata[6:4], 1'b0, wdata[2:0]};
                    5'h03: rd = {8'b0, wdata[23:0]};
                    5'h04: rd = {26'b0, evstat_r & ~wdata[5:0]};
                    5'h05, 5'h06, 5'h07,
                    5'h08, 5'h09, 5'h0a:
                           rd = {20'b0, wdata[11:0]};
                    5'h17: rd = 32'b0;
                    5'h10, 5'h11, 5'h12, 5'h13, 5'h14, 5'h15, 5'h16,
                    5'h18, 5'h19, 5'h1a, 5'h1b, 5'h1c, 5'h1d, 5'h1e,
                    5'h1f:
                           rd = pin_mask(wdata);
                    default: ;
                endcase
            end

            // ------------- register writes
            clear = 6'b0;
            if (we) begin
                case (addr)
                    5'h00: out_r[hart] = out_mask(wdata);
                    5'h01: ;                       // IN is read-only
                    5'h02: own_r = wdata[6:0];
                    5'h03: lanein_r = wdata[23:0];
                    5'h04: clear = wdata[5:0];     // write 1 to clear
                    5'h05, 5'h06, 5'h07,
                    5'h08, 5'h09, 5'h0a:
                           ev_r[addr - 5'h05] = wdata[11:0];
                    5'h17: ;                       // PIN7 is not configurable
                    5'h10, 5'h11, 5'h12, 5'h13, 5'h14, 5'h15, 5'h16,
                    5'h18, 5'h19, 5'h1a, 5'h1b, 5'h1c, 5'h1d, 5'h1e,
                    5'h1f:
                           pin_r[addr - 5'h10] = pin_mask(wdata);
                    default: ;
                endcase
            end

            // ------------- input synchroniser and edge history
            sync2_d = sync2;
            sync2   = sync1;
            sync1   = raw;

            // ------------- output flops, one edge behind the registers
            uo_out  = uo_n;
            uio_out = uio_n;
            uio_oe  = oe_n;

            // ------------- registered status and events
            res_safe_r = safe_now;
            low_hold   = low_now;
            ev_pulse_r = ev_now;
            evstat_r   = (evstat_r & ~clear) | ev_now;

            // ------------- registered read data
            rdata = rd;
        end
    end

    assign res_safe = res_safe_r;
    assign ev_pulse = ev_pulse_r;
    assign evstat   = evstat_r;

endmodule
`default_nettype wire
