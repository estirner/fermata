// The host of a Siemens SDA 2506-5 EEPROM (128 bytes; clock uio[4], data
// uio[3] with a pull-up, CE# uio[6]). Stores the payload at 0x20: reads each
// byte, erases it if a bit must go back to 1, writes it, and reads it back.
#include "flex.h"
#define D UIO(3)                                // open drain: 1 pulls low
#define CK UIO(4)
#define CE UIO(6)
#define BASE 0x20u
static const uint8_t data[16] = {DRAW_BYTES};
volatile uint32_t differ, rounds, erased, written;
static uint32_t o = CE;
static void out(uint32_t v, uint32_t us) { PINS_OUT = o = v; pause_for(us * MHZ); }

static uint32_t pulse(void) {                   // the clock is high 10 us and low 15; returns D before the next rise
    out(o | CK, 10);
    out(o & ~CK, 13);
    return UIO_IN(3);
}
static void enter(uint32_t v, uint32_t n) {     // least significant bit first, with CE# high
    for (; n--; v >>= 1) {
        out(v & 1 ? o & ~D : o | D, 4);
        pulse();
        out(o, 3);
    }
}
static uint32_t rd(uint32_t a) {
    uint32_t v = 0;
    o |= BUSY;
    enter(a, 8);                                // the address and a control bit of 0
    out(o & ~D, 6);
    out(o & ~CE, 10);
    for (uint32_t i = 0; i < 8; i++)
        v |= pulse() << i;
    out(o | CE, 10);
    PINS_OUT = o &= ~BUSY;
    pause_for(US(200));
    return v;
}
static void program(uint32_t a, uint32_t v, uint32_t erase) {
    o |= BUSY;
    enter(v, 8);
    enter(a | 0x80, 8);
    out(erase ? o & ~D : o | D, 6);             // what D says when CE# falls: erase or write
    out(o & ~CE, 10);
    pulse();                                    // the start pulse
    pause_for(US(12000));                       // 10 to 20 ms
    out(o | CE, 10);
    out(o & ~D, 10);
    PINS_OUT = o &= ~BUSY;
    pause_for(US(200));
    if (erase) erased++;
    else written++;
}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_OUT = o;
    PINS_PIN(11) = PIN_FW(0) | PIN_OD;
    PINS_PIN(12) = PINS_PIN(14) = PIN_FW(0) | PIN_DIR;
    busy_init(0);
    HALT_BOUND_MS(40);
    pause_for(US(100));
    for (uint32_t flip = 0;; flip ^= 0xff) {    // the payload, then its complement
        for (uint32_t i = 0; i < 16; i++) {
            uint32_t want = data[i] ^ flip, is = rd(BASE + i);
            if (want & ~is) program(BASE + i, 0, 1);
            if (want != is) program(BASE + i, want, 0);
        }
        for (uint32_t i = 0; i < 16; i++)
            differ += rd(BASE + i) != (data[i] ^ flip);
        rounds++;
    }
}
