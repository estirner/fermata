// The protocol gallery: four protocols the chip was not designed for, one
// per hart, each judged by sigrok's own decoder on the simulated wire
// (sim/test_gallery.py).
//   hart 0  UART, 115200 8N1, on lane 0 (NRZ framing, a start-bit hunt):
//           echoes each line it receives in capitals; TX uo[2], RX ui[4]
//   hart 1  SPI master, mode 0, 1 MHz, by hand on three pins: reads a
//           flash chip's JEDEC ID (0x9f) every 200 us; SCK uo[3], MOSI uo[4],
//           CS uo[5], MISO ui[5]. CS is the hart's safepoint condition, so a
//           debugger halt waits for the end of a transaction.
//   hart 2  CAN 2.0A, 500 kbit/s, on lane 1 (NRZ, CAN's any-level stuffing,
//           CRC-15 by pe.crc): a frame with a sequence number every 300 us on
//           uio[5], open drain; lane 1 belongs to the hart, so a halt waits
//           for the end of the frame
//   hart 3  WS2812 LEDs on uo[6], timed by the barrel's exact clock: three
//           LEDs, red, green, blue, rotating once a frame
#include "fermata.h"

// ---------------------------------------------------------------- UART
#define UART_RATE 32212u                        // 2^24 * 115200 / 60 MHz: 520.8 clocks a bit

static uint8_t uart_line[64];
static uint32_t uart_lines;

static void uart_init(void) {
    PINS_PIN(2) = 1u | 1u << 7;                 // uo[2]: lane 0 tx_a, owner hart 0
    LANE(0, L_CFG) = 1u | 1u << 8;              // NRZ, idle high
    LANE(0, L_RATE) = UART_RATE;
    // a start bit (one 0) sampled half a bit after its edge, no resync, 8 data bits
    LANE(0, L_HUNT) = 0u | 0u << 8 | 8u << 12 | 15u << 16 | 0u << 20 | 7u << 24;
    LANE(0, L_CFG) = 1u | 1u << 8 | 1u << 10;   // RXEN last; ENDMODE 0: RXLEN+1 bits a unit
}

static void uart_put(uint32_t c) {
    while (!(LANE(0, L_TXD) & 15))
        pe_wait_ev(EV_L0_TX);
    LANE(0, L_TXD) = 9u << 16 | 1u << 9 | (c & 0xff) << 1;   // start 0, 8 bits LSB first, stop 1
    LANE(0, L_TXGO) = 0;                        // ignored while a packet runs: the byte follows it
}

static void uart_main(void) {
    uart_init();
    uint32_t n = 0;
    for (;;) {
        pe_wait_ev(EV_L0_RX);
        uint32_t e = LANE(0, L_RXD);
        if (!(e >> 31))
            continue;
        uint32_t c = e & 0xff;
        if (c != '\r' && n < sizeof uart_line) {
            uart_line[n++] = c;
            continue;
        }
        for (uint32_t i = 0; i < n; i++) {
            uint32_t d = uart_line[i];
            uart_put(d >= 'a' && d <= 'z' ? d - 32 : d);
        }
        uart_put('\r');
        uart_put('\n');
        uart_lines++;
        n = 0;
    }
}

// ---------------------------------------------------------------- SPI
#define SCK  (1u << 3)
#define MOSI (1u << 4)
#define CS   (1u << 5)
#define HALF 30u                                // clocks: SCK at 1 MHz

static uint32_t spi_id, spi_reads;

static uint32_t spi_byte(uint32_t o, uint32_t *t) {
    uint32_t in = 0;
    for (uint32_t i = 0; i < 8; i++) {
        uint32_t m = o & 0x80 ? MOSI : 0;
        o <<= 1;
        PINS_OUT = m;                           // SCK low, CS low, the bit
        *t += HALF;
        pe_wait(0, *t);
        PINS_OUT = m | SCK;                     // the rising edge: both sides sample
        in = in << 1 | (PINS_IN >> 5 & 1);
        *t += HALF;
        pe_wait(0, *t);
    }
    return in;
}

