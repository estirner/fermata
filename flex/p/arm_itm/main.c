// The trace output (SWO) of an ARM Cortex-M: its instrumentation macrocell's
// packets on uo[0] as a UART at 2 Mbit/s, by lane 1. A program writes text to
// stimulus port 0 and the payload, as four words, to port 1; the hardware adds
// where the program is, an interrupt and how much time has passed.
#include "flex.h"
static const uint8_t burst[] = {
    0, 0, 0, 0, 0, 0x80,                                        // synchronisation
    1 << 3 | 3, DRAW0, DRAW1, DRAW2, DRAW3, 1 << 3 | 3, DRAW4, DRAW5, DRAW6, DRAW7,
    0x0e, 15, 1 << 4, 0xc0, 0x9a, 0x05,                         // into exception 15; 666 cycles
    1 << 3 | 3, DRAW8, DRAW9, DRAW10, DRAW11, 1 << 3 | 3, DRAW12, DRAW13, DRAW14, DRAW15,
    0x0e, 15, 2 << 4, 0x0e, 0, 3 << 4,                          // out of it, back to the program
    0x17, 0x34, 0x12, 0x00, 0x08,                               // it is at 0x08001234
    2 << 3 | 2, 0xef, 0xbe, 0x30,                               // port 2, a half word; 3 cycles
    1, 'F', 1, 'e', 1, 'r', 1, 'm', 1, 'a', 1, 't', 1, 'a',
};
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_OWN = OWN_LANE1(0);
    LANE(1, L_RATE) = RATE(2e6);
    LANE(1, L_CFG) = 1u | 1u << 8;              // rests high
    PINS_PIN(0) = PIN_L1A | PIN_FW(0);
    busy_init(0);
    pause_for(US(200));
    for (;;) {
        PINS_OUT = BUSY;
        for (uint32_t i = 0; i < sizeof burst; i++) {
            pe_wait_ev(EV_L1_TX);
            LANE(1, L_TXD) = 9u << 16 | 1u << 9 | burst[i] << 1;
            if (!i) LANE(1, L_TXGO) = 0;
        }
        while (LANE(1, L_TXGO) & 1)
            ;
        PINS_OUT = 0;
        pause_for(US(100));
    }
}
