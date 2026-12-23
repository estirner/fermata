// lib/i2c_dev.h joining a bus that is already busy: the host is in the middle
// of a transfer when this device comes up, and later turns to it with a
// repeated START after talking to another chip
#include "flex.h"
static uint8_t reg[16] = {DRAW_BYTES};
static uint32_t ptr;
static uint32_t i2c_select(uint32_t a) { return a >> 1 == 0x2a; }
static uint32_t i2c_put(uint32_t n, uint32_t b) { if (n) reg[ptr++ & 15] = b; else ptr = b; return 1; }
static uint32_t i2c_get(uint32_t n) { (void)n; return reg[ptr++ & 15]; }
static void i2c_done(void) {}
#include "i2c_dev.h"
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    pause_for(200 * MHZ);                       // the host started 200 us ago
    busy_init(0);
    HALT_BOUND_MS(20);
    i2c_device(0);
}
