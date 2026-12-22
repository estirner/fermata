// A low-speed USB device in firmware, on lane 0 (docs/blocks/lane.md section
// 10): enumeration, control transfers in both directions, and an optional
// interrupt IN endpoint 1. Included by an image's main.c after its
// descriptor header (desc_rom, desc_table) and a class file that defines the
// hooks below; the image calls usb_main() on the hart that owns lane 0.
//
// The lane answers every token by itself: NAK when nothing is armed, ACK for
// SETUP (into the mailbox) and OUT data. The hart prepares the next IN packet
// (descriptor chunks, status stages, STALL, interrupt data), arms it, and
// waits for the host's ACK in the RX FIFO. A class request may finish later:
// its hook returns USB_PENDING and the image answers from usb_poll() with
// usb_reply_in(), usb_reply_status() or usb_reply_stall(); until then the
// lane NAKs the host's polls, which USB allows.
#include "fermata.h"

enum { PID_OUT = 0xe1, PID_IN = 0x69, PID_SETUP = 0x2d, PID_DATA0 = 0xc3, PID_DATA1 = 0x4b,
       PID_ACK = 0xd2, PID_NAK = 0x5a, PID_STALL = 0x1e };
enum { EP0_IDLE, EP0_IN, EP0_STATUS, EP0_STALL, EP0_OUT, EP0_WAIT };
enum { USB_DONE = 0, USB_PENDING = 1, USB_UNKNOWN = 2 };
#define NONE 0xff
#define RXEN (1u << 10)
#define STAT_BUSRESET (1u << 6)
#define STAT_MBFULL (1u << 8)
#define TXGO_ARM (1u << 17)
#define TXGO_DISARM_FLUSH (3u << 18)
#define USB_OUT_MAX 64

// Hooks, defined by the class file
static uint32_t usb_class_setup(uint32_t bm, uint32_t req, uint32_t value, uint32_t index, uint32_t length);
static uint32_t usb_out_done(const uint8_t *data, uint32_t len);   // the OUT data stage of a class request
static int usb_ep1(uint8_t *buf);                                  // interrupt data to arm, or -1
static void usb_ep1_acked(void);
static void usb_poll(void);

// Action-table entries (lane.md section 6)
#define ENTRY(run, rrun, park, rpark, pat, crcb, needcrc, quiet, trig) \
    ((run) | (rrun) << 2 | (park) << 3 | (rpark) << 5 | (pat) << 6 | (crcb) << 7 | (needcrc) << 8 | \
     (quiet) << 9 | (trig) << 10)
#define E_IN    ENTRY(1, 0, 1, 0, 1, 0, 1, 1, 1)    // NAK, or the armed packet; a trigger input
#define E_OUT   ENTRY(2, 1, 2, 0, 1, 0, 1, 0, 0)    // ACK after good data; NAK while parked
#define E_SETUP ENTRY(3, 1, 3, 1, 1, 0, 1, 1, 0)    // into the mailbox, ACK, parked or not
#define E_DATA  ENTRY(0, 0, 0, 0, 0, 1, 1, 0, 0)    // CRC16 for REPLY_NEXT and ACCEPT

static uint32_t addr, new_addr, configured;
static uint32_t ep0, armed_ep = NONE;
static const uint8_t *ip;
static uint32_t ileft, ilast, itoggle, izlp, ilength;
static uint32_t ep1_toggle;
static uint8_t usb_out_buf[USB_OUT_MAX], ep1_buf[8];
static uint32_t out_len, out_n, out_toggle, out_tok;
static uint32_t su_bm, su_req, su_value, su_index;   // the current SETUP, for the class hooks

static uint32_t crc16(const uint8_t *d, uint32_t n) {
    uint32_t c = 0xffff;
    for (uint32_t i = 0; i < n; i++)
        c = pe_crc(c ^ d[i], 0xa001, 8, 0);
    return ~c & 0xffff;
}

static void set_address(uint32_t a) {
    addr = a;
    LANE(0, L_MATCH0) = a << 8;
}

// Queue SYNC + pid [+ data + CRC16] and arm it for an IN to endpoint ep
static void arm(uint32_t ep, uint32_t pid, const uint8_t *data, uint32_t n) {
    uint8_t b[12];
    uint32_t m = 0;
    b[m++] = 0x80;                                    // SYNC
    b[m++] = pid;
    if (pid != PID_STALL) {
        for (uint32_t i = 0; i < n; i++)
            b[m++] = data[i];
        uint32_t c = crc16(data, n);
        b[m++] = c & 0xff;
        b[m++] = c >> 8;
    }
    LANE(0, L_TXGO) = TXGO_DISARM_FLUSH;
    LANE(0, L_MATCH1) = ep << 15 | addr << 8;
    for (uint32_t i = 0; i < m; i += 2)
        LANE(0, L_TXD) = i + 1 < m ? 15u << 16 | b[i + 1] << 8 | b[i] : 7u << 16 | b[i];
    LANE(0, L_TXGO) = TXGO_ARM;
    armed_ep = ep;
}

