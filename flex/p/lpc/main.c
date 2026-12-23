// A PC's low pin count bus, the host's side: LAD[3:0] uio[0-3], LFRAME# uo[0],
// LCLK uo[1], LRESET# uo[2]. LCLK is PCI's clock, which may run at anything up
// to 33 MHz and stop while it is low: 0.6 to 0.9 MHz here. The payload goes out as the
// addresses of four memory reads and then as sixteen writes to I/O port 0x80,
// where a PC's firmware shows how far it has got.
#include "flex.h"
#define HALF   30u
#define FRAME  UO(0)                                    // LFRAME#: low while the START field is on LAD
#define CLK    UO(1)
#define RESET  UO(2)
static const uint8_t data[16] = {DRAW_BYTES};
volatile uint32_t rounds, wrong, late;
static uint32_t t;

static uint32_t clock(uint32_t v) {                     // one LCLK; LAD as it was before the rise
    t = or_now(t);
    PINS_OUT = v | BUSY | RESET;
    until(t + HALF);
    uint32_t lad = PINS_IN >> 8 & 15;
    PINS_OUT = v | BUSY | RESET | CLK;
    until(t += 2 * HALF);                               // LAD changes with the fall
    return lad;
}
static void start(void) {                               // START, 0000: LFRAME# goes up after the rise that ends it
    clock(0);
    PINS_OUT = BUSY | RESET | CLK | FRAME;
}
static void send(uint32_t nibble) { clock(FRAME | nibble << 8); }
static void drive(uint32_t on) {
    on = PIN_FW(0) | (on ? PIN_DIR : 0);
    PINS_PIN(8) = on;
    PINS_PIN(9) = on;
    PINS_PIN(10) = on;
    PINS_PIN(11) = on;
}
static void begin(uint32_t type) {
    t = cycle_now() + 60;
    PINS_OUT = BUSY | RESET | FRAME | 15u << 8;
    drive(1);
    until(t);
    start();
    send(type);
}
static void turn(void) {                                // to the peripheral: 1111, then nobody drives
    send(15);
    drive(0);
    late += clock(FRAME) != 15;
    late += clock(FRAME) != 0;                          // SYNC: ready
}
static uint32_t mem_read(uint32_t a) {
    begin(4);
    for (uint32_t i = 0; i < 8; i++, a <<= 4)
        send(a >> 28);
    turn();
    uint32_t v = clock(FRAME);
    v |= clock(FRAME) << 4;
    late += clock(FRAME) != 15;                         // and back
    clock(FRAME);
    PINS_OUT = RESET | FRAME;
    return v;
}
static void io_write(uint32_t a, uint32_t v) {
    begin(2);
    for (uint32_t i = 0; i < 4; i++, a <<= 4)
        send(a >> 12 & 15);
    send(v & 15);
    send(v >> 4);
    turn();
    late += clock(FRAME) != 15;
    clock(FRAME);
    PINS_OUT = RESET | FRAME;
}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_OUT = FRAME;
    PINS_PIN(0) = PINS_PIN(1) = PINS_PIN(2) = PIN_FW(0);
    busy_init(0);
    pause_for(US(100));
    PINS_OUT = FRAME | RESET;
    pause_for(US(100));
    for (;;) {
        for (uint32_t k = 0; k < 16; k += 4) {
            uint32_t a = data[k] << 24 | data[k + 1] << 16 | data[k + 2] << 8 | data[k + 3];
            wrong += mem_read(a) != (data[k] ^ data[k + 1] ^ data[k + 2] ^ data[k + 3]);
            pause_for(US(20));
        }
        for (uint32_t k = 0; k < 16; k++) {
            io_write(0x80, data[k]);
            pause_for(US(20));
        }
        rounds++;
    }
}
