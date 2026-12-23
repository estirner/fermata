// The host of an nRF24L01+ radio over SPI at 10 MHz, chip enable on uo[0]:
// sets it up, sends the payload as a packet, then listens and reads the packet
// that comes back.
#include "flex.h"
#include "spi_host.h"
#define CE UO(0)
enum { CONFIG = 0, EN_AA = 1, EN_RXADDR = 2, RF_CH = 5, RF_SETUP = 6, STATUS = 7, RX_ADDR_P0 = 0x0a, TX_ADDR = 0x10, RX_PW_P0 = 0x11 };
enum { WRITE = 0x20, R_RX_PAYLOAD = 0x61, W_TX_PAYLOAD = 0xa0, FLUSH_TX = 0xe1, FLUSH_RX = 0xe2, NOP = 0xff };
static const uint8_t data[16] = {DRAW_BYTES}, address[5] = {'F', 'r', 'm', 't', '1'};
static uint8_t got[16];
volatile uint32_t differ, rounds;
static uint32_t ce;

static uint32_t command(uint32_t c, const uint8_t *out, uint32_t n) {     // returns the status register
    PINS_OUT = BUSY | ce;
    pause_for(12);
    uint32_t status = spi_byte(c);
    if (c == R_RX_PAYLOAD)
        for (uint32_t i = 0; i < n; i++) got[i] = spi_byte(0xff);
    else
        while (n--) spi_byte(*out++);
    PINS_OUT = BUSY | ce | SPI_CS;
    pause_for(12);
    PINS_OUT = ce | SPI_CS;
    pause_for(30);
    return status;
}
static void set(uint32_t r, uint32_t v) { uint8_t b = v; command(WRITE | r, &b, 1); }
static void enable(uint32_t on) { PINS_OUT = SPI_CS | (ce = on ? CE : 0); }
static void await(uint32_t flag) {
    while (!(command(NOP, 0, 0) & flag))
        pause_for(US(20));
    set(STATUS, flag);                          // writing a 1 clears it
}

void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    spi_init(0, 3, 0, 1);
    PINS_PIN(0) = PIN_FW(0);
    set(CONFIG, 0x0e);                          // powered, sender, two CRC bytes
    pause_for(US(150));
    for (;;) {
        set(CONFIG, 0x0e);
        set(EN_AA, 0);                          // no acknowledgements
        set(EN_RXADDR, 1);
        set(RF_CH, 76);
        set(RF_SETUP, 0x06);                    // 1 Mbit/s, 0 dBm
        command(WRITE | TX_ADDR, address, 5);
        command(WRITE | RX_ADDR_P0, address, 5);
        set(RX_PW_P0, 16);
        command(W_TX_PAYLOAD, data, 16);
        enable(1);
        pause_for(US(12));                      // 10 us or more send one packet
        enable(0);
        await(0x20);                            // sent
        set(CONFIG, 0x0f);                      // listen
        enable(1);
        await(0x40);                            // a packet has come
        enable(0);
        command(R_RX_PAYLOAD, 0, 16);
        command(FLUSH_RX, 0, 0);
        for (uint32_t i = 0; i < 16; i++)
            differ += got[i] != data[i];
        rounds++;
    }
}
