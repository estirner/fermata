// The second protocol gallery: four more protocols the chip was not designed
// for, one per hart, each judged by sigrok's own decoder (sim/test_gallery2.py).
//   hart 0  DALI forward frames (IEC 62386: Manchester at 1200 bit/s, a start
//           bit, 16 bits MSB first, idle high) on lane 0, uo[2]
//   hart 1  DMX512 (250 kbit/s, a break, a mark after break, a start code
//           and 512 slots of 8N2, the first 16 set) on lane 1, uo[3]
//   hart 2  an IR remote's NEC frame (9 ms leader, 4.5 ms space, address,
//           command and their complements, pulse distance), the demodulated
//           signal on uo[4], timed by pe.wait deadlines
//   hart 3  a 1-Wire master on uio[6], open drain: reset, presence, READ ROM,
//           64 bits back, the ROM's CRC-8 checked with pe.crc
#include "fermata.h"

#define US(x) ((uint32_t)(x) * 60u)             // clocks at 60 MHz

// ---------------------------------------------------------------- DALI
static uint32_t dali_frames;

static void dali_send(uint32_t addr, uint32_t data) {
    uint32_t f = 1u << 16 | addr << 8 | data;   // the start bit, then 16 bits
    pe_wait_ev(EV_L0_TX);
    LANE(0, L_TXD) = 15u << 16 | (f >> 1 & 0xffff);   // start bit and 15 bits (MSB first)
    LANE(0, L_TXD) = 0u << 16 | (f & 1);              // the last bit
    LANE(0, L_TXGO) = 0;
    while (LANE(0, L_STAT) >> 11 & 1)
        pe_wait(0, cycle_now() + US(100));
    dali_frames++;
}

static void dali_main(void) {
    PINS_PIN(2) = 1u | 1u << 7;                 // uo[2]: lane 0 tx_a, owner hart 0
    LANE(0, L_CFG) = 3u | 1u << 6 | 1u << 8;    // Manchester, MSB first, idle high
    LANE(0, L_RATE) = (1u << 24) / 25000 + 1;   // a half bit is 25,000 clocks (416.7 us)
    static const uint8_t level[4] = {0x80, 0xfe, 0x00, 0x40};
    pe_wait(0, cycle_now() + US(2000));         // the bus idles before the first frame
    for (uint32_t i = 0;; i = (i + 1) & 3) {
        dali_send(0xfe, level[i]);              // broadcast, direct arc power
        pe_wait(0, cycle_now() + US(10000));    // the forward frames 10 ms apart
    }
}

// ---------------------------------------------------------------- DMX512
static uint8_t dmx_level[16];
static uint32_t dmx_packets;

static void dmx_slot(uint32_t v) {
    pe_wait_ev(EV_L1_TX);
    // start 0, 8 bits LSB first, two stop bits, and one bit of mark between slots
    LANE(1, L_TXD) = 11u << 16 | 7u << 9 | (v & 0xff) << 1;
}

static void dmx_main(void) {
    PINS_PIN(3) = 3u | (4u | 1u) << 5;          // uo[3]: lane 1 tx_a, owner hart 1
    LANE(1, L_CFG) = 1u | 1u << 8;              // NRZ, idle high (mark)
    LANE(1, L_RATE) = (1u << 24) / 240 + 1;     // 250 kbit/s: 240 clocks a bit
    for (uint32_t i = 0; i < 16; i++)
        dmx_level[i] = 16 * i + 15;
    for (;;) {
        LANE(1, L_TXGO) = 1u << 19;             // nothing left over
        LANE(1, L_TXD) = 11u << 16;             // the break: 24 bits low (96 us) ...
        LANE(1, L_TXD) = 11u << 16;
        LANE(1, L_TXGO) = 0;
        pe_wait_ev(EV_L1_TX);
        LANE(1, L_TXD) = 2u << 16 | 7u;         // ... the mark after break: 3 bits high (12 us)
        dmx_slot(0);                            // the start code
        for (uint32_t i = 0; i < 512; i++)      // a full universe: 16 levels, the rest 0
            dmx_slot(i < 16 ? dmx_level[i] : 0);
        while (LANE(1, L_STAT) >> 11 & 1)
            pe_wait(0, cycle_now() + US(20));
        dmx_packets++;
        for (uint32_t i = 0; i < 16; i++)
            dmx_level[i] += 1;
        pe_wait(0, cycle_now() + US(200));
    }
}

