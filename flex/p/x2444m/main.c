// The host of an X2444, a RAM of 16 words with an EEPROM behind it: CE uo[0]
// (active high), SK uo[1], DI uo[2], DO ui[3], about 400 kHz. Writes the payload and
// its complement, stores them, writes zeros over them, recalls, reads them back.
#include "flex.h"
#define CE UO(0)
#define SK UO(1)
#define DI UO(2)
#define HALF 60u
enum { WRDS = 0x80, STO, SLEEP, WRITE, WREN, RCL, READ };
static const uint8_t data[16] = {DRAW_BYTES};
volatile uint32_t differ, rounds;
static uint32_t t;

static uint32_t clock(uint32_t v, uint32_t n) {         // n bits out, first the highest; what DO said
    uint32_t in = 0;
    while (n--) {
        uint32_t o = BUSY | CE | (v >> n & 1 ? DI : 0);
        PINS_OUT = o;
        t = or_now(t);
        until(t += HALF);
        PINS_OUT = o | SK;
        in = in << 1 | UI_IN(3);
        until(t += HALF);
    }
    return in;
}
static uint32_t command(uint32_t c, uint32_t v, uint32_t more) {
    t = cycle_now() + 60;
    PINS_OUT = BUSY | CE;
    until(t);
    clock(c, 8);
    uint32_t in = more ? clock(v, 16) : 0;
    PINS_OUT = BUSY | CE;
    until(t += HALF / 2);
    PINS_OUT = 0;
    pause_for(US(2));
    return in;
}
static uint32_t word(uint32_t i) {
    uint32_t w = data[2 * i & 15] << 8 | data[(2 * i & 15) + 1];
    return i < 8 ? w : w ^ 0xffff;
}

void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    for (uint32_t i = 0; i < 3; i++)
        PINS_PIN(i) = PIN_FW(0);
    busy_init(0);
    for (;;) {
        command(RCL, 0, 0);                             // it accepts writes only after a recall
        command(WREN, 0, 0);
        for (uint32_t i = 0; i < 16; i++) command(WRITE | i << 3, word(i), 1);
        command(STO, 0, 0);
        pause_for(US(10000));                           // into the EEPROM
        for (uint32_t i = 0; i < 16; i++) command(WRITE | i << 3, 0, 1);
        command(RCL, 0, 0);
        for (uint32_t i = 0; i < 16; i++) differ += command(READ | i << 3, 0, 1) != word(i);
        command(WRDS, 0, 0);
        command(SLEEP, 0, 0);
        rounds++;
        pause_for(US(100));
    }
}
