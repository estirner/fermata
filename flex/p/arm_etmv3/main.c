// The instruction trace of an ARM Cortex-M3 (its ETM, ETMv3 packets), packed
// by the trace port into 16-byte frames as stream 2, on the SWO pin (uo[0]) as
// a UART at 2 Mbit/s by lane 1. The program it traces takes eight branches,
// whose targets are the payload, runs 1 to 8 instructions after each, and is
// interrupted once.
#include "flex.h"
static const uint8_t data[16] = {DRAW_BYTES};
static uint8_t burst[4 + 16 * 5] = {0xff, 0xff, 0xff, 0x7f};     // "a frame begins", then the frames
static uint32_t size, have;                     // bytes in the burst; in the frame

static void put(uint32_t v) {
    uint8_t *frame = burst + size;
    if (!have) {
        frame[0] = 2 << 1 | 1;                  // "stream 2 from here"
        frame[15] = 0;
        have = 1;
    }
    if (have & 1) frame[have] = v;
    else {                                      // an even byte keeps its lowest bit in the frame's last byte
        frame[have] = v & 0xfe;
        frame[15] |= (v & 1) << (have >> 1);
    }
    if (++have == 15) {
        size += 16;
        have = 0;
    }
}
static void branch(uint32_t a, uint32_t irq) {  // three bytes: address bits 19 to 1; then the exception's number
    put(0x81 | (a & 0x7e));
    put(0x80 | (a >> 7 & 0x7f));
    put((irq ? 0x40 : 0) | (a >> 14 & 0x3f));
    if (irq) put(irq << 1);
}
void hart_main(uint32_t hart) {
    static const uint8_t start[12] = {0, 0, 0, 0, 0, 0x80, 0x08, 0x20, 0x01, 0x01, 0x00, 0x08};     // tracing starts at 0x08000100, Thumb
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_OWN = OWN_LANE1(0);
    LANE(1, L_RATE) = RATE(2e6);
    LANE(1, L_CFG) = 1u | 1u << 8;              // rests high
    PINS_PIN(0) = PIN_L1A | PIN_FW(0);
    busy_init(0);
    pause_for(US(20));
    for (;;) {
        size = 4;
        for (uint32_t i = 0; i < 12; i++) put(start[i]);
        for (uint32_t i = 0; i < 8; i++) {
            put(0x80 | (i + 1) << 2);           // so many instructions
            branch(0x08000000 | data[2 * i] << 9 | data[2 * i + 1] << 1, 0);
        }
        put(0x80 | 1 << 6 | 3 << 2);            // three more and one skipped
        branch(0x08000040, 15);                 // the timer's interrupt
        put(0x80 | 5 << 2);
        put(0x76);                              // and back
        while (have) put(0x66);                 // "ignore" fills the frame
        PINS_OUT = BUSY;
        for (uint32_t i = 0; i < size; i++) {
            pe_wait_ev(EV_L1_TX);
            LANE(1, L_TXD) = 9u << 16 | 1u << 9 | burst[i] << 1;
            if (!i) LANE(1, L_TXGO) = 0;
        }
        while (LANE(1, L_TXGO) & 1)
            ;
        PINS_OUT = 0;
        pause_for(US(30));
    }
}
