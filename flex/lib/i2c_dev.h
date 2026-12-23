// An I2C device on uio[3] (SDA) and uio[4] (SCL), driven by pin events. The
// including file supplies
//   uint32_t i2c_select(uint32_t a)            the address byte (R/W in bit 0): 1 to acknowledge
//   uint32_t i2c_put(uint32_t n, uint32_t b)   byte n of a write: 1 to acknowledge
//   uint32_t i2c_get(uint32_t n)               byte n of a read
//   void     i2c_done(void)                    after a STOP
// BUSY is high from START to STOP, so a polite halt waits for the STOP. The
// hart owns SCL with the park rule "hold low from the next low phase": a host
// that starts a transfer while the hart is halted has its clock stretched, as
// an I2C device may, and loses nothing.
#pragma once
#ifndef I2C_READS
#define I2C_READS(a) ((a) & 1)                  // which address bytes ask for a read
#endif
#define SDA UIO(3)
#define SCL UIO(4)
#define EV_START EV_PIN(0)
#define EV_STOP  EV_PIN(1)
#define EV_RISE  EV_PIN(2)
#define EV_FALL  EV_PIN(3)

static uint32_t i2c_select(uint32_t a), i2c_put(uint32_t n, uint32_t b), i2c_get(uint32_t n);
static void i2c_done(void);
static uint32_t i2c_out;                        // BUSY and what this hart pulls low

static void i2c_low(uint32_t pin)  { PINS_OUT = i2c_out |= pin; }
static void i2c_free(uint32_t pin) { PINS_OUT = i2c_out &= ~pin; }

// The next edge of SCL; 0 when a START or a STOP came first
static uint32_t i2c_edge(uint32_t ev) {
    pe_wait_ev(ev | EV_START | EV_STOP);
    uint32_t s = PINS_EVSTAT << 8;
    if (s & (EV_START | EV_STOP))
        return 0;
    PINS_EVSTAT = ev >> 8;
    return 1;
}

// Waits for a START (or a STOP, if asked) and forgets what goes by until then: another chip's
// traffic, or a transfer that began before this hart came up. Only flags already seen are cleared,
// and none once a START is there: after a halt its first clock edges may be waiting behind it.
static uint32_t i2c_next(uint32_t what) {
    for (;;) {
        pe_wait_ev(EV_START | EV_STOP | EV_RISE | EV_FALL);
        uint32_t s = PINS_EVSTAT << 8;
        if (s & what)
            return s;
        PINS_EVSTAT = s >> 8;
    }
}

// Eight bits after a fall of SCL, then the acknowledge's fall is still to come; -1 on START or STOP
static int i2c_rx(void) {
    uint32_t b = 0;
    for (uint32_t i = 0; i < 8; i++) {
        if (!i2c_edge(EV_RISE)) return -1;
        b = b << 1 | UIO_IN(3);
        if (!i2c_edge(EV_FALL)) return -1;
    }
    return b;
}

static uint32_t i2c_ack(uint32_t yes) {
    if (yes) i2c_low(SDA);
    uint32_t ok = i2c_edge(EV_RISE) && i2c_edge(EV_FALL);
    i2c_free(SDA);
    return ok;
}

// A byte out; 1 when the host acknowledged it
static uint32_t i2c_tx(uint32_t b) {
    for (uint32_t i = 0; i < 8; i++, b <<= 1) {
        if (b & 0x80) i2c_free(SDA);
        else i2c_low(SDA);
        if (!i) i2c_free(SCL);                  // the caller held it while the byte was fetched
        if (!i2c_edge(EV_RISE) || !i2c_edge(EV_FALL)) return 0;
    }
    i2c_free(SDA);
    if (!i2c_edge(EV_RISE)) return 0;
    uint32_t ack = !UIO_IN(3);
    return i2c_edge(EV_FALL) && ack;
}

static void i2c_transfer(void) {                // from a START, up to the next START or STOP
    PINS_EVSTAT = (EV_START | EV_STOP) >> 8;    // a STOP here is older than the START
    if (!i2c_edge(EV_FALL)) return;
    int a = i2c_rx(), b;
    if (a < 0) return;
    uint32_t mine = i2c_select(a);
    if (!i2c_ack(mine) || !mine) return;
    if (I2C_READS(a)) {
        for (uint32_t n = 0;; n++) {
            i2c_low(SCL);
            if (!i2c_tx(i2c_get(n))) return;
        }
    }
    for (uint32_t n = 0; (b = i2c_rx()) >= 0; n++)
        if (!i2c_ack(i2c_put(n, b))) return;
}

static void i2c_device(uint32_t hart) {
    PINS_PIN(11) = PIN_FW(hart) | PIN_OD;
    PINS_PIN(12) = PIN_FW(hart) | PIN_OD | PARK_LOW;
    PINS_EV(0) = 11 | 2u << 4 | 12u << 6 | 3u << 10;      // SDA falls while SCL is high
    PINS_EV(1) = 11 | 1u << 4 | 12u << 6 | 3u << 10;      // SDA rises while SCL is high
    PINS_EV(2) = 12 | 1u << 4;                            // SCL rises
    PINS_EV(3) = 12 | 2u << 4;                            // SCL falls
    PINS_EVSTAT = 0xf;
    for (;;) {
        i2c_next(EV_START);
        PINS_OUT = i2c_out = BUSY;
        do {
            i2c_transfer();
            PINS_OUT = i2c_out = BUSY;
        } while (!(i2c_next(EV_START | EV_STOP) & EV_STOP));
        PINS_EVSTAT = 0xf;
        i2c_done();
        PINS_OUT = i2c_out = 0;
    }
}
