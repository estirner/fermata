// A 10BASE-T half-duplex port in firmware, on lane 1 (docs/blocks/lane.md
// section 10): it answers ARP requests and ICMP echo requests for 10.77.0.2
// (MAC 02:00:00:00:00:01), the harness's addresses (harness/eth10.py).
// Included by an image's main.c, which calls eth_main() on the hart that owns
// lane 1.
//
// The lane receives Manchester frames after the SFD, checks their CRC-32 and
// hands over 16-bit words; the hart stores them (a word every 96 clocks, 24
// of its instructions) in a 256-byte buffer, which holds any echo request of
// the default ping size. Replies are built in place, their FCS computed with
// pe.crc, and streamed back through the two-word TX FIFO. Link pulses come
// from the lane's pulse generator, whether the hart runs or is halted.
#include "fermata.h"

#define ETH_RXEN (1u << 10)
#define STAT_COLL (1u << 7)

static const uint8_t my_mac[6] = {0x02, 0, 0, 0, 0, 0x01};
static const uint8_t my_ip[4] = {10, 77, 0, 2};
static uint8_t eth_buf[256];
static uint32_t eth_rx_frames, eth_tx_frames, eth_dropped;

static void eth_init(void) {
    LANE(1, L_CFG) = 3 | 2u << 11 | 1u << 15;                     // Manchester, quiet end, CD; RXEN last
    LANE(1, L_RATE) = (1u << 24) / 3 + 1;                         // a half-bit every 3 clocks
    LANE(1, L_HUNT) = 0xd5 | 7u << 8 | 13u << 12 | 15u << 20 | 15u << 24 | 1u << 28;   // averaged edges
    LANE(1, L_TAIL) = 6u << 16 | 0x555;                           // TP_IDL: 300 ns high
    LANE(1, L_TIMES) = 4;
    LANE(1, L_PULSE) = 59999 | 5u << 16 | 1u << 20 | 1u << 22;    // a 100 ns link pulse every 16 ms
    LANE(1, L_CRCCFG) = 31 | 1u << 5;
    LANE(1, L_CRCA_POLY) = 0xedb88320;
    LANE(1, L_CRCA_RES) = 0xdebb20e3;
    LANE(1, L_CFG) = 3 | ETH_RXEN | 2u << 11 | 1u << 15;
}

// One frame into eth_buf; returns its length without the FCS, or 0 when the
// frame was damaged or too long
static uint32_t eth_receive(void) {
    uint32_t n = 0;
    for (;;) {
        pe_wait_ev(EV_L1_RX);
        uint32_t e = LANE(1, L_RXD);
        if (!(e >> 31))
            continue;
        if (n + 2 <= sizeof eth_buf) {
            eth_buf[n] = e;
            eth_buf[n + 1] = e >> 8;
        }
        n += (((e >> 16) & 15) + 1) >> 3;                         // whole bytes in this word
        if (e >> 20 & 1)
            return (e >> 22 & 1) && n <= sizeof eth_buf && n >= 18 ? n - 4 : 0;
    }
}

static void eth_send(uint32_t n) {
    while (n < 60)                                                // the minimum frame
        eth_buf[n++] = 0;
    uint32_t c = 0xffffffff;
    for (uint32_t i = 0; i < n; i++)
        c = pe_crc(c ^ eth_buf[i], 0xedb88320, 8, 0);
    c = ~c;
    eth_buf[n] = c;
    eth_buf[n + 1] = c >> 8;
    eth_buf[n + 2] = c >> 16;
    eth_buf[n + 3] = c >> 24;
    n += 4;
    pe_wait(0, cycle_now() + 600);                                // the interframe gap, 10 us
    while (!(LANE(1, L_STAT) >> 10 & 1))                          // carrier sense: not while receiving
        ;
    LANE(1, L_STAT) = STAT_COLL;
    LANE(1, L_TXD) = 15u << 16 | 0x5555;                          // preamble ...
    LANE(1, L_TXD) = 15u << 16 | 0x5555;
    LANE(1, L_TXGO) = 0;
    pe_wait_ev(EV_L1_TX);
    LANE(1, L_TXD) = 15u << 16 | 0x5555;
    pe_wait_ev(EV_L1_TX);
    LANE(1, L_TXD) = 15u << 16 | 0xd555;                          // ... and the SFD
    for (uint32_t i = 0; i < n; i += 2) {
        uint32_t w = i + 1 < n ? 15u << 16 | eth_buf[i + 1] << 8 | eth_buf[i] : 7u << 16 | eth_buf[i];
        pe_wait_ev(EV_L1_TX);
        LANE(1, L_TXD) = w;
    }
    eth_tx_frames++;
}

static uint32_t same(const uint8_t *a, const uint8_t *b, uint32_t n) {
    for (uint32_t i = 0; i < n; i++)
        if (a[i] != b[i])
            return 0;
    return 1;
}

static void copy(uint8_t *d, const uint8_t *s, uint32_t n) {
    for (uint32_t i = 0; i < n; i++)
        d[i] = s[i];
}

// Swap two byte ranges of eth_buf
static void swap(uint32_t a, uint32_t b, uint32_t n) {
    for (uint32_t i = 0; i < n; i++) {
        uint8_t t = eth_buf[a + i];
        eth_buf[a + i] = eth_buf[b + i];
        eth_buf[b + i] = t;
    }
}

static void eth_main(void) {
    static const uint8_t bcast[6] = {0xff, 0xff, 0xff, 0xff, 0xff, 0xff};
    eth_init();
    for (;;) {
        uint32_t n = eth_receive();
        if (!n) {
            eth_dropped++;
            continue;
        }
        eth_rx_frames++;
        uint8_t *f = eth_buf;
        if (!same(f, my_mac, 6) && !same(f, bcast, 6))
            continue;
        uint32_t type = f[12] << 8 | f[13];
        if (type == 0x0806 && n >= 42 && f[21] == 1 && same(f + 38, my_ip, 4)) {     // ARP request for us
            copy(f, f + 6, 6);
            copy(f + 6, my_mac, 6);
            f[21] = 2;                                                            // reply
            copy(f + 32, f + 22, 10);                                            // target = the asker
            copy(f + 22, my_mac, 6);
            copy(f + 28, my_ip, 4);
            eth_send(42);
        } else if (type == 0x0800 && n >= 42 && f[23] == 1 && same(f + 30, my_ip, 4)) {
            uint32_t ihl = (f[14] & 15) * 4;
            uint8_t *icmp = f + 14 + ihl;
            if (icmp[0] != 8)
                continue;
            swap(0, 6, 6);                                                       // MACs
            swap(26, 30, 4);                                                     // IP addresses
            icmp[0] = 0;                                                         // echo reply
            uint32_t s = (icmp[2] << 8 | icmp[3]) + 0x0800;                      // RFC 1624
            s = (s & 0xffff) + (s >> 16);
            icmp[2] = s >> 8;
            icmp[3] = s;
            eth_send(n);
        }
    }
}
