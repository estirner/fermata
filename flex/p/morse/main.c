// A Morse key on uo[0]: 30 words a minute, so a dot of 40 ms. The payload as
// 32 hexadecimal digits in groups of four, over and over.
#include "flex.h"
static const uint8_t data[16] = {DRAW_BYTES};
static const uint8_t code[16] = {               // after the first 1, from the left: 0 a dot, 1 a dash
    0x3f, 0x2f, 0x27, 0x23, 0x21, 0x20, 0x30, 0x38, 0x3c, 0x3e, 0x05, 0x18, 0x1a, 0x0c, 0x02, 0x12};
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_PIN(0) = PIN_FW(0);
    busy_init(0);
    HALT_BOUND_MS(1500);
    uint32_t t = cycle_now() + US(100000);
    for (;;)
        for (uint32_t i = 0; i < 32; i++) {
            uint32_t c = code[data[i >> 1] >> (i & 1 ? 0 : 4) & 15], n = 7;
            while (!(c >> n)) n--;
            if ((int32_t)(t - cycle_now()) < 400)       // after a halt
                t = cycle_now() + 400;
            until(t);
            PINS_OUT = BUSY;
            while (n--) {
                until(t);
                PINS_OUT = BUSY | UO(0);
                until(t += c >> n & 1 ? US(120000) : US(40000));
                PINS_OUT = n ? BUSY : 0;
                t += US(40000);
            }
            t += (i & 3) == 3 ? US(240000) : US(80000); // three dots between letters, seven between words
        }
}
