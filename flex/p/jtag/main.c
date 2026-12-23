// A JTAG probe: TCK uo[0], TMS uo[1], TDI uo[2], TDO ui[3]. Resets the TAP,
// reads IDCODE, then writes the payload into a 32-bit user register and reads
// back what the scan before left there.
#include "flex.h"
#define TCK UO(0)
#define TMS UO(1)
#define TDI UO(2)

volatile uint32_t idcode, scans, readback;
static uint32_t busy;

static uint32_t clock_bit(uint32_t tms, uint32_t tdi) {
    uint32_t v = busy | (tms ? TMS : 0) | (tdi ? TDI : 0);
    PINS_OUT = v;                       // TMS and TDI change while TCK is low
    pe_wait(0, cycle_now() + 20);
    PINS_OUT = v | TCK;
    uint32_t tdo = UI_IN(3);            // TDO is stable since the falling edge
    pe_wait(0, cycle_now() + 24);
    return tdo;
}

static uint32_t scan(uint32_t ir, uint32_t value, uint32_t n) {
    uint32_t r = 0;
    busy = BUSY;
    clock_bit(1, 0);                    // select DR
    if (ir)
        clock_bit(1, 0);                // select IR
    clock_bit(0, 0);                    // capture
    clock_bit(0, 0);                    // shift
    for (uint32_t i = 0; i < n; i++, value >>= 1)
        r |= clock_bit(i == n - 1, value & 1) << i;
    clock_bit(1, 0);                    // update
    clock_bit(0, 0);                    // idle
    busy = 0;
    PINS_OUT = 0;
    pause_for(US(10));
    return r;
}

void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_PIN(0) = PINS_PIN(1) = PINS_PIN(2) = PIN_FW(0);
    busy_init(0);
    for (uint32_t i = 0; i < 6; i++)
        clock_bit(1, 0);                // test-logic-reset from anywhere
    clock_bit(0, 0);
    for (;;) {
        scan(1, 0x1, 4);                // IDCODE
        idcode = scan(0, 0, 32);
        scan(1, 0x8, 4);                // the user register
        readback = scan(0, DRAW0 | DRAW1 << 8 | DRAW2 << 16 | DRAW3 << 24, 32);
        scans++;
    }
}
