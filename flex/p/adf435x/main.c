// The controller of an ADF4351 synthesizer (35 MHz to 4.4 GHz): 32-bit words,
// CLK uio[5], DATA uo[3], LE uio[6], 10 MHz by lane 1; MUXOUT, set to say
// "locked", on ui[4]. From a 10 MHz reference it tunes four channels, whose
// frequency, phase, divider and power are the payload, and waits for each lock.
#include "flex.h"
#include "spi_host.h"
static const uint32_t word[4] = {DRAW0 << 24 | DRAW1 << 16 | DRAW2 << 8 | DRAW3, DRAW4 << 24 | DRAW5 << 16 | DRAW6 << 8 | DRAW7,
                                 DRAW8 << 24 | DRAW9 << 16 | DRAW10 << 8 | DRAW11, DRAW12 << 24 | DRAW13 << 16 | DRAW14 << 8 | DRAW15};
volatile uint32_t locks, unlocked;
static void put(uint32_t v) {
    PINS_OUT = BUSY;
    pause_for(12);
    spi_word(v >> 16, 16);
    spi_word(v & 0xffff, 16);
    PINS_OUT = BUSY | SPI_CS;                           // LE rises: the register takes it
    pause_for(12);
}
static void tune(uint32_t w) {
    PINS_OUT = BUSY | SPI_CS;
    put(1u << 23 | (w >> 25 & 3) << 20 | 80u << 12 | 1u << 5 | (w >> 24 & 1) << 3 | 4);     // divided by 1 to 8; -4 or -1 dBm
    put(1u << 27 | (w & 0xfff) << 15 | 4095u << 3 | 1);                                     // phase; steps of 10 MHz / 4095
    put((220 + (w >> 27)) << 15 | (w >> 12 & 0xfff) << 3);                                  // 2.2 GHz and up: starts the search
    uint32_t t = cycle_now() + US(300);
    pause_for(US(5));
    while (!UI_IN(4) && (int32_t)(t - cycle_now()) > 0)
        ;
    if (UI_IN(4)) locks++;
    else unlocked++;
    PINS_OUT = SPI_CS;
}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    spi_init(0, 3, 0, 1);
    pause_for(US(30));
    PINS_OUT = BUSY | SPI_CS;
    put(0x00580005);                                    // LD pin: digital lock detect
    put(150u << 3 | 3);
    put(6u << 26 | 1u << 14 | 7u << 9 | 1u << 6 | 2);   // MUXOUT: digital lock detect; reference / 1; 2.5 mA; positive
    PINS_OUT = SPI_CS;
    for (;;)
        for (uint32_t i = 0; i < 4; i++) {
            tune(word[i]);
            pause_for(US(20));
        }
}
