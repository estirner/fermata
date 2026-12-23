// The framework's own trial of lib/spi_host.h: every mode, both bit orders
#include "flex.h"
#include "spi_host.h"
#ifndef MODE
#define MODE 3
#endif
volatile uint32_t got;
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    spi_init(0, 4, MODE, 1);
    for (;;) {
        spi_on();
        uint32_t v = spi_byte(DRAW0);
        v = v << 8 | spi_byte(DRAW1);
        v = v << 16 | spi_word(DRAW2 << 8 | DRAW3, 16);
        got = v;
        spi_off();
        pause_for(US(5));
    }
}
