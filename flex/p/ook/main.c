// On-off keying of a 433 MHz transmitter with Manchester code on uo[0]: 4000
// bits a second. A frame is 16 ones, a zero, the payload and a one (its low half
// runs into the pause of three bits that ends the frame).
#include "flex.h"
#define HALF US(125)
static const uint8_t data[16] = {DRAW_BYTES};
static uint32_t t;
static void bit(uint32_t v) {
    PINS_OUT = BUSY | v;
    until(t += HALF);
    PINS_OUT = BUSY | !v;
    until(t += HALF);
}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_PIN(0) = PIN_FW(0);
    busy_init(0);
    HALT_BOUND_MS(60);
    for (;;) {
        pause_for(US(400));
        t = cycle_now();
        for (uint32_t i = 0; i < 16; i++)
            bit(1);
        bit(0);
        for (uint32_t i = 0; i < 128; i++)
            bit(data[i >> 3] >> (7 - (i & 7)) & 1);
        bit(1);
        until(t += 6 * HALF);
        PINS_OUT = 0;
    }
}
