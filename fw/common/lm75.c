// An LM75 temperature sensor (National/TI LM75: address 0x48, pointer
// register, temperature, configuration, THYST and TOS) played by a hart on the
// chip's own SDA (uio[3]) and SCL (uio[4]), driven by pin events: event slots
// 0-3 report START, STOP, SCL rising and SCL falling (docs/blocks/pins.md).
// From START to STOP the hart owns SCL with the park rule "hold low from the
// next low phase" and the safepoint condition "SCL reads low", so a halt in
// the middle of a transfer stretches the clock, as an I2C target may, and an
// idle sensor halts at once. Before a read's first byte the hart stretches
// SCL itself until that byte's first bit is on SDA: the park rule lets go of
// SCL at the hart's first instruction after a resume, before it could set
// SDA. The temperature is lm75_temp (an LM75 register:
// degrees in the high byte, half degrees in bit 7 of the low byte).
#include "fermata.h"

#define LM75_SDA (1u << 11)
#define LM75_SCL (1u << 12)
#define EV_START EV_PIN(0)
#define EV_STOP  EV_PIN(1)
#define EV_RISE  EV_PIN(2)
#define EV_FALL  EV_PIN(3)
#define PIN_OD   (1u << 3)
#define PIN_OWNED_BY(h) (1u << 7 | (h) << 5)

volatile uint32_t lm75_temp = 0x1980;                // 25.5 degrees
static uint32_t lm75_conf, lm75_thyst = 0x4b00, lm75_tos = 0x5000, lm75_ptr, lm75_hart, lm75_pull;

static void lm75_pin(uint32_t pin, uint32_t level) {
    if (level) lm75_pull &= ~pin;
    else lm75_pull |= pin;
    PINS_OUT = lm75_pull;
}
static void lm75_sda(uint32_t level) { lm75_pin(LM75_SDA, level); }

// Wait for one edge (EV_RISE or EV_FALL); 0 when a START or STOP came first
static uint32_t lm75_edge(uint32_t ev) {
    for (;;) {
        pe_wait_ev(ev | EV_START | EV_STOP);
        uint32_t s = PINS_EVSTAT << 8;
        if (s & (EV_START | EV_STOP))
            return 0;
        if (s & ev) {
            PINS_EVSTAT = ev >> 8;
            return 1;
        }
    }
}

// The register the master reads next; a function of its own, where a
// breakpoint stops the sensor between the address and the data
__attribute__((noinline)) uint32_t lm75_register(void) {
    switch (lm75_ptr & 3) {
    case 0: return lm75_temp;
    case 1: return lm75_conf << 8 | lm75_conf;
    case 2: return lm75_thyst;
    default: return lm75_tos;
    }
}

// Receive a byte after an SCL fall; ACK it if ack. -1 on START or STOP.
static int lm75_rx(uint32_t ack) {
    uint32_t b = 0;
    for (int i = 0; i < 8; i++) {
        if (!lm75_edge(EV_RISE)) return -1;
        b = b << 1 | ((PINS_IN & LM75_SDA) ? 1 : 0);
        if (!lm75_edge(EV_FALL)) return -1;
    }
    if (ack) lm75_sda(0);
    if (!lm75_edge(EV_RISE)) return -1;
    if (!lm75_edge(EV_FALL)) return -1;
    lm75_sda(1);
    return b;
}

// Send a byte after an SCL fall; returns 1 when the master acknowledged. A
// clock stretch by the caller ends once the first bit is on SDA.
static int lm75_tx(uint32_t b) {
    for (int i = 7; i >= 0; i--) {
        lm75_sda(b >> i & 1);
        if (i == 7)
            lm75_pin(LM75_SCL, 1);
        if (!lm75_edge(EV_RISE)) return -1;
        if (!lm75_edge(EV_FALL)) return -1;
    }
    lm75_sda(1);
    if (!lm75_edge(EV_RISE)) return -1;
    uint32_t ack = !(PINS_IN & LM75_SDA);
    if (!lm75_edge(EV_FALL)) return -1;
    return ack;
}

static void lm75_main(uint32_t hart) {
    lm75_hart = hart;
    PINS_EV(0) = 11 | 2u << 4 | 12u << 6 | 1u << 10 | 1u << 11;    // SDA falls while SCL is high
    PINS_EV(1) = 11 | 1u << 4 | 12u << 6 | 1u << 10 | 1u << 11;    // SDA rises while SCL is high
    PINS_EV(2) = 12 | 1u << 4;                                     // SCL rises
    PINS_EV(3) = 12 | 2u << 4;                                     // SCL falls
    PINS_EVSTAT = 0xf;
    for (;;) {
        pe_wait_ev(EV_START);
        do {                                                       // from START or a repeated START
            PINS_EVSTAT = 0xf;
            PINS_PIN(12) = PIN_OD | PIN_OWNED_BY(hart) | 2u << 8 | 1u << 11;   // park: hold SCL low; safe when low
            if (!lm75_edge(EV_FALL))
                continue;
            uint32_t a = 0;
            int ok = 1;
            for (int i = 0; ok && i < 8; i++) {                    // the address and R/W
                ok = lm75_edge(EV_RISE);
                a = a << 1 | ((PINS_IN & LM75_SDA) ? 1 : 0);
                ok = ok && lm75_edge(EV_FALL);
            }
            if (!ok)
                continue;
            if ((a >> 1) != 0x48) {                                // not us: wait for the end
                pe_wait_ev(EV_START | EV_STOP);
                continue;
            }
            lm75_sda(0);                                           // ACK over the ninth clock
            ok = lm75_edge(EV_RISE) && lm75_edge(EV_FALL);
            lm75_sda(1);
            if (!ok)
                continue;
            if (a & 1) {                                           // read: MSB, LSB, MSB ... until a NACK
                lm75_pin(LM75_SCL, 0);                             // stretch while the register is fetched
                uint32_t r = lm75_register();
                for (uint32_t i = 0; lm75_tx((i & 1) ? r & 0xff : r >> 8) == 1; i++)
                    ;
                pe_wait_ev(EV_START | EV_STOP);
            } else {                                               // write: the pointer, then the register
                for (uint32_t n = 0;; n++) {
                    int d = lm75_rx(1);
                    if (d < 0)
                        break;
                    if (n == 0)
                        lm75_ptr = d & 3;
                    else if ((lm75_ptr & 3) == 1)
                        lm75_conf = d;
                    else if ((lm75_ptr & 3) == 2)
                        lm75_thyst = n == 1 ? (uint32_t)d << 8 : (lm75_thyst & 0xff00) | d;
                    else if ((lm75_ptr & 3) == 3)
                        lm75_tos = n == 1 ? (uint32_t)d << 8 : (lm75_tos & 0xff00) | d;
                }
            }
        } while (PINS_EVSTAT & 1);                                 // a repeated START: go again
        lm75_pull = 0;
        PINS_OUT = 0;
        PINS_PIN(12) = PIN_OD;                                     // owned by nobody between transfers
    }
}
