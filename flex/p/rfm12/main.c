// The host of a HopeRF RFM12B radio over SPI at 2.5 MHz, its nIRQ on ui[4]:
// sets it up, sends the payload byte by byte as the transmitter asks for it,
// then listens and takes the packet that comes back from its FIFO. The radio
// will not wait for a byte, so a halt waits for the whole packet's end.
#include "flex.h"
#include "spi_host.h"
static const uint8_t data[16] = {DRAW_BYTES};
static const uint16_t setup[] = {
    0x80d7,     // transmit register and FIFO on, 433 MHz band (434 MHz, as after reset), 12 pF
    0x8208,     // crystal on, the rest off
    0xc606,     // 49.3 kbit/s
    0x94a2,     // valid data on pin 16, 134 kHz bandwidth, 0 dB, -91 dBm
    0xc2ac,     // clock recovery automatic, digital filter, threshold 4
    0xca83,     // FIFO: 8 bits, fills after the two sync bytes (2D D4, as after reset)
    0xc483,     // frequency control always, no limit
    0x9850,     // 90 kHz deviation, full power
    0xcc77,     // PLL for up to 256 kbit/s
    0xe000,     // no wake-up timer
    0xc800,     // no low duty cycle
    0xc049,     // clock output 1.66 MHz, low battery at 3.1 V
};
volatile uint32_t differ, rounds;

static uint32_t packet;                         // BUSY while one is under way

static uint32_t command(uint32_t v) {
    spi_on();
    v = spi_word(v, 16);
    PINS_OUT = BUSY | SPI_CS;
    pause_for(12);
    PINS_OUT = SPI_CS | packet;
    pause_for(30);
    return v;
}
static void ready(void) {                       // nIRQ low: a byte is wanted, or there
    while (UI_IN(4))
        pause_for(US(2));
}
static void send(uint32_t v) {
    ready();
    command(0);                                 // the status, which also ends the interrupt's other causes
    command(0xb800 | v);
}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    spi_init(0, 12, 0, 1);
    HALT_BOUND_MS(6);
    command(0);
    for (uint32_t i = 0; i < sizeof setup / 2; i++)
        command(setup[i]);
    for (;;) {
        packet = BUSY;
        command(0x8238);                        // transmitter on
        send(0xaa);
        send(0xaa);
        send(0x2d);
        send(0xd4);
        for (uint32_t i = 0; i < 16; i++)
            send(data[i]);
        send(0xaa);                             // pushes the last byte out of the register
        ready();
        packet = 0;
        command(0x8208);
        command(0xca81);                        // empty the FIFO, and wait for the sync bytes again
        command(0xca83);
        packet = BUSY;
        command(0x82d8);                        // receiver on
        for (uint32_t i = 0; i < 16; i++) {
            ready();
            differ += (command(0xb000) & 0xff) != data[i];
        }
        packet = 0;
        command(0x8208);
        rounds++;
    }
}
