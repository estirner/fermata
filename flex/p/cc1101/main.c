// The host of a TI CC1101 radio over SPI at 6 MHz: SCK uio[5], CS uio[6],
// MOSI uo[3], MISO ui[7]. Resets it, sets it up for packets of 16 bytes at
// 868.3 MHz, sends the payload, then listens and reads what comes back.
#include "flex.h"
#include "spi_host.h"
enum { WRITE = 0, BURST = 0x40, READ = 0x80, FIFO = 0x3f, SRES = 0x30, SRX = 0x34, STX = 0x35, SFRX = 0x3a, SFTX = 0x3b, SNOP = 0x3d,
       RXBYTES = 0xfb };
static const uint8_t data[16] = {DRAW_BYTES};
static uint8_t got[16];
volatile uint32_t differ, rounds;

static uint32_t command(uint32_t c, const uint8_t *out, uint8_t *in, uint32_t n) {     // returns the status byte
    PINS_OUT = BUSY;
    pause_for(12);
    while (UI_IN(7))                            // the chip says it is ready
        ;
    uint32_t status = spi_byte(c);
    for (uint32_t i = 0; i < n; i++) {
        uint32_t v = spi_byte(out ? out[i] : 0);
        if (in) in[i] = v;
    }
    spi_off();
    return status;
}
static uint32_t state(void) { return command(SNOP, 0, 0, 0) >> 4 & 7; }
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    // from IOCFG2 (0) on: clear channel on GDO2, the sync word on GDO0, 16 bytes in a packet of fixed length with a CRC, 868.3 MHz
    static const uint8_t first[15] = {0x29, 0x2e, 0x06, 0x07, 0xd3, 0x91, 0x10, 0x04, 0x04, 0x00, 0x00, 0x06, 0x00, 0x21, 0x65};
    spi_init(0, 5, 0, 1);
    pause_for(US(200));
    command(SRES, 0, 0, 0);
    pause_for(US(300));
    command(BURST, first, 0, 15);
    uint8_t v = 0x6a;
    command(WRITE | 0x0f, &v, 0, 1);            // the last byte of the frequency
    for (;;) {
        command(SFTX, 0, 0, 0);
        command(BURST | FIFO, data, 0, 16);
        command(STX, 0, 0, 0);
        while (state()) pause_for(US(50));      // back to idle: sent
        command(SFRX, 0, 0, 0);
        command(SRX, 0, 0, 0);
        do {
            pause_for(US(50));
            command(RXBYTES, 0, &v, 1);
        } while (v < 16);
        command(READ | BURST | FIFO, 0, got, 16);
        for (uint32_t i = 0; i < 16; i++) differ += got[i] != data[i];
        rounds++;
    }
}
