// The host of an Epson RTC-8564 clock on I2C (address 0x51): sets the time,
// switches alarms off and loads the countdown timer with one payload byte
// after another, then reads all 16 registers back.
#include "flex.h"
#include "i2c_host.h"
#define RTC 0x51
static const uint8_t data[16] = {DRAW_BYTES};
volatile uint32_t differ, rounds;
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    i2c_host_init(0);
    HALT_BOUND_MS(20);
    // register 0, both control registers, 23.12.26 (a Wednesday) 10:23:00, no alarms, no clock out, 1/64 s ticks, the count
    static uint8_t set[17] = {0, 0x00, 0x11, 0x00, 0x23, 0x10, 0x23, 0x03, 0x12, 0x26, 0x80, 0x80, 0x80, 0x80, 0x00, 0x81, 0};
    static uint8_t got[16];
    for (uint32_t k = 0;; k = (k + 1) & 15) {
        set[16] = data[k];
        i2c_write(RTC, set, 17, 0);
        i2c_write(RTC, set, 1, 1);
        i2c_read(RTC, got, 16);
        for (uint32_t i = 0; i < 16; i++)
            differ += got[i] != set[i + 1];
        rounds++;
    }
}