static void spi_main(void) {
    for (uint32_t p = 3; p <= 5; p++)           // firmware pins of hart 1; CS (uo[5]) is safe when high
        PINS_PIN(p) = (4u | 1u) << 5 | (p == 5 ? 2u << 11 : 0);
    PINS_OUT = CS;
    uint32_t t = cycle_now();
    for (;;) {
        t += 12000;                             // every 200 us
        pe_wait(0, t);
        PINS_OUT = 0;                           // CS low
        t = cycle_now() + HALF;
        pe_wait(0, t);
        spi_byte(0x9f, &t);
        uint32_t id = spi_byte(0, &t) << 16;
        id |= spi_byte(0, &t) << 8;
        id |= spi_byte(0, &t);
        PINS_OUT = 0;                           // SCK low for the last half period
        t += HALF;
        pe_wait(0, t);
        PINS_OUT = CS;
        spi_id = id;
        spi_reads++;
    }
}

// ---------------------------------------------------------------- CAN
#define CAN_RATE ((1u << 24) / 120 + 1)         // 500 kbit/s: 120 clocks a bit
#define CAN_ID   0x123u

static uint16_t can_w[8];
static uint8_t can_n[8];
static uint32_t can_nw, can_acc, can_nacc, can_crc, can_seq;

static void can_bit(uint32_t b, uint32_t crc) {
    if (crc)
        can_crc = pe_crc(can_crc ^ b << 31, 0x4599u << 17, 1, 1);   // CRC-15, MSB first, at bits 31..17
    can_acc = can_acc << 1 | b;
    if (++can_nacc == 16) {
        can_w[can_nw] = can_acc;
        can_n[can_nw++] = 16;
        can_acc = can_nacc = 0;
    }
}

static void can_field(uint32_t v, uint32_t n, uint32_t crc) {
    while (n--)
        can_bit(v >> n & 1, crc);
}

static void can_send(const uint8_t *d, uint32_t dlc) {
    LANE(1, L_TXGO) = 1u << 19;                 // flush what a forced halt left in the FIFO
    can_nw = can_acc = can_nacc = can_crc = 0;
    can_field(0, 1, 1);                         // SOF
    can_field(CAN_ID, 11, 1);
    can_field(0, 3, 1);                         // RTR, IDE, r0
    can_field(dlc, 4, 1);
    for (uint32_t i = 0; i < dlc; i++)
        can_field(d[i], 8, 1);
    can_field(can_crc >> 17, 15, 0);
    if (can_nacc) {
        can_w[can_nw] = can_acc;
        can_n[can_nw++] = can_nacc;
    }
    // SOF to CRC is stuffed by the lane; the line idles recessive for the
    // delimiters, the ACK slot (the other node pulls it) and EOF
    for (uint32_t i = 0; i < can_nw; i++) {
        pe_wait_ev(EV_L1_TX);
        LANE(1, L_TXD) = (uint32_t)(can_n[i] - 1) << 16 | can_w[i];
        if (i == 1)
            LANE(1, L_TXGO) = 0;
    }
    if (can_nw < 2)
        LANE(1, L_TXGO) = 0;
    while (LANE(1, L_STAT) >> 11 & 1)           // until the frame has gone
        pe_wait(0, cycle_now() + 120);
}

static void can_main(void) {
    PINS_PIN(13) = 3u | 1u << 3 | (4u | 2u) << 5;   // uio[5]: lane 1 tx_a, open drain, owner hart 2
    LANE(1, L_CFG) = 1u | 5u << 2 | 1u << 5 | 1u << 6 | 1u << 8;   // NRZ, stuff 5 any level, MSB first, idle 1
    LANE(1, L_RATE) = CAN_RATE;
    uint32_t t = cycle_now();
    for (;;) {
        uint8_t d[4] = {(uint8_t)(can_seq >> 8), (uint8_t)can_seq, 0xca, 0xfe};
        can_send(d, 4);
        can_seq++;
        t += 18000;                             // a frame every 300 us
        pe_wait(0, t);
    }
}

