// The bus of an Intel 8039 (MCS-48) reading its program memory: ALE uo[0],
// /PSEN uo[1], address bits 8 to 10 uo[2-4], the multiplexed address and data
// on uio[0-7]. A machine cycle takes 6 us, as with a 2.5 MHz crystal. The
// payload is where it reads: twelve addresses of 11 bits, a 2716 EPROM.
#include "flex.h"
#define ALE  UO(0)
#define PSEN UO(1)                              // low while the memory drives the bus
static const uint8_t data[18] = {DRAW_BYTES};
volatile uint32_t reads, wrong;
static void bus(uint32_t drive) {
    drive = PIN_FW(0) | (drive ? PIN_DIR : 0);
    PINS_PIN(8) = drive;
    PINS_PIN(9) = drive;
    PINS_PIN(10) = drive;
    PINS_PIN(11) = drive;
    PINS_PIN(12) = drive;
    PINS_PIN(13) = drive;
    PINS_PIN(14) = drive;
    PINS_PIN(15) = drive;
}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_OUT = PSEN;
    for (uint32_t i = 0; i < 5; i++) PINS_PIN(i) = PIN_FW(0);
    busy_init(0);
    uint32_t bus_at[12], want[12], t;
    for (uint32_t i = 0, at = 0; i < 12; i++, at += 11) {
        uint32_t a = (data[at >> 3] << 16 | data[(at >> 3) + 1] << 8 | data[(at >> 3) + 2]) >> (13 - (at & 7)) & 0x7ff;
        bus_at[i] = BUSY | PSEN | a >> 8 << 2 | (a & 0xff) << 8;
        want[i] = (a ^ a >> 3 ^ 0x5a) & 0xff;
    }
    t = cycle_now() + US(100);
    for (;;)
        for (uint32_t i = 0; i < 12; i++) {
            uint32_t v = bus_at[i];
            PINS_OUT = v & ~(0xffu << 8);
            if ((int32_t)(t - cycle_now()) < 8) t = cycle_now() + 60;       // after a halt
            until(t);
            PINS_OUT = v | ALE;
            bus(1);
            until(t + 72);                      // the address holds for 300 ns before ALE falls and 130 ns after
            PINS_OUT = v;
            until(t + 80);
            bus(0);
            until(t + 124);
            PINS_OUT = v ^ PSEN;
            until(t + 176);                     // the memory has 800 ns
            uint32_t d = PINS_IN >> 8 & 0xff;
            PINS_OUT = v;
            wrong += d != want[i];
            reads++;
            PINS_OUT = v ^ BUSY;
            t += US(6);
        }
}
