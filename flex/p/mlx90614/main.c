// An MLX90614 infrared thermometer at address 0x5a, over SMBus: a word read
// gives a temperature in units of 0.02 K and a check byte (PEC). RAM address
// 7, the object's temperature, gives the payload, 15 bits at a time: the 16th
// bit would mark an error.
#include "flex.h"
// The sensor answers to its own address and to 0. A host may leave the
// direction bit of the second address byte at 0 when it uses address 0
// (sigrok's own capture of a real sensor shows it): after a command that is a
// read all the same.
static uint32_t told;
#define I2C_READS(a) ((a) & 1 || told)
#include "i2c_dev.h"
static const uint8_t data[19] = {DRAW_BYTES};
volatile uint32_t reads;
static uint32_t cmd, next, word, crc;

static uint32_t pec(uint32_t c, uint32_t b) { return pe_crc(c ^ b << 24, 0x07000000u, 8, 1); }      // CRC-8, top byte

static uint32_t i2c_select(uint32_t a) {
    if (a >> 1 != 0x5a && a >> 1 != 0) return 0;
    if (!told) {
        crc = pec(0, a);
        return !(a & 1);
    }
    crc = pec(crc, a);
    uint32_t v = data[next >> 3] << 16 | data[(next >> 3) + 1] << 8 | data[(next >> 3) + 2];
    word = cmd == 7 ? v >> (9 - (next & 7)) & 0x7fff : 0x3a27;          // 24.6 C for the ambient sensor
    return 1;
}
static uint32_t i2c_put(uint32_t n, uint32_t b) {
    if (n) return 0;                            // writes to its EEPROM: not taken
    cmd = b;
    crc = pec(crc, b);
    told = 1;
    return 1;
}
static uint32_t i2c_get(uint32_t n) {
    uint32_t b = n == 0 ? word & 255 : n == 1 ? word >> 8 : n == 2 ? crc >> 24 : 0xff;
    if (n < 2) crc = pec(crc, b);
    if (n == 2 && cmd == 7) {
        next = next >= 120 ? 0 : next + 15;
        reads++;
    }
    return b;
}
static void i2c_done(void) { told = 0; }

void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    busy_init(0);
    HALT_BOUND_MS(20);
    i2c_device(0);
}
