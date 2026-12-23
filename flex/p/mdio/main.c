// The management interface of Ethernet PHYs, the station's side: MDC on
// uio[5], MDIO on uio[4], 2.5 MHz, made by lane 1. Writes the payload to
// registers 16 to 23 of PHY 5 (clause 22), reads them back, and reads one
// register the clause 45 way.
#include "flex.h"
#include "spi_host.h"
static const uint8_t data[16] = {DRAW_BYTES};
volatile uint32_t differ, rounds, id;

static void drive(uint32_t on) { PINS_PIN(12) = on ? PIN_L1A | PIN_DIR | PIN_FW(0) : PIN_FW(0); }

// st 1: clause 22, 0: clause 45. A read lets go of MDIO for the turnaround and the data
static uint32_t frame(uint32_t st, uint32_t op, uint32_t phy, uint32_t reg, uint32_t v) {
    uint32_t read = op == (st ? 2 : 3);
    spi_on();
    drive(1);
    spi_word(0xffff, 16);                       // the preamble: 32 ones
    spi_word(0xffff, 16);
    spi_word(st << 12 | op << 10 | phy << 5 | reg, 14);
    if (read) drive(0);
    spi_word(2, 2);
    v = spi_word(v, 16);
    drive(0);
    spi_off();
    return v;
}

void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    spi_init(0, 12, 0, 1);
    PINS_LANEIN = 12u << 8 | 13u << 12 | 14u << 20;
    PINS_PIN(3) = 0;                            // no MOSI; CS (uio[6]) only frames the lane's work
    for (;;) {
        for (uint32_t i = 0; i < 8; i++)
            frame(1, 1, 5, 16 + i, data[2 * i] << 8 | data[2 * i + 1]);
        for (uint32_t i = 0; i < 8; i++)
            differ += frame(1, 2, 5, 16 + i, 0) != (uint32_t)(data[2 * i] << 8 | data[2 * i + 1]);
        frame(0, 0, 5, 1, 2);                   // clause 45: device 1, register 2
        id = frame(0, 3, 5, 1, 0);
        rounds++;
        pause_for(US(20));
    }
}
