// The smallest complete program, and the one Tiny Tapeout's test loads over
// JTAG (test/test.py; `make -C test program` regenerates test/program.txt).
//   hart 0  a UART on lane 0, 1 Mbaud 8N1 on uo[2]: "Fermata 0\n", "Fermata 1\n", ...
//   hart 1  a square wave on uo[6] that changes every 100 clocks exactly
#include "fermata.h"

// One character, one unit: the lane is at a safepoint after each, so a halt
// never cuts one. (A FIFO kept full would make the whole stream one unit.)
static void put(uint32_t c) {
    LANE(0, L_TXD) = 9u << 16 | 1u << 9 | c << 1;   // start 0, eight bits, stop 1
    LANE(0, L_TXGO) = 0;
    while (LANE(0, L_TXGO) & 1)
        ;
}

static void uart(void) {
    static const char text[] = "Fermata ";
    PINS_OWN = OWN_LANE0(0);                        // a debugger's halt now waits for the lane
    LANE(0, L_CFG) = 1u | 1u << 8;                  // NRZ, idle high
    LANE(0, L_RATE) = (1u << 24) / 60 + 1;          // one bit every 60 clocks
    PINS_PIN(2) = 1u | 1u << 7;                     // uo[2] shows lane 0
    for (uint32_t n = 0;; n = n == 9 ? 0 : n + 1) {
        for (uint32_t i = 0; i < 8; i++)
            put(text[i]);
        put('0' + n);
        put('\n');
    }
}

static void square(void) {
    uint32_t t = cycle_now(), v = 0;
    PINS_PIN(6) = (4u | 1u) << 5;                   // uo[6]: hart 1's own output bit
    for (;;) {
        t += 100;
        pe_wait(0, t);
        PINS_OUT = v ^= 1u << 6;
    }
}

void hart_main(uint32_t hart) {
    if (hart == 0)
        uart();
    if (hart == 1)
        square();
    for (;;)
        pe_wait(0, cycle_now() + 6000000);
}
