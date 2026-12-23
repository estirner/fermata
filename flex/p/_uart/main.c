// The framework's own trial: a UART transmitter by firmware, 115200 8N1 on uo[0]
#include "flex.h"
static const uint8_t text[8] = {DRAW0, DRAW1, DRAW2, DRAW3, DRAW4, DRAW5, DRAW6, DRAW7};
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_PIN(0) = PIN_FW(0);
    PINS_OUT = UO(0);
    busy_init(0);
    pause_for(US(200));
    for (;;) {
        for (uint32_t i = 0; i < 8; i++) {
            uint32_t w = 1u << 9 | (uint32_t)text[i] << 1, t = cycle_now() + 400;
            PINS_OUT = BUSY | UO(0);
            for (uint32_t k = 0; k < 10; k++, w >>= 1) {
                until(t);
                PINS_OUT = BUSY | (w & 1);
                t += HZ(115200);
            }
            until(t);
            PINS_OUT = UO(0);
            pause_for(US(20));
        }
    }
}
