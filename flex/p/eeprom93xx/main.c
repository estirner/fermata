// The host of a 93C66 Microwire EEPROM (256 words of 16 bits): CS uo[0], SK
// uo[1], DI uo[2], DO ui[3], about 400 kHz. Enables writing, writes the payload as
// eight words, waits for each to finish, reads them all in one go, disables.
#include "flex.h"
#define CS UO(0)
#define SK UO(1)
#define DI UO(2)
#define HALF 60u
static const uint8_t data[16] = {DRAW_BYTES};
volatile uint32_t differ, rounds, polls;
static uint32_t t;

static void select(void) {
    t = cycle_now() + 20;
    PINS_OUT = BUSY | CS;
    until(t += HALF);
}
static uint32_t clock(uint32_t v, uint32_t n) {             // n bits out, first the highest; what DO said
    uint32_t in = 0;
    while (n--) {
        uint32_t o = BUSY | CS | (v >> n & 1 ? DI : 0);
        PINS_OUT = o;
        t = or_now(t);
        until(t += HALF);
        PINS_OUT = o | SK;
        until(t += HALF);
        in = in << 1 | UI_IN(3);
    }
    PINS_OUT = BUSY | CS;
    return in;
}
static void deselect(uint32_t more) {
    until(t += HALF / 2);
    PINS_OUT = more;
    pause_for(US(1));
}
static uint32_t word(uint32_t i) { return data[2 * i] << 8 | data[2 * i + 1]; }

void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    for (uint32_t i = 0; i < 3; i++)
        PINS_PIN(i) = PIN_FW(0);
    busy_init(0);
    for (;;) {
        select(); clock(4u << 8 | 0xc0, 11); deselect(0);                // EWEN: start bit, 00, 11xxxxxx
        for (uint32_t i = 0; i < 8; i++) {
            select();
            clock(5u << 8 | i, 11);                                      // WRITE
            clock(word(i), 16);
            deselect(BUSY);
            PINS_OUT = BUSY | CS;                                        // DO: low while it programs
            pause_for(US(2));
            while (!UI_IN(3))
                polls++;
            deselect(0);
        }
        select();
        clock(6u << 8, 11);                                              // READ from 0, on and on
        for (uint32_t i = 0; i < 8; i++)
            differ += clock(0, 16) != word(i);
        deselect(0);
        select(); clock(4u << 8, 11); deselect(0);                       // EWDS
        rounds++;
        pause_for(US(100));
    }
}
