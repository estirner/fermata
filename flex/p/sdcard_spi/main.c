// An SD card of the first kind (SDSC) in SPI mode: chip select uio[6], clock
// ui[4], data in ui[3], data out uio[3]; the host makes the clock, lane 0
// follows it. Block 0 holds the payload, 32 times; block 1 is kept in memory.
// A card that is busy holds its output low, and a host waits for it: that is
// what the pin's park rule does while a debugger holds the hart, and a halt
// waits until the card is not selected.
#include "flex.h"
#define OUT_IDLE (PIN_FW(0) | PIN_OD | PARK_HOLD(0))
#define OUT_LANE (PIN_L0A | PIN_FW(0))
static const uint8_t data[16] = {DRAW_BYTES};
static const uint8_t csd[16] = {0x00, 0x26, 0x00, 0x32, 0x5b, 0x59, 0x00, 0x7f, 0xc0, 0x00, 0x7f, 0x80, 0x0a, 0x40, 0x00, 0x43};   // 1 MB, blocks of 512
static uint8_t block[512];                      // block 1
volatile uint32_t crc_errors, blocks_in, blocks_out;
static uint32_t idle, crc_on, app;

static int take(void) {                         // the next byte from the host; -1 when it lets the card go
    uint32_t e = pe_wait_ev(EV_L0_RX | EV_PIN(0));
    if (e & EV_L0_RX) return LANE(0, L_RXD) & 0xff;
    return -1;
}
static void put(uint32_t v) {
    pe_wait_ev(EV_L0_TX);
    LANE(0, L_TXD) = 7u << 16 | v;
}
static void start(void) {                       // with the clock's next fall
    LANE(0, L_TXGO) = 0;
    while (!(LANE(0, L_TXGO) & 1) && !UIO_IN(6))
        ;
}
static void go(void) {                          // from the next byte's first bit
    PINS_PIN(11) = OUT_LANE;
    if (take() >= 0) start();
}
static void end(void) {                         // sent, or the host has gone
    while (LANE(0, L_TXGO) & 1)
        ;
    PINS_PIN(11) = OUT_IDLE;
    while (LANE(0, L_RXD) >> 31)
        ;
}
static void answer(uint32_t r1, uint32_t n, uint32_t more) {     // R1 and n more bytes, most significant first
    put(r1 | idle);
    while (n--) put(more >> 8 * n & 0xff);
    go();
    end();
}
static uint32_t crc16(uint32_t c, uint32_t v) { return pe_crc(c ^ v << 24, 0x10210000u, 8, 1); }

static void send(const uint8_t *p, uint32_t n, uint32_t mask) {  // R1, a start token, n bytes, CRC-16
    uint32_t c = 0;
    put(idle);
    put(0xff);
    put(0xfe);
    go();
    for (uint32_t i = 0; i < n; i++) {
        uint32_t v = p[i & mask];
        put(v);
        c = crc16(c, v);
    }
    put(c >> 24);
    put(c >> 16 & 0xff);
    end();
}
static void receive(void) {                     // a block for block 1
    int v;
    uint32_t c = 0;
    answer(0, 0, 0);
    while ((v = take()) != 0xfe)
        if (v < 0) return;
    for (uint32_t i = 0; i < 512; i++) {
        if ((v = take()) < 0) return;
        block[i] = v;
        c = crc16(c, v);
    }
    put(0x05);                                  // accepted; then busy for 16 bytes
    for (uint32_t i = 0; i < 4; i++) put(0);
    PINS_PIN(11) = OUT_LANE;
    v = take() << 8;
    v |= take();
    if (v == (int)(c >> 16) || !crc_on) {
        start();
        for (uint32_t i = 0; i < 12; i++) put(0);
        blocks_in++;
    } else {
        crc_errors++;
        LANE(0, L_TXGO) = 1u << 19;
        put(0x0b);                              // refused: the CRC is wrong
        go();
    }
    end();
}
static void command(uint32_t c) {               // its first byte has come
    uint32_t a = 0, k = pe_crc(c << 24, 0x12000000u, 8, 1), t = app;
    for (uint32_t i = 0; i < 4; i++) {
        uint32_t v = take() & 0xff;
        a = a << 8 | v;
        k = pe_crc(k ^ v << 24, 0x12000000u, 8, 1);
    }
    k ^= (take() & 0xff) << 24;
    c &= 63;
    app = 0;
    if ((crc_on || c == 0 || c == 8) && k >> 24 != 1) { crc_errors++; answer(8, 0, 0); }
    else if (t && c == 41) { static uint32_t asked; if (asked++) idle = 0; answer(0, 0, 0); }
    else if (c == 0) { idle = 1; answer(0, 0, 0); }
    else if (c == 8) answer(0, 4, a & 0xfff);   // the voltage and the pattern, back
    else if (c == 55) { app = 1; answer(0, 0, 0); }
    else if (c == 58) answer(0, 4, idle ? 0x00ff8000 : 0x80ff8000u);
    else if (c == 59) { crc_on = a & 1; answer(0, 0, 0); }
    else if (idle) answer(4, 0, 0);
    else if (c == 13) answer(0, 1, 0);
    else if (c == 16) answer(a == 512 ? 0 : 0x40, 0, 0);
    else if (c == 9) send(csd, 16, 15);
    else if (c == 17 && a == 0) { send(data, 512, 15); blocks_out++; }
    else if (c == 17 && a == 512) { send(block, 512, 511); blocks_out++; }
    else if (c == 24 && a == 512) receive();
    else answer(c == 17 || c == 24 ? 0x40 : 4, 0, 0);
}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_OWN = OWN_LANE0(0);
    PINS_LANEIN = 3u | 4u << 4 | 14u << 16;
    LANE(0, L_CFG) = 0;
    LANE(0, L_WIN) = 1u << 28 | 1u << 29;       // both ways at once, by the host's clock, mode 0
    LANE(0, L_HUNT) = 7u << 24;
    LANE(0, L_CFG) = 1u | 1u << 6 | 1u << 8 | 1u << 10 | 3u << 11;
    PINS_PIN(11) = OUT_IDLE;
    PINS_PIN(14) = PIN_FW(0) | SAFE_HIGH;
    PINS_EV(0) = 14 | 1u << 4;                  // chip select rises
    busy_init(0);
    HALT_BOUND_MS(30);
    for (;;) {
        PINS_OUT = 0;
        int v = take();
        if (v < 0) PINS_EVSTAT = 1;
        else if ((v & 0xc0) == 0x40) {
            PINS_OUT = BUSY;
            command(v);
        }
    }
}
