// Commodore's serial bus (the C64's disk drives), the computer's side: DATA
// uio[0], CLK uio[1], ATN uio[2], open drain; the 5 V bus needs level
// shifters. It sends the payload to device 8, channel 2, and then lets the
// device talk and reads it back. Between two bytes the bus may rest for as
// long as its talker or its listener likes, so a halt waits for a byte's end.
#include "flex.h"
#define DATA UIO(0)
#define CLK  UIO(1)
#define ATN  UIO(2)
#define DATA_IN UIO_IN(0)
#define CLK_IN  UIO_IN(1)
static const uint8_t data[16] = {DRAW_BYTES};
volatile uint32_t differ, rounds, lost;
static uint32_t low;                            // the lines this side pulls low, and BUSY

static void pull(uint32_t lines) { PINS_OUT = low |= lines; }
static void let(uint32_t lines) { PINS_OUT = low &= ~lines; }

static void send(uint32_t b, uint32_t last) {   // CLK is low here, and the listener holds DATA
    pull(BUSY);
    let(CLK);                                   // ready to send
    while (!DATA_IN) ;                          // until the listener is ready
    if (last) {                                 // no clock for 200 us says so: the listener confirms with a pulse
        while (DATA_IN) ;
        while (!DATA_IN) ;
    }
    pause_for(US(40));
    pull(CLK);
    for (uint32_t i = 0; i < 8; i++, b >>= 1) {
        if (!(b & 1)) pull(DATA);
        pause_for(US(70));
        let(CLK);                               // valid
        pause_for(US(60));
        pull(CLK);
        let(DATA);
    }
    uint32_t t = cycle_now();
    while (DATA_IN)                             // the listener has it, within 1 ms
        if (cycle_now() - t > US(1000)) { lost++; break; }
    let(BUSY);
    pause_for(US(100));
}

static uint32_t receive(uint32_t *last) {       // the talker holds CLK, this side holds DATA
    uint32_t b = 0, t;
    while (!CLK_IN) ;
    pull(BUSY);
    let(DATA);
    t = cycle_now();
    *last = 0;
    while (CLK_IN)
        if (!*last && cycle_now() - t > US(200)) {
            *last = 1;
            pull(DATA);
            pause_for(US(60));
            let(DATA);
        }
    for (uint32_t i = 0; i < 8; i++) {
        while (!CLK_IN) ;
        b |= DATA_IN << i;
        while (CLK_IN) ;
    }
    pull(DATA);
    let(BUSY);
    pause_for(US(20));
    return b;
}

static void attention(void) {
    pull(ATN | CLK);
    let(DATA);
    pause_for(US(1000));                        // every device answers by pulling DATA
    lost += DATA_IN;
}

void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    for (uint32_t i = 8; i < 11; i++)
        PINS_PIN(i) = PIN_FW(0) | PIN_OD;
    busy_init(0);
    HALT_BOUND_MS(5);
    pause_for(US(100));
    for (;;) {
        attention();
        send(0x28, 0);                          // LISTEN 8
        send(0x62, 0);                          // channel 2
        let(ATN);
        pause_for(US(20));
        for (uint32_t i = 0; i < 16; i++)
            send(data[i], i == 15);
        attention();
        send(0x3f, 0);                          // UNLISTEN
        let(ATN);
        pause_for(US(20));
        let(CLK);
        pause_for(US(300));

        attention();
        send(0x48, 0);                          // TALK 8
        send(0x62, 0);
        pull(DATA);                             // the turnaround: this side becomes the listener
        let(ATN);
        let(CLK);
        while (CLK_IN) ;                        // and the device the talker
        for (uint32_t i = 0, last = 0; !last; i++)
            differ += receive(&last) != data[i & 15] || (last != (i == 15));
        attention();
        send(0x5f, 0);                          // UNTALK
        let(ATN);
        let(CLK);
        rounds++;
        pause_for(US(300));
    }
}
