// An EM4100 tag: it takes its time from the reader's 125 kHz field, which a
// coil and a comparator put on ui[4], and keys its coil's load with uo[0].
// Manchester code at 64 field cycles a bit; nine ones, ten digits with their
// parities, four column parities and a zero. Four tags carry the payload.
#include "flex.h"
static const uint8_t data[20] = {DRAW_BYTES, DRAW0, DRAW1, DRAW2, DRAW3};
static void half(uint32_t v) {                  // for 32 cycles of the field
    PINS_OUT = BUSY | v;
    for (uint32_t i = 0; i < 32; i++) {
        PINS_EVSTAT = 1;
        pe_wait_ev(EV_PIN(0));
    }
}
static void bit(uint32_t v) { half(v); half(!v); }
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_OUT = 1;
    PINS_PIN(0) = PIN_FW(0);
    PINS_EV(0) = 4 | 1u << 4;                   // the field rises
    busy_init(0);
    HALT_BOUND_MS(60);
    pause_for(US(1500));
    for (;;)
        for (uint32_t t = 0; t < 20; t += 5) {
            uint32_t column = 0;
            for (uint32_t i = 0; i < 9; i++)
                bit(1);
            for (uint32_t d = 0; d < 10; d++) {
                uint32_t v = data[t + (d >> 1)] >> (d & 1 ? 0 : 4) & 15, p = 0;
                column ^= v;
                for (int k = 3; k >= 0; k--) {
                    p ^= v >> k & 1;
                    bit(v >> k & 1);
                }
                bit(p);
            }
            for (int k = 3; k >= 0; k--)
                bit(column >> k & 1);
            bit(0);
            PINS_OUT = 1;                       // the load stays as the last half bit left it
            pause_for(US(1000));
        }
}
