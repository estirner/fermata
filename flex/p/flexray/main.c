// A FlexRay node, 10 Mbit/s: TXD uo[0] and TXEN uo[1] (low while it sends) by
// lane 1, RXD ui[3] into lane 0. In every cycle of 1 ms it sends the payload in
// slot 1, a sync frame with the cycle's number, and takes the other node's frame
// from slot 3. A byte on the wire is 1, 0 and eight bits, so lane 0 reads it as
// a UART would. A halted node misses its slots and joins again in time.
#include "flex.h"
#define CYCLE US(1000)
#define SLOT3 US(200)
static const uint8_t data[16] = {DRAW_BYTES};
static uint32_t line[32];                       // a frame: 256 bits, each with TXEN = 0 beside it
static uint8_t in[25];
static uint32_t n;
volatile uint32_t sent, taken, bad, sum;

static void bits(uint32_t v, uint32_t k) {
    while (k--) {
        if (!(n & 7)) line[n >> 3] = 15u << 16;
        line[n >> 3] |= (v >> k & 1) << (2 * (n & 7));
        n++;
    }
}
static uint32_t crc24;
static void byte(uint32_t v) {                  // the byte start sequence, then the byte; the CRC's state is kept to the left
    bits(0x200 | v, 10);
    crc24 = pe_crc(crc24 ^ v << 24, 0x5d6dcb00, 8, 1);
}
static uint32_t crc11(uint32_t v) {             // of 20 bits: sync, startup, identifier, length
    uint32_t s = 0x01au << 21;
    v <<= 12;
    for (uint32_t i = 0; i < 20; i += 4, v <<= 4) s = pe_crc(s ^ (v & 0xf0000000), 0x385u << 21, 4, 1);
    return s >> 21;
}
static void frame(uint32_t cycle) {
    uint32_t h = 3u << 18 | 1u << 7 | 8, c = crc11(h);          // sync and startup, slot 1, eight words
    n = 0;
    bits(0, 13);                                // the transmission start sequence
    bits(1, 1);                                 // the frame start sequence
    crc24 = 0xfedcba00;
    byte(0x20 | h >> 15);                       // a data frame (not a null frame)
    byte(h >> 7);
    byte((h & 0x7f) << 1 | c >> 10);
    byte(c >> 2);
    byte((c & 3) << 6 | cycle);
    for (uint32_t i = 0; i < 16; i++) byte(data[i]);
    uint32_t s = crc24;
    byte(s >> 24);
    byte(s >> 16 & 0xff);
    byte(s >> 8 & 0xff);
    bits(1, 2);                                 // the frame end sequence
}
static void check(uint32_t cycle) {             // in[0] is the start sequence
    const uint8_t *p = in + 1;
    uint32_t s = 0xfedcba00, h = (p[0] & 0x1f) << 15 | p[1] << 7 | p[2] >> 1, k = 0;
    for (uint32_t i = 0; i < 24; i++) s = pe_crc(s ^ p[i] << 24, 0x5d6dcb00, 8, 1);
    if (s || crc11(h) != ((p[2] & 1) << 10 | p[3] << 2 | p[4] >> 6) || h != (3u << 18 | 3u << 7 | 8) || (p[4] & 63) != cycle) bad++;
    else taken++;
    for (uint32_t i = 5; i < 21; i++) k = k << 1 ^ p[i];
    sum = k;
}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_OWN = OWN_LANE0(0) | OWN_LANE1(0);
    PINS_LANEIN = 3;
    LANE(1, L_RATE) = RATE(10e6);
    LANE(1, L_CFG) = 1u << 8 | 1u << 9;         // raw pairs of bits; both lines rest high
    LANE(0, L_RATE) = RATE(10e6);
    LANE(0, L_HUNT) = 1u | 1u << 8 | 8u << 12 | 15u << 20 | 7u << 24;
    PINS_PIN(0) = PIN_L1A | PIN_FW(0);
    PINS_PIN(1) = PIN_L1B | PIN_FW(0);
    busy_init(0);
    uint32_t t = cycle_now() + US(500), cycle = 0;
    for (;;) {
        frame(cycle);
        until(t - US(5));
        PINS_OUT = BUSY;
        if ((int32_t)(cycle_now() - t) < -100) {
            LANE(1, L_TXD) = line[0];
            LANE(1, L_TXD) = line[1];
            LANE(1, L_TXGO) = 1u << 16 | (t & 0xffff);
            for (uint32_t i = 2; i < 32; i++) {
                pe_wait_ev(EV_L1_TX);
                LANE(1, L_TXD) = line[i];
            }
            until(t + SLOT3 - US(10));
            sent++;
            LANE(0, L_CFG) = 1u | 1u << 6 | 1u << 8 | 1u << 10;             // the other node's slot begins
            uint32_t i = 0;
            for (; i < 25; i++) {
                if (!(pe_wait(EV_L0_RX, t + SLOT3 + US(40)) & EV_L0_RX)) break;
                in[i] = LANE(0, L_RXD);
            }
            LANE(0, L_CFG) = 0;
            while (LANE(0, L_RXD) >> 31)
                ;
            if (i == 25) check(cycle);
            else bad++;
        }
        PINS_OUT = 0;
        do {                                    // after a halt: the next cycle that is still to come
            t += CYCLE;
            cycle = (cycle + 1) & 63;
        } while ((int32_t)(t - cycle_now()) < (int32_t)US(300));
    }
}
