// An Oregon Scientific THGN123N thermometer and hygrometer, as the keying
// input of its 433 MHz transmitter sees it on uo[0]: message format 2.1. Bits
// are Manchester coded at 1024 a second, each sent first inverted, then as it
// is. A message carries two payload bytes: its rolling code and, in tenths of
// a degree, its temperature.
#include "flex.h"
#define HALF HZ(2048)
static const uint8_t data[16] = {DRAW_BYTES};
static uint32_t t, sum;
static void symbol(uint32_t v) {                // 1: on, off
    PINS_OUT = BUSY | v;
    until(t += HALF);
    PINS_OUT = BUSY | !v;
    until(t += HALF);
}
static void nibble(uint32_t v) {
    sum += v;
    for (uint32_t i = 0; i < 4; i++, v >>= 1) {
        symbol(!(v & 1));
        symbol(v & 1);
    }
}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_PIN(0) = PIN_FW(0);
    busy_init(0);
    HALT_BOUND_MS(230);
    for (uint32_t k = 0;; k = (k + 2) & 15) {
        pause_for(US(10000));
        uint32_t d[3] = {data[k + 1], 0, 0};    // tenths, ones and tens of a degree
        for (; d[0] >= 100; d[2]++) d[0] -= 100;
        for (; d[0] >= 10; d[1]++) {
            d[0] -= 10;
            __asm__("" : "+r"(d[0]));           // the compiler would make it a division, which the chip has not
        }
        t = cycle_now();
        for (uint32_t i = 0; i < 4; i++) nibble(15);
        nibble(10);
        sum = 0;
        nibble(1); nibble(0xd); nibble(2); nibble(0);       // the sensor's kind: 1D20
        nibble(1);                                          // channel 1
        nibble(data[k] >> 4); nibble(data[k] & 15);
        nibble(0);                                          // the battery is good
        nibble(d[0]); nibble(d[1]); nibble(d[2]); nibble(0);
        nibble(5); nibble(4);                               // 45 percent humidity
        nibble(0);
        uint32_t c = sum;
        nibble(c & 15); nibble(c >> 4);
        nibble(0); nibble(0);
        PINS_OUT = 0;
    }
}
