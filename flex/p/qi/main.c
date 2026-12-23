// A phone on a wireless charger: the messages a Qi power receiver sends by
// switching its coil's load, uo[0], at 2 kbit/s. Every bit begins with a
// change of level and a 1 has another in its middle; a byte is a start bit,
// eight bits lowest first, odd parity and a stop bit. ui[4] says that the
// charger's field is there. Identifies itself, then reports until it is full.
#include "flex.h"
#define HALF US(250)
static const uint8_t data[16] = {DRAW_BYTES};
static uint32_t t, level;

static void bit(uint32_t v) {
    PINS_OUT = BUSY | (level ^= 1);
    until(t += HALF);
    if (v) PINS_OUT = BUSY | (level ^= 1);
    until(t += HALF);
}
static void byte(uint32_t v) {
    uint32_t p = 1;
    bit(0);
    for (uint32_t i = 0; i < 8; i++, v >>= 1) {
        p ^= v & 1;
        bit(v & 1);
    }
    bit(p);
    bit(1);
}
static void packet(uint32_t ones, uint32_t header, const uint8_t *p, uint32_t n) {
    uint32_t check = header;
    t = cycle_now() + 40;
    until(t);
    while (ones--) bit(1);
    byte(header);
    while (n--) {
        check ^= *p;
        byte(*p++);
    }
    byte(check);
    PINS_OUT = BUSY | (level ^= 1);             // the last bit's end
    until(t += HALF);
    PINS_OUT = level;
    pause_for(US(8000));                        // at least 7 ms of silence, and no more than 21 ms
}
void hart_main(uint32_t hart) {
    static const uint8_t configuration[5] = {10, 0, 0, 0x20, 0};    // 5 W; power averaged over 16 ms, no offset
    static const uint8_t full[1] = {1};
    static uint8_t who[7] = {0x10, DRAW1, DRAW2, DRAW3 & 0x7f, DRAW4, DRAW5, DRAW6};
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_PIN(0) = PIN_FW(0);
    busy_init(0);
    HALT_BOUND_MS(65);
    for (;;) {
        while (!UI_IN(4))
            ;
        pause_for(US(30000));                   // it wakes: 19 to 64 ms
        packet(25, 0x01, data, 1);              // signal strength
        packet(11, 0x71, who, 7);               // identification: version 1.0, manufacturer, device
        packet(11, 0x51, configuration, 5);
        packet(11, 0x03, data + 7, 1);          // control error
        packet(11, 0x04, data + 8, 1);          // received power
        packet(11, 0x68, data + 9, 6);          // the maker's own
        packet(11, 0x05, data + 15, 1);         // charge status
        packet(11, 0x02, full, 1);              // end of power transfer: charge complete
        while (UI_IN(4))
            ;
    }
}
