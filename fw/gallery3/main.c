// The clocked gallery: protocols with a clock line, on the lanes.
//   hart 0, lane 0  a SPI flash chip: a GigaDevice GD25Q512 (64 KB, 16 sectors
//           of 4 KB) that flashrom reads, erases, writes and verifies
//           (sim/test_gallery3.py). SCK ui[4], MOSI ui[5], CS ui[6], MISO uo[2].
//           The lane answers the JEDEC ID and the status register by itself;
//           while the hart is halted it answers the status with "busy", which
//           is what a flash host waits on.
//   hart 1, lane 1  a SPI master at 15 MHz: reads a flash chip and programs
//           what it read back into it, inverted; then the same lane plays a
//           stereo tone over I2S. SCK uio[5], CS uio[6], MOSI/SD uo[3],
//           MISO ui[7], WS uo[4].
#include "fermata.h"

#define LANE_IN (5u | 4u << 4 | 6u << 16 | 7u << 8 | 13u << 12 | 14u << 20)   // lane 0: ui5, ui4, ui6; lane 1: ui7, uio5, uio6
#define W_DUPLEX (1u << 28)
#define W_CLKIN  (1u << 29)
#define W_CLKPOL (1u << 30)
#define W_CLKOUT (1u << 31)
#define TXGO_ARM (1u << 17)
#define TXGO_DISARM_FLUSH (3u << 18)
#define ENTRY(run, rrun, park, rpark, pat, quiet, trig) \
    ((run) | (rrun) << 2 | (park) << 3 | (rpark) << 5 | (pat) << 6 | (quiet) << 9 | (trig) << 10)

// ---------------------------------------------------------------- the flash chip
// 64 KB do not fit in 2 KB of RAM. The factory content is a formula, erased
// sectors are a bit each, and one programmed page is kept: enough for a host
// that changes one page.
#define WIP 1u
#define WEL 2u
#define NO_PAGE 0xffffffffu
static uint8_t page[256] __attribute__((aligned(4)));
static uint32_t page_no = NO_PAGE, erased;
static volatile uint32_t status;
static uint32_t fl_reads, fl_programs, fl_erases, fl_lost;

static void set_status(uint32_t s) {
    status = s;
    uint32_t busy = s | WIP;                                      // the parked answer
    LANE(0, L_REPLY) = (busy << 8 | busy) << 16 | s << 8 | s;
}

// The ID waits, armed, for the next 0x9f
static void arm_id(void) {
    LANE(0, L_TXGO) = TXGO_DISARM_FLUSH;
    LANE(0, L_TXD) = 15u << 16 | 0xc840;
    LANE(0, L_TXD) = 7u << 16 | 0x10;
    LANE(0, L_TXGO) = TXGO_ARM;
}

#define RELEASED (PINS_IN >> 6 & 1)                               // chip select is high

// The next byte of this command; 0 once chip select has risen and none is left
static uint32_t next_byte(uint32_t *b) {
    for (;;) {
        uint32_t over = RELEASED, e = LANE(0, L_RXD);
        if (e >> 31) {
            *b = e & 0xff;
            return 1;
        }
        if (over)
            return 0;
    }
}

static uint32_t address(void) {
    uint32_t b, a = 0;
    for (uint32_t i = 0; i < 3 && next_byte(&b); i++)
        a = a << 8 | b;
    return a;
}

// 0x03 READ: the first data bit is due one SCK period after the address's last
// bit, so everything the address's low byte does not decide is ready before it
static void __attribute__((noinline)) flash_read(void) {
    uint32_t b, e, hi;
    LANE(0, L_TXGO) = TXGO_DISARM_FLUSH;                          // the ID waits for the next select
    if (!next_byte(&b))                                           // A23-16: this chip has 64 KB
        return;
    PINS_EVSTAT = 1;                                              // slot 0: chip select rises from here on
    if (!next_byte(&hi))
        return;
    if (hi == page_no) {
        uint32_t n = 7u << 16;
        const uint8_t *q = page;
        __asm__ volatile("" : "+r"(n), "+r"(q));                  // both in registers before the wait
        pe_wait_ev(EV_L0_RX);
        e = LANE(0, L_RXD);
        LANE(0, L_TXD) = n | q[e & 0xff];
    } else {
        uint32_t blank = erased >> (hi >> 4) & 1, mask = blank ? 0 : 0xff, x = 7u << 16 | (blank ? 0xff : hi);
        __asm__ volatile("" : "+r"(mask), "+r"(x));
        pe_wait_ev(EV_L0_RX);
        e = LANE(0, L_RXD);
        LANE(0, L_TXD) = (e & mask) ^ x;
    }
    LANE(0, L_TXGO) = 0;
    uint32_t a = hi << 8 | (e & 0xff);
    for (;;) {                                                    // until chip select rises
        a = (a + 1) & 0xffff;
        uint32_t p = a >> 8, d;
        d = p == page_no ? page[a & 0xff] : erased >> (p >> 4) & 1 ? 0xff : (p ^ a) & 0xff;
        while (!(LANE(0, L_TXD) & 15))
            if (pe_wait_ev(EV_L0_TX | EV_PIN(0)) & EV_PIN(0))
                goto done;
        if (PINS_EVSTAT & 1)
            break;
        LANE(0, L_TXD) = 7u << 16 | d;
    }
done:
    fl_reads++;
}

