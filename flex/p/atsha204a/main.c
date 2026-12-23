// An ATSHA204A, an authentication chip, at I2C address 0x64. Hart 0 keeps the
// bus; hart 1 works out the answers, and until one is ready the chip does not
// answer to its address, as the real one. It has a serial number, a secret key
// in slot 0 that no command gives away, and the payload with its complement in
// slot 1. The MAC command hashes the key with the host's challenge (SHA-256).
#include "flex.h"
static const uint8_t data[16] = {DRAW_BYTES};
static const uint8_t config[32] = {0x01, 0x23, 0x5a, 0xc3, 0x00, 0x09, 0x04, 0x00, 0x0f, 0x99, 0x81, 0xe4, 0xee, 0x00, 0x01, 0x00,
                                   0xc8, 0x00, 0x55, 0x00, 0x8f, 0x80, 0x80, 0xa1, 0x82, 0xe0, 0xa3, 0x60, 0x94, 0x40, 0xa0, 0x85};
enum { SLEEPS, READY, WORKS };
static volatile uint32_t state;                 // WORKS: hart 1 is at it
static uint8_t in[80], out[36];                 // the command from its count on; the answer
static uint32_t got, to, seen;
#include "i2c_dev.h"
static uint32_t i2c_select(uint32_t a) {
    seen = 1;
    got = 0;
    to = 0xff;
    return a >> 1 == 0x64 && state == READY;
}
static uint32_t i2c_put(uint32_t n, uint32_t v) {
    if (!n) to = v;
    else if (n <= sizeof in) in[got++] = v;
    return 1;
}
static uint32_t i2c_get(uint32_t n) { return n < sizeof out ? out[n] : 0xff; }
static void i2c_done(void) {
    if (!seen && state == SLEEPS) { in[0] = 0; state = WORKS; }    // SDA low and no clock: the host wakes it
    else if (seen && to == 3) state = WORKS;
    else if (seen && to == 1) state = SLEEPS;
    seen = 0;
    to = 0xff;
}

static uint32_t crc16(const uint8_t *p, uint32_t n) {
    uint32_t c = 0, r = 0;
    while (n--) c = pe_crc(c ^ *p++, 0xa001, 8, 0);
    for (uint32_t i = 0; i < 16; i++) r = r << 1 | (c >> i & 1);
    return r;
}
static void answer(uint32_t n) {                // n bytes stand in out[1]
    out[0] = n + 3;
    uint32_t c = crc16(out, n + 1);
    out[n + 1] = c;
    out[n + 2] = c >> 8;
}

static const uint32_t K[64] = {
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be,
    0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa,
    0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967, 0x27b70a85,
    0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3,
    0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070, 0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f,
    0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2};
static uint32_t H[8], W[16];
static uint32_t ror(uint32_t x, uint32_t n) { return x >> n | x << (32 - n); }
static void block(void) {
    uint32_t s[8];
    for (uint32_t i = 0; i < 8; i++) s[i] = H[i];
    for (uint32_t i = 0; i < 64; i++) {
        uint32_t w = W[i & 15];
        if (i >= 16) {
            uint32_t a = W[(i + 1) & 15], b = W[(i + 14) & 15];
            w = W[i & 15] += W[(i + 9) & 15] + (ror(a, 7) ^ ror(a, 18) ^ a >> 3) + (ror(b, 17) ^ ror(b, 19) ^ b >> 10);
        }
        uint32_t e = s[4], a = s[0];
        uint32_t t = s[7] + (ror(e, 6) ^ ror(e, 11) ^ ror(e, 25)) + (s[6] ^ (e & (s[5] ^ s[6]))) + K[i] + w;
        uint32_t u = (ror(a, 2) ^ ror(a, 13) ^ ror(a, 22)) + ((a & s[1]) | (s[2] & (a | s[1])));
        for (uint32_t k = 7; k; k--) s[k] = s[k - 1];
        s[4] += t;
        s[0] = t + u;
    }
    for (uint32_t i = 0; i < 8; i++) H[i] += s[i];
}
static uint32_t len;
static void feed(uint32_t v) {
    uint32_t k = len >> 2 & 15;
    W[k] = W[k] << 8 | (v & 0xff);
    if (!(++len & 63)) block();
}
static void mac(void) {                         // key, challenge, the command, and who is asked
    static const uint32_t start[8] = {0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19};
    for (uint32_t i = 0; i < 8; i++) H[i] = start[i];
    len = 0;
    for (uint32_t i = 0; i < 32; i++) feed(0xa5 ^ i * 9);
    for (uint32_t i = 0; i < 32; i++) feed(in[5 + i]);
    for (uint32_t i = 0; i < 4; i++) feed(in[1 + i]);
    for (uint32_t i = 0; i < 11; i++) feed(0);
    feed(config[12]);
    for (uint32_t i = 0; i < 4; i++) feed(0);
    feed(config[0]);
    feed(config[1]);
    feed(0);
    feed(0);
    uint32_t bits = len << 3;
    for (feed(0x80); (len & 63) != 60;) feed(0);
    for (int i = 24; i >= 0; i -= 8) feed(bits >> i);
    for (uint32_t i = 0; i < 32; i++) out[1 + i] = H[i >> 2] >> (24 - (i & 3) * 8);
}
static void work(void) {
    uint32_t n = in[0], err = 0, block_ = in[3];
    if (!n) {                                   // awake
        pause_for(US(1000));
        out[1] = 0x11;
        return answer(1);
    }
    uint32_t c = n >= 7 && n <= sizeof in ? crc16(in, n - 2) : 1u << 16;
    if ((in[n - 2] | in[n - 1] << 8) != c) err = 0xff;
    else if (in[1] == 0x02 && n == 7 && (in[2] == 0x80 && !block_ || in[2] == 0x82 && block_ == 8)) {
        for (uint32_t i = 0; i < 32; i++) out[1 + i] = in[2] == 0x80 ? config[i] : data[i & 15] ^ (i > 15 ? 0xff : 0);
        return answer(32);
    } else if (in[1] == 0x08 && n == 39 && !in[2] && !block_) {
        mac();
        return answer(32);
    } else err = in[1] == 0x02 || in[1] == 0x08 ? 0x0f : 0x03;     // not allowed; not a command it knows
    out[1] = err;
    answer(1);
}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart == 2) sleep_forever();
    if (hart == 1)
        for (;;) {
            while (state != WORKS)
                pause_for(US(5));
            work();
            state = READY;
        }
    busy_init(0);
    HALT_BOUND_MS(10);
    i2c_device(0);
}
