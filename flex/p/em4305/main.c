// A 125 kHz RFID reader for EM4305 tags. uo[0] is the carrier, for the coil's
// driver; hart 1 makes it and hart 0 decides when it is on. A bit lasts 32
// field clocks: a 1 leaves the field on, a 0 stops it after 18, for 23. The
// tag answers on ui[4] (the reader's demodulator) in bi-phase code at 32 field
// clocks a bit. Logs in, writes the payload to words 7 to 10, reads them back.
#include "flex.h"
#define FC 480u                                 // a field clock: 8 us
static const uint8_t data[16] = {DRAW_BYTES};
volatile uint32_t field, epoch, differ, refused, rounds;

static uint32_t t;
static void gap(uint32_t n) { field = 0; until(t += n * FC); field = 1; }
static uint32_t bit(uint32_t v) {               // returns the bit
    until(t += (v ? 32 : 18) * FC);
    if (!v) gap(23);
    return v;
}
static void command(uint32_t c) {               // three bits and even parity
    pause_for(400 * FC);                        // 3.2 ms: the tag has power, and the last command is over
    t = epoch + 2 * FC + 3 * FC / 4;            // decisions fall late in a field clock
    until(t);
    PINS_OUT = BUSY;
    gap(55);                                    // the first field stop
    bit(0);
    bit(c >> 2 & 1); bit(c >> 1 & 1); bit(c & 1);
    bit((c >> 2 ^ c >> 1 ^ c) & 1);
}
static void address(uint32_t a) {               // four bits, lowest first, two zeros, parity
    uint32_t p = 0;
    for (uint32_t i = 0; i < 6; i++)
        p ^= bit(a >> i & 1);
    bit(p);
}
static void word(const uint8_t *d) {            // four rows of eight and a parity, column parities, a zero
    uint32_t column = 0;
    for (uint32_t i = 0; i < 4; i++) {
        uint32_t p = 0;
        for (uint32_t k = 8; k--;)
            p ^= bit(d[i] >> k & 1);
        bit(p);
        column ^= d[i];
    }
    for (uint32_t k = 8; k--;)
        bit(column >> k & 1);
    bit(0);
}
static uint32_t answer_bits(uint32_t n) {       // a 0 changes level in its middle, a 1 does not
    uint32_t v = 0;
    while (n--) {
        until(t += 8 * FC);
        uint32_t a = UI_IN(4);
        until(t += 16 * FC);
        v = v << 1 | (UI_IN(4) == a);
        t += 8 * FC;
    }
    return v;
}
static void answer(void) {                      // 00001010: done
    PINS_EVSTAT = 1;
    if (!(pe_wait(EV_PIN(0), cycle_now() + US(15000)) & EV_PIN(0))) {
        refused++;
        return;
    }
    t = cycle_now();
    refused += answer_bits(8) != 0x0a;
}
static void done(void) { until(t); PINS_OUT = 0; }

void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart == 2) sleep_forever();
    if (hart == 1) {
        PINS_PIN(0) = PIN_FW(1);
        field = 1;
        uint32_t e = cycle_now() + 1000;
        for (;;) {
            until(e);
            PINS_OUT = field;
            epoch = e;
            until(e + FC / 2);
            PINS_OUT = 0;
            e += FC;
        }
    }
    static const uint8_t password[4] = {0};
    PINS_EV(0) = 4 | 3u << 4;                   // either edge of the answer
    busy_init(0);
    HALT_BOUND_MS(50);
    pause_for(US(1000));
    command(1);                                 // log in with the factory's password
    word(password);
    answer();
    done();
    for (;;) {
        for (uint32_t i = 0; i < 4; i++) {
            command(2);                         // write
            address(7 + i);
            word(data + 4 * i);
            answer();
            done();
        }
        for (uint32_t i = 0; i < 4; i++) {
            uint32_t column = 0;
            command(4);                         // read
            address(7 + i);
            answer();
            for (uint32_t k = 0; k < 4; k++) {
                uint32_t v = answer_bits(8), p = answer_bits(1), q = v ^ v >> 4;
                q ^= q >> 2;
                differ += v != data[4 * i + k] || ((q ^ q >> 1) & 1) != p;
                column ^= v;
            }
            differ += answer_bits(9) != column << 1;
            done();
        }
        rounds++;
    }
}
