// The controller of an ADE7758 energy meter chip, over SPI at 10 MHz: sets
// levels, time-outs, the interrupt mask and four gains from the payload, reads
// each back, then reads the energy, current and voltage registers.
#include "flex.h"
#include "spi_host.h"
static const uint8_t data[16] = {DRAW_BYTES};
static const uint8_t reg[11] = {0x1d, 0x1e, 0x1f, 0x20, 0x1b, 0x1c, 0x18, 0x2a, 0x2b, 0x2c, 0x2d};
static const uint8_t len[11] = {1, 1, 1, 1, 2, 2, 3, 2, 2, 2, 2};
static const uint8_t meter[6] = {0x01, 0x07, 0x0a, 0x0d, 0x10, 0x11}, mlen[6] = {2, 2, 3, 3, 2, 1};
static uint32_t value[11];
volatile uint32_t differ, rounds, sum;

static uint32_t transfer(uint32_t r, uint32_t n, uint32_t v) {
    uint32_t got = 0;
    spi_on();
    spi_byte(r);
    pause_for(r & 0x80 ? US(1) : US(4.2));      // 900 ns between written bytes, 4 us before a read
    for (uint32_t i = 0, s = 8 * n - 8; i < n; i++, s -= 8) {
        got = got << 8 | spi_byte(v >> s & 0xff);
        pause_for(US(1));
    }
    spi_off();
    return got;
}

void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    spi_init(0, 3, 1, 1);
    const uint8_t *d = data;
    for (uint32_t i = 0; i < 7; i++)
        for (uint32_t k = 0; k < len[i]; k++)
            value[i] = value[i] << 8 | *d++;
    value[7] = d[0] << 4 | d[1] >> 4;           // 40 bits are left, in gains of 12
    value[8] = (d[1] & 15) << 8 | d[2];
    value[9] = d[3] << 4 | d[4] >> 4;
    value[10] = (d[4] & 15) << 8;
    for (;;) {
        for (uint32_t i = 0; i < 11; i++)
            transfer(0x80 | reg[i], len[i], value[i]);
        for (uint32_t i = 0; i < 11; i++)
            differ += transfer(reg[i], len[i], 0) != value[i];
        uint32_t s = 0;
        for (uint32_t i = 0; i < 6; i++)
            s += transfer(meter[i], mlen[i], 0);
        sum = s;
        rounds++;
    }
}
