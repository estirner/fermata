// An AC'97 controller, the digital half of a PC sound card: SDATA_OUT uo[0],
// RESET# uo[1], SYNC uo[2]; the codec gives BIT_CLK (12.288 MHz) on ui[3] and
// SDATA_IN on ui[4]. A frame is 256 bits, 48000 times a second, and may not
// stop. Hart 1 feeds lane 0, whose two outputs are SYNC and the data; they
// change after the clock's fall, half a clock early, because a lane answers a
// clock edge two to three of its own clocks later. Lane 1 takes the codec's
// answers, on the fall as the standard has it, for hart 2. Hart 0 writes a
// volume, asks for the maker's number and plays the payload, eight samples;
// while it waits, or a debugger has it, the frames go on and say that they
// hold nothing.
#include "flex.h"
#define ENTRY (15u << 16)                       // eight bits of SYNC and of data, in pairs
#define WORDS 12                                // of a frame's 32: slots 0 to 4, the rest is 0
static const uint8_t data[16] = {DRAW_BYTES};
static uint32_t frame[6][WORDS], none[WORDS];
static const uint32_t *volatile next;           // the frame hart 1 sends next, or none
static volatile uint32_t answers, value[2];     // from the codec: register, value
volatile uint32_t rounds, maker, wrong;

static void make(uint32_t *w, uint32_t tag, uint32_t s1, uint32_t s2, uint32_t s3, uint32_t s4) {
    uint32_t h[6] = {tag, s1 >> 4, (s1 & 15) << 12 | s2 >> 8, (s2 & 255) << 8 | s3 >> 12, (s3 & 0xfff) << 4 | s4 >> 16, s4 & 0xffff};
    for (uint32_t i = 0; i < 96; i++) {         // SYNC is high from the bit before a frame for 16 bits
        uint32_t two = (h[i >> 4] >> (15 - (i & 15)) & 1) | (uint32_t)(i < 15) << 1;
        w[i >> 3] = ((i & 7) ? w[i >> 3] : ENTRY) | two << 2 * (i & 7);
    }
}
static void link(void) {
    const uint32_t *p = none;
    LANE(0, L_TXD) = ENTRY;
    LANE(0, L_TXD) = ENTRY | 1u << 15;
    LANE(0, L_TXGO) = 1;
    for (;;) {
        for (uint32_t i = 0; i < WORDS; i++) {
            pe_wait_ev(EV_L0_TX);
            LANE(0, L_TXD) = p[i];
        }
        for (uint32_t i = WORDS; i < 31; i++) {
            pe_wait_ev(EV_L0_TX);
            LANE(0, L_TXD) = ENTRY;
        }
        pe_wait_ev(EV_L0_TX);
        LANE(0, L_TXD) = ENTRY | 1u << 15;
        p = next;
        next = 0;
        if (!p) p = none;
    }
}
static void listen(void) {                      // a unit begins after the first 1 of a frame, "the codec is ready"
    for (;;) {
        uint32_t w[4], n = 0, v;
        do {
            pe_wait_ev(EV_L1_RX);
            v = LANE(1, L_RXD);
            if (n < 4) w[n++] = v & 0xffff;
        } while (!(v >> 20 & 1));
        if (n == 4 && (w[0] & 0xc000) == 0xc000) {          // slots 1 and 2 hold an answer
            value[0] = w[1] >> 9;
            value[1] = (w[2] & 0x1fff) << 3 | w[3] >> 13;
        }
        answers++;
    }
}
static void play(const uint32_t *w) {
    while (next)
        ;
    next = w;
}
void hart_main(uint32_t hart) {
    static volatile uint32_t on;
    if (hart == 3) reference();
    if (hart) {
        while (!on)
            ;
        if (hart == 1) link();
        listen();
    }
    PINS_OUT = 0;
    PINS_PIN(1) = PIN_FW(0);                    // the codec is in reset
    busy_init(0);
    make(frame[0], 0xe000, 0x02 << 12, 0x0808 << 4, 0, 0);          // register 2, the volume
    make(frame[1], 0xc000, 1u << 19 | 0x7c << 12, 0, 0, 0);         // read register 7c, the maker
    for (uint32_t i = 0; i < 4; i++) {
        const uint8_t *d = data + 4 * i;
        make(frame[2 + i], 0x9800, 0, 0, d[0] << 12 | d[1] << 4, d[2] << 12 | d[3] << 4);
    }
    make(none, 0, 0, 0, 0, 0);
    PINS_OWN = OWN_LANE0(1) | OWN_LANE1(1);
    PINS_LANEIN = 4u | 3u << 4 | 4u << 8 | 3u << 12;
    LANE(0, L_WIN) = 1u << 29;                  // out after the clock's fall
    LANE(0, L_CFG) = 0;                         // raw: two lines
    LANE(1, L_WIN) = 1u << 29 | 1u << 30;       // in on the fall
    LANE(1, L_HUNT) = 2u | 1u << 8 | 15u << 24;
    LANE(1, L_TIMES) = 60;                      // a unit ends after 60 bits without a change
    LANE(1, L_CFG) = 1u | 1u << 6 | 1u << 10 | 2u << 11;
    PINS_PIN(0) = PIN_L0A | PIN_FW(1);
    PINS_PIN(2) = PIN_L0B | PIN_FW(1);
    pause_for(US(3));
    PINS_OUT = UO(1);
    pause_for(US(10));
    on = 1;
    while (!answers)                            // until the codec says that it is ready
        ;
    for (;;) {
        PINS_OUT = BUSY | UO(1);
        value[0] = 0;
        for (uint32_t i = 0; i < 6; i++) play(frame[i]);
        while (next)
            ;
        maker = value[1];
        if (value[0] != 0x7c || maker != 0x4144) wrong++;
        rounds++;
        PINS_OUT = UO(1);
        pause_for(US(60));
    }
}
