// A Wiegand card reader (the 26-bit format of access control): D0 on uo[0] and
// D1 on uo[1] rest high; a 40 us low pulse on one or the other is a bit, one
// every millisecond. Six cards hold the payload.
#include "flex.h"
static const uint8_t card[18] = {DRAW_BYTES, 0xa5, 0x3c};
static uint32_t t;
static void bit(uint32_t v) {
    PINS_OUT = BUSY | (v ? UO(0) : UO(1));
    until(t + US(40));
    PINS_OUT = BUSY | UO(0) | UO(1);
    until(t += US(1000));
}
static uint32_t odd(uint32_t v) {               // 1 when v has an odd number of ones
    uint32_t p = 0;
    for (; v; v &= v - 1) p ^= 1;
    return p;
}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_OUT = UO(0) | UO(1);
    PINS_PIN(0) = PINS_PIN(1) = PIN_FW(0);
    busy_init(0);
    HALT_BOUND_MS(40);
    for (;;)
        for (uint32_t c = 0; c < 18; c += 3) {
            uint32_t w = card[c] << 16 | card[c + 1] << 8 | card[c + 2];      // facility code, card number
            pause_for(US(4000));
            t = cycle_now();
            bit(odd(w >> 12));                                              // even parity over the first half
            for (int i = 23; i >= 0; i--)
                bit(w >> i & 1);
            bit(!odd(w & 0xfff));                                           // odd parity over the second
            PINS_OUT = UO(0) | UO(1);
        }
}
