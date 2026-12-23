// One end of an SSI32 link, two processors that exchange 64-byte messages over
// SPI (10 MHz): a control message goes out while the other side's comes in,
// then four bytes of acknowledgement go both ways. What came in must be the
// message sent the time before.
#include "flex.h"
#include "spi_host.h"
static const uint8_t data[16] = {DRAW_BYTES};
static uint8_t in[20];
volatile uint32_t differ, rounds;

static uint32_t half(uint32_t v) { return spi_word(v, 16); }

void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    spi_init(0, 3, 0, 1);
    for (;;) {
        uint32_t check = 0, v;
        for (uint32_t i = 0; i < 16; i++)
            check = pe_crc(check ^ (uint32_t)data[i] << 24, 0x07000000u, 8, 1);
        check >>= 24;
        spi_on();
        for (uint32_t i = 0; i < 32; i++) {     // CTRL, LUN, SIZE, CRC, 16 bytes, and zeros to fill 64
            v = !i ? 0x0102 : i == 1 ? 0x1000 | check : i < 10 ? data[2 * i - 4] << 8 | data[2 * i - 3] : 0;
            v = half(v);
            if (i < 10) {
                in[2 * i] = v >> 8;
                in[2 * i + 1] = v;
            }
        }
        spi_off();
        pause_for(US(5));
        if (rounds) {
            differ += in[0] != 1 || in[1] != 2 || in[2] != 16 || in[3] != check;
            for (uint32_t i = 0; i < 16; i++)
                differ += in[4 + i] != data[i];
        }
        spi_on();
        v = half(0x8100);                       // the acknowledgement of message 1
        half(0);
        differ += v >> 8 != 0x81;
        spi_off();
        rounds++;
        pause_for(US(20));
    }
}
