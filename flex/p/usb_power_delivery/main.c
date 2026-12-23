// A USB-C charger's side of USB Power Delivery: the CC wire on uio[0], which
// both ends drive in turn, 300 kbit/s in biphase mark code (BMC), symbols of
// five bits for four, a CRC-32. It offers three voltages, accepts what the
// device asks for, switches (uo[0] and uo[1] choose the voltage) and says when
// the supply is ready. Then it sends the payload in vendor messages. Every
// message must be confirmed within a millisecond, or it is sent again. A
// polite halt waits until the exchange in progress is over.
#include "flex.h"
#define CC UIO(0)
#define HALF HZ(600000)
#define EDGE EV_PIN(0)
enum { GOODCRC = 1, ACCEPT = 3, REJECT = 4, PS_RDY = 6, SOURCE_CAP = 1, REQUEST = 2, VDM = 15 };
static const uint8_t to5[16] = {0x1e, 0x09, 0x14, 0x15, 0x0a, 0x0b, 0x0e, 0x0f, 0x12, 0x13, 0x16, 0x17, 0x1a, 0x1b, 0x1c, 0x1d};
#define SOP (0x18u | 0x18u << 5 | 0x18u << 10 | 0x11u << 15)
#define EOP 0x0du
static const uint32_t offer[3] = {1u << 27 | 100 << 10 | 300, 180 << 10 | 300, 300 << 10 | 200};      // 5 V 3 A, 9 V 3 A, 15 V 2 A
static const uint32_t vendor[5] = {0x1209u << 16 | 0x0001, DRAW0 | DRAW1 << 8 | DRAW2 << 16 | DRAW3 << 24,
                                   DRAW4 | DRAW5 << 8 | DRAW6 << 16 | DRAW7 << 24, DRAW8 | DRAW9 << 8 | DRAW10 << 16 | DRAW11 << 24,
                                   DRAW12 | DRAW13 << 8 | DRAW14 << 16 | DRAW15 << 24};
volatile uint32_t sent, resent, lost, chosen;
static uint32_t rest;                           // the voltage pins
static uint32_t t, level, id;
static uint8_t in[2 + 7 * 4 + 4];               // the last message: header, objects, CRC

static void flip(void) { until(t); PINS_OUT = BUSY | rest | (level ^= CC); }
static void bits(uint32_t v, uint32_t n) {      // lowest first: a change at every bit's start, one more in the middle of a 1
    for (; n--; v >>= 1) {
        flip();
        t += HALF;
        if (v & 1) flip();
        t += HALF;
    }
}
static uint16_t symbols[2 + 7 * 4 + 4];         // two symbols for each byte
static uint32_t crc, count;
static void bytes(uint32_t v, uint32_t n) {
    for (; n--; v >>= 8) {
        crc = pe_crc(crc ^ (v & 255), 0xedb88320, 8, 0);
        symbols[count++] = to5[v & 15] | to5[v >> 4 & 15] << 5;
    }
}
static void transmit(uint32_t type, uint32_t number, const uint32_t *obj, uint32_t n) {
    crc = ~0u;
    count = 0;
    bytes(type | 1u << 5 | 1u << 6 | 1u << 8 | number << 9 | n << 12, 2);       // revision 2.0; a source, a host
    for (uint32_t i = 0; i < n; i++) bytes(obj[i], 4);
    bytes(~crc, 4);
    level = 0;
    PINS_OUT = BUSY | rest;
    PINS_PIN(8) = PIN_FW(0) | PIN_DIR;
    t = cycle_now() + 60;
    for (uint32_t i = 0; i < 2; i++) bits(0xaaaaaaaa, 32);          // the preamble: 0, 1, 0, 1 ...
    bits(SOP, 20);
    for (uint32_t i = 0; i < count; i++) bits(symbols[i], 10);
    bits(EOP, 5);
    flip();                                     // the last bit's end; the line then goes low and is let go
    t += 2 * HALF;
    if (level) flip();
    until(t + US(2));
    PINS_PIN(8) = PIN_FW(0);
}

