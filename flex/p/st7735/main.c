// The host of an ST7735 colour display over SPI at 10 MHz: SCK uio[5], CS
// uio[6], MOSI uo[3], data or command on uo[0]. Wakes it, then writes the
// payload as eight pixels of each row in turn.
#include "flex.h"
#include "spi_host.h"
#define DC UO(0)
enum { SWRESET = 0x01, SLPOUT = 0x11, DISPON = 0x29, CASET = 0x2a, RASET = 0x2b, RAMWR = 0x2c, MADCTL = 0x36, COLMOD = 0x3a };
static const uint8_t data[16] = {DRAW_BYTES};
static void command(uint32_t c, const uint8_t *p, uint32_t n) {
    spi_on();
    spi_byte(c);
    PINS_OUT = BUSY | DC;
    while (n--) spi_byte(*p++);
    spi_off();
}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    spi_init(0, 3, 0, 1);
    PINS_PIN(0) = PIN_FW(0);
    command(SWRESET, 0, 0);
    pause_for(US(120000));
    command(SLPOUT, 0, 0);
    pause_for(US(120000));
    uint8_t v[4] = {0x05, 0, 0, 7};
    command(COLMOD, v, 1);                      // 16 bits a pixel
    v[0] = 0xc8;
    command(MADCTL, v, 1);
    v[0] = 0;
    command(CASET, v, 4);                       // columns 0 to 7
    command(DISPON, 0, 0);
    for (uint32_t row = 0;; row = row == 159 ? 0 : row + 1) {
        v[0] = v[2] = 0;
        v[1] = v[3] = row;
        command(RASET, v, 4);
        command(RAMWR, data, 16);
        pause_for(US(5));
    }
}
