// The framework's own trial of lib/ow_host.h
#include "flex.h"
#include "ow_host.h"
volatile uint32_t got, absent;
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    ow_init(0);
    for (;;) {
        absent += !ow_reset();
        ow_byte(0xcc);
        ow_byte(DRAW0);
        got = ow_byte(0xff) | ow_byte(0xff) << 8;
        ow_end();
        pause_for(US(200));
    }
}