static void busy_until(uint32_t t) {
    pe_wait(0, t);
    set_status(0);
}

static void flash_program(void) {
    set_status(WEL | WIP);                                        // before the host lets go and asks
    uint32_t a = address(), b, got = 0, p = a >> 8 & 0xff;
    if (page_no != p) {
        if (page_no != NO_PAGE)
            fl_lost++;                                            // a second page: no room for it
        uint32_t blank = erased >> (p >> 4) & 1, w = 0x03020100, x = p * 0x01010101;
        for (uint32_t i = 0; i < 64; i++, w += 0x04040404)        // what the page holds now; the FIFO keeps 8 bytes meanwhile
            ((uint32_t *)page)[i] = blank ? 0xffffffff : w ^ x;
    }
    page_no = p;
    while (next_byte(&b)) {
        page[(a + got) & 0xff] &= b;                              // programming only clears bits
        got++;
    }
    fl_programs++;
    busy_until(cycle_now() + 24000);                              // 0.4 ms, a page program
}

static void flash_erase(void) {
    set_status(WEL | WIP);
    uint32_t s = address() >> 12 & 15;
    erased |= 1u << s;
    if (page_no >> 4 == s)
        page_no = NO_PAGE;
    fl_erases++;
    busy_until(cycle_now() + 120000);                             // 2 ms, a sector erase
}

static void flash_main(void) {
    PINS_LANEIN = LANE_IN;
    PINS_PIN(2) = 1u | 1u << 7;                                   // uo[2]: lane 0 tx_a, owner hart 0
    PINS_EV(0) = 6u | 1u << 4;                                    // slot 0: CS rises
    LANE(0, L_CFG) = 0;
    LANE(0, L_HUNT) = 7u << 24;                                   // bytes
    LANE(0, L_TIMES) = 0;
    LANE(0, L_TAIL) = 0;
    LANE(0, L_WIN) = W_CLKIN;                                     // modes 0 and 3; half duplex
    LANE(0, L_CARE0) = 0xff | 4u << 24;                           // the type is the command's low nibble
    LANE(0, L_MATCH0) = 0x04;                                     // 0x20, sector erase, first bit first: a trigger
    LANE(0, L_MATCH1) = 0xf9;                                     // 0x9f releases the armed ID
    LANE(0, L_CARE1) = 0xff;
    for (uint32_t i = 0; i < 8; i++)
        LANE(0, L_ACT0 + i) = 0;
    LANE(0, L_ACT0 + 0) = ENTRY(0, 0, 0, 0, 1, 0, 1);             // type 0: 0x20 pulses the trigger
    LANE(0, L_ACT0 + 5) = ENTRY(1, 0, 1, 1, 0, 1, 0);             // type 10: 0x05, status; parked: busy. The hart never sees it
    LANE(0, L_ACT0 + 7) = ENTRY(1, 0, 0, 0, 0, 0, 0) << 16;       // type 15: 0x9f
    set_status(0);
    arm_id();
    LANE(0, L_CFG) = 1u | 1u << 6 | 1u << 10 | 3u << 11;          // NRZ, MSB first, RXEN, chip-select units
    for (;;) {
        uint32_t c, wel = status & WEL;
        pe_wait_ev(EV_L0_RX);
        c = LANE(0, L_RXD) & 0xff;
        if (c == 0x03)
            flash_read();
        else if (c == 0x06)
            set_status(WEL);
        else if (c == 0x04)
            set_status(0);
        else if (c == 0x02 && wel)
            flash_program();
        else if (c == 0x20 && wel)
            flash_erase();
        else                                                      // 0x9f, or a command this chip does not have
            while (next_byte(&c))
                ;
        if (!(LANE(0, L_TXGO) & 2))                               // the ID was read, or a read took its place
            arm_id();
    }
}

// ---------------------------------------------------------------- the master
#define M_CS (1u << 14)
#define M_WS (1u << 4)
static uint16_t m_buf[36];
static uint32_t m_runs;

// n halfwords out of m_buf and into it, at one word every 64 clocks
static void spi_xfer(uint32_t n) {
    uint16_t *in = m_buf, *out = m_buf, *end = m_buf + n;
    PINS_OUT = 0;                                                 // CS low
    LANE(1, L_TXD) = 15u << 16 | *out++;
    if (out != end)
        LANE(1, L_TXD) = 15u << 16 | *out++;
    LANE(1, L_TXGO) = 0;
    while (in != end) {
        pe_wait_ev(EV_L1_RX);
        uint32_t w = LANE(1, L_RXD);
        if (out != end)
            LANE(1, L_TXD) = 15u << 16 | *out++;
        *in++ = w;
    }
    PINS_OUT = M_CS;
    pe_wait(0, cycle_now() + 60);
}

