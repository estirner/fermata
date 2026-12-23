// The trace port of an ARM Cortex-M: two streams packed into the 16-byte
// frames of its trace port interface unit, on the SWO pin (uo[0]) as a UART at
// 2 Mbit/s by lane 1. Seven of a frame's bytes give up their lowest bit to say
// "a stream's number, not data"; the last byte carries those bits.
#include "flex.h"
static const uint8_t data[16] = {DRAW_BYTES};
static const uint8_t burst[4][3] = {{1, 0, 3}, {2, 8, 4}, {1, 3, 5}, {2, 12, 4}};   // stream, first byte, count
static uint8_t frame[16];
static uint32_t b, k, now;                      // where we are in the bursts, and the frame's current stream

static uint32_t stream(void) { return b < 4 ? burst[b][0] : 0; }
static uint32_t after(void) { return b < 4 && k + 1 < burst[b][2] ? stream() : b < 3 ? burst[b + 1][0] : 0; }
static uint32_t take(void) {                    // stream 0, all zeros, fills what is left
    if (b == 4) return 0;
    uint32_t v = data[burst[b][1] + k];
    if (++k == burst[b][2]) { k = 0; b++; }
    return v;
}
static void fill(void) {
    uint32_t low = 0;
    for (uint32_t i = 0; i < 15; i += 2) {
        uint32_t bit = 1u << (i >> 1), v;
        if (stream() != now) {                  // a new stream from the next byte on
            frame[i] = (now = stream()) << 1 | 1;
            if (i < 14) frame[i + 1] = take();
        } else if (i < 14 && after() != now) {  // from the byte after the next one on
            v = after();
            frame[i + 1] = take();
            frame[i] = (now = v) << 1 | 1;
            low |= bit;
        } else {
            v = take();
            frame[i] = v & 0xfe;
            if (v & 1) low |= bit;
            if (i < 14) frame[i + 1] = take();
        }
    }
    frame[15] = low;
}
static void out(const uint8_t *p, uint32_t n) {
    PINS_OUT = BUSY;
    for (uint32_t i = 0; i < n; i++) {
        pe_wait_ev(EV_L1_TX);
        LANE(1, L_TXD) = 9u << 16 | 1u << 9 | p[i] << 1;
        if (!i) LANE(1, L_TXGO) = 0;
    }
    while (LANE(1, L_TXGO) & 1)
        ;
    PINS_OUT = 0;
}
void hart_main(uint32_t hart) {
    static const uint8_t sync[4] = {0xff, 0xff, 0xff, 0x7f};
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_OWN = OWN_LANE1(0);
    LANE(1, L_RATE) = RATE(2e6);
    LANE(1, L_CFG) = 1u | 1u << 8;              // rests high
    PINS_PIN(0) = PIN_L1A | PIN_FW(0);
    busy_init(0);
    pause_for(US(20));
    for (;;) {
        out(sync, 4);
        for (b = 0, now = 0; b < 4 || now;) {
            fill();
            out(frame, 16);
        }
        pause_for(US(10));
    }
}
