// The DCF77 time signal, as a receiver module gives it: on uo[0] a pulse
// starts each second, 100 ms for a 0 and 200 ms for a 1, and second 59 has
// none. The 14 bits kept for warnings and weather carry the payload.
#include "flex.h"
static const uint8_t data[16] = {DRAW_BYTES};
static uint32_t ones(uint32_t v) { uint32_t n = 0; for (; v; v &= v - 1) n++; return n & 1; }
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_PIN(0) = PIN_FW(0);
    busy_init(0);
    HALT_BOUND_MS(1000);
    uint32_t t = cycle_now() + US(100000), m = 0x24, k = 0;                // the minute, in BCD
    for (uint32_t first = 1;; first = 0) {
        uint32_t h = 0x11, date = 0x24 | 4 << 6 | 0x12 << 9 | 0x26 << 14;      // Thursday, 24.12.26, 11:24 CET
        uint32_t lo = (data[k] | (data[k + 1] & 63) << 8) << 1 | 1u << 18 | 1u << 20 | m << 21 | ones(m) << 28;
        uint32_t hi = h | ones(h) << 6 | date << 7 | ones(date) << 29;                          // from second 29
        for (uint32_t s = 0; s < 59; s++, t += US(1e6)) {
            if (first && s < 56) { s = 56; }                                                    // begins near a minute's end
            uint32_t bit = s < 29 ? lo >> s & 1 : hi >> (s - 29) & 1;
            until(t);
            PINS_OUT = BUSY | UO(0);
            until(t + (bit ? US(200e3) : US(100e3)));
            PINS_OUT = 0;
        }
        t += US(1e6);
        k = first ? 0 : (k + 2) & 15;
        if (!first) m = (m & 15) == 9 ? m + 7 : m + 1;
        if (m == 0x60) m = 0;
    }
}
