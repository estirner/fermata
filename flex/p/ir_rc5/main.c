// A Philips RC-5 remote control: 36 kHz light on uo[0], 14 bits in Manchester
// code, a half bit of 32 periods (889 us), a frame every 128 bits (114 ms).
// The payload goes out as twelve key presses of 11 bits: address and command.
#include "flex.h"
#define IR_CARRIER 36000u
#include "ir_out.h"
static const uint8_t data[18] = {DRAW_BYTES};
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    ir_init(0);
    HALT_BOUND_MS(40);
    uint32_t t = cycle_now() + US(1000), toggle = 0;
    for (;;)
        for (uint32_t at = 0; at < 132; at += 11) {
            uint32_t v = (data[at >> 3] << 16 | data[(at >> 3) + 1] << 8 | data[(at >> 3) + 2]) >> (13 - (at & 7)) & 0x7ff;
            v |= 3u << 12 | toggle << 11;                   // two start bits, a bit that changes with each key press
            toggle ^= 1;
            until(t);
            ir_start();
            for (uint32_t i = 1u << 13; i; i >>= 1) {       // a 1: dark, then light
                if (v & i) { ir_space(32); ir_mark(32); }
                else { ir_mark(32); ir_space(32); }
            }
            ir_end();
            t += US(113778);
            if ((int32_t)(t - cycle_now()) < (int32_t)US(80000))    // after a halt: the full gap again
                t = cycle_now() + US(88889);
        }
}
