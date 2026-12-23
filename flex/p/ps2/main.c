// A PS/2 keyboard on uio[3] (clock) and uio[4] (data), open drain. It sends
// the payload as scan codes, gives way when the host holds the clock, and
// takes the host's commands, answering 0xfa.
#include "flex.h"
#define CLK UIO(3)
#define DAT UIO(4)
#define Q US(20)                        // a quarter of an 80 us bit (12.5 kHz; the bus allows 10 to 16.7)

static const uint8_t code[8] = {DRAW0, DRAW1, DRAW2, DRAW3, DRAW4, DRAW5, DRAW6, DRAW7};
volatile uint32_t commands[4], ncommands, sent, aborted;
static uint32_t t;

static uint32_t clk(void) { return UIO_IN(3); }
static uint32_t dat(void) { return UIO_IN(4); }

static uint32_t odd(uint32_t v) {
    v ^= v >> 4; v ^= v >> 2; v ^= v >> 1;
    return ~v & 1;
}

// One bit: the data line, then the clock low for two quarters. 0 if the host took the clock.
static uint32_t bit(uint32_t low) {
    PINS_OUT = BUSY | low;
    until(t += Q);
    if (!clk())
        return 0;
    PINS_OUT = BUSY | low | CLK;
    until(t += 2 * Q);
    PINS_OUT = BUSY | low;
    until(t += Q);
    return 1;
}

static uint32_t send(uint32_t v) {
    uint32_t w = v << 1 | odd(v) << 9 | 1u << 10;
    t = cycle_now() + 200;
    for (uint32_t i = 0; i < 11; i++, w >>= 1)
        if (!bit(w & 1 ? 0 : DAT)) {
            PINS_OUT = 0;
            aborted++;
            return 0;
        }
    PINS_OUT = 0;
    return 1;
}

static uint32_t receive(void) {         // the host holds data low (its start bit) and has let the clock go
    uint32_t v = 0;
    t = cycle_now() + 200;
    PINS_OUT = BUSY;
    for (uint32_t i = 0; i < 10; i++) { // the host changes data after a falling edge; it is read before the next
        until(t += Q);
        PINS_OUT = BUSY | CLK;
        until(t += 2 * Q);
        PINS_OUT = BUSY;
        until(t += Q);
        v |= dat() << i;                // eight bits, parity, stop
    }
    bit(DAT);                           // the acknowledge
    PINS_OUT = 0;
    return v & 0xff;
}

void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_PIN(11) = PINS_PIN(12) = PIN_FW(0) | PIN_OD;
    busy_init(0);
    for (uint32_t i = 0;;) {
        pause_for(US(120));
        if (!clk())
            continue;                   // the host inhibits
        if (!dat()) {
            uint32_t c = receive();
            commands[ncommands & 3] = c;
            pause_for(US(100));
            while (!send(0xfa))
                pause_for(US(200));
            ncommands++;                // the answer is out
            continue;
        }
        if (send(code[i])) {
            sent++;
            i = i == 7 ? 0 : i + 1;
        }
    }
}
