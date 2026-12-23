// An S/PDIF output, digital audio on one wire, uo[0]: 48 kHz stereo, 16 bits,
// from a chip clocked at 49.152 MHz, so that a symbol is exactly eight clocks.
// Lane 0 sends the biphase code as NRZI: a 0 changes the line, a 1 keeps it.
// The payload is eight samples, four of each channel, over and over. The stream
// has no pause of its own; a polite halt falls between two blocks of 192 frames,
// the lane sends what it still holds, and the line stops.
#include "flex.h"
static const uint8_t data[16] = {DRAW_BYTES};
static const uint8_t status[24] = {0x04, 0, 0, 0x02, 0x02};     // consumer, PCM, may be copied; 48 kHz; 16 bits
static const uint8_t start[3] = {0xc6, 0x36, 0x96};             // B (a block), M (left), W (right), first symbol in bit 0
static uint32_t word[8][4];                     // of each sample: slots 8-15, 16-23, 24-31 with channel status 0, and 1

static uint32_t biphase(uint32_t v) {           // eight bits, two symbols each: change, and change again for a 1
    uint32_t w = 0;
    for (uint32_t i = 0; i < 8; i++) w |= (~v >> i & 1) << (2 * i + 1);
    return 15u << 16 | w;
}
static void put(uint32_t w) {
    pe_wait_ev(EV_L0_TX);
    LANE(0, L_TXD) = w;
}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    for (uint32_t i = 0; i < 8; i++) {
        uint32_t v = data[2 * i] << 8 | data[2 * i + 1], p = v ^ v >> 8;
        p ^= p >> 4;
        p ^= p >> 2;
        p = (p ^ p >> 1) & 1;
        word[i][0] = biphase((v & 15) << 4);
        word[i][1] = biphase(v >> 4 & 0xff);
        word[i][2] = biphase(v >> 12 | p << 7);             // valid, no user data, status, even parity
        word[i][3] = biphase(v >> 12 | 1 << 6 | (p ^ 1) << 7);
    }
    LANE(0, L_RATE) = 1u << 21;                 // no hart owns the lane: it finishes a block while this one is halted
    LANE(0, L_CFG) = 2u;
    PINS_PIN(0) = PIN_L0A | PIN_FW(0);
    busy_init(0);
    HALT_BOUND_MS(8);
    pause_for(US(20));
    PINS_OUT = BUSY;
    for (uint32_t go = 1;;) {
        for (uint32_t f = 0; f < 192; f++) {
            uint32_t c = status[f >> 3] >> (f & 7) & 1;
            for (uint32_t ch = 0; ch < 2; ch++) {
                const uint32_t *w = word[(f & 3) << 1 | ch];
                put(15u << 16 | 0xaa00 | (ch ? start[2] : start[f ? 1 : 0]));
                if (go) LANE(0, L_TXGO) = go = 0;
                put(w[0]);
                put(w[1]);
                put(w[2 + c]);
            }
        }
        uint32_t t = cycle_now();
        PINS_OUT = 0;
        until(t + 24);
        PINS_OUT = BUSY;
        if (cycle_now() - t > 200) {            // halted: the lane may have run dry
            while (LANE(0, L_TXGO) & 1)
                ;
            pause_for(US(50));
            go = 1;
        }
    }
}
