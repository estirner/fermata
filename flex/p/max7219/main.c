// The controller of a MAX7219, which lights 8 x 8 LEDs or eight digits: CLK
// uio[5], DIN uo[3], LOAD uio[6], 10 MHz by lane 1; DOUT, which hands the words
// on to the next chip of a chain, on ui[7]. Two pictures of eight rows are the
// payload. A halt waits for the end of a picture.
#include "flex.h"
#include "spi_host.h"
static const uint8_t data[16] = {DRAW_BYTES};
volatile uint32_t differ, pictures;
static void put(uint32_t reg, uint32_t v) {
    static uint32_t last;
    PINS_OUT = BUSY;
    pause_for(8);
    differ += spi_word(reg << 8 | v, 16) != last;       // DOUT: the word before
    last = reg << 8 | v;
    PINS_OUT = BUSY | SPI_CS;                           // LOAD rises: the register takes it
    pause_for(8);
}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    spi_init(0, 3, 0, 1);
    pause_for(US(20));
    PINS_OUT = BUSY | SPI_CS;
    put(15, 0);                                         // no display test
    put(9, 0);                                          // plain segments, no digits
    put(11, 7);                                         // all eight rows
    put(12, 1);                                         // on
    for (;;)
        for (uint32_t i = 0; i < 16; i += 8) {
            PINS_OUT = BUSY | SPI_CS;
            put(10, i ? 15 : 4);                        // brightness
            for (uint32_t k = 0; k < 8; k++)
                put(k + 1, data[i + k]);
            PINS_OUT = SPI_CS;
            pictures++;
            pause_for(US(30));
        }
}
