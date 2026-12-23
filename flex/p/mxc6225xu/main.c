// A MEMSIC MXC6225XU accelerometer at I2C address 0x15: registers 0 and 1 are
// the acceleration along x and y, 2 the orientation, 3 (written by the host)
// the detection settings. Each reading of x and y carries two payload bytes.
#include "flex.h"
#include "i2c_dev.h"
static const uint8_t data[16] = {DRAW_BYTES};
volatile uint32_t reads, detection;
static uint32_t reg, k;
static uint32_t i2c_select(uint32_t a) { return a >> 1 == 0x15; }
static uint32_t i2c_put(uint32_t n, uint32_t b) {
    if (!n) reg = b;
    else if (reg++ == 3) detection = b;
    return 1;
}
static uint32_t i2c_get(uint32_t n) {
    uint32_t r = reg++;
    if (r == 1) reads++;
    return r == 0 ? data[k] : r == 1 ? data[k + 1] : r == 2 ? 0x05 : 0;
}
static void i2c_done(void) {
    if (reg == 2) k = (k + 2) & 15;                         // y was read: the next sample
    reg = 0;
}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    busy_init(0);
    HALT_BOUND_MS(20);
    i2c_device(0);
}
