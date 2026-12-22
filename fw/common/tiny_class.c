// The i2c-tiny-usb protocol (Linux's drivers/i2c/busses/i2c-tiny-usb.c):
// vendor control requests to the interface. CMD_ECHO 0, CMD_GET_FUNC 1,
// CMD_SET_DELAY 2, CMD_GET_STATUS 3, CMD_I2C_IO 4 with BEGIN 1 and END 2:
// a read comes as an IN transfer of wLength bytes from the address in wIndex,
// a write as an OUT transfer; the driver then asks for the status (address
// acknowledged or not). Hooks for fw/common/usb_dev.c. The I2C itself runs on
// another hart: this one posts the message to tiny_req and answers the host
// when that hart is done; meanwhile the lane NAKs the host's polls.
#define CMD_ECHO 0
#define CMD_GET_FUNC 1
#define CMD_SET_DELAY 2
#define CMD_GET_STATUS 3
#define CMD_I2C_IO 4
#define STATUS_IDLE 0
#define STATUS_ADDRESS_ACK 1
#define STATUS_ADDRESS_NAK 2

struct tiny_req {
    volatile uint32_t state;                         // 0 idle, 1 posted, 2 done
    uint32_t addr, rd, len, begin, end, ack;
    uint8_t buf[USB_OUT_MAX];
};
static struct tiny_req tiny_req;
static uint32_t tiny_status, tiny_delay = 10;

static void tiny_post(uint32_t req, uint32_t rd, const uint8_t *data, uint32_t len) {
    tiny_req.addr = su_index & 0x7f;
    tiny_req.rd = rd;
    tiny_req.len = len < USB_OUT_MAX ? len : USB_OUT_MAX;
    tiny_req.begin = req & 1;
    tiny_req.end = req & 2;
    for (uint32_t i = 0; !rd && i < tiny_req.len; i++)
        tiny_req.buf[i] = data[i];
    tiny_req.state = 1;
}

static uint32_t usb_class_setup(uint32_t bm, uint32_t req, uint32_t value, uint32_t index, uint32_t length) {
    static uint8_t r[4];
    (void)index;
    if (bm == 0xc1) {                                 // vendor, interface, IN
        if (req == CMD_ECHO) {
            r[0] = value; r[1] = value >> 8;
            usb_reply_in(r, 2);
            return USB_DONE;
        }
        if (req == CMD_GET_FUNC) {                    // I2C_FUNC_I2C | I2C_FUNC_SMBUS_EMUL
            r[0] = 0x09; r[1] = 0x00; r[2] = 0xff; r[3] = 0x0e;
            usb_reply_in(r, 4);
            return USB_DONE;
        }
        if (req == CMD_GET_STATUS) {
            r[0] = tiny_status;
            usb_reply_in(r, 1);
            return USB_DONE;
        }
        if ((req & ~3u) == CMD_I2C_IO) {
            tiny_post(req, 1, 0, length);
            return USB_PENDING;
        }
    } else if (bm == 0x41) {                          // vendor, interface, OUT, no data
        if (req == CMD_SET_DELAY) {
            tiny_delay = value;
            usb_reply_status();
            return USB_DONE;
        }
        if ((req & ~3u) == CMD_I2C_IO) {              // a zero-length write (an SMBus quick command)
            tiny_post(req, 0, 0, 0);
            return USB_PENDING;
        }
    }
    return USB_UNKNOWN;
}

static uint32_t usb_out_done(const uint8_t *data, uint32_t len) {
    if (su_bm == 0x41 && (su_req & ~3u) == CMD_I2C_IO) {
        tiny_post(su_req, 0, data, len);
        return USB_PENDING;
    }
    return USB_UNKNOWN;
}

static int usb_ep1(uint8_t *buf) { (void)buf; return -1; }
static void usb_ep1_acked(void) {}

static void usb_poll(void) {
    if (ep0 != EP0_WAIT || tiny_req.state != 2)
        return;
    tiny_req.state = 0;
    tiny_status = tiny_req.ack ? STATUS_ADDRESS_ACK : STATUS_ADDRESS_NAK;
    if (tiny_req.rd)
        usb_reply_in(tiny_req.buf, tiny_req.len);   // the length the host asked for, even after a NAK
    else
        usb_reply_status();
}
