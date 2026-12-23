// The host of a 24LC64 I2C EEPROM (address 0x50, two address bytes): writes
// the payload as one page, asks until the chip acknowledges again, and reads
// it back.
#include "flex.h"
#include "i2c_host.h"
static const uint8_t data[18] = {0x01, 0x20, DRAW_BYTES};       // the word address first
volatile uint32_t differ, rounds;
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    i2c_host_init(0);
    for (;;) {
        uint8_t back[16];
        i2c_write(0x50, data, 18, 0);
        while (i2c_start(), !i2c_wr(0xa0))                      // acknowledge polling; then the word address
            i2c_stop();
        i2c_wr(data[0]);
        i2c_wr(data[1]);
        i2c_read(0x50, back, 16);
        for (uint32_t i = 0; i < 16; i++)
            differ += back[i] != data[2 + i];
        rounds++;
    }
}
