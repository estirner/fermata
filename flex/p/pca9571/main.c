// The host of a PCA9571, an 8-bit output expander at I2C address 0x25: sets
// the outputs to each payload byte and reads them back.
#include "flex.h"
#include "i2c_host.h"
static const uint8_t data[16] = {DRAW_BYTES};
volatile uint32_t differ, rounds;
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    i2c_host_init(0);
    for (;;) {
        for (uint32_t i = 0; i < 16; i++) {
            uint8_t back;
            i2c_write(0x25, data + i, 1, 0);
            i2c_read(0x25, &back, 1);
            differ += back != data[i];
        }
        rounds++;
    }
}
