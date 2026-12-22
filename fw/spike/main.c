// Spike firmware: hart 0 counts on the GPIO pins every 1000 cycles; harts 1-3
// count in memory, so a debugger sees all four move.
#include "fermata.h"

volatile uint32_t counters[4];

void hart_main(uint32_t hart) {
    uint32_t t = cycle_now();
    for (;;) {
        t += 1000;
        pe_wait(0, t);
        counters[hart]++;
        if (hart == 0)
            GPIO_OUT = counters[0];
    }
}
