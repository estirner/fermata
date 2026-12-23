// A player on the HDMI-CEC line (uio[3], open drain): tells the television
// (address 0) a vendor command with 14 payload bytes, and everyone that it is
// the active source. Each block of ten bits ends with the receiver's
// acknowledge; a message nobody acknowledged is sent again.
#include "flex.h"
#define CEC UIO(3)
volatile uint32_t sent, refused, lost;
static uint32_t t;

static uint32_t bit(uint32_t v) {               // 2.4 ms: low for 0.6 (a 1) or 1.5 (a 0); returns the line at 1.05
    PINS_OUT = BUSY | CEC;
    if (v) {
        until(t + US(600));
        PINS_OUT = BUSY;
    }
    until(t + US(1050));
    uint32_t line = UIO_IN(3);
    until(t + US(1500));
    PINS_OUT = BUSY;
    until(t += US(2400));
    return line;
}
static uint32_t message(const uint8_t *p, uint32_t n) {
    uint32_t all = (*p & 15) == 15, ok = 1;     // for everyone, a low acknowledge means refused
    t = cycle_now();
    PINS_OUT = BUSY | CEC;                      // the start bit: 3.7 ms low, 0.8 high
    until(t + US(3700));
    PINS_OUT = BUSY;
    until(t += US(4500));
    while (n-- && ok) {
        uint32_t b = *p++;
        for (int i = 7; i >= 0; i--)
            if (bit(b >> i & 1) != (b >> i & 1)) lost++;
        bit(!n);                                // the end of the message
        ok = bit(1) == all;
    }
    PINS_OUT = 0;
    pause_for(US(7 * 2400));                    // the line stays free for seven bits after one's own message
    if (ok) sent++;
    else refused++;
    return ok;
}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_PIN(11) = PIN_FW(0) | PIN_OD;
    busy_init(0);
    csr_write(0x7c0, MSAFE_BOUND(0xffff));      // a message lasts up to 0.39 s
    static uint8_t vendor[16] = {0x40, 0x89, DRAW0, DRAW1, DRAW2, DRAW3, DRAW4, DRAW5, DRAW6, DRAW7, DRAW8, DRAW9, DRAW10, DRAW11, DRAW12, DRAW13}, active[4] = {0x4f, 0x82, 0x10, 0x00};
    pause_for(US(8000));
    for (;;) {
        while (!message(vendor, 16))
            ;
        while (!message(active, 4))
            ;
    }
}
