// A string of six WS2801 LED drivers: 24 bits each, clocked at 7.5 MHz on SCK
// uio[5], data uo[3]; 500 us of silence shows them.
#include "flex.h"
#include "spi_host.h"
static const uint8_t data[18] = {DRAW_BYTES};
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    spi_init(0, 4, 0, 1);
    for (;;) {
        spi_on();
        for (uint32_t i = 0; i < 18; i++)
            spi_byte(data[i]);
        spi_off();
        pause_for(US(600));
    }
}
