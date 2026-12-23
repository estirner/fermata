// A reader of NFC cards (ISO 14443 type A, 106 kbit/s). uo[0] switches the
// 13.56 MHz field: 1 on, 0 a pause of 2.5 us, which carry the reader's bits
// in modified Miller code; ui[3] is the envelope of the card's answer, 1 while
// its subcarrier is there (Manchester code). It selects a card with a seven-byte
// number, writes the payload into its pages 4 to 7 and reads it back. A card
// waits for as long as the field stays on, so a halt between two commands,
// with the field on, loses nothing.
#include "flex.h"
#define FIELD UO(0)
#define BIT ((uint32_t)(MHZ * 256 * 128 / 13.56 + 0.5))         // a bit in 1/256 clocks
static const uint8_t data[16] = {DRAW_BYTES};
volatile uint32_t rounds, bad, differ;
volatile uint8_t card[8];                       // its number
static uint8_t rx[20];
static uint32_t t0, at, prev;                   // the frame's start, the bit in 1/256 clocks after it, the bit before

static void gap(uint32_t a) {
    until(t0 + (a >> 8));
    PINS_OUT = BUSY;
    until(t0 + (a >> 8) + NS(2500));
    PINS_OUT = BUSY | FIELD;
}
static void bit(uint32_t v) {                   // a 1: a gap in the middle; a 0 after a 0: at the start; a 0 after a 1: none
    if (v) gap(at + BIT / 2);
    else if (!prev) gap(at);
    prev = v;
    at += BIT;
}
static uint32_t odd(uint32_t v) {
    v ^= v >> 4;
    v ^= v >> 2;
    return ~(v ^ v >> 1) & 1;
}
// The card's answer into rx: bytes with their parity; how many bits came, 0 for none
static uint32_t answer(void) {
    if (!(pe_wait(EV_PIN(0), cycle_now() + US(150)) & EV_PIN(0))) return 0;
    uint32_t t = cycle_now() - 8, a = BIT, n = 0, v = 0, k = 0, m = 0;
    for (;; a += BIT, n++) {
        until(t + ((a + BIT / 4) >> 8));
        uint32_t x = UI_IN(3);
        until(t + ((a + 3 * BIT / 4) >> 8));
        uint32_t y = UI_IN(3);
        if (x == y) return x ? 0 : n;           // no subcarrier in a whole bit: the end
        if (k < 8) {
            v |= x << k++;
            if (m < sizeof rx) rx[m] = v;
        } else {                                // the parity bit
            if (x != odd(v)) bad++;
            k = v = 0;
            m++;
        }
    }
}
static uint32_t crc_a(const uint8_t *p, uint32_t n) {
    uint32_t c = 0x6363;
    while (n--) c = pe_crc(c ^ *p++, 0x8408, 8, 0);
    return c;
}
// Sends n bytes, with a CRC if asked, or seven bits (n = 0), and takes the answer
static uint32_t exchange(uint8_t *b, uint32_t n, uint32_t crc) {
    if (crc) {
        uint32_t c = crc_a(b, n);
        b[n++] = c;
        b[n++] = c >> 8;
    }
    PINS_OUT = BUSY | FIELD;
    t0 = cycle_now() + 200;
    at = prev = 0;
    bit(0);
    if (!n)
        for (uint32_t i = 0; i < 7; i++) bit(b[0] >> i & 1);
    for (uint32_t i = 0; i < n; i++) {
        for (uint32_t k = 0; k < 8; k++) bit(b[i] >> k & 1);
        bit(odd(b[i]));
    }
    bit(0);                                     // the end: a 0, then nothing
    PINS_EVSTAT = 1;
    n = answer();
    pause_for(US(90));                          // the card must be ready again
    PINS_OUT = FIELD;
    pause_for(US(20));
    return n;
}
static uint32_t whole(uint32_t bits, uint32_t bytes) {          // that many bytes, and a good CRC over them
    return bits == bytes * 9 && !crc_a(rx, bytes);
}
static uint32_t pick(uint8_t *b, uint32_t level) {              // one level of the card's number, then "select"
    b[0] = level;
    b[1] = 0x20;
    if (exchange(b, 2, 0) != 45 || rx[0] ^ rx[1] ^ rx[2] ^ rx[3] ^ rx[4]) return 0x100;
    b[1] = 0x70;
    for (uint32_t i = 0; i < 5; i++) b[2 + i] = rx[i];
    return whole(exchange(b, 7, 1), 3) ? rx[0] : 0x100;
}
static uint32_t visit(uint8_t *b, uint32_t wake) {
    b[0] = wake;
    if (exchange(b, 0, 0) != 18) return 0;
    if (pick(b, 0x93) != 0x04 || b[2] != 0x88) return 0;        // more of its number to come
    for (uint32_t i = 0; i < 3; i++) card[i] = b[3 + i];
    if (pick(b, 0x95) != 0x00) return 0;
    for (uint32_t i = 0; i < 4; i++) card[3 + i] = b[2 + i];
    for (uint32_t i = 0; i < 4; i++) {
        b[0] = 0xa2;                            // write a page
        b[1] = 4 + i;
        for (uint32_t k = 0; k < 4; k++) b[2 + k] = data[4 * i + k];
        if (exchange(b, 6, 1) != 4 || rx[0] != 0xa) return 0;
    }
    b[0] = 0x30;                                // read four pages
    b[1] = 4;
    if (!whole(exchange(b, 2, 1), 18)) return 0;
    for (uint32_t i = 0; i < 16; i++) differ += rx[i] != data[i];
    b[0] = 0x50;                                // sleep; no answer
    b[1] = 0;
    return !exchange(b, 2, 1);
}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_OUT = FIELD;
    PINS_PIN(0) = PIN_FW(0);
    PINS_EV(0) = 3 | 1u << 4;                   // an answer begins
    busy_init(0);
    HALT_BOUND_MS(6);
    pause_for(US(500));                         // the card wakes up in the field
    for (uint32_t wake = 0x26;; wake = 0x52) {
        uint8_t b[12];
        if (visit(b, wake)) rounds++;
        else bad++;
        pause_for(US(300));
    }
}
