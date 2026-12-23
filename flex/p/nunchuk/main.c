// A Wii Nunchuk, an I2C device at address 0x52: stick, accelerometer and two
// buttons in six bytes, a new sample for each read from register 0. After the
// console's old start (0x40 = 0) what it sends is scrambled, as in the real
// one; after the new start (0xf0 = 0x55) it is plain.
#include "flex.h"
static const uint8_t data[18] = {DRAW_BYTES, 0x80, 0x83};
static uint8_t report[6];
static uint32_t at, next, scramble = 1;
#include "i2c_dev.h"
static uint32_t i2c_select(uint32_t a) { return a >> 1 == 0x52; }
static uint32_t i2c_put(uint32_t n, uint32_t v) {
    if (!n) {
        at = v;
        if (!v) {                                       // register 0: take a new sample
            for (uint32_t i = 0; i < 6; i++) report[i] = data[next + i];
            next = next == 12 ? 0 : next + 6;
        }
        return 1;
    }
    if (at == 0x40 && !v) scramble = 1;
    if (at == 0xf0 && v == 0x55) scramble = 0;
    at++;
    return 1;
}
static uint32_t i2c_get(uint32_t n) {
    static const uint8_t id[6] = {0, 0, 0xa4, 0x20, 0, 0};
    uint32_t r = at++, v = r < 6 ? report[r] : r >= 0xfa ? id[(r - 0xfa) & 7] : 0xff;
    return scramble ? ((v - 0x17) ^ 0x17) & 0xff : v;
}
static void i2c_done(void) {}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    busy_init(0);
    i2c_device(0);
}
