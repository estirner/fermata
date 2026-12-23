// A DS1307 real-time clock at I2C address 0x68: time in BCD that runs, the
// control register and 56 bytes of RAM, which hold the payload. Hart 0
// answers the bus, hart 1 counts the seconds.
#include "flex.h"
#include "i2c_dev.h"
static volatile uint8_t clock_[7] = {0x59, 0x22, 0x10, 0x04, 0x23, 0x12, 0x26};    // Wednesday, 23.12.2026 10:22:59
static uint8_t copy[7], ram[57] = {0x03, DRAW_BYTES};                              // register 7 is ram[0]
static uint32_t ptr;

static uint32_t i2c_select(uint32_t a) {
    if (a >> 1 != 0x68) return 0;
    for (uint32_t i = 0; i < 7; i++)            // the time stands still for as long as it is read
        copy[i] = clock_[i];
    return 1;
}
static uint32_t i2c_put(uint32_t n, uint32_t b) {
    if (n == 0) { ptr = b & 63; return 1; }
    if (ptr < 7) clock_[ptr] = b;
    else ram[ptr - 7] = b;
    ptr = (ptr + 1) & 63;
    return 1;
}
static uint32_t i2c_get(uint32_t n) {
    uint32_t p = ptr;
    ptr = (ptr + 1) & 63;
    return p < 7 ? copy[p] : ram[p - 7];
}
static void i2c_done(void) {}

static uint32_t up(uint32_t i, uint32_t limit, uint32_t first) {     // one BCD step; 1 when it starts again
    uint32_t v = clock_[i] + 1;
    if ((v & 15) > 9) v += 6;
    clock_[i] = v > limit ? first : v;
    return v > limit;
}
static void second(void) {
    static const uint8_t days[] = {0x31, 0x28, 0x31, 0x30, 0x31, 0x30, 0x31, 0x31, 0x30, 0x31, 0x30, 0x31};
    if (clock_[0] & 0x80) return;               // the halt bit
    if (!up(0, 0x59, 0) || !up(1, 0x59, 0) || !up(2, 0x23, 0)) return;
    up(3, 7, 1);
    uint32_t m = clock_[5], y = clock_[6], last = days[(m >> 4) * 10 + (m & 15) - 1];
    if (m == 2 && !(((y >> 4) * 2 + (y & 15)) & 3)) last = 0x29;
    if (up(4, last, 1) && up(5, 0x12, 1)) up(6, 0x99, 0);
}

void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart == 2) sleep_forever();
    if (hart == 1) {
        uint32_t t = cycle_now() + US(2500);    // where in its second a clock starts is chance
        for (;; t += 60000000) {
            until(t);
            second();
        }
    }
    busy_init(0);
    HALT_BOUND_MS(20);
    i2c_device(0);
}
