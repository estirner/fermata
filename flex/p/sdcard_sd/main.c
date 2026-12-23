// A host for an SD card in SD mode, one data line: CLK uo[0], CMD uio[0], DAT0
// uio[1], about 300 kHz (400 at most). It wakes the card, takes its address, writes a 512-byte
// block (the payload over and over) and reads it back.
#include "flex.h"
#define CLK UO(0)
#define CMD UIO(0)
#define DAT UIO(1)
#define HALF 75u
static const uint8_t data[16] = {DRAW_BYTES};
volatile uint32_t faults, rounds, differ;
static uint32_t t, out;                         // the levels of CMD and DAT0

static void drive(uint32_t pin, uint32_t on) { PINS_PIN(pin) = PIN_FW(0) | (on ? PIN_DIR : 0); }
// One clock: the outputs change with its fall, and the lines are read just before its rise
static __attribute__((noinline)) uint32_t tick(void) {
    t = or_now(t);
    PINS_OUT = BUSY | out;
    until(t += HALF);
    uint32_t in = PINS_IN;
    PINS_OUT = BUSY | CLK | out;
    until(t += HALF);
    return in;
}
static void send(uint32_t line, uint32_t v, uint32_t n) {      // the top n bits of v
    for (; n; n--, v <<= 1) {
        out = v >> 31 ? out | line : out & ~line;
        tick();
    }
}
static uint32_t start_bit(uint32_t line, uint32_t limit) {
    while (limit--)
        if (!(tick() & line))
            return 1;
    faults++;
    return 0;
}
static uint32_t take(uint32_t line, uint32_t n) {
    uint32_t v = 0;
    while (n--)
        v = v << 1 | !!(tick() & line);
    return v;
}
static uint32_t crc7(uint32_t c, uint32_t b) { return pe_crc(c ^ b << 24, 0x09u << 25, 8, 1); }

static uint32_t command(uint32_t n, uint32_t arg) {            // returns the 32 bits after a 48-bit response's first byte
    uint32_t c = crc7(0, 0x40 | n), r = 0;
    for (int i = 24; i >= 0; i -= 8)
        c = crc7(c, arg >> i & 0xff);
    t = cycle_now() + 60;
    drive(8, 1);
    send(CMD, (0x40 | n) << 24, 8);
    send(CMD, arg, 32);
    send(CMD, c | 1u << 24, 8);
    drive(8, 0);
    if (n == 0) {
        take(CMD, 8);
    } else if (start_bit(CMD, 64)) {
        if (n == 2) {                                          // the card's 128-bit identification
            take(CMD, 7);
            for (int i = 0; i < 4; i++)
                r ^= take(CMD, 32);
        } else {
            uint32_t h = take(CMD, 7), e;
            r = take(CMD, 32);
            e = take(CMD, 8);
            c = crc7(0, h);
            for (int i = 24; i >= 0; i -= 8)
                c = crc7(c, r >> i & 0xff);
            if (n != 41 && (h != n || e != (c >> 24 | 1)))
                faults++;
        }
    }
    return r;
}
static void rest(void) {                                       // eight clocks, and the clock may stop
    take(CMD, 8);
    PINS_OUT = CMD | DAT;
    pause_for(US(20));
}

static __attribute__((noinline)) uint32_t ask(uint32_t n, uint32_t arg) {
    uint32_t r = command(n, arg);
    rest();
    return r;
}

static uint32_t c16;
static void write_block(void) {
    c16 = 0;
    take(CMD, 2);
    drive(9, 1);
    send(DAT, 0, 1);
    for (uint32_t i = 0; i < 512; i++) {
        c16 = pe_crc(c16 ^ data[i & 15] << 24, 0x1021u << 16, 8, 1);
        send(DAT, data[i & 15] << 24, 8);
    }
    send(DAT, c16, 16);
    send(DAT, 1u << 31, 1);
    drive(9, 0);
    if (start_bit(DAT, 8) && take(DAT, 4) != 5)                // status 010 and the end bit
        faults++;
    while (!(tick() & DAT))                                    // busy
        ;
}
static void read_block(void) {
    c16 = 0;
    if (!start_bit(DAT, 200))
        return;
    for (uint32_t i = 0; i < 512; i++) {
        uint32_t b = take(DAT, 8);
        c16 = pe_crc(c16 ^ b << 24, 0x1021u << 16, 8, 1);
        differ += b != data[i & 15];
    }
    if (take(DAT, 16) != c16 >> 16)
        faults++;
    take(DAT, 1);
}

void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_PIN(0) = PIN_FW(0);
    drive(8, 0);
    drive(9, 0);
    busy_init(0);
    HALT_BOUND_MS(30);
    out = CMD | DAT;
    PINS_OUT = BUSY | out;
    t = cycle_now() + 60;
    take(CMD, 80);                                             // 74 clocks or more to wake it
    ask(0, 0);
    if ((ask(8, 0x1aa) & 0xfff) != 0x1aa) faults++;
    uint32_t ocr;
    do {
        ask(55, 0);
        ocr = ask(41, 0x40300000);
    } while (!(ocr >> 31));
    ask(2, 0);
    uint32_t rca = ask(3, 0) & 0xffff0000;
    ask(7, rca);
    uint32_t block = (DRAW0 | DRAW1 << 8 | DRAW2 << 16 | DRAW3 << 24) & 0x03ffffff;
    for (;;) {
        command(24, block); write_block(); rest();
        command(17, block); read_block(); rest();
        ask(13, rca);
        rounds++;
    }
}
