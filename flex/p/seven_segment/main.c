// A seven-segment display, common cathode: segments a-e on uo[0-4], f and g on
// uio[5] and uio[6]. The payload as 32 hexadecimal digits, 1 ms each, dark for
// 100 us between them.
#include "flex.h"
static const uint8_t data[16] = {DRAW_BYTES};
//                                  0     1     2     3     4     5     6     7     8     9     A     b     C     d     E     F
static const uint8_t font[16] = {0x3f, 0x06, 0x5b, 0x4f, 0x66, 0x6d, 0x7d, 0x07, 0x7f, 0x6f, 0x77, 0x7c, 0x39, 0x5e, 0x79, 0x71};
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    for (uint32_t i = 0; i < 5; i++)
        PINS_PIN(i) = PIN_FW(0);
    PINS_PIN(13) = PINS_PIN(14) = PIN_FW(0) | PIN_DIR;
    busy_init(0);
    for (;;)
        for (uint32_t i = 0; i < 32; i++) {
            uint32_t s = font[data[i >> 1] >> (i & 1 ? 0 : 4) & 15], t = cycle_now();
            PINS_OUT = BUSY | (s & 31) | (s >> 5) << 13;    // all seven change at once
            until(t + US(1000));
            PINS_OUT = 0;
            pause_for(US(100));
        }
}
