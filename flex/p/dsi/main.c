// A DSI lighting controller (Digital Serial Interface, before DALI) on uo[0]:
// 1200 baud Manchester, a start bit, a level, four stop bits. The payload is
// 16 levels.
#include "flex.h"
#define TE US(1e6 / 1200)                       // half a bit
static const uint8_t level[16] = {DRAW_BYTES};
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_PIN(0) = PIN_FW(0);
    busy_init(0);
    HALT_BOUND_MS(40);
    pause_for(US(6000));
    for (;;)
        for (uint32_t i = 0; i < 16; i++) {
            uint32_t t = cycle_now(), w = level[i];        // the start bit is a 0: low, then high
            for (int k = 8; k >= 0; k--) {
                uint32_t v = w >> k & 1;
                PINS_OUT = BUSY | v;
                until(t += TE);
                PINS_OUT = BUSY | !v;
                until(t += TE);
            }
            PINS_OUT = BUSY;
            until(t += 8 * TE);                            // the stop bits
            PINS_OUT = 0;
            pause_for(US(500));
        }
}
