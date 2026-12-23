// A JTAG debugger for an STM32F1: TCK uo[0], TMS uo[1], TDI uo[2], TDO ui[3],
// 0.7 to 1.2 MHz. Two TAPs in a row: the boundary scan TAP (5-bit IR, kept in BYPASS)
// and the Cortex-M3's (4-bit IR). Reads IDCODE, powers the debug port up, then
// writes the payload into the target's RAM through the memory access port and
// reads it back.
#include "flex.h"
#define TCK UO(0)
#define TMS UO(1)
#define TDI UO(2)
enum { ABORT = 8, DPACC = 10, APACC = 11, IDCODE = 14 };
enum { CTRL = 1, SELECT = 2, RDBUFF = 3, CSW = 0, TAR = 1, DRW = 3 };
static const uint32_t word[4] = {DRAW0 | DRAW1 << 8 | DRAW2 << 16 | DRAW3 << 24, DRAW4 | DRAW5 << 8 | DRAW6 << 16 | DRAW7 << 24,
                                 DRAW8 | DRAW9 << 8 | DRAW10 << 16 | DRAW11 << 24, DRAW12 | DRAW13 << 8 | DRAW14 << 16 | DRAW15 << 24};
volatile uint32_t idcode, differ, rounds, bad_ack;
static uint32_t busy, ir_now;

static uint32_t clock_bit(uint32_t tms, uint32_t tdi) {
    uint32_t v = busy | (tms ? TMS : 0) | (tdi ? TDI : 0);
    PINS_OUT = v;                               // TMS and TDI change while TCK is low
    until(cycle_now() + 12);
    uint32_t tdo = UI_IN(3);                    // stable since the falling edge
    PINS_OUT = v | TCK;
    until(cycle_now() + 12);
    return tdo;
}

// Shifts n bits (up to 32 from lo, the rest from hi); returns the first 32, the acknowledge aside
static uint32_t shift(uint32_t is_ir, uint32_t lo, uint32_t hi, uint32_t n, uint32_t *top) {
    uint32_t r = 0, t = 0;
    busy = BUSY;
    clock_bit(1, 0);                            // select DR
    if (is_ir) clock_bit(1, 0);                 // select IR
    clock_bit(0, 0);                            // capture
    clock_bit(0, 0);                            // shift
    for (uint32_t i = 0; i < n; i++) {
        uint32_t b = clock_bit(i == n - 1, lo & 1);
        lo = lo >> 1 | hi << 31;
        hi >>= 1;
        if (i < 32) r |= b << i;
        else t |= b << (i - 32);
    }
    clock_bit(1, 0);                            // update
    clock_bit(0, 0);                            // idle
    if (top) *top = t;
    busy = 0;
    PINS_OUT = 0;
    pause_for(60);
    return r;
}
static void ir(uint32_t i) {
    shift(1, 0x1f << 4 | i, 0, 9, 0);
    ir_now = i;
}
// One access; returns the result of the one before
static uint32_t acc(uint32_t which, uint32_t a, uint32_t rnw, uint32_t v) {
    uint32_t hi, lo;
    ir(which);
    lo = shift(0, v << 3 | a << 1 | rnw, v >> 29, 36, &hi);        // the 36th bit is the other TAP's
    bad_ack += (lo & 7) != 2;
    return lo >> 3 | hi << 29;
}

void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_PIN(0) = PINS_PIN(1) = PINS_PIN(2) = PIN_FW(0);
    busy_init(0);
    for (uint32_t i = 0; i < 6; i++)
        clock_bit(1, 0);                        // test-logic-reset from anywhere
    clock_bit(0, 0);
    for (;;) {
        ir(IDCODE);
        idcode = shift(0, 0, 0, 33, 0);
        acc(DPACC, CTRL, 0, 0x50000000);        // power up the debug port and the system
        acc(DPACC, CTRL, 1, 0);
        acc(DPACC, SELECT, 0, 0);
        acc(APACC, CSW, 0, 0x23000052);         // words, address counts up
        acc(APACC, TAR, 0, 0x20000000);
        for (uint32_t i = 0; i < 4; i++)
            acc(APACC, DRW, 0, word[i]);
        acc(APACC, TAR, 0, 0x20000000);
        acc(APACC, DRW, 1, 0);
        for (uint32_t i = 0; i < 4; i++)
            differ += (i < 3 ? acc(APACC, DRW, 1, 0) : acc(DPACC, RDBUFF, 1, 0)) != word[i];
        rounds++;
    }
}
