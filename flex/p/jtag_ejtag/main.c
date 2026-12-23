// An EJTAG probe for a MIPS processor: TCK uo[0], TMS uo[1], TDI uo[2], TDO
// ui[3], 0.7 to 1.2 MHz. It stops the processor, which then fetches its
// instructions through the probe: a loop that takes the payload from the probe,
// keeps it in its RAM, reads it back and hands it to the probe again.
#include "flex.h"
#define TCK UO(0)
#define TMS UO(1)
#define TDI UO(2)
enum { IDCODE = 1, IMPCODE = 3, ADDRESS = 8, DATA = 9, CONTROL = 10 };
#define PRNW     (1u << 19)
#define PRACC    (1u << 18)
#define PROBEN   (1u << 15)
#define PROBTRAP (1u << 14)
#define EJTAGBRK (1u << 12)
#define LW(rt, off, rs) (0x8c000000u | (rs) << 21 | (rt) << 16 | (off))
#define SW(rt, off, rs) (0xac000000u | (rs) << 21 | (rt) << 16 | (off))
#define MOVE(i) LW(8, 4 * (i), 15), SW(8, 4 * (i), 14)
#define BACK(i) LW(8, 4 * (i), 14), SW(8, 16 + 4 * (i), 15)
static uint32_t area[8] = {DRAW0 | DRAW1 << 8 | DRAW2 << 16 | DRAW3 << 24, DRAW4 | DRAW5 << 8 | DRAW6 << 16 | DRAW7 << 24,
                           DRAW8 | DRAW9 << 8 | DRAW10 << 16 | DRAW11 << 24, DRAW12 | DRAW13 << 8 | DRAW14 << 16 | DRAW15 << 24};
static const uint32_t code[20] = {
    0x3c0fff20, 0x3c0ea000,                     // $15 = the probe's memory, ff200000; $14 = RAM, a0000000
    MOVE(0), MOVE(1), MOVE(2), MOVE(3), BACK(0), BACK(1), BACK(2), BACK(3),
    0x1000ffed, 0                               // from the top again; the delay slot
};
volatile uint32_t idcode, impcode, differ, rounds, lost;
static uint32_t busy;

static uint32_t clock_bit(uint32_t tms, uint32_t tdi) {
    uint32_t v = busy | (tms ? TMS : 0) | (tdi ? TDI : 0);
    PINS_OUT = v;
    until(cycle_now() + 12);
    uint32_t tdo = UI_IN(3);
    PINS_OUT = v | TCK;
    until(cycle_now() + 12);
    return tdo;
}
static uint32_t shift(uint32_t is_ir, uint32_t v, uint32_t n) {
    uint32_t r = 0;
    clock_bit(1, 0);
    if (is_ir) clock_bit(1, 0);
    clock_bit(0, 0);
    clock_bit(0, 0);
    for (uint32_t i = 0; i < n; i++, v >>= 1)
        r |= clock_bit(i == n - 1, v & 1) << i;
    clock_bit(1, 0);
    clock_bit(0, 0);
    return r;
}
static uint32_t reg(uint32_t ir, uint32_t v) {
    shift(1, ir, 5);
    return shift(0, v, 32);
}

void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_PIN(0) = PINS_PIN(1) = PINS_PIN(2) = PIN_FW(0);
    busy_init(0);
    for (uint32_t i = 0; i < 6; i++)
        clock_bit(1, 0);
    clock_bit(0, 0);
    idcode = reg(IDCODE, 0);
    impcode = reg(IMPCODE, 0);
    reg(CONTROL, PRACC | PROBEN | PROBTRAP | EJTAGBRK);
    for (uint32_t started = 0;;) {              // one access of the processor in each turn
        PINS_OUT = 0;
        pause_for(US(2));
        PINS_OUT = busy = BUSY;
        uint32_t c = reg(CONTROL, PRACC | PROBEN | PROBTRAP), a, v = 0;
        if (c & PRACC) {
            a = reg(ADDRESS, 0) - 0xff200000u;
            if (a == 0x200) {
                for (uint32_t i = 0; i < 4 && started; i++) {
                    differ += area[i] != area[4 + i];
                    area[4 + i] = 0;
                }
                rounds += started;
                started = 1;
            }
            uint32_t *p = a < 32 ? &area[a >> 2] : a - 0x200 < 80 ? (uint32_t *)&code[(a - 0x200) >> 2] : 0;
            if (a >= 32 && a - 0x200 >= 80) lost++;
            else if (c & PRNW) *p = reg(DATA, PRACC);       // what goes in does not matter; sigrok's decoder looks at it
            else reg(DATA, v = *p);
            reg(CONTROL, PROBEN | PROBTRAP);    // done: the processor goes on
        }
        busy = 0;
    }
}
