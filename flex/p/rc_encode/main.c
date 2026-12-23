// A PT2262 remote control encoder on uo[0]. A code word is twelve three-state
// digits and a sync pulse; the payload's 128 bits go out in seven words of 19
// bits (3^12 > 2^19).
#include "flex.h"
#define T US(8 / 0.076)                         // a short pulse: 8 periods of a 76 kHz oscillator

static const uint8_t data[17] = {DRAW_BYTES, 0};
static const uint32_t pow3[12] = {177147, 59049, 19683, 6561, 2187, 729, 243, 81, 27, 9, 3, 1};
static uint32_t t;

static void pulse(uint32_t high, uint32_t low) {
    PINS_OUT = BUSY | UO(0);
    until(t += high);
    PINS_OUT = BUSY;
    until(t += low);
}
static void half(uint32_t wide) { wide ? pulse(3 * T, T) : pulse(T, 3 * T); }

void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_PIN(0) = PIN_FW(0);
    busy_init(0);
    HALT_BOUND_MS(20);
    for (;;)
        for (uint32_t word = 0, bit = 0; word < 7; word++) {
            uint32_t v = 0;
            for (uint32_t i = 0; i < 19; i++, bit++)
                v = v << 1 | (bit < 128 ? data[bit >> 3] >> (7 - (bit & 7)) & 1 : 0);
            pause_for(US(100));
            t = cycle_now();
            for (uint32_t i = 0; i < 12; i++) {
                uint32_t d = 0;
                while (v >= pow3[i]) v -= pow3[i], d++;
                half(d == 1);                   // 0: two short pulses, 1: two wide, 2 (floating): short, wide
                half(d != 0);
            }
            pulse(T, 31 * T);                   // sync
            PINS_OUT = 0;
        }
}
