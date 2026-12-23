// A Modbus RTU server (address 17) on an RS-485 port at 19200 baud, 8 data
// bits, even parity: receive on ui[4], send on uo[0], driver enable on uo[1].
// Hart 1 collects frames, which end with 3.5 characters of silence; hart 0
// answers functions 3 (read holding registers), 6 (write one) and 16 (write
// several), and refuses others. Registers 100 to 107 hold the payload.
#include "flex.h"
#define BIT  HZ(19200)
#define T35  (39 * BIT)                         // 3.5 characters of 11 bits, from the middle of the last stop bit
#define ME   17
#define FIRST 100u
#define COUNT 24u
static uint8_t reg[2 * COUNT] = {DRAW_BYTES};
static uint8_t in[64], out[64];
static volatile uint32_t ready;                 // a frame's length, until it is answered
volatile uint32_t bad;                          // frames with a wrong check or parity

static uint32_t crc(const uint8_t *p, uint32_t n) {
    uint32_t c = 0xffff;
    while (n--)
        c = pe_crc(c ^ *p++, 0xa001, 8, 0);
    return c;
}
static uint32_t odd(uint32_t v) { v ^= v >> 4; v ^= v >> 2; return (v ^ v >> 1) & 1; }

static void receive(void) {
    for (;;) {
        uint32_t n = 0, last = cycle_now(), ok = 1;
        for (;;) {
            uint32_t t, w = 0;
            while (UI_IN(4))
                if (n && cycle_now() - last > T35) goto end;
            t = cycle_now() + BIT / 2;
            for (uint32_t i = 0; i < 10; i++) {
                until(t += BIT);
                w |= UI_IN(4) << i;
            }
            ok &= w >> 9 & (odd(w & 0xff) ^ (w >> 8 & 1) ^ 1);
            if (n < sizeof in) in[n++] = w;
            last = cycle_now();
        }
end:
        if (n < 4 || !ok || crc(in, n)) bad++;
        else if (in[0] == ME) {
            ready = n;
            while (ready)
                ;
        }
    }
}

static void answer(const uint8_t *p, uint32_t n) {
    uint32_t c = crc(p, n), t = cycle_now() + 200;
    PINS_OUT = BUSY | UO(1) | UO(0);
    for (uint32_t i = 0; i < n + 2; i++) {
        uint32_t b = i < n ? p[i] : i == n ? c & 0xff : c >> 8, w = b << 1 | odd(b) << 9 | 1u << 10;
        for (uint32_t k = 0; k < 11; k++, w >>= 1) {
            until(t);
            PINS_OUT = BUSY | UO(1) | (w & 1);
            t += BIT;
        }
    }
    until(t);
    PINS_OUT = UO(0);
}

static uint32_t serve(void) {                   // the answer's length
    uint32_t f = in[1], a = (in[2] << 8 | in[3]) - FIRST, v = in[4] << 8 | in[5], n;
    out[0] = ME;
    out[1] = f;
    if (f == 3) {
        if (!v || v > COUNT || a > COUNT - v) goto address;
        out[2] = n = 2 * v;
        for (uint32_t i = 0; i < n; i++)
            out[3 + i] = reg[2 * a + i];
        return 3 + n;
    }
    if (f == 6) {
        if (a >= COUNT) goto address;
        v = 1;
        n = 4;
    } else if (f == 16) {
        if (!v || v > COUNT || a > COUNT - v) goto address;
        n = 7;
    } else {
        out[1] = f | 0x80;
        out[2] = 1;                             // illegal function
        return 3;
    }
    for (uint32_t i = 0; i < 2 * v; i++)
        reg[2 * a + i] = in[n + i];
    for (uint32_t i = 2; i < 6; i++)
        out[i] = in[i];
    return 6;
address:
    out[1] = f | 0x80;
    out[2] = 2;                                 // illegal address
    return 3;
}

void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart == 2) sleep_forever();
    if (hart == 1) receive();
    PINS_OUT = UO(0);
    PINS_PIN(0) = PINS_PIN(1) = PIN_FW(0);
    busy_init(0);
    HALT_BOUND_MS(40);
    for (;;) {
        while (!ready)
            ;
        uint32_t n = serve();
        ready = 0;
        answer(out, n);
    }
}
