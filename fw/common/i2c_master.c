// An I2C master bit-banged on the chip's open-drain SDA (uio[3]) and SCL
// (uio[4]), 100 kHz, with clock stretching: after releasing SCL it waits
// until the bus reads high (a target may hold it low, and a halted target
// does, by its pins' park rule). A bit in this hart's OUT register pulls its
// pin low; every hart's pulls are ORed, so a target hart on the same pins
// shares the bus inside the chip (docs/blocks/pins.md).
#include "fermata.h"

#define I2C_SDA (1u << 11)
#define I2C_SCL (1u << 12)
static uint32_t i2c_pull, i2c_q = 150;            // a quarter of the 10 us bit, in clocks

static void i2c_tick(void) { pe_wait(0, cycle_now() + i2c_q); }
static void i2c_set(uint32_t pin, uint32_t level) {
    if (level) i2c_pull &= ~pin;
    else i2c_pull |= pin;
    PINS_OUT = i2c_pull;
}
static uint32_t i2c_sda(void) { return PINS_IN & I2C_SDA; }

static void i2c_scl_release(void) {
    i2c_set(I2C_SCL, 1);
    uint32_t t = cycle_now();
    while (!(PINS_IN & I2C_SCL) && cycle_now() - t < 6000000)    // stretched, up to 100 ms
        ;
}

static void i2c_start(void) {
    i2c_set(I2C_SDA, 1);
    i2c_scl_release();
    i2c_tick();
    i2c_set(I2C_SDA, 0);
    i2c_tick();
    i2c_set(I2C_SCL, 0);
    i2c_tick();
}

static void i2c_stop(void) {
    i2c_set(I2C_SDA, 0);
    i2c_tick();
    i2c_scl_release();
    i2c_tick();
    i2c_set(I2C_SDA, 1);
    i2c_tick();
}

// Returns 1 when the target acknowledged
static uint32_t i2c_write_byte(uint32_t b) {
    for (int i = 7; i >= 0; i--) {
        i2c_set(I2C_SDA, b >> i & 1);
        i2c_tick();
        i2c_scl_release();
        i2c_tick();
        i2c_tick();
        i2c_set(I2C_SCL, 0);
        i2c_tick();
    }
    i2c_set(I2C_SDA, 1);
    i2c_tick();
    i2c_scl_release();
    i2c_tick();
    uint32_t ack = !i2c_sda();
    i2c_tick();
    i2c_set(I2C_SCL, 0);
    i2c_tick();
    return ack;
}

static uint32_t i2c_read_byte(uint32_t ack) {
    uint32_t b = 0;
    i2c_set(I2C_SDA, 1);
    for (int i = 0; i < 8; i++) {
        i2c_tick();
        i2c_scl_release();
        i2c_tick();
        b = b << 1 | (i2c_sda() ? 1 : 0);
        i2c_tick();
        i2c_set(I2C_SCL, 0);
        i2c_tick();
    }
    i2c_set(I2C_SDA, !ack);
    i2c_tick();
    i2c_scl_release();
    i2c_tick();
    i2c_tick();
    i2c_set(I2C_SCL, 0);
    i2c_tick();
    i2c_set(I2C_SDA, 1);
    return b;
}

// One i2c-tiny-usb message: START (BEGIN) or a repeated START, the address,
// the data, STOP (END). Returns 1 when the address was acknowledged.
static uint32_t i2c_message(uint32_t addr, uint32_t rd, uint8_t *buf, uint32_t len, uint32_t begin, uint32_t end) {
    if (!begin) {                                    // a repeated START
        i2c_set(I2C_SDA, 1);
        i2c_tick();
    }
    i2c_start();
    uint32_t ack = i2c_write_byte(addr << 1 | rd);
    for (uint32_t i = 0; ack && i < len; i++) {
        if (rd)
            buf[i] = i2c_read_byte(i + 1 < len);
        else if (!i2c_write_byte(buf[i]))
            break;
    }
    if (end || !ack)
        i2c_stop();
    return ack;
}
