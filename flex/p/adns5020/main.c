// The sensor of an optical mouse, an ADNS-5020: NCS uio[6], SCLK uio[5], both
// from the mouse's controller, and one data wire, SDIO, on uio[3]. The payload
// is eight movements, each a Delta_X and a Delta_Y. A polite halt waits until
// the controller has read both halves of a movement; meanwhile, and while it is
// halted, the wire floats high.
#include "flex.h"
#define DIO UIO(3)
#define SELECT EV_PIN(0)                        // NCS falls
#define LEAVE  EV_PIN(1)                        // NCS rises
#define RISE   EV_PIN(2)                        // SCLK
#define FALL   EV_PIN(3)
static const uint8_t moves[16] = {DRAW_BYTES};
static uint8_t reg[64] = {[0] = 0x12, 0x01, [5] = 0x3c, 0x04, 0xd2, 0x7f, 0x55, 0x03, [0x3f] = 0xfe};
enum { MOTION = 2, DX = 3, DY = 4, RESET = 0x3a };

static uint32_t take(void) {                    // a byte in; ones when it was cut short
    uint32_t v = 0;
    for (uint32_t i = 0; i < 8; i++) {
        pe_wait_ev(RISE | LEAVE);
        uint32_t in = PINS_IN;
        if (PINS_EVSTAT & LEAVE >> 8) return ~0u;
        PINS_EVSTAT = RISE >> 8;
        v = v << 1 | (in >> 11 & 1);
        __asm__("" : "+r"(v));                  // now, not all eight after the last bit, when the next byte begins
    }
    return v;
}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_PIN(11) = PIN_FW(0);
    PINS_EV(0) = 14 | 2u << 4;
    PINS_EV(1) = 14 | 1u << 4;
    PINS_EV(2) = 13 | 1u << 4;
    PINS_EV(3) = 13 | 2u << 4;
    busy_init(0);
    for (uint32_t next = 0;;) {
        while (!UIO_IN(6))                      // woken in the middle of a transfer: not for us
            ;
        PINS_EVSTAT = 15;
        pe_wait_ev(SELECT);
        PINS_OUT = BUSY;
        if (PINS_EVSTAT & (RISE | LEAVE) >> 8) { PINS_OUT = 0; continue; }     // a halt has eaten its start
        uint32_t a = take(), keep = 0;
        if (a < 0x80) {
            if (a == MOTION) {                  // from here the movement stays as it is until it has been read
                reg[MOTION] = 0x80;
                reg[DX] = moves[next];
                reg[DY] = moves[next + 1];
                next = (next + 2) & 15;
            }
            keep = a == MOTION || a == DX;
            uint32_t v = (a < 64 ? reg[a] : 0) << 4, drive = PIN_FW(0) | PIN_DIR;      // SDIO is bit 11, the byte's first is bit 7
            PINS_EVSTAT = FALL >> 8;
            for (uint32_t i = 0; i < 8; i++, v <<= 1) {
                uint32_t o = BUSY | (v & DIO);
                pe_wait_ev(FALL | LEAVE);
                PINS_OUT = o;
                PINS_PIN(11) = drive;
                if (PINS_EVSTAT & LEAVE >> 8) break;
                PINS_EVSTAT = FALL >> 8;
            }
            pe_wait_ev(LEAVE);
            PINS_PIN(11) = PIN_FW(0);           // the wire is free
        } else if (a < 0x100) {
            uint32_t v = take();
            if (v < 0x100 && (a &= 0x7f) < 64) reg[a] = v;
            if (a == RESET && v == 0x5a) next = 0;
        }
        PINS_OUT = keep ? BUSY : 0;
    }
}
