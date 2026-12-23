// The Dreamcast's Maple bus, the console's side: SDCKA uio[0], SDCKB uio[1],
// which take turns as clock and data, 2 Mbit/s. Each frame sets the vibration
// of a pack plugged into the first controller (four bytes of the payload); its
// acknowledge comes in through both lanes: lane 0 takes B at each fall of A,
// lane 1 takes A at each fall of B. uio[2] opens and closes both lanes.
#include "flex.h"
#define A   UIO(0)
#define B   UIO(1)
#define SEL UIO(2)
static const uint8_t data[16] = {DRAW_BYTES};
volatile uint32_t acks, wrong;

// A byte takes 60 instructions, 240 clocks. A line's data holds for 16 clocks
// or more after the other line's fall. Returns with both falls of the last pair done.
__attribute__((noinline)) static void send(const uint8_t *p, const uint8_t *end) {
    uint32_t w, c, d;
#define BIT(up, clk, at)                                                          \
    "slli %[d], %[w], " up "\n andi %[d], %[d], " at "\n ori %[d], %[d], 0x420\n"  \
    "ori %[c], %[d], " clk "\n sw %[c], 0(%[out])\n nop\n sw %[d], 0(%[out])\n"
    __asm__ volatile(
        "1: lbu %[w], 0(%[p])\n addi %[p], %[p], 1\n nop\n"
        BIT("2", "0x100", "0x200") BIT("2", "0x200", "0x100")       // bit 7 on B, bit 6 on A
        BIT("4", "0x100", "0x200") BIT("4", "0x200", "0x100")
        BIT("6", "0x100", "0x200") BIT("6", "0x200", "0x100")
        BIT("8", "0x100", "0x200") BIT("8", "0x200", "0x100")
        "bne %[p], %[end], 1b\n"
        : [p] "+r"(p), [w] "=&r"(w), [d] "=&r"(d), [c] "=&r"(c)
        : [end] "r"(end), [out] "r"(&PINS_OUT) : "memory");
}
static uint32_t t;
static void lines(uint32_t v) { until(t += 15); PINS_OUT = BUSY | SEL | v; }

static void receiver(uint32_t l) {
    LANE(l, L_CFG) = 0;
    LANE(l, L_HUNT) = 15u << 24;
    LANE(l, L_WIN) = 1u << 28 | 1u << 29 | 1u << 30;        // samples at the falls of its clock line
    LANE(l, L_CFG) = 1u | 1u << 6 | 1u << 10 | 3u << 11;
}

void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_OUT = A | B | SEL;
    PINS_PIN(10) = PIN_FW(0) | PIN_DIR;
    busy_init(0);
    PINS_LANEIN = 9u | 8u << 4 | 10u << 16 | 8u << 8 | 9u << 12 | 10u << 20;
    receiver(0);
    receiver(1);
    for (uint32_t k = 0;; k = (k + 4) & 15) {
        // two words follow; from port A's console to its first pack; set condition; the function: vibration
        uint8_t f[13] = {2, 0x00, 0x01, 0x0e, 0x00, 0x00, 0x01, 0x00, data[k], data[k + 1], data[k + 2], data[k + 3], 0};
        for (uint32_t i = 0; i < 12; i++)
            f[12] ^= f[i];
        pause_for(US(300));
        PINS_OUT = BUSY | A | B | SEL;
        PINS_PIN(8) = PINS_PIN(9) = PIN_FW(0) | PIN_DIR;
        t = cycle_now() + 60;
        lines(B);                                           // start: B falls four times while A is low
        for (uint32_t i = 0; i < 4; i++) {
            lines(0);
            lines(B);
        }
        lines(A | B);
        lines(A);
        send(f, f + 13);
        t = cycle_now() + 30;
        lines(A | B);                                       // end: a 1 on A, then A falls twice
        lines(A);
        lines(0);
        lines(A);
        lines(0);
        lines(A);
        lines(A | B);
        PINS_OUT = BUSY | A | B;                            // the lanes listen
        PINS_PIN(8) = PINS_PIN(9) = PIN_FW(0);
        pe_wait(EV_L1_RX, cycle_now() + US(1000));
        pause_for(US(30));
        PINS_OUT = BUSY | A | B | SEL;
        pause_for(30);
        uint32_t a = LANE(0, L_RXD) << 16, b = LANE(1, L_RXD) << 16;
        a |= (LANE(0, L_RXD) & 0x7f) << 9;                  // start 1, 20 bits, end 00
        b |= (LANE(1, L_RXD) & 0x3ff) << 6;                 // start 00001, 20 bits, end 1
        // the acknowledge: 00 01 00 07 06, its odd bits and its even bits
        if (a == (1u << 31 | 0x00011u << 11) && b == (1u << 27 | 0x01032u << 7 | 1u << 6)) acks++;
        else wrong++;
        PINS_OUT = A | B | SEL;
    }
}
