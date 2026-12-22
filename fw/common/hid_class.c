// The HID class of the reference device (harness/descriptors.py): a vendor
// page 0xFF00 HID whose 8-byte report counts up: the count (4 bytes, little
// end first) and "PE!\n". Hooks for fw/common/usb_dev.c.
static uint32_t report_n;

static void make_report(uint8_t *r) {
    r[0] = report_n;
    r[1] = report_n >> 8;
    r[2] = report_n >> 16;
    r[3] = report_n >> 24;
    r[4] = 'P'; r[5] = 'E'; r[6] = '!'; r[7] = '\n';
}

static uint32_t usb_class_setup(uint32_t bm, uint32_t req, uint32_t value, uint32_t index, uint32_t length) {
    static uint8_t r[8];
    (void)value; (void)index; (void)length;
    if (bm == 0xa1 && req == 1) {                     // GET_REPORT
        make_report(r);
        usb_reply_in(r, 8);
        return USB_DONE;
    }
    if (bm == 0x21 && req == 0x0a) {                  // SET_IDLE
        usb_reply_status();
        return USB_DONE;
    }
    return USB_UNKNOWN;
}

static uint32_t usb_out_done(const uint8_t *data, uint32_t len) {
    (void)data; (void)len;
    usb_reply_status();                               // SET_REPORT and the like: accepted, ignored
    return USB_DONE;
}

static int usb_ep1(uint8_t *buf) {
    make_report(buf);
    return 8;
}

static void usb_ep1_acked(void) { report_n++; }

static void usb_poll(void) {}