static inline uint32_t bit(uint32_t *before, uint32_t end) {        // the next bit, 2 when nothing comes
    for (uint32_t halves = 0;;) {
        if (!(pe_wait(EDGE, end) & EDGE)) return 2;
        uint32_t now = cycle_now(), d = now - *before;
        PINS_EVSTAT = EDGE >> 8;
        *before = now;
        if (d > HALF + HALF / 2) return 0;
        if (++halves == 2) return 1;
    }
}
static uint32_t receive(uint32_t wait) {        // bytes of a good message in `in`, 0 for none
    static const uint8_t to4[32] = {[0x1e] = 16, [0x09] = 17, [0x14] = 18, [0x15] = 19, [0x0a] = 20, [0x0b] = 21, [0x0e] = 22, [0x0f] = 23,
                                    [0x12] = 24, [0x13] = 25, [0x16] = 26, [0x17] = 27, [0x1a] = 28, [0x1b] = 29, [0x1c] = 30, [0x1d] = 31};
    static uint8_t raw[2 * sizeof in + 1];
    uint32_t end = cycle_now() + wait, before = cycle_now() - 4 * HALF, r = 0, n = 0, c = ~0u;
    PINS_EVSTAT = EDGE >> 8;
    do {
        uint32_t b = bit(&before, end);
        if (b > 1) return 0;
        r = r >> 1 | b << 19;
    } while (r != SOP);
    end += US(2000);
    for (;;) {                                  // half a bit is 25 instructions: the symbols wait for later
        r = 0;
        for (uint32_t i = 0; i < 5; i++) {
            uint32_t b = bit(&before, end);
            if (b > 1) return 0;
            r |= b << i;
        }
        if (r == EOP) break;
        if (n == sizeof raw - 1) return 0;
        raw[n++] = r;
    }
    for (uint32_t i = 0; i < n; i++) {
        r = to4[raw[i]];
        if (!r) return 0;
        in[i >> 1] = i & 1 ? in[i >> 1] | r << 4 : r & 15;
    }
    n >>= 1;
    for (uint32_t i = 0; i < n; i++) c = pe_crc(c ^ in[i], 0xedb88320, 8, 0);
    pause_for(US(30));                          // the gap between two messages
    return c == 0xdebb20e3 ? n : 0;             // what is left of a good CRC-32
}
static uint32_t send(uint32_t type, const uint32_t *obj, uint32_t n) {          // until it is confirmed, four times at most
    for (uint32_t tries = 0; tries < 4; tries++) {
        transmit(type, id, obj, n);
        uint32_t k = receive(US(1000));
        if (k == 6 && (in[0] & 15) == GOODCRC && !(in[1] >> 4) && (in[1] >> 1 & 7) == id) {
            id = (id + 1) & 7;
            sent++;
            return 1;
        }
        resent++;
    }
    lost++;
    return 0;
}
static uint32_t negotiate(void) {
    if (!send(SOURCE_CAP, offer, 3) || receive(US(27000)) != 10) return 0;
    if ((in[0] & 15) != REQUEST || in[1] >> 4 != 1) return 0;
    uint32_t pos = in[5] >> 4 & 7;
    transmit(GOODCRC, in[1] >> 1 & 7, 0, 0);
    pause_for(US(50));
    if (pos < 1 || pos > 3) return send(REJECT, 0, 0) & 0;
    if (!send(ACCEPT, 0, 0)) return 0;
    pause_for(US(28000));                       // the device lowers its load: 25 to 35 ms
    rest = pos;
    PINS_OUT = BUSY | rest;                     // the new voltage
    chosen = pos;
    pause_for(US(500));
    return send(PS_RDY, 0, 0);
}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_PIN(0) = PINS_PIN(1) = PINS_PIN(8) = PIN_FW(0);
    PINS_EV(0) = 8 | 3u << 4;                   // any change of CC
    busy_init(0);
    HALT_BOUND_MS(65);
    pause_for(US(500));
    PINS_OUT = BUSY;
    while (!negotiate())
        pause_for(US(5000));
    for (;;) {
        PINS_OUT = rest;
        pause_for(US(1000));
        PINS_OUT = BUSY | rest;
        send(VDM, vendor, 5);
    }
}
