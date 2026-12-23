// A TDM audio source for a codec that makes the clocks: bit clock on ui[4],
// frame sync on ui[3], eight channels of 16 bits at 48 kHz (6.144 MHz) out on
// uo[0] from lane 1, which follows the codec's clock. The first bit of
// channel 1 comes one bit clock after the sync. The payload is one sample of
// each channel. A block is 16 frames; then the line rests, which is silence,
// for a frame or two, and there a halt may stop the program.
#include "flex.h"
#define FRAME 1250u                             // clocks from sync to sync
#define EARLY 2u                                // from the sync as this program sees it back to the start's window
static const uint8_t data[16] = {DRAW_BYTES};
volatile uint32_t late;                         // the queue ran dry in a block: never
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    uint32_t w[8];
    for (uint32_t i = 0; i < 8; i++)
        w[i] = 15u << 16 | data[2 * i] << 8 | data[2 * i + 1];
    PINS_OWN = OWN_LANE1(0);
    PINS_LANEIN = 3u << 8 | 4u << 12;
    LANE(1, L_RATE) = 0;
    LANE(1, L_TAIL) = 0;
    LANE(1, L_WIN) = 1u << 29 | 1u << 30;       // ticks come from the bit clock; the next bit leaves on its rise
    LANE(1, L_CFG) = 1u | 1u << 6;              // NRZ, most significant bit first, rests at 0
    PINS_PIN(0) = PIN_L1A | PIN_FW(0);
    PINS_EV(0) = 3 | 1u << 4;                   // the sync rises
    busy_init(0);
    for (;;) {
        PINS_EVSTAT = 1;
        pe_wait_ev(EV_PIN(0));
        uint32_t t = cycle_now() + FRAME - EARLY;
        PINS_OUT = BUSY;
        LANE(1, L_TXD) = w[0];
        LANE(1, L_TXD) = w[1];
        LANE(1, L_TXGO) = 1u << 16 | (t & 0xffff);
        until(t + 100);
        for (uint32_t i = 2; i < 128; i++) {
            pe_wait_ev(EV_L1_TX);
            LANE(1, L_TXD) = w[i & 7];
            if (!(LANE(1, L_TXGO) & 1)) late++;
        }
        while (LANE(1, L_TXGO) & 1)
            ;
        PINS_OUT = 0;
    }
}