static void drop_arm(void) {
    LANE(0, L_TXGO) = TXGO_DISARM_FLUSH;
    armed_ep = NONE;
}

static void arm_chunk(void) {
    ilast = ileft < 8 ? ileft : 8;
    arm(0, itoggle ? PID_DATA1 : PID_DATA0, ip, ilast);
}

// Answers to the current control request
static void usb_reply_in(const uint8_t *d, uint32_t n) {
    if (n > ilength)
        n = ilength;
    ip = d;
    ileft = n;
    izlp = n < ilength && n % 8 == 0;                 // a short final packet ends the stage
    itoggle = 1;
    ep0 = EP0_IN;
    arm_chunk();
}

static void usb_reply_status(void) {
    ep0 = EP0_STATUS;
    arm(0, PID_DATA1, 0, 0);
}

static void usb_reply_stall(void) {
    ep0 = EP0_STALL;
    arm(0, PID_STALL, 0, 0);
}

static void handle_setup(void) {
    uint32_t w0 = LANE(0, L_MBOX0), w1 = LANE(0, L_MBOX1);
    LANE(0, L_MBOX1) = 0;                             // clear MBFULL
    drop_arm();                                       // a SETUP ends whatever was under way
    uint32_t bm = w0 & 0xff, req = w0 >> 8 & 0xff, value = w0 >> 16, index = w1 & 0xffff, length = w1 >> 16;
    static uint8_t one[2];
    ilength = length;
    su_bm = bm; su_req = req; su_value = value; su_index = index;
    if ((bm & 0x60) == 0) {                           // standard requests
        if (bm == 0x80 && req == 6) {                 // GET_DESCRIPTOR
            uint32_t type = value >> 8, idx = value & 0xff;
            for (uint32_t i = 0; i < sizeof desc_table / sizeof desc_table[0]; i++)
                if (desc_table[i].type == type && desc_table[i].index == idx) {
                    usb_reply_in(desc_rom + desc_table[i].offset, desc_table[i].length);
                    return;
                }
        } else if (bm == 0x81 && req == 6) {          // GET_DESCRIPTOR of an interface (HID's report descriptor)
            for (uint32_t i = 0; i < sizeof desc_table / sizeof desc_table[0]; i++)
                if (desc_table[i].type == value >> 8 && desc_table[i].index == (value & 0xff)) {
                    usb_reply_in(desc_rom + desc_table[i].offset, desc_table[i].length);
                    return;
                }
        } else if (bm == 0x80 && req == 8) {          // GET_CONFIGURATION
            one[0] = configured;
            usb_reply_in(one, 1);
            return;
        } else if ((bm & 0x80) && req == 0) {         // GET_STATUS
            one[0] = one[1] = 0;
            usb_reply_in(one, 2);
            return;
        } else if (bm == 0x00 && req == 5) {          // SET_ADDRESS, applied after the status stage
            new_addr = value & 0x7f;
            usb_reply_status();
            return;
        } else if (bm == 0x00 && req == 9) {          // SET_CONFIGURATION
            configured = value & 0xff;
            ep1_toggle = 0;
            usb_reply_status();
            return;
        } else if (!(bm & 0x80) && (req == 1 || req == 3 || req == 11)) {   // CLEAR/SET_FEATURE, SET_INTERFACE
            usb_reply_status();
            return;
        }
        usb_reply_stall();
        return;
    }
    if (!(bm & 0x80) && length) {                     // a class or vendor request with data: collect it first
        out_len = length < USB_OUT_MAX ? length : USB_OUT_MAX;
        out_n = 0;
        out_toggle = 1;
        out_tok = 0;
        ep0 = EP0_OUT;
        return;
    }
    uint32_t r = usb_class_setup(bm, req, value, index, length);
    if (r == USB_UNKNOWN)
        usb_reply_stall();
    else if (r == USB_PENDING)
        ep0 = EP0_WAIT;
}

static void acked(void) {
    uint32_t ep = armed_ep;
    armed_ep = NONE;
    if (ep == 1) {
        ep1_toggle ^= 1;
        usb_ep1_acked();
        return;
    }
    if (ep0 == EP0_IN) {
        ip += ilast;
        ileft -= ilast;
        itoggle ^= 1;
        if (ileft || (izlp && ilast == 8)) {
            if (!ileft)
                izlp = 0;
            arm_chunk();
        } else
            ep0 = EP0_IDLE;                           // the host's status OUT is ACKed by the lane
    } else if (ep0 == EP0_STATUS) {
        if (new_addr) {
            set_address(new_addr);
            new_addr = 0;
        }
        ep0 = EP0_IDLE;
    }
}

