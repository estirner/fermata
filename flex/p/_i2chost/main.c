// The framework's own trial of lib/i2c_host.h
#include "flex.h"
#include "i2c_host.h"
static const uint8_t out[9] = {0, DRAW0, DRAW1, DRAW2, DRAW3, DRAW4, DRAW5, DRAW6, DRAW7};
volatile uint32_t got[2], bad;
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    i2c_host_init(0);
    HALT_BOUND_MS(20);
    for (;;) {
        i2c_write(0x2a, out, 9, 0);
        i2c_write(0x2a, out, 1, 1);
        i2c_read(0x2a, (uint8_t *)got, 8);
        pause_for(US(50));
    }
}
