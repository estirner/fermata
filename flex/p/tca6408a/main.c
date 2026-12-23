// The host of a TCA6408A, an 8-bit input and output expander at I2C address
// 0x20: makes every pin an output, sets each payload byte and reads the pins.
#include "flex.h"
#include "i2c_host.h"
static const uint8_t data[16] = {DRAW_BYTES};
volatile uint32_t differ;
static void set(uint32_t reg, uint32_t v) {
    uint8_t b[2] = {reg, v};
    i2c_write(0x20, b, 2, 0);
}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    i2c_host_init(0);
    for (;;) {
        set(2, 0);                              // polarity: as it is
        set(3, 0);                              // configuration: outputs
        for (uint32_t i = 0; i < 16; i++) {
            uint8_t in = 0, back;
            set(1, data[i]);
            i2c_write(0x20, &in, 1, 1);         // the input port, after a repeated START
            i2c_read(0x20, &back, 1);
            differ += back != data[i];
        }
    }
}
