// Ports of fermata_pins (specs/pins.md). The lanes' signals are vectors,
// bit 0 for lane 0 and bit 1 for lane 1.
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
    output wire [1:0]  l_rx_sel,   // the lanes' chip selects: raw pads, LANEIN [19:16]/[23:20]
    input  wire [1:0]  l_at_safe,
    output wire [1:0]  l_parked,
    input  wire [3:0]  halted,     // per hart, from the core
    output reg  [3:0]  res_safe,
    output reg  [5:0]  ev_pulse,   // one-clock pulses of the six event slots
    output reg  [5:0]  evstat      // EVSTAT
);
endmodule
`default_nettype wire
