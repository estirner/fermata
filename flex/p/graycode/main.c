// A rotary encoder's two outputs in quadrature: A uo[0], B uo[1]. Each payload
// byte, signed, turns it by that many steps, 50,000 a second.
#include "flex.h"
static const int8_t moves[16] = {DRAW_BYTES};
static uint32_t gray(uint32_t p) { p &= 3; return p ^ p >> 1; }
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_PIN(0) = PINS_PIN(1) = PIN_FW(0);
    busy_init(0);
    HALT_BOUND_MS(6);
    uint32_t pos = 0;
    for (;;)
        for (uint32_t i = 0; i < 16; i++) {
            int32_t n = moves[i], d = n < 0 ? -1 : 1;
            uint32_t t = cycle_now() + 60;
            for (; n; n -= d) {
                pos += d;
                uint32_t g = gray(pos);
                until(t);
                PINS_OUT = BUSY | g;
                t += US(20);
            }
            until(t);
            PINS_OUT = gray(pos);
            pause_for(US(50));
        }
}
