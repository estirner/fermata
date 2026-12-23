// Step and direction for a stepper motor driver: STEP uo[0], DIR uo[1]. Each
// payload byte, signed, is a move of that many steps at 50,000 steps a second.
#include "flex.h"
#define STEP UO(0)
#define DIR  UO(1)
static const int8_t moves[16] = {DRAW_BYTES};
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_PIN(0) = PINS_PIN(1) = PIN_FW(0);
    busy_init(0);
    HALT_BOUND_MS(6);
    for (;;)
        for (uint32_t i = 0; i < 16; i++) {
            int32_t n = moves[i];
            uint32_t d = BUSY | (n > 0 ? DIR : 0), t = cycle_now() + 200;
            if (n < 0) n = -n;
            PINS_OUT = d;                       // the direction, well before the first step
            for (; n; n--) {
                until(t);
                PINS_OUT = d | STEP;
                until(t + US(2));
                PINS_OUT = d;
                t += US(20);
            }
            until(t);
            PINS_OUT = d & ~BUSY;
            pause_for(US(50));
        }
}
