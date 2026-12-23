// The host of a CFP module, a 100 Gigabit transceiver, on MDIO clause 45: MDC
// on uio[5], MDIO on uio[4], 3.75 MHz (4 at most), made by lane 1. Reads what
// the module is, stores the payload in the user's nonvolatile registers from
// 0x8800 and reads it back with addresses that count up.
#include "flex.h"
#include "spi_host.h"
enum { ADDRESS, WRITE, READ_NEXT, READ };
static const uint8_t data[16] = {DRAW_BYTES};
volatile uint32_t differ, rounds, id;

static void drive(uint32_t on) { PINS_PIN(12) = on ? PIN_L1A | PIN_DIR | PIN_FW(0) : PIN_FW(0); }
static uint32_t frame(uint32_t op, uint32_t v) {        // port 0, device 1
    spi_on();
    drive(1);
    spi_word(0xffff, 16);                       // the preamble: 32 ones
    spi_word(0xffff, 16);
    spi_word(op << 10 | 1, 14);
    if (op >= READ_NEXT) drive(0);              // the turnaround: the module drives from its second half
    spi_word(2, 2);
    v = spi_word(v, 16);
    drive(0);
    spi_off();
    return v;
}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    spi_init(0, 8, 0, 1);
    PINS_LANEIN = 12u << 8 | 13u << 12 | 14u << 20;
    PINS_PIN(3) = 0;                            // no MOSI; CS (uio[6]) only frames the lane's work
    for (;;) {
        frame(ADDRESS, 0x8000);
        id = frame(READ, 0);
        for (uint32_t i = 0; i < 16; i++) {
            frame(ADDRESS, 0x8800 + i);
            frame(WRITE, data[i]);
        }
        frame(ADDRESS, 0x8800);
        for (uint32_t i = 0; i < 16; i++)
            differ += frame(READ_NEXT, 0) != data[i];
        rounds++;
        pause_for(US(20));
    }
}
