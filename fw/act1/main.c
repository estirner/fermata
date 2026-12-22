// Act 1's image: the USB HID device on hart 0 (lane 0) and the 10BASE-T port
// answering ping on hart 1 (lane 1); harts 2 and 3 wait. Each hart owns its
// lane and pins, so a halt of one leaves the other's wire untouched.
#include "../hid/descriptors.h"
#include "usb_dev.c"
#include "hid_class.c"
#include "eth_dev.c"

void hart_main(uint32_t hart) {
    if (hart == 0) {
        PINS_OWN = OWN_LANE0(0) | OWN_LANE1(1);
        usb_main();
    }
    if (hart == 1) {
        PINS_PIN(0) = 3 | 1u << 7 | 1u << 5;              // uo[0] TD+ from lane 1's tx_a, owned by hart 1
        PINS_PIN(1) = 4 | 1u << 7 | 1u << 5;              // uo[1] TD- from tx_b
        eth_main();
    }
    for (;;)
        pe_wait_ev(0);
}
