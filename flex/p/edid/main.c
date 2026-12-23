// A monitor's identity, EDID 1.3, on the DDC lines of its plug (an I2C memory
// at address 0x50, 100 kHz). The payload is its serial number and, in
// hexadecimal, its two text descriptors. The checksum is worked out here.
#include "flex.h"
#include "i2c_dev.h"
#define HEX(n) ((n) < 10 ? '0' + (n) : 'A' - 10 + (n))
#define H(b) HEX((b) >> 4), HEX((b) & 15)
static uint8_t edid[128] = {
    0x00, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0x00,
    0x1a, 0x4d, 0x27, 0x0a, DRAW0, DRAW1, DRAW2, DRAW3, 52, 36, 1, 3,       // FRM, product 0x0a27, its number, week 52 of 2026
    0x80, 60, 34, 120, 0x0a,                                                // digital, 60 x 34 cm, gamma 2.2
    0xee, 0x91, 0xa3, 0x54, 0x4c, 0x99, 0x26, 0x0f, 0x50, 0x54,             // sRGB
    0x21, 0x08, 0x00, 0xd1, 0xc0, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1,  // 640x480, 800x600, 1024x768; 1920x1080
    0x02, 0x3a, 0x80, 0x18, 0x71, 0x38, 0x2d, 0x40, 0x58, 0x2c, 0x45, 0x00, 0x58, 0x54, 0x21, 0x00, 0x00, 0x1e,     // 1080p, 60 Hz
    0, 0, 0, 0xfc, 0, 'F', 'E', 'R', 'M', 'A', 'T', 'A', '\n', ' ', ' ', ' ', ' ', ' ',
    0, 0, 0, 0xff, 0, H(DRAW4), H(DRAW5), H(DRAW6), H(DRAW7), H(DRAW8), H(DRAW9), '\n',
    0, 0, 0, 0xfe, 0, H(DRAW10), H(DRAW11), H(DRAW12), H(DRAW13), H(DRAW14), H(DRAW15), '\n',
    0, 0};
static uint32_t ptr;
static uint32_t i2c_select(uint32_t a) { return a >> 1 == 0x50; }
static uint32_t i2c_put(uint32_t n, uint32_t b) {
    if (n) return 0;                            // it cannot be written
    ptr = b;
    return 1;
}
static uint32_t i2c_get(uint32_t n) { return edid[ptr++ & 127]; }
static void i2c_done(void) {}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    uint32_t sum = 0;
    for (uint32_t i = 0; i < 127; i++)
        sum += edid[i];
    edid[127] = -sum;
    busy_init(0);
    HALT_BOUND_MS(20);
    i2c_device(0);
}
