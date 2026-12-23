// An STM8 programmer's side of SWIM, the one-wire debug port, on uio[3], open
// drain: the entry sequence, then the payload written to the target's RAM and
// read back. A bit is 22 clocks of the target's 8 MHz: 2 low and 20 high for a
// 1, 20 low and 2 high for a 0. Here it is 164 of our clocks (2.733 us).
#include "flex.h"
#define LINE UIO(3)
#define BIT 164u
static const uint8_t data[16] = {DRAW_BYTES};
volatile uint32_t differ, faults, rounds;
static uint32_t t;

static void bit(uint32_t v) {
    until(t);
    if (v) {                                    // low for 16 clocks: four instructions
        uint32_t a = BUSY | LINE, b = BUSY;
        __asm__ volatile("sw %0, 0(%2)\n\tnop\n\tnop\n\tnop\n\tsw %1, 0(%2)" :: "r"(a), "r"(b), "r"(&PINS_OUT));
    } else {
        PINS_OUT = BUSY | LINE;
        until(t + 148);
        PINS_OUT = BUSY;
    }
    t += BIT;
}
static uint32_t from_target(void) {             // the target's bit: it pulls the line low, briefly for a 1
    if (!(pe_wait(EV_PIN(0), cycle_now() + US(60)) & EV_PIN(0))) {
        faults++;
        return 0;
    }
    uint32_t f = cycle_now();
    PINS_EVSTAT = 1;
    until(f + BIT / 2 - 12);
    uint32_t v = UIO_IN(3);
    t = f + BIT + 60;
    return v;
}
static uint32_t parity(uint32_t v) { v ^= v >> 4; v ^= v >> 2; v ^= v >> 1; return v & 1; }

static void byte(uint32_t v, uint32_t n) {      // start bit 0, n bits, parity, and the target's acknowledge
    bit(0);
    for (uint32_t i = n; i--;)
        bit(v >> i & 1);
    bit(parity(v));
    PINS_EVSTAT = 1;
    if (!from_target())
        faults++;
}
static uint32_t byte_in(void) {
    PINS_EVSTAT = 1;
    if (!from_target()) faults++;               // its start bit is a 1
    uint32_t v = 0;
    for (uint32_t i = 0; i < 8; i++)
        v = v << 1 | from_target();
    uint32_t p = from_target(), ok = p == parity(v);
    if (!ok) faults++;
    bit(ok);
    return v;
}
static void header(uint32_t cmd, uint32_t n, uint32_t a) {
    PINS_OUT = BUSY;
    t = cycle_now() + 100;
    byte(cmd, 3);
    byte(n, 8);
    byte(a >> 16, 8);
    byte(a >> 8 & 0xff, 8);
    byte(a & 0xff, 8);
}
static void done(void) {
    until(t);
    PINS_OUT = 0;
    pause_for(US(30));
}

void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_PIN(11) = PIN_FW(0) | PIN_OD;
    busy_init(0);
    HALT_BOUND_MS(12);
    PINS_EV(0) = 11 | 2u << 4;
    PINS_OUT = BUSY | LINE;                     // the entry sequence: 16 us low, four pulses at 1 kHz, four at 2 kHz
    t = cycle_now();
    until(t += US(16));
    for (uint32_t i = 0; i < 8; i++) {
        uint32_t half = i < 4 ? US(500) : US(250);
        PINS_OUT = BUSY;
        until(t += half);
        PINS_OUT = BUSY | LINE;
        until(t += half);
    }
    PINS_OUT = BUSY;
    PINS_EVSTAT = 1;
    pe_wait_ev(EV_PIN(0));                      // the target answers with 128 of its clocks: 16 us low
    while (!UIO_IN(3))
        ;
    pause_for(US(10));
    header(2, 1, 0x007f80);                     // SWIM_CSR: safe mask and SWIM active
    byte(0xa0, 8);
    done();
    for (uint32_t i = 0;; i ^= 8) {
        header(2, 8, i);                        // WOTF, write on the fly
        for (uint32_t k = 0; k < 8; k++)
            byte(data[i + k], 8);
        done();
        header(1, 8, i);                        // ROTF, read on the fly
        for (uint32_t k = 0; k < 8; k++)
            differ += byte_in() != data[i + k];
        done();
        rounds++;
    }
}
