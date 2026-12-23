// A programmer on an ATxmega's Program and Debug Interface: the clock (which
// is also the target's RESET) on uio[5], 750 kHz, made by hart 1 without a
// pause, because a clock that stops for 100 us ends the session; the data on
// uio[3], both ways, by lane 0, which follows that clock. Writes the payload
// to the target's memory in two ways and reads it back.
#include "flex.h"
#define CK   UIO(5)
#define HALF 40u
static const uint8_t data[16] = {DRAW_BYTES};
static const uint8_t key[8] = {0xff, 0x88, 0xd8, 0xcd, 0x45, 0xab, 0x89, 0x12};
volatile uint32_t differ, bad, rounds, enabled;

static uint32_t parity(uint32_t v) { v ^= v >> 4; v ^= v >> 2; v ^= v >> 1; return v & 1; }
static void send(uint32_t b) {                  // start, 8 bits, even parity, two stops
    LANE(0, L_TXD) = 11u << 16 | 3u << 10 | parity(b) << 9 | b << 1;
    PINS_EVSTAT = 1;
    pe_wait_ev(EV_PIN(0));                      // the clock has fallen: half a clock until it samples
    LANE(0, L_TXGO) = 0;
    pause_for(10 * 2 * HALF);
    while (LANE(0, L_TXGO) & 1)
        ;
}
static uint32_t take(void) {
    pe_wait_ev(EV_L0_RX);
    uint32_t v = LANE(0, L_RXD);
    bad += parity(v & 0xff) != (v >> 8 & 1) || !(v >> 9 & 1);
    return v & 0xff;
}
static void word(uint32_t v) { for (uint32_t i = 0; i < 4; i++, v >>= 8) send(v & 0xff); }
static void open(uint32_t opcode) { PINS_OUT = BUSY; send(opcode); }
static void close(void) { pause_for(6 * HALF); PINS_OUT = 0; pause_for(US(20)); }

static void clock(void) {
    PINS_PIN(13) = PIN_FW(1) | PIN_DIR;         // low: RESET, until the data line has been high for 5 us
    uint32_t t = cycle_now() + US(20), v = 0;
    for (;;) {
        until(t);
        PINS_OUT = v ^= CK;
        t += HALF;
    }
}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart == 1) clock();
    if (hart) sleep_forever();
    PINS_OWN = OWN_LANE0(0);
    PINS_LANEIN = 11u | 13u << 4;
    LANE(0, L_CFG) = 0;
    LANE(0, L_WIN) = 1u << 29;                  // the bits follow uio[5]
    LANE(0, L_HUNT) = 1u | 1u << 8 | 9u << 24;  // idle, then a start bit; 10 more bits
    LANE(0, L_CFG) = 1u | 3u << 8 | 1u << 10;
    PINS_PIN(11) = PIN_L0A | PIN_FW(0);
    busy_init(0);
    PINS_EV(0) = 13 | 2u << 4;
    pe_wait_ev(EV_PIN(0));                      // hart 1 has pulled the clock low
    while (!UIO_IN(5))
        ;                                       // the clock runs, and the data line stays high
    pause_for(24 * 2 * HALF);                   // for 16 clocks and more: the interface is on
    open(0xc2); send(0x05); close();            // CTRL: a guard time of 4 bits
    open(0xe0);                                 // KEY
    for (uint32_t i = 0; i < 8; i++) send(key[i]);
    close();
    do {
        open(0x80);                             // STATUS: the memory's bus is ours when bit 1 is set
        enabled = take();
        close();
    } while (enabled != 2);
    for (;;) {
        open(0x4f);                             // STS: 4 bytes to an address
        word(0x01002000);
        for (uint32_t i = 0; i < 4; i++) send(data[i]);
        close();
        open(0x6b); word(0x01002004); close();  // the pointer
        open(0xa0); send(11); close();          // REPEAT: the next instruction 12 times
        open(0x64);                             // ST *(ptr++)
        for (uint32_t i = 4; i < 16; i++) send(data[i]);
        close();
        open(0x6b); word(0x01002000); close();
        open(0xa0); send(15); close();
        open(0x24);                             // LD *(ptr++)
        for (uint32_t i = 0; i < 16; i++) differ += take() != data[i];
        close();
        open(0x0d);                             // LDS: 2 bytes from an address
        word(0x0100200e);
        differ += take() != data[14];
        differ += take() != data[15];
        close();
        rounds++;
    }
}
