// The commander of a LIN bus at 19200 baud: TXD of the transceiver on uo[0],
// its RXD on ui[3]. Three frames in turn: two carry the payload to the
// responders, the third asks one of them for eight bytes. LIN 2: the checksum
// covers the identifier.
#include "flex.h"
#define BIT HZ(19200)
static const uint8_t data[16] = {DRAW_BYTES};
volatile uint32_t frames, bad;                  // answers taken, and those that were wrong or did not come
static uint32_t t;

static void level(uint32_t v, uint32_t bits) {
    until(t);
    PINS_OUT = BUSY | v;
    while (bits--) t += BIT;
}
static void byte(uint32_t v) {
    v = v << 1 | 1u << 9;
    for (uint32_t i = 0; i < 10; i++, v >>= 1)
        level(v & 1, 1);
}
static uint32_t header(uint32_t id) {
    uint32_t p0 = (id ^ id >> 1 ^ id >> 2 ^ id >> 4) & 1, p1 = ~(id >> 1 ^ id >> 3 ^ id >> 4 ^ id >> 5) & 1;
    t = cycle_now() + 100;
    level(0, 14);                               // the break
    level(1, 2);
    byte(0x55);
    id |= p0 << 6 | p1 << 7;
    byte(id);
    until(t);
    return id;
}
static uint32_t add(uint32_t sum, uint32_t b) { sum += b; return sum > 255 ? sum - 255 : sum; }
static void publish(uint32_t id, const uint8_t *p) {
    uint32_t sum = header(id);
    for (uint32_t i = 0; i < 8; i++) {
        sum = add(sum, p[i]);
        byte(p[i]);
    }
    byte(~sum & 0xff);
    until(t);
}
static void subscribe(uint32_t id) {
    uint32_t sum = header(id), ok = 1;
    while (LANE(0, L_RXD))                      // what this chip sent has come back
        ;
    for (uint32_t i = 0; i < 9; i++) {
        if (!(pe_wait(EV_L0_RX, cycle_now() + 20 * BIT) & EV_L0_RX)) { ok = 0; break; }
        uint32_t b = LANE(0, L_RXD) & 0xff;
        sum = add(sum, b);
        if (i < 8) ok &= b == (data[i] ^ 0xff);
    }
    ok &= sum == 0xff;
    frames += ok;
    bad += !ok;
    pause_for(2 * BIT);
}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_OUT = UO(0);
    PINS_PIN(0) = PIN_FW(0);
    busy_init(0);
    HALT_BOUND_MS(20);
    PINS_OWN = OWN_LANE0(0);
    PINS_LANEIN = 3;
    LANE(0, L_CFG) = 0;
    LANE(0, L_RATE) = RATE(19200);
    LANE(0, L_HUNT) = 1u | 1u << 8 | 8u << 12 | 15u << 20 | 7u << 24;
    LANE(0, L_CFG) = 1u | 1u << 8 | 1u << 10;
    pause_for(US(1000));
    for (;;)
        for (uint32_t i = 0; i < 3; i++) {
            if (i < 2) publish(0x10 + i, data + 8 * i);
            else subscribe(0x20);
            PINS_OUT = UO(0);
            pause_for(US(2000));
        }
}
