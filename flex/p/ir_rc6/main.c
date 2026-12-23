// A Philips RC-6 remote control, mode 0: 36 kHz light on uo[0]. A leader, a
// start bit, three mode bits, a toggle bit of twice the length, an address and
// a command byte. A bit is 32 periods (889 us): a 1 is light, then dark. The
// payload goes out as eight key presses, one frame every 106.7 ms.
#include "flex.h"
#define IR_CARRIER 36000u
#include "ir_out.h"
static const uint8_t data[16] = {DRAW_BYTES};
static void bits(uint32_t v, uint32_t n, uint32_t half) {
    while (n--) {
        if (v >> n & 1) { ir_mark(half); ir_space(half); }
        else { ir_space(half); ir_mark(half); }
    }
}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    ir_init(0);
    HALT_BOUND_MS(40);
    uint32_t t = cycle_now() + US(1000), toggle = 0;
    for (;;)
        for (uint32_t i = 0; i < 16; i += 2) {
            until(t);
            ir_start();
            ir_mark(96);
            ir_space(32);
            bits(8, 4, 16);                             // the start bit, mode 0
            bits(toggle ^= 1, 1, 32);                   // changes with each key press
            bits(data[i] << 8 | data[i + 1], 16, 16);
            ir_end();
            t += US(106667);
            if ((int32_t)(t - cycle_now()) < (int32_t)US(80000))    // after a halt: the full gap again
                t = cycle_now() + US(83555);
        }
}
