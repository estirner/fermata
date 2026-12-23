// A DS2408, a 1-Wire switch with eight channels, on uio[3]. Six bytes of the
// payload are its serial number; the other ten are what its channels read,
// one after another. What the host writes to the channels' latches it can read
// back, and so can uo[0-3], which show the lowest four.
#include "flex.h"
#include "ow_dev.h"
static const uint8_t in[10] = {DRAW6, DRAW7, DRAW8, DRAW9, DRAW10, DRAW11, DRAW12, DRAW13, DRAW14, DRAW15};
static uint8_t ow_id[8] = {0x29, DRAW0, DRAW1, DRAW2, DRAW3, DRAW4, DRAW5};
static uint8_t reg[8] = {0xff, 0xff, 0, 0, 0, 0x88, 0xff, 0xff};    // 0x88: levels, latches, activity, search mask, polarity, control
volatile uint32_t shown;                        // the latches, for hart 1
static uint32_t crc;
static void sum(uint32_t v) { crc = pe_crc(crc ^ v, 0xa001, 8, 0); }
static uint32_t take(void) { uint32_t v = ow_take(); sum(v); return v; }
static void give(uint32_t v) { ow_give(v); sum(v); }
static void give_crc(void) { uint32_t c = ~crc; ow_give(c & 0xff); ow_give(c >> 8 & 0xff); crc = 0; }

static void ow_function(void) {
    crc = 0;
    uint32_t c = take();
    if (c == 0xf0) {                            // read the registers up to 0x8f, then a CRC-16
        uint32_t a = take();
        if (take() || (a & 0xf8) != 0x88) return;
        for (a &= 7; a < 8; a++) give(reg[a]);
        give_crc();
    } else if (c == 0xf5) {                     // the channels' levels, again and again
        for (uint32_t i = 0; !ow_reset; i++) {
            if (i == 32) { give_crc(); i = 0; }
            give(i < 10 ? in[i] : 0xff);
        }
    } else if (c == 0x5a) {                     // new latches, each byte with its complement
        while (!ow_reset) {
            uint32_t v = ow_take(), w = ow_take();
            if (ow_reset || (v ^ w) != 0xff) return;
            reg[0] = reg[1] = shown = v;
            ow_give(0xaa);
            ow_give(v);
        }
    } else if (c == 0xc3) {                     // forget the activity
        reg[2] = 0;
        while (!ow_reset) ow_give(0xaa);
    }
}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart == 2) sleep_forever();
    if (hart == 1) {
        for (uint32_t i = 0; i < 4; i++) PINS_PIN(i) = PIN_FW(1);
        for (;;) PINS_OUT = shown & 15;
    }
    ow_device(0);
}
