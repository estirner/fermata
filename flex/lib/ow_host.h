// A 1-Wire host at standard speed on uio[3], open drain (Maxim application note 126's times)
#pragma once
#define OW UIO(3)
static void ow_init(uint32_t hart) { PINS_PIN(11) = PIN_FW(hart) | PIN_OD; busy_init(hart); HALT_BOUND_MS(60); }
static uint32_t ow_slot(uint32_t low, uint32_t sample, uint32_t end) {
    uint32_t t = cycle_now() + 60, v;
    until(t);
    PINS_OUT = BUSY | OW;
    until(t + low);
    PINS_OUT = BUSY;
    until(t + sample);
    v = UIO_IN(3);
    until(t + end);
    return v;
}
static uint32_t ow_reset(void) { return !ow_slot(US(490), US(560), US(980)); }      // 1: a device is there
static uint32_t ow_bit(uint32_t v) { return v ? ow_slot(US(6), US(14), US(70)) : ow_slot(US(60), US(66), US(70)); }
static uint32_t ow_byte(uint32_t b) {                                                // read: send 0xff
    uint32_t v = 0;
    for (uint32_t i = 0; i < 8; i++, b >>= 1)
        v |= ow_bit(b & 1) << i;
    return v;
}
static void ow_end(void) { PINS_OUT = 0; pause_for(US(20)); }