// ---------------------------------------------------------------- IR, NEC
#define IR (1u << 4)
#define UNIT 33750u                             // 562.5 us

static uint32_t ir_frames;

static void ir_main(void) {
    PINS_PIN(4) = (4u | 2u) << 5;               // uo[4]: firmware, owner hart 2
    PINS_OUT = IR;                              // idle high (a receiver's output: low = carrier)
    uint32_t t = cycle_now() + US(1000);
    for (;;) {
        const uint32_t frame = 0x00u | 0xffu << 8 | 0x45u << 16 | 0xbau << 24;   // address 0, command 0x45
        pe_wait(0, t);
        PINS_OUT = 0;                           // the leader: 9 ms of carrier ...
        t += 16 * UNIT;
        pe_wait(0, t);
        PINS_OUT = IR;                          // ... 4.5 ms of space
        t += 8 * UNIT;
        for (uint32_t i = 0; i < 32; i++) {
            pe_wait(0, t);
            PINS_OUT = 0;                       // a burst ...
            t += UNIT;
            pe_wait(0, t);
            PINS_OUT = IR;                      // ... and a space of 1 or 3 units
            t += frame >> i & 1 ? 3 * UNIT : UNIT;
        }
        pe_wait(0, t);
        PINS_OUT = 0;                           // the final burst
        t += UNIT;
        pe_wait(0, t);
        PINS_OUT = IR;
        ir_frames++;
        t += US(40000);
    }
}

// ---------------------------------------------------------------- 1-Wire
#define OW (1u << 14)                           // uio[6] in OUT and IN: 1 in OUT pulls the bus low

volatile uint32_t ow_rom_lo, ow_rom_hi, ow_reads, ow_crc_ok, ow_present;   // read by the test

static uint32_t ow_in(void) {
    return PINS_IN >> 14 & 1;
}

static uint32_t ow_reset(void) {
    PINS_OUT = OW;
    pe_wait(0, cycle_now() + US(480));
    PINS_OUT = 0;
    pe_wait(0, cycle_now() + US(70));
    uint32_t presence = !ow_in();
    pe_wait(0, cycle_now() + US(430));          // 500 us released in all (at least 480)
    return presence;
}

static void ow_write(uint32_t v) {
    for (uint32_t i = 0; i < 8; i++, v >>= 1) {
        uint32_t t = cycle_now();
        PINS_OUT = OW;
        pe_wait(0, t + (v & 1 ? US(6) : US(60)));
        PINS_OUT = 0;
        pe_wait(0, t + US(70));
    }
}

static uint32_t ow_read(void) {
    uint32_t v = 0;
    for (uint32_t i = 0; i < 8; i++) {
        uint32_t t = cycle_now();
        PINS_OUT = OW;
        pe_wait(0, t + US(6));
        PINS_OUT = 0;
        pe_wait(0, t + US(15));
        v |= ow_in() << i;
        pe_wait(0, t + US(70));
    }
    return v;
}

static void ow_main(void) {
    PINS_PIN(14) = 1u << 3 | (4u | 3u) << 5;    // uio[6]: firmware, open drain, owner hart 3
    for (;;) {
        pe_wait(0, cycle_now() + US(1000));
        ow_present = ow_reset();
        if (!ow_present)
            continue;
        ow_write(0x33);                         // READ ROM
        uint32_t crc = 0, lo = 0, hi = 0;
        for (uint32_t i = 0; i < 8; i++) {
            uint32_t b = ow_read();
            if (i < 4)
                lo |= b << 8 * i;
            else
                hi |= b << 8 * (i - 4);
            if (i < 7)
                crc = pe_crc(crc ^ b, 0x8cu, 8, 0);   // Dallas CRC-8, reflected
            else
                ow_crc_ok += crc == b;
        }
        ow_rom_lo = lo;
        ow_rom_hi = hi;
        ow_reads++;
    }
}

void hart_main(uint32_t hart) {
    if (hart == 0) {
        PINS_OWN = OWN_LANE0(0) | OWN_LANE1(1);
        dali_main();
    }
    if (hart == 1)
        dmx_main();
    if (hart == 2)
        ir_main();
    ow_main();
}
