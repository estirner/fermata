// The host of an ENC28J60 Ethernet controller, over SPI at 10 MHz: resets it,
// writes the payload into its buffer memory and reads it back, and reads the
// revision register in bank 3.
#include "flex.h"
#include "spi_host.h"
#define RCR 0x00u
#define WCR 0x40u
#define BFS 0x80u
#define BFC 0xa0u
#define ECON1 0x1fu
#define ECON2 0x1eu
static const uint8_t data[16] = {DRAW_BYTES};
volatile uint32_t differ, rounds, revision;

static uint32_t cmd(uint32_t op, uint32_t b) {
    spi_on();
    spi_byte(op);
    b = spi_byte(b);
    spi_off();
    return b;
}

void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    spi_init(0, 3, 0, 1);
    spi_on(); spi_byte(0xff); spi_off();        // system reset; the data sheet's errata ask for 1 ms
    pause_for(US(1000));
    cmd(BFS | ECON2, 0x80);                     // AUTOINC
    for (;;) {
        cmd(WCR | 2, 0x00);                     // EWRPT = 0x0600
        cmd(WCR | 3, 0x06);
        spi_on();
        spi_byte(0x7a);                         // write buffer memory
        for (uint32_t i = 0; i < 16; i++)
            spi_byte(data[i]);
        spi_off();
        cmd(WCR | 0, 0x00);                     // ERDPT = 0x0600
        cmd(WCR | 1, 0x06);
        spi_on();
        spi_byte(0x3a);                         // read buffer memory
        for (uint32_t i = 0; i < 16; i++)
            differ += spi_byte(0) != data[i];
        spi_off();
        cmd(BFS | ECON1, 3);                    // bank 3
        revision = cmd(RCR | 0x12, 0);          // EREVID
        cmd(BFC | ECON1, 3);
        rounds++;
        pause_for(US(20));
    }
}