static void spi_cmd8(uint32_t c) {
    PINS_OUT = 0;
    LANE(1, L_TXD) = 7u << 16 | c;
    LANE(1, L_TXGO) = 0;
    while (LANE(1, L_TXGO) & 1)
        ;
    PINS_OUT = M_CS;
    pe_wait(0, cycle_now() + 60);
    (void)LANE(1, L_RXD);                                         // the byte that came back
}

static void master_init(void) {
    LANE(1, L_CFG) = 0;
    LANE(1, L_RATE) = 1u << 23;                                   // a half period every 2 clocks: 15 MHz
    LANE(1, L_HUNT) = 15u << 24;
    LANE(1, L_TIMES) = 0;
    LANE(1, L_TAIL) = 0;
    LANE(1, L_WIN) = W_DUPLEX | W_CLKIN | W_CLKOUT;               // mode 0
    LANE(1, L_CFG) = 1u | 1u << 6 | 1u << 10 | 3u << 11;
}

static void master_run(void) {
    m_buf[0] = 0x9f00;
    m_buf[1] = 0;
    spi_xfer(2);
    m_buf[0] = 0x0300;                                            // READ 0x000100, 32 bytes
    m_buf[1] = 0x0100;
    spi_xfer(18);
    spi_cmd8(0x06);                                               // WRITE ENABLE
    m_buf[0] = 0x0200;                                            // PROGRAM 0x000200 with what it read, inverted
    m_buf[1] = 0x0200;
    for (uint32_t i = 2; i < 18; i++)
        m_buf[i] = ~m_buf[i];
    spi_xfer(18);
}

// ---------------------------------------------------------------- I2S
// 16-bit stereo at 60 MHz / 1280 = 46.875 kHz: 40 clocks a bit. Each word
// starts on an exact clock, and WS changes one bit before it.
static const int16_t sine[16] = {0, 11585, 21406, 27968, 30273, 27968, 21406, 11585,
                                 0, -11585, -21406, -27968, -30273, -27968, -21406, -11585};
#define I2S_FRAMES 64u
static void i2s_run(void) {
    LANE(1, L_CFG) = 0;
    LANE(1, L_RATE) = (1u << 24) / 20 + 1;
    LANE(1, L_WIN) = W_CLKOUT;                                    // data moves on the falling edge
    LANE(1, L_CFG) = 1u | 1u << 6;
    LANE(1, L_TXD) = 15u << 16 | (uint16_t)sine[0];
    LANE(1, L_TXD) = 15u << 16 | (uint16_t)sine[4];
    PINS_OUT = M_CS;                                              // WS low: left
    uint32_t t = cycle_now() + 400;
    LANE(1, L_TXGO) = 1u << 16 | (t & 0xffff);
    for (uint32_t i = 1; i < 2 * I2S_FRAMES; i++) {
        t += 640;
        uint32_t ws = i & 1 ? M_CS | M_WS : M_CS;
        __asm__ volatile("" : "+r"(ws));                          // ready before the wait
        pe_wait(0, t - 44);                                       // WS leads the word by one bit (40 clocks)
        PINS_OUT = ws;
        if (i + 1 < 2 * I2S_FRAMES) {
            uint32_t f = (i + 1) >> 1, s = i & 1 ? sine[f & 15] : sine[(f + 4) & 15];   // right leads by 90 degrees
            pe_wait_ev(EV_L1_TX);
            LANE(1, L_TXD) = 15u << 16 | (s & 0xffff);
        }
    }
    pe_wait(0, t + 700);
    PINS_OUT = M_CS;
}

static void master_main(void) {
    PINS_PIN(13) = 4u | 1u << 4 | (4u | 1u) << 5;                 // uio[5]: SCK, lane 1 tx_b, always driven
    PINS_PIN(14) = 1u << 4 | (4u | 1u) << 5 | 2u << 11;           // uio[6]: CS, safe when high
    PINS_PIN(3) = 3u | (4u | 1u) << 5;                            // uo[3]: MOSI and SD, lane 1 tx_a
    PINS_PIN(4) = (4u | 1u) << 5;                                 // uo[4]: WS
    PINS_OUT = M_CS;
    uint32_t t = cycle_now();
    for (;;) {
        t += 6000;
        pe_wait(0, t);
        master_init();
        master_run();
        i2s_run();
        m_runs++;
        t = cycle_now() + 240000;                                 // again in 4 ms
        pe_wait(0, t);
    }
}

void hart_main(uint32_t hart) {
    if (hart == 0) {
        PINS_OWN = OWN_LANE0(0) | OWN_LANE1(1);
        flash_main();
    }
    if (hart == 1)
        master_main();
    for (;;)
        pe_wait(0, cycle_now() + 6000000);
}
