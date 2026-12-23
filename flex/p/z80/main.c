// A small Z80 processor on its own bus, at 500 kHz: it fetches a program
// from memory and runs it. It knows LD dd,nn, PUSH, POP, EX AF,AF', EXX and JP.
// Its registers start with the payload, 16 bytes, which is all the registers a
// Z80 program can push.
//
// D0-D7 on uio[0-7], open drain, with pull-ups of 1 kohm. /M1 uo[0], /RD
// uo[1], /WR uo[2], /MREQ uo[3]. The address needs 16 more pins than the chip
// has: two 74HC574 registers in a row on the data bus hold it, and uo[4]
// clocks them, the high byte first, while the bus is idle.
#include "flex.h"
#define M1   UO(0)
#define RD   UO(1)
#define WR   UO(2)
#define MREQ UO(3)
#define LATCH UO(4)
#define IDLE (M1 | RD | WR | MREQ)
#define FETCH (BUSY | RD | WR | MREQ)          // /M1 low
#define BUS(d) ((~(d) & 0xffu) << 8)
#define FAST static inline __attribute__((always_inline))
#define T 120u                                  // a T state
static const uint8_t data[16] = {DRAW_BYTES};
static uint16_t reg[2][3], af[2], pc, sp;       // BC, DE, HL; the main set and the alternate
static uint32_t set, afset;                     // which of the two is in use
static uint32_t t, refresh;                     // when the next bus cycle starts
volatile uint32_t unknown;

static uint32_t next_h, next_l;                 // the next instruction's address, worked out while a cycle waits

FAST void plan(void) {
    next_h = FETCH | BUS(pc >> 8);
    next_l = FETCH | BUS(pc);
}
FAST void latch(uint32_t h, uint32_t l) {     // an address, at the start of a cycle
    until(t);
    PINS_OUT = h;
    PINS_OUT = h | LATCH;
    PINS_OUT = l;
    PINS_OUT = l | LATCH;
}
FAST void address(uint32_t a) { latch(BUSY | IDLE | BUS(a >> 8), BUSY | IDLE | BUS(a)); }
FAST void rd(uint32_t a) {                     // a read cycle; there is time for work before got()
    address(a);
    until(t + T / 2);
    PINS_OUT = BUSY | M1 | WR;
    plan();
}
FAST uint32_t got(void) {
    until(t + 5 * T / 2);
    uint32_t d = PINS_IN >> 8 & 0xff;
    PINS_OUT = BUSY | IDLE;
    t += 3 * T;
    return d;
}
FAST void wr(uint32_t a, uint32_t d) {
    address(a);
    until(t + T / 2);
    PINS_OUT = BUSY | M1 | RD | WR | BUS(d);
    until(t + 3 * T / 2);
    PINS_OUT = BUSY | M1 | RD | BUS(d);
    plan();
    until(t + 5 * T / 2);
    PINS_OUT = BUSY | IDLE | BUS(d);
    t += 3 * T;
}
FAST uint16_t *pair(uint32_t q) { return q == 3 ? &af[afset] : &reg[set][q]; }

FAST void step(void) {                        // M1 first: four T states, the last two refresh dynamic memory
    latch(next_h, next_l);
    until(t + T / 2);
    PINS_OUT = BUSY | WR;
    pc++;
    until(t + 2 * T);
    uint32_t op = PINS_IN >> 8 & 0xff;
    PINS_OUT = BUSY | IDLE;
    uint32_t r = BUSY | IDLE | BUS(refresh++ & 0x7f), kind = op & 0xcf;
    PINS_OUT = r | BUS(0) | LATCH;
    PINS_OUT = r;
    PINS_OUT = r | LATCH;
    until(t + 5 * T / 2);
    PINS_OUT = r ^ MREQ;
    if (op == 0x08) afset ^= 1;                 // EX AF,AF'
    if (op == 0xd9) set ^= 1;                   // EXX
    plan();
    until(t + 7 * T / 2);
    PINS_OUT = r;
    t += 4 * T;
    if (op == 0x08 || op == 0xd9) return;
    if (kind == 0xc1) {                         // POP qq
        rd(sp++);
        uint16_t *p = pair(op >> 4 & 3);
        uint32_t l = got();
        rd(sp++);
        *p = l | got() << 8;
    } else if (kind == 0xc5) {                  // PUSH qq: a T state longer
        uint32_t v = *pair(op >> 4 & 3);
        t += T;
        wr(--sp, v >> 8);
        wr(--sp, v & 0xff);
    } else if (kind == 0x01) {                  // LD dd,nn
        rd(pc++);
        uint16_t *p = op == 0x31 ? &sp : pair(op >> 4 & 3);
        uint32_t l = got();
        rd(pc++);
        *p = l | got() << 8;
    } else if (op == 0xc3) {                    // JP nn
        rd(pc++);
        uint32_t l = got();
        rd(pc);
        next_l = FETCH | BUS(l);
        uint32_t h = got();
        next_h = FETCH | BUS(h);
        pc = l | h << 8;
    } else if (op)
        unknown++;
}

void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    for (uint32_t s = 0; s < 2; s++) {
        const uint8_t *d = data + 8 * s;
        af[s] = d[0] << 8 | d[1];
        for (uint32_t i = 0; i < 3; i++)
            reg[s][i] = d[2 * i + 2] << 8 | d[2 * i + 3];
    }
    PINS_OUT = IDLE;
    for (uint32_t i = 0; i < 5; i++)
        PINS_PIN(i) = PIN_FW(0);
    for (uint32_t i = 8; i < 16; i++)
        PINS_PIN(i) = PIN_FW(0) | PIN_OD;
    busy_init(0);
    t = cycle_now() + 1000;
    plan();
    for (;;) {
        step();
        PINS_OUT = IDLE;                        // the instruction is complete: a halt may come here
        uint32_t now = cycle_now();
        if ((int32_t)(now - t) > (int32_t)(T / 4))
            t = now + 24;                       // after a debugger's pause the clock goes on from here
    }
}
