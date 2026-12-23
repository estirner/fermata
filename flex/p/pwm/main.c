// Pulse-width modulation on uo[0] at 25 kHz, the rate of four-wire fans: 256
// steps of 8 clocks between 7 and 92 percent. Sixteen periods carry the
// payload, a seventeenth of one half ends the frame, and a halt leaves the pin
// low.
#include "flex.h"
#define PERIOD 2400u
static const uint8_t data[16] = {DRAW_BYTES};
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    uint32_t high[17];
    for (uint32_t i = 0; i < 16; i++)
        high[i] = 176 + (data[i] << 3);
    high[16] = PERIOD / 2;
    PINS_PIN(0) = PIN_FW(0) | SAFE_LOW;
    busy_init(0);
    for (;;) {
        uint32_t t = cycle_now() + 200;
        for (uint32_t i = 0; i < 17; i++) {
            until(t);
            PINS_OUT = BUSY | UO(0);
            until(t + high[i]);
            PINS_OUT = BUSY;
            t += PERIOD;
        }
        until(t);
        PINS_OUT = 0;
    }
}