// One unit from the RX FIFO: its first byte is the PID
static void handle_unit(void) {
    uint8_t u[12];
    uint32_t n = 0;
    for (;;) {
        uint32_t e = LANE(0, L_RXD);
        if (!(e >> 31)) {                             // the rest of the unit is still on the wire
            if (!n || !pe_wait(EV_L0_RX, cycle_now() + 4000))
                break;
            continue;
        }
        if (n < sizeof u) u[n] = e;
        if (n + 1 < sizeof u) u[n + 1] = e >> 8;
        n += (((e >> 16) & 15) + 1) >> 3;
        if (e >> 20 & 1)
            break;
    }
    if (!n)
        return;
    uint32_t pid = u[0];
    if (pid == PID_ACK && armed_ep != NONE && !(LANE(0, L_TXGO) & 2))
        acked();
    else if (pid == PID_OUT) {
        out_tok = 1;
        if (ep0 == EP0_IN) {                          // the host ended the data stage
            drop_arm();
            ep0 = EP0_IDLE;
        }
    } else if ((pid == PID_DATA0 || pid == PID_DATA1) && out_tok && ep0 == EP0_OUT && n > 3) {
        // n > 3: a data stage that still owes bytes has no zero-length packet, but the status stage of
        // the previous control IN transfer (OUT, zero-length DATA1) can still wait in the RX FIFO when
        // the next SETUP reaches the mailbox
        out_tok = 0;
        if ((pid == PID_DATA1) != out_toggle)
            return;                                   // a repeat of data we have
        out_toggle ^= 1;
        for (uint32_t i = 1; i + 2 < n && out_n < out_len; i++)
            usb_out_buf[out_n++] = u[i];
        if (out_n >= out_len) {
            uint32_t r = usb_out_done(usb_out_buf, out_n);
            if (r == USB_UNKNOWN)
                usb_reply_stall();
            else if (r == USB_PENDING)
                ep0 = EP0_WAIT;
        }
    } else
        out_tok = 0;
}

static void usb_init(void) {
    LANE(0, L_CFG) = 2 | 6u << 2 | 1u << 7 | 1u << 9 | 1u << 11 | 1u << 13 | 1u << 14;   // RXEN last
    LANE(0, L_RATE) = (1u << 24) / 40;
    LANE(0, L_HUNT) = 0x80 | 7u << 8 | 8u << 12 | 15u << 20 | 15u << 24;
    LANE(0, L_TAIL) = 3u << 16 | 0x20;                // SE0, SE0, J
    LANE(0, L_TIMES) = 38u << 8 | 200u << 16 | 16u << 26;   // SE0 for 17 clocks ends a packet (267 to 283 ns)
    LANE(0, L_WIN) = 720 | 87u << 16;
    LANE(0, L_CRCCFG) = 4 | 1u << 5 | 15u << 8 | 1u << 12 | 8u << 16;
    LANE(0, L_CRCA_POLY) = 0x14;
    LANE(0, L_CRCA_RES) = 0x06;
    LANE(0, L_CRCB) = 0xb001u << 16 | 0xa001;
    LANE(0, L_CARE0) = 0x007f00;
    LANE(0, L_CARE1) = 0x07ff00;
    LANE(0, L_REPLY) = 0xd280u << 16 | 0x5a80;        // R1 ACK, R0 NAK
    LANE(0, L_ACT0 + 0) = E_OUT << 16;                // types 0, 1
    LANE(0, L_ACT0 + 1) = E_DATA << 16;               // 2, 3
    LANE(0, L_ACT0 + 4) = E_IN << 16;                 // 8, 9
    LANE(0, L_ACT0 + 5) = E_DATA << 16;               // 10, 11
    LANE(0, L_ACT0 + 6) = E_SETUP << 16;              // 12, 13
    set_address(0);
    LANE(0, L_CFG) = 2 | 6u << 2 | 1u << 7 | 1u << 9 | RXEN | 1u << 11 | 1u << 13 | 1u << 14;
    PINS_PIN(8) = 1 | 1u << 7;                        // uio[0] D+ from lane 0's tx_a, owned by hart 0
    PINS_PIN(9) = 2 | 1u << 7;                        // uio[1] D- from tx_b
    PINS_PIN(10) = 1u << 4 | 1u << 7;                 // uio[2]: the D- pull-up, driven
    PINS_OUT = 1u << 10;                              // attach
}

// The device's main loop; the caller owns lane 0 (PINS_OWN)
static void usb_main(void) {
    usb_init();
    for (;;) {
        pe_wait(EV_L0_RX | EV_L0_MB, cycle_now() + 6000);   // or 100 us, for bus resets, STALLs, class work
        uint32_t st = LANE(0, L_STAT);
        if (st & STAT_BUSRESET) {
            LANE(0, L_STAT) = STAT_BUSRESET;
            drop_arm();
            set_address(0);
            new_addr = 0;
            configured = 0;
            ep0 = EP0_IDLE;
        }
        if (st & STAT_MBFULL)
            handle_setup();
        while (LANE(0, L_STAT) & 0xf)
            handle_unit();
        if (ep0 == EP0_STALL && armed_ep != NONE && !(LANE(0, L_TXGO) & 2)) {
            armed_ep = NONE;                          // the STALL went out
            ep0 = EP0_IDLE;
        }
        usb_poll();
        if (configured && ep0 == EP0_IDLE && armed_ep == NONE) {
            int n = usb_ep1(ep1_buf);
            if (n >= 0)
                arm(1, ep1_toggle ? PID_DATA1 : PID_DATA0, ep1_buf, n);
        }
    }
}