// ---------------------------------------------------------------- WS2812
// A bit is 80 clocks (1.33 us): high for 24 (0.40 us, a 0) or 44 (0.73 us, a
// 1), inside the WS2812B's limits (T0H 0.4, T1H 0.8, T0L 0.85, T1L 0.45 us,
// each +-0.15). An instruction slot is 4 clocks, so the loop is scheduled by
// hand: the next bit's deadlines are computed in the high time (4 slots fit
// in the shortest) and after the falling edge, and each LED's last bit is
// unrolled so that loading the next LED's word costs no time.
//   ws_send(words, count): each word holds one LED's 24 bits (GRB) at the top;
//   uo[6] through hart 3's OUT
__asm__(
    "    .section .text.ws_send, \"ax\"\n"
    "    .globl ws_send\n"
    "ws_send:\n"
    "    li    a2, 0x40\n"                     // the LED bit in OUT
    "    lw    t0, 0(a0)\n"                     // b: the LED's bits, the next one at bit 31
    "    addi  a0, a0, 4\n"
    "    srai  t2, t0, 31\n"
    "    andi  t2, t2, 20\n"                    // d = 20 for a 1, 0 for a 0
    "    csrr  a3, cycle\n"
    "    addi  a3, a3, 16\n"                    // t: the rising edge
    "    add   a4, a3, t2\n"
    "    addi  a4, a4, 24\n"                    // f = t + 24 + d: the falling edge
    "1:  li    t1, 23\n"
    "2:  .insn r 0x0b, 0, 0, x0, x0, a3\n"      // pe.wait until t
    "    sw    a2, -0x800(x0)\n"                // rise
    "    addi  a3, a3, 80\n"                    // the next bit, in the high time
    "    slli  t0, t0, 1\n"
    "    srai  t2, t0, 31\n"
    "    andi  t2, t2, 20\n"
    "    .insn r 0x0b, 0, 0, x0, x0, a4\n"      // pe.wait until f
    "    sw    x0, -0x800(x0)\n"                // fall
    "    add   a4, a3, t2\n"
    "    addi  a4, a4, 24\n"
    "    addi  t1, t1, -1\n"
    "    bnez  t1, 2b\n"
    "    .insn r 0x0b, 0, 0, x0, x0, a3\n"      // the LED's last bit
    "    sw    a2, -0x800(x0)\n"
    "    addi  a3, a3, 80\n"
    "    lw    t0, 0(a0)\n"                     // the next LED's word (past the end: unused)
    "    srai  t2, t0, 31\n"
    "    andi  t2, t2, 20\n"
    "    .insn r 0x0b, 0, 0, x0, x0, a4\n"
    "    sw    x0, -0x800(x0)\n"
    "    add   a4, a3, t2\n"
    "    addi  a4, a4, 24\n"
    "    addi  a0, a0, 4\n"
    "    addi  a1, a1, -1\n"
    "    bnez  a1, 1b\n"
    "    ret\n"
    "    .text\n");
void ws_send(const uint32_t *words, uint32_t n);

#define LED (1u << 6)

static uint32_t ws_frames;

static void ws_main(void) {
    PINS_PIN(6) = (4u | 3u) << 5 | 1u << 8;     // uo[6]: hart 3, held low while halted (a latch)
    static const uint32_t col[3] = {0x00ff00u << 8, 0xff0000u << 8, 0x0000ffu << 8};   // GRB: red, green, blue
    uint32_t w[3];
    uint32_t r = 0;                             // the rotation, kept below 3 (no divider)
    for (;;) {
        for (uint32_t i = 0, k = r; i < 3; i++, k = k == 2 ? 0 : k + 1)
            w[i] = col[k];
        ws_send(w, 3);
        ws_frames++;
        r = r == 2 ? 0 : r + 1;
        pe_wait(0, cycle_now() + 6000);         // 100 us low: the LEDs latch
    }
}

void hart_main(uint32_t hart) {
    if (hart == 0) {
        PINS_OWN = OWN_LANE0(0) | OWN_LANE1(2);
        PINS_LANEIN = 0x4300u | 4u << 4 | 4u;   // lane 0 rx on ui[4]; lane 1 as at reset
        uart_main();
    }
    if (hart == 1)
        spi_main();
    if (hart == 2)
        can_main();
    ws_main();
}
