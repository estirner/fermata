// The branch trace of a Renesas SuperH debugger port (AUD): clock uo[0], sync
// uo[1] (low while an address is sent), data uio[0-3]. An address goes out
// lowest digit first, and only as many digits (1, 2, 4 or 8) as changed.
#include "flex.h"
#define CK UO(0)
#define SYNC UO(1)
static const uint32_t branch[4] = {DRAW0 << 24 | DRAW1 << 16 | DRAW2 << 8 | DRAW3, DRAW4 << 24 | DRAW5 << 16 | DRAW6 << 8 | DRAW7,
                                   DRAW8 << 24 | DRAW9 << 16 | DRAW10 << 8 | DRAW11, DRAW12 << 24 | DRAW13 << 16 | DRAW14 << 8 | DRAW15};
static uint32_t last, t;
static void put(uint32_t v) {                   // one clock of 1.2 us; data changes on its fall
    PINS_OUT = v;
    until(t += 36);
    PINS_OUT = v | CK;
    until(t += 36);
}
static void trace(uint32_t a) {
    uint32_t d = a ^ last, k = d >> 16 ? 3 : d >> 8 ? 2 : d >> 4 ? 1 : 0;
    last = a;
    t = cycle_now() + 20;
    put(BUSY | SYNC | (8 | k) << 8);
    for (uint32_t n = 1u << k; n--; a >>= 4)
        put(BUSY | (a & 15) << 8);
    put(BUSY | SYNC | 3 << 8);                  // rest
    put(BUSY | SYNC | 3 << 8);
    PINS_OUT = SYNC | 3 << 8;
}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_OUT = SYNC | 3 << 8;
    PINS_PIN(0) = PINS_PIN(1) = PIN_FW(0);
    for (uint32_t i = 8; i < 12; i++)
        PINS_PIN(i) = PIN_FW(0) | PIN_DIR;
    busy_init(0);
    for (;;)
        for (uint32_t i = 0; i < 4; i++) {
            trace(branch[i]);
            trace(branch[i] ^ 0x5);             // a short jump, a longer one, one inside 64 KB
            trace(branch[i] ^ 0x75);
            trace(branch[i] ^ 0x2475);
            pause_for(US(3));
        }
}
