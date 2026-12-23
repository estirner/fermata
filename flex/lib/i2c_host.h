// An I2C host on uio[3] (SDA) and uio[4] (SCL), open drain, with clock
// stretching. I2C_Q is a quarter of a bit in clocks: 150 for 100 kHz. BUSY is
// high from START to STOP.
#pragma once
#ifndef I2C_Q
#define I2C_Q 150u
#endif
#define SDA UIO(3)
#define SCL UIO(4)
static uint32_t i2c_out, i2c_t;
volatile uint32_t i2c_nacks;

static void i2c_set(uint32_t pin, uint32_t level) {
    if (level) i2c_out &= ~pin;
    else i2c_out |= pin;
    PINS_OUT = i2c_out;
}
static void i2c_q(uint32_t n) { until(i2c_t += n * I2C_Q); }
static void i2c_up(void) {                      // SCL rises, once nobody holds it
    i2c_set(SCL, 1);
    if (!UIO_IN(4)) {
        pause_for(20);
        while (!UIO_IN(4))
            ;
    }
    i2c_t = cycle_now();
}
static void i2c_host_init(uint32_t hart) {
    PINS_PIN(11) = PINS_PIN(12) = PIN_FW(hart) | PIN_OD;
    busy_init(hart);
}
static uint32_t i2c_bit(uint32_t v) {
    i2c_set(SDA, v);
    i2c_q(1);
    i2c_up();
    i2c_q(1);
    v = UIO_IN(3);
    i2c_q(1);
    i2c_set(SCL, 0);
    i2c_q(1);
    return v;
}
static void i2c_start(void) {                   // also a repeated START: SCL is low, or the bus is free
    if (i2c_out & BUSY) {
        i2c_set(SDA, 1);
        i2c_q(1);
        i2c_up();
        i2c_q(2);
    }
    i2c_out |= BUSY;
    i2c_t = cycle_now();
    i2c_set(SDA, 0);
    i2c_q(2);
    i2c_set(SCL, 0);
    i2c_q(1);
}
static void i2c_stop(void) {
    i2c_set(SDA, 0);
    i2c_q(1);
    i2c_up();
    i2c_q(2);
    i2c_set(SDA, 1);
    i2c_q(1);
    PINS_OUT = i2c_out = 0;
    pause_for(3 * I2C_Q);
}
static uint32_t i2c_wr(uint32_t b) {
    for (uint32_t i = 0; i < 8; i++, b <<= 1)
        i2c_bit(b >> 7 & 1);
    uint32_t ack = !i2c_bit(1);
    i2c_nacks += !ack;
    return ack;
}
static uint32_t i2c_rd(uint32_t ack) {
    uint32_t b = 0;
    for (uint32_t i = 0; i < 8; i++)
        b = b << 1 | i2c_bit(1);
    i2c_bit(!ack);
    return b;
}
// n bytes to 7-bit address a, then STOP unless keep
static void i2c_write(uint32_t a, const uint8_t *p, uint32_t n, uint32_t keep) {
    i2c_start();
    if (i2c_wr(a << 1))
        while (n-- && i2c_wr(*p++))
            ;
    if (!keep) i2c_stop();
}
static void i2c_read(uint32_t a, uint8_t *p, uint32_t n) {
    i2c_start();
    if (i2c_wr(a << 1 | 1))
        while (n--)
            *p++ = i2c_rd(n);
    i2c_stop();
}
