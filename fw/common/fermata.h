// Fermata's custom instructions and I/O registers, for C firmware.
#pragma once
#include <stdint.h>

#define FERMATA_IO(off) (*(volatile uint32_t *)(0xfffff800u + (off)))
#define GPIO_OUT FERMATA_IO(0x000)

static inline uint32_t cycle_now(void) {
    uint32_t c;
    __asm__ volatile("csrr %0, cycle" : "=r"(c));
    return c;
}

// Hold until (events & mask) != 0 or the cycle counter reaches deadline.
static inline uint32_t pe_wait(uint32_t mask, uint32_t deadline) {
    uint32_t r;
    __asm__ volatile(".insn r 0x0b, 0, 0, %0, %1, %2" : "=r"(r) : "r"(mask), "r"(deadline));
    return r;
}

// One to eight steps of a CRC; steps in {1, 2, 4, 8}, msb_first shifts left.
#define pe_crc(state, poly, steps, msb_first) ({                                   \
    uint32_t _r;                                                                \
    __asm__(".insn r 0x0b, 1, %3, %0, %1, %2" : "=r"(_r) : "r"(state), "r"(poly), \
            "i"(((msb_first) ? 16 : 0) | ((steps) == 8 ? 3 : (steps) == 4 ? 2 : (steps) == 2 ? 1 : 0))); \
    _r; })

// A safepoint poll: the hart may halt here if a halt is pending.
static inline void pe_safe(void) { __asm__ volatile(".insn r 0x0b, 2, 0, x0, x0, x0"); }

// Pins and ownership (docs/blocks/pins.md), I/O words 0x00-0x1f
#define PINS_OUT      FERMATA_IO(0x000)             // the calling hart's own OUT register
#define PINS_IN       FERMATA_IO(0x004)
#define PINS_OWN      FERMATA_IO(0x008)             // [2:0] lane 0 {en, hart}, [6:4] lane 1
#define PINS_LANEIN   FERMATA_IO(0x00c)
#define PINS_EVSTAT   FERMATA_IO(0x010)
#define PINS_EV(k)    FERMATA_IO(0x014 + 4 * (k))
#define PINS_PIN(p)   FERMATA_IO(0x040 + 4 * (p))   // p: 0-6 uo[0-6], 8-15 uio[0-7]
#define OWN_LANE0(h)  (4u | (h))
#define OWN_LANE1(h)  ((4u | (h)) << 4)

// Lanes (docs/blocks/lane.md): lane 0 at I/O words 0x20-0x3f, lane 1 at 0x40-0x5f
#define LANE(l, reg)  FERMATA_IO(0x080 + 0x80 * (l) + 4 * (reg))
enum { L_CFG = 0x00, L_RATE, L_HUNT, L_TAIL, L_TIMES, L_WIN, L_PULSE, L_CRCCFG, L_CRCA_POLY, L_CRCA_RES,
       L_CRCB, L_MATCH0, L_CARE0, L_MATCH1, L_CARE1, L_REPLY, L_ACT0 = 0x10, L_TXD = 0x18, L_TXGO, L_RXD,
       L_STAT, L_TSTAMP, L_UNIT, L_MBOX0, L_MBOX1 };

// Events for pe_wait: lane 0 [3:0], lane 1 [7:4] ({mailbox, ended, tx space, rx data}), pin slots [13:8]
#define EV_L0_RX  (1u << 0)
#define EV_L0_TX  (1u << 1)
#define EV_L0_END (1u << 2)
#define EV_L0_MB  (1u << 3)
#define EV_L1_RX  (1u << 4)
#define EV_L1_TX  (1u << 5)
#define EV_L1_END (1u << 6)
#define EV_PIN(k) (1u << (8 + (k)))

// MSAFE (CSR 0x7c0, docs/blocks/safepoint.md)
#define MSAFE_FW       1u
#define MSAFE_SAFESTEP 2u
#define MSAFE_FORCED   4u
#define MSAFE_BOUND(n) ((uint32_t)(n) << 16)
#define csr_write(csr, v) __asm__ volatile("csrw " #csr ", %0" :: "r"(v))
#define csr_read(csr) ({ uint32_t _v; __asm__ volatile("csrr %0, " #csr : "=r"(_v)); _v; })

// Hold until (events & mask) != 0, with no deadline (rs2 = x0).
static inline uint32_t pe_wait_ev(uint32_t mask) {
    uint32_t r;
    __asm__ volatile(".insn r 0x0b, 0, 0, %0, %1, x0" : "=r"(r) : "r"(mask));
    return r;
}
