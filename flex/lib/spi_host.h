// An SPI host on lane 1: SCK uio[5], CS uio[6] (active low), MOSI uo[3], MISO
// ui[7]. spi_init(hart, half, mode, msb) sets half a clock period in 60 MHz
// clocks (2 or more), the SPI mode and the bit order; spi_on and spi_off frame
// a transfer (BUSY goes with it), spi_word moves 1 to 16 bits each way.
#pragma once
#define SPI_CS UIO(6)
static void spi_init(uint32_t hart, uint32_t half, uint32_t mode, uint32_t msb) {
    uint32_t cpol = mode >> 1, clkpol = cpol ^ (mode & 1);   // CLKPOL: SCK's level before the sampling edge
    PINS_OUT = SPI_CS;
    PINS_OWN = OWN_LANE1(hart);
    PINS_LANEIN = 7u << 8 | 13u << 12 | 14u << 20;
    LANE(1, L_CFG) = 0;
    LANE(1, L_RATE) = (1u << 24) / half + (half & (half - 1) ? 1 : 0);
    LANE(1, L_HUNT) = 7u << 24;
    LANE(1, L_TIMES) = 0;
    LANE(1, L_TAIL) = 0;
    LANE(1, L_WIN) = 1u << 28 | 1u << 29 | clkpol << 30 | 1u << 31;
    LANE(1, L_CFG) = 1u | msb << 6 | cpol << 9 | 1u << 10 | 3u << 11;
    PINS_PIN(13) = PIN_L1B | PIN_DIR | PIN_FW(hart);
    PINS_PIN(14) = PIN_FW(hart) | PIN_DIR;
    PINS_PIN(3) = PIN_L1A | PIN_FW(hart);
    busy_init(hart);
}
static uint32_t spi_len = 8;
static void spi_on(void) { PINS_OUT = BUSY; pause_for(12); }
static void spi_off(void) {
    PINS_OUT = BUSY | SPI_CS;
    pause_for(12);
    PINS_OUT = SPI_CS;
    pause_for(30);
}
static uint32_t spi_word(uint32_t v, uint32_t n) {
    if (n != spi_len)
        LANE(1, L_HUNT) = (n - 1) << 24;
    spi_len = n;
    LANE(1, L_TXD) = (n - 1) << 16 | v;
    LANE(1, L_TXGO) = 0;
    pe_wait_ev(EV_L1_RX);
    v = LANE(1, L_RXD) & 0xffff;
    while (LANE(1, L_TXGO) & 1)                             // the last half of the last clock
        ;
    return v;
}
static uint32_t spi_byte(uint32_t v) { return spi_word(v, 8); }
