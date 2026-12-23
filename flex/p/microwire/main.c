// A 93C46 EEPROM on a Microwire bus, 64 words of 16 bits: CS ui[3], SK ui[4],
// DI ui[5], DO uo[0]. It starts with the payload in words 0 to 7. DO says
// "busy" (low) after CS rises while a word is written, 1 ms, and also while a
// debugger has the hart: the host waits, as it does for any write.
#include "flex.h"
#define DO UO(0)
#define RISE EV_PIN(0)                          // CS rises, CS falls, SK rises
#define FALL EV_PIN(1)
#define CLK  EV_PIN(2)
static uint16_t mem[64] = {DRAW0 << 8 | DRAW1, DRAW2 << 8 | DRAW3, DRAW4 << 8 | DRAW5, DRAW6 << 8 | DRAW7,
                           DRAW8 << 8 | DRAW9, DRAW10 << 8 | DRAW11, DRAW12 << 8 | DRAW13, DRAW14 << 8 | DRAW15};
static uint32_t gone;                           // CS has fallen

static uint32_t clock(uint32_t out) {           // sets DO at the next rise of SK; what DI said
    if (gone) return 0;
    pe_wait_ev(CLK | FALL);
    PINS_OUT = BUSY | out;
    uint32_t in = PINS_IN;
    gone = PINS_EVSTAT & FALL >> 8;
    PINS_EVSTAT = CLK >> 8;
    return in >> 5 & 1;
}
static uint32_t take(uint32_t n) {
    uint32_t v = 0;
    while (n--) v = v << 1 | clock(DO);
    return v;
}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_OUT = DO;
    PINS_PIN(0) = PIN_FW(0) | PARK_HOLD(0);
    PINS_EV(0) = 3 | 1u << 4;
    PINS_EV(1) = 3 | 2u << 4;
    PINS_EV(2) = 4 | 1u << 4;
    busy_init(0);
    for (uint32_t open = 0;;) {
        pe_wait_ev(RISE);
        PINS_OUT = BUSY | DO;
        PINS_EVSTAT = 7;
        gone = !UI_IN(3);
        while (!gone && !clock(DO))             // zeros before the start bit do not count
            ;
        uint32_t op = take(2), a = 0;
        for (uint32_t i = 0; i < 5; i++) a = a << 1 | clock(DO);
        if (op == 2) {                          // READ: a 0 with the last address bit, then word after word
            a = a << 1 | clock(0);
            while (!gone) {
                uint32_t w = mem[a++ & 63];
                for (uint32_t i = 0; i < 16; i++, w <<= 1) clock(w >> 15 & 1);
            }
        } else {
            a = a << 1 | clock(DO);
            uint32_t v = op == 1 ? take(16) : 0;
            if (!gone && op == 0) open = a >> 4 == 3 ? 1 : a >> 4 == 0 ? 0 : open;      // EWEN, EWDS
            while (!gone) clock(DO);
            if (open && op & 1) {               // WRITE, ERASE: DO is low until it is done
                mem[a] = op == 1 ? v : 0xffff;
                PINS_OUT = BUSY;
                pause_for(US(1000));
            }
        }
        PINS_OUT = DO;
    }
}
