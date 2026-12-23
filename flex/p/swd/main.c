// A serial wire debug probe: SWCLK uo[0], SWDIO uio[0] (a pull-up on the board).
// Switches the target from JTAG to SWD, reads DPIDR, powers up, then writes the
// payload to memory through the memory access port and reads it back.
#include "flex.h"
#define CLK UO(0)
#define DIO UIO(0)

volatile uint32_t dpidr, got, rounds, faults;

static void half(void) { pe_wait(0, cycle_now() + 24); }

static void put(uint32_t v, uint32_t n) {
    PINS_PIN(8) = PIN_FW(0) | PIN_DIR;
    for (; n; n--, v >>= 1) {
        PINS_OUT = BUSY | (v & 1 ? DIO : 0);
        half();
        PINS_OUT = BUSY | CLK | (v & 1 ? DIO : 0);
        half();
    }
    PINS_OUT = BUSY;
}

static uint32_t get(uint32_t n) {
    uint32_t v = 0;
    PINS_PIN(8) = PIN_FW(0);
    for (uint32_t i = 0; i < n; i++) {
        PINS_OUT = BUSY;
        half();
        v |= UIO_IN(0) << i;            // the target changed it after the last rising edge
        PINS_OUT = BUSY | CLK;
        half();
    }
    PINS_OUT = BUSY;
    return v;
}

static uint32_t parity(uint32_t v) {
    v ^= v >> 16; v ^= v >> 8; v ^= v >> 4; v ^= v >> 2; v ^= v >> 1;
    return v & 1;
}

// One transfer: ap, read, the register's address (bits 3:2)
static uint32_t transfer(uint32_t ap, uint32_t read, uint32_t a, uint32_t v) {
    uint32_t f = ap | read << 1 | (a >> 2) << 2, ack;
    put(1 | f << 1 | parity(f) << 5 | 1 << 7, 8);
    get(1);                             // the line turns round
    ack = get(3);
    if (ack != 1)
        faults++;
    if (read) {
        v = get(32);
        if (get(1) != parity(v))
            faults++;
        get(1);
    } else {
        get(1);
        put(v, 32);
        put(parity(v), 1);
    }
    put(0, 8);                          // idle clocks complete the transfer
    PINS_OUT = DIO;
    pause_for(US(3));
    return v;
}

static void line_reset(void) {
    put(0xffffffff, 32);
    put(0xffffffff, 24);
}

void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_PIN(0) = PIN_FW(0);
    busy_init(0);
    for (;;) {
        line_reset();
        put(0xe79e, 16);
        line_reset();
        put(0, 8);
        PINS_OUT = DIO;
        dpidr = transfer(0, 1, 0x0, 0);
        transfer(0, 0, 0x4, 0x50000000);            // CTRL/STAT: power up
        transfer(0, 0, 0x8, 0);                     // SELECT: AP 0, bank 0
        transfer(1, 0, 0x0, 0x23000052);            // CSW: 32 bits, increment
        transfer(1, 0, 0x4, 0x20000000);            // TAR
        transfer(1, 0, 0xc, DRAW0 | DRAW1 << 8 | DRAW2 << 16 | DRAW3 << 24);     // DRW
        transfer(1, 0, 0x4, 0x20000000);
        transfer(1, 1, 0xc, 0);                     // posted: the value comes with the next read
        got = transfer(0, 1, 0xc, 0);               // RDBUFF
        rounds++;
        pause_for(US(20));
    }
}
