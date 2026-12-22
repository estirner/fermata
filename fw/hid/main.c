// The USB HID device alone (fw/common/usb_dev.c with hid_class.c) on hart 0;
// harts 1-3 wait.
#include "descriptors.h"
#include "usb_dev.c"
#include "hid_class.c"

void hart_main(uint32_t hart) {
    if (hart != 0)
        for (;;)
            pe_wait_ev(0);
    PINS_OWN = OWN_LANE0(0);
    usb_main();
}
