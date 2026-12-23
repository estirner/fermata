// An AM2302 humidity and temperature sensor (DHT22) on uio[3], open drain. The
// host holds the line low for 1 ms or more and lets go; the sensor answers with
// a response pulse and 40 bits: humidity, temperature, checksum. The payload is
// four readings.
#include "flex.h"
#define LINE UIO(3)
static const uint8_t data[16] = {DRAW_BYTES};
volatile uint32_t readings;
static uint32_t t;

static void low_high(uint32_t low, uint32_t high) {
    PINS_OUT = BUSY | LINE;
    until(t += low);
    PINS_OUT = BUSY;
    until(t += high);
}

void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_PIN(11) = PIN_FW(0) | PIN_OD;
    busy_init(0);
    HALT_BOUND_MS(15);
    PINS_EV(0) = 11 | 2u << 4;                  // the line falls
    PINS_EV(1) = 11 | 1u << 4;                  // the line rises
    for (uint32_t n = 0;;) {
        PINS_EVSTAT = 3;
        pe_wait_ev(EV_PIN(0));
        PINS_OUT = BUSY;
        t = cycle_now();
        pe_wait_ev(EV_PIN(1));
        if (cycle_now() - t >= US(800)) {
            uint8_t b[5] = {0, 0, 0, 0, 0};
            for (uint32_t i = 0; i < 4; i++)
                b[4] += b[i] = data[n + i];
            t = cycle_now();
            until(t += US(30));
            low_high(US(80), US(80));
            for (uint32_t i = 0; i < 40; i++)
                low_high(US(50), b[i >> 3] >> (7 - (i & 7)) & 1 ? US(70) : US(26));
            low_high(US(50), US(5));
            n = (n + 4) & 15;
            readings++;
        }
        PINS_OUT = 0;
    }
}
