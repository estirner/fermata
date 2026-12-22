// Act 2's image: an i2c-tiny-usb adapter (1c40:0534) whose I2C bus carries
// an LM75 played by another hart of the same chip.
//   hart 0  USB: the i2c-tiny-usb protocol on lane 0 (fw/common/tiny_class.c)
//   hart 1  the I2C master, running each message hart 0 posts
//   hart 2  the LM75 at 0x48 (fw/common/lm75.c), on the same two pins
#include "descriptors.h"
#include "usb_dev.c"
#include "tiny_class.c"
#include "i2c_master.c"
#include "lm75.c"

void hart_main(uint32_t hart) {
    if (hart == 0) {
        PINS_PIN(11) = 1u << 3;                       // uio[3] SDA, open drain
        PINS_PIN(12) = 1u << 3;                       // uio[4] SCL, open drain
        PINS_OWN = OWN_LANE0(0);
        usb_main();
    }
    if (hart == 1) {
        for (;;) {
            while (tiny_req.state != 1)
                pe_wait(0, cycle_now() + 600);
            tiny_req.ack = i2c_message(tiny_req.addr, tiny_req.rd, tiny_req.buf, tiny_req.len, tiny_req.begin,
                                       tiny_req.end);
            tiny_req.state = 2;
        }
    }
    if (hart == 2)
        lm75_main(2);
    for (;;)
        pe_wait_ev(0);
}
