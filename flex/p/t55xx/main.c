// A 125 kHz RFID writer for T5557/ATA5577 tags: uo[0] is the carrier, for the
// coil's driver. Data goes to the tag as gaps in the carrier. The payload is
// written to blocks 1 to 4. Hart 1 makes the carrier and hart 0 decides when
// it is on: a debugger can halt hart 0 and the tag keeps its power.
#include "flex.h"
#define FC 480u                                 // a field clock: 8 us
static const uint8_t data[16] = {DRAW_BYTES};
volatile uint32_t field, epoch;

static uint32_t t;
static void gap(uint32_t n) { field = 0; until(t += n * FC); field = 1; }
static void bit(uint32_t v) {                   // the field stays on for 24 or 56 clocks, then a write gap of 24
    until(t += (v ? 56 : 24) * FC);
    gap(24);
}

void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart == 2) sleep_forever();
    if (hart == 1) {
        PINS_PIN(0) = PIN_FW(1);
        field = 1;
        uint32_t e = cycle_now() + 1000;
        for (;;) {
            until(e);
            uint32_t on = field;
            PINS_OUT = on;
            epoch = e;
            until(e + FC / 2);
            PINS_OUT = 0;
            e += FC;
        }
    }
    busy_init(0);
    HALT_BOUND_MS(40);
    for (;;)
        for (uint32_t b = 0; b < 4; b++) {
            pause_for(150 * FC);                // power for the tag; the last write ends
            t = epoch + 2 * FC + 3 * FC / 4;    // decisions fall late in a field clock
            until(t);
            PINS_OUT = BUSY;
            gap(30);                            // the start gap
            bit(1); bit(0);                     // opcode 10: write, page 0
            bit(0);                             // no lock
            for (uint32_t i = 0; i < 32; i++)
                bit(data[4 * b + (i >> 3)] >> (7 - (i & 7)) & 1);
            for (uint32_t i = 0; i < 3; i++)
                bit((b + 1) >> (2 - i) & 1);
            until(t += 80 * FC);                // the tag sees the end of the command after 64 field clocks
            PINS_OUT = 0;
            pause_for(700 * FC);                // it programs for 5.6 ms
        }
}
