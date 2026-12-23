// The management interface of a 10 Gigabit XFP module (I2C address 0x50):
// 128 bytes of status, alarms and control, and above them the page that byte
// 127 selects; page 1 says what the module is. Its part number and serial
// number carry the payload in hexadecimal.
#include "flex.h"
#include "i2c_dev.h"
#define HEX(n) ((n) < 10 ? '0' + (n) : 'A' - 10 + (n))
#define H(b) HEX((b) >> 4), HEX((b) & 15)
#define SP4 ' ', ' ', ' ', ' '
static uint8_t low[128] = {
    [0] = 0x06,                                 // XFP
    [2] = 0x50, 0x00, 0xf6, 0x00, 0x4b, 0x00, 0xfb, 0x00,           // temperature: alarms 80, -10, warnings 75, -5 C
    [18] = 0xc3, 0x50, 0x13, 0x88, 0xaf, 0xc8, 0x1d, 0x4c,          // laser bias: 100, 10, 90, 15 mA
    [26] = 0x27, 0x10, 0x07, 0xd0, 0x1f, 0x40, 0x09, 0xc4,          // power out: 1.0, 0.2, 0.8, 0.25 mW
    [34] = 0x2e, 0xe0, 0x00, 0x64, 0x27, 0x10, 0x00, 0xc8,          // power in: 1.2, 0.01, 1.0, 0.02 mW
    [96] = 0x24, 0x80, 0, 0, 0x7d, 0x00, 0x13, 0x88, 0x10, 0x68,    // now: 36.5 C, 64 mA, 0.5 mW out, 0.42 mW in
    [127] = 1};
static const uint8_t page1[128] = {
    0x06, 0x90, 0x07, 0x40, 0, 0, 0, 0, 0, 0, 0,                    // XFP, level 3, LC, 10GBASE-LR
    0x80, 99, 113, 10, 0, 0, 0, 0, 0x40,                            // 64B/66B, 9.9 to 11.3 Gb/s, 10 km, 1310 nm DFB
    'F', 'E', 'R', 'M', 'A', 'T', 'A', ' ', SP4, SP4, 0xe0, 0x02, 0x00, 0x5e,       // the maker, its recovery circuits, its number
    H(DRAW0), H(DRAW1), H(DRAW2), H(DRAW3), H(DRAW4), H(DRAW5), H(DRAW6), H(DRAW7),
    '0', '1', 0x66, 0x58, 0x07, 0xd0, 70, 0,                        // revision, 1310 nm +- 10 nm, 70 C
    125, 150, 0x02, 0x40, H(DRAW8), H(DRAW9), H(DRAW10), H(DRAW11), H(DRAW12), H(DRAW13), H(DRAW14), H(DRAW15),
    '2', '6', '1', '2', '2', '3', ' ', ' ', 0x08, 0x60, 0x00};
static uint32_t ptr;
volatile uint32_t pages;                        // times a page was selected

static uint32_t i2c_select(uint32_t a) { return a >> 1 == 0x50; }
static uint32_t i2c_put(uint32_t n, uint32_t b) {
    if (n == 0) { ptr = b; return 1; }
    if (ptr == 127) { low[127] = b; pages++; }
    else if (ptr == 110) low[110] = (low[110] & 0xbf) | (b & 0x40);     // the only control kept: soft TX disable
    ptr = (ptr + 1) & 0xff;
    return 1;
}
static uint32_t i2c_get(uint32_t n) {
    uint32_t p = ptr;
    ptr = (ptr + 1) & 0xff;
    return p < 128 ? low[p] : low[127] == 1 ? page1[p - 128] : 0;
}
static void i2c_done(void) {}

void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    busy_init(0);
    HALT_BOUND_MS(20);
    i2c_device(0);
}
