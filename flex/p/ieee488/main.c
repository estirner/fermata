// The controller of an IEEE-488 (GPIB) bus: data uio[0-7], DAV uo[0], EOI
// uo[1], ATN uo[2], IFC uo[3], REN uo[4], NRFD ui[3], NDAC ui[4]; a low line
// says "true". It clears the bus, makes itself (address 21) the talker and the
// instrument at address 5 the listener, and sends the payload, EOI with its
// last byte. The three-wire handshake waits for the slowest instrument, so the
// controller may stop between any two bytes: BUSY covers one byte.
#include "flex.h"
#define DAV UO(0)
#define EOI UO(1)
#define ATN UO(2)
#define IFC UO(3)
#define REN UO(4)
static const uint8_t data[16] = {DRAW_BYTES};
static uint32_t lines = DAV | EOI | ATN | IFC | REN | 0xff00;
volatile uint32_t absent, messages;

static void put(uint32_t b, uint32_t last) {
    uint32_t v = (lines & 0xff) ^ (last ? EOI : 0) | (b ^ 0xff) << 8;
    PINS_OUT = BUSY | v;
    uint32_t t = cycle_now() + US(2);           // the data settles for 2 us
    while (!UI_IN(3))                           // everyone is ready
        ;
    until(t);
    absent += UI_IN(4);                         // nobody holds NDAC: there is no listener
    PINS_OUT = BUSY | (v & ~DAV);
    while (!UI_IN(4))                           // everyone has taken it
        ;
    PINS_OUT = BUSY | v;
    PINS_OUT = lines = lines & 0xff | v & 0xff00;
}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_OUT = lines;
    for (uint32_t i = 0; i < 5; i++) PINS_PIN(i) = PIN_FW(0);
    for (uint32_t i = 8; i < 16; i++) PINS_PIN(i) = PIN_FW(0) | PIN_DIR;
    busy_init(0);
    pause_for(US(100));
    PINS_OUT = lines ^= IFC;                    // everyone lets go of the bus
    pause_for(US(120));
    PINS_OUT = lines ^= IFC;
    PINS_OUT = lines ^= REN;                    // instruments obey the bus, not their front panels
    pause_for(US(20));
    for (;;) {
        PINS_OUT = lines ^= ATN;                // commands
        pause_for(US(1));
        put(0x3f, 0);                           // unlisten
        put(0x40 + 21, 0);                      // I talk
        put(0x20 + 5, 0);                       // you listen
        PINS_OUT = lines ^= ATN;
        pause_for(US(1));
        for (uint32_t i = 0; i < 16; i++) put(data[i], i == 15);
        messages++;
        pause_for(US(50));
    }
}
