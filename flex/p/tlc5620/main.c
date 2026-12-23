// A TLC5620 quad 8-bit DAC: CLK uo[0], DATA uo[1], LOAD uo[2], LDAC uo[3],
// clocked at 750 kHz (1 MHz at most). Four values go in, then LDAC updates the four outputs at
// once; a halt never leaves half of them loaded.
#include "flex.h"
#define CLK UO(0)
#define DATA UO(1)
#define LOAD UO(2)
#define LDAC UO(3)
#define HALF 40u
static const uint8_t data[16] = {DRAW_BYTES};
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_OUT = LOAD | LDAC;
    for (uint32_t i = 0; i < 4; i++)
        PINS_PIN(i) = PIN_FW(0);
    busy_init(0);
    for (;;)
        for (uint32_t i = 0; i < 16; i += 4) {
            for (uint32_t k = 0; k < 4; k++) {
                uint32_t w = k << 9 | (i >> 2 & 1) << 8 | data[i + k], o = BUSY | LOAD | LDAC, t = cycle_now() + 40;
                for (int n = 10; n >= 0; n--) {
                    uint32_t d = o | (w >> n & 1 ? DATA : 0);
                    until(t);
                    PINS_OUT = d | CLK;
                    until(t += HALF);
                    PINS_OUT = d;                       // the DAC takes DATA on the fall
                    t += HALF;
                }
                until(t);
                PINS_OUT = o & ~LOAD;
                pause_for(HALF);
                PINS_OUT = o;
            }
            PINS_OUT = BUSY | LOAD;
            pause_for(HALF);
            PINS_OUT = LOAD | LDAC;
            pause_for(US(10));
        }
}
