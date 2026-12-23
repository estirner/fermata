// A DS28EA00, a 1-Wire thermometer, on uio[3]. Six bytes of the payload are
// its serial number; the other ten are eight readings of 10 bits, one for each
// conversion, from -10 to 53.9 degrees. The two bytes a host may keep in it
// (its alarm limits) and the resolution can be written and read back.
#include "flex.h"
#include "ow_dev.h"
static const uint8_t readings[12] = {DRAW6, DRAW7, DRAW8, DRAW9, DRAW10, DRAW11, DRAW12, DRAW13, DRAW14, DRAW15};
static uint8_t ow_id[8] = {0x42, DRAW0, DRAW1, DRAW2, DRAW3, DRAW4, DRAW5};
static uint8_t pad[8] = {0x50, 0x05, 0x4b, 0x46, 0x7f, 0xff, 0x00, 0x10};   // 85 degrees until the first conversion
static uint8_t eeprom[3] = {0x4b, 0x46, 0x7f};
static uint32_t at;

static void ow_function(void) {
    uint32_t c = ow_take(), crc = 0;
    if (c == 0x44) {                            // convert: zeros for the host until it is done
        uint32_t t = cycle_now();
        const uint8_t *p = readings + (at >> 3);
        uint32_t v = ((p[0] << 16 | p[1] << 8 | p[2]) >> (14 - (at & 7)) & 0x3ff) - 160;
        at = at == 70 ? 0 : at + 10;
        while (!ow_reset && cycle_now() - t < US(1500)) ow_bit(0);
        pad[0] = v;
        pad[1] = v >> 8;
    } else if (c == 0xbe) {                     // read the scratchpad and its check byte
        for (uint32_t i = 0; i < 8; i++) {
            ow_give(pad[i]);
            crc = pe_crc(crc ^ pad[i], 0x8c, 8, 0);
        }
        ow_give(crc);
    } else if (c == 0x4e) {                     // write the limits and the resolution
        for (uint32_t i = 2; i < 5; i++) {
            uint32_t v = ow_take();
            if (ow_reset) return;
            pad[i] = i == 4 ? v & 0x60 | 0x1f : v;
        }
    } else if (c == 0x48) {                     // keep them
        for (uint32_t i = 0; i < 3; i++) eeprom[i] = pad[i + 2];
    } else if (c == 0xb8) {                     // as they were kept
        for (uint32_t i = 0; i < 3; i++) pad[i + 2] = eeprom[i];
    } else if (c == 0xb4) ow_bit(1);            // it has its own supply
}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    ow_device(0);
}
