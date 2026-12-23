// The host of an MRF24J40 radio (IEEE 802.15.4) over SPI at 10 MHz: writes a
// data frame with the payload into the transmit buffer and sends it, waits
// for a frame to arrive, reads it and empties the receive buffer.
#include "flex.h"
#include "spi_host.h"
#define RXFLUSH 0x0du
#define TXNCON  0x1bu
#define INTSTAT 0x31u
#define BBREG1  0x39u
static const uint8_t frame[25] = {0x41, 0x88, 0x01, 0xcd, 0xab, 0xff, 0xff, 0x01, 0x00, DRAW_BYTES};   // PAN 0xabcd, from 1 to all
volatile uint32_t differ, rounds;

static uint32_t reg(uint32_t a, uint32_t write, uint32_t v) {       // a short address
    spi_on();
    spi_byte(a << 1 | write);
    v = spi_byte(v);
    spi_off();
    return v;
}
static uint32_t mem(uint32_t a, uint32_t write, uint32_t v) {       // a long address
    spi_on();
    spi_byte(0x80 | a >> 3);
    spi_byte((a & 7) << 5 | write << 4);
    v = spi_byte(v);
    spi_off();
    return v;
}

void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    spi_init(0, 3, 0, 1);
    for (;;) {
        mem(0, 1, 9);                           // the header's length, the frame's length, the frame
        mem(1, 1, 25);
        for (uint32_t i = 0; i < 25; i++)
            mem(2 + i, 1, frame[i]);
        reg(TXNCON, 1, 1);
        while (!(reg(INTSTAT, 0, 0) & 8))       // a frame has come
            pause_for(US(20));
        reg(BBREG1, 1, 4);                      // no more frames while this one is read
        uint32_t n = mem(0x300, 0, 0);
        differ += n != 27;                      // with its two check bytes
        for (uint32_t i = 0; i < 25; i++)
            differ += mem(0x301 + i, 0, 0) != frame[i];
        reg(RXFLUSH, 1, 1);
        reg(BBREG1, 1, 0);
        rounds++;
        pause_for(US(50));
    }
}
