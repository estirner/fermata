// The controller of a Nintendo Entertainment System: a 4021 shift register that
// takes the eight buttons while the console holds OUT0 (ui[3]) high and shifts
// one on at each rise of the console's clock (ui[4]). Data on uo[0], low for a
// pressed button: A first, then B, Select, Start, up, down, left, right.
#include "flex.h"
#define LATCH EV_PIN(0)
#define CLOCK EV_PIN(1)
static const uint8_t data[16] = {DRAW_BYTES};
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_PIN(0) = PIN_FW(0);
    busy_init(0);
    PINS_EV(0) = 3 | 1u << 4;
    PINS_EV(1) = 4 | 1u << 4;
    PINS_EVSTAT = 3;
    for (uint32_t k = 0;; k = (k + 1) & 15) {
        uint32_t b = data[k] << 1;
        pe_wait_ev(LATCH);
        PINS_OUT = BUSY | (b >> 8 & 1);
        PINS_EVSTAT = 3;
        for (uint32_t i = 0; i < 8; i++) {
            b <<= 1;
            uint32_t next = BUSY | (b >> 8 & 1);    // after the eighth: the register's serial input, low
            pe_wait_ev(CLOCK);
            PINS_OUT = next;
            PINS_EVSTAT = CLOCK >> 8;
        }
        PINS_OUT = 0;
    }
}
