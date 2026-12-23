// A 1-Wire host on uio[3] with a DS2433 EEPROM (512 bytes in pages of 32):
// writes the payload as the last eight bytes of two pages, through the
// scratchpad, and reads it back. The memory's CRC-16 guards both steps.
#include "flex.h"
#include "ow_host.h"
static const uint8_t data[16] = {DRAW_BYTES};
volatile uint32_t differ, bad, rounds;
static uint32_t crc;
static uint32_t byte(uint32_t v) {              // out, or in with v = 0xff
    v &= ow_byte(v);
    crc = pe_crc(crc ^ v, 0xa001, 8, 0);
    return v;
}
static void command(uint32_t c, uint32_t a) {   // to the only device on the wire
    ow_reset();
    ow_byte(0xcc);
    crc = 0;
    byte(c);
    byte(a);
    byte(0);
}
static void crc_check(void) {                   // the memory sends the inverted CRC
    uint32_t c = crc ^ 0xffff, r = ow_byte(0xff);
    bad += (r | ow_byte(0xff) << 8) != c;
}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    ow_init(0);
    pause_for(US(300));
    for (;;) {
        ow_reset();
        ow_byte(0x33);                          // who is there
        for (uint32_t i = 0; i < 8; i++)
            ow_byte(0xff);
        ow_end();
        for (uint32_t p = 0; p < 2; p++) {
            uint32_t a = 0x18 + 0x20 * p, status;
            const uint8_t *d = data + 8 * p;
            command(0x0f, a);                   // write the scratchpad, to its end
            for (uint32_t i = 0; i < 8; i++)
                byte(d[i]);
            crc_check();
            ow_end();
            command(0xaa, a);                   // read it
            status = byte(0xff);
            for (uint32_t i = 0; i < 8; i++)
                differ += byte(0xff) != d[i];
            crc_check();
            ow_end();
            command(0x55, a);                   // and copy it to the memory
            ow_byte(status);
            pause_for(US(5000));
            ow_end();
            command(0xf0, a);                   // read the memory
            for (uint32_t i = 0; i < 8; i++)
                differ += byte(0xff) != d[i];
            ow_reset();                         // which would go on
            ow_end();
        }
        rounds++;
    }
}
