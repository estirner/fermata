// A 1-Wire device at standard speed on uio[3], open drain. The including file
// supplies ow_id[8] (family, six bytes of serial number; the check byte is
// filled in) and
//   void ow_function(void)     after a reset, once the host has chosen this device
// which uses ow_take, ow_give and ow_reset: a reset by the host ends every
// call at once with ones, and sets ow_reset. BUSY is high from the presence
// pulse until the function returns. A host that resets the bus while the hart
// is halted gets no presence pulse, as from an empty socket, and tries again.
#pragma once
static uint8_t ow_id[8];                        // defined by the including file
static uint32_t ow_reset;

static uint32_t ow_fall(void) {
    pe_wait_ev(EV_PIN(0));
    uint32_t t = cycle_now();
    PINS_EVSTAT = 1;
    return t;
}
static void ow_rise(uint32_t t) {               // the line is high again; low for long, it was a reset
    while (!UIO_IN(3))
        ;
    ow_reset = cycle_now() - t > US(300);
}
static uint32_t ow_bit(uint32_t v) {            // one slot, out (0 holds the line low) and in
    if (ow_reset) return 1;
    uint32_t t = ow_fall();
    if (!v) PINS_OUT = BUSY | UIO(3);
    until(t + US(28));
    if (!v) {
        PINS_OUT = BUSY;
        pause_for(20);
    }
    v = UIO_IN(3);
    ow_rise(t);
    return v;
}
static uint32_t ow_take(void) {
    uint32_t v = 0;
    for (uint32_t i = 0; i < 8; i++)
        v |= ow_bit(1) << i;
    return v;
}
static void ow_give(uint32_t v) {
    for (uint32_t i = 0; i < 8; i++, v >>= 1)
        ow_bit(v & 1);
}
static uint32_t ow_chosen(void) {               // the ROM command: is it for this device?
    uint32_t c = ow_take(), ok = 1;
    if (c == 0xcc) return !ow_reset;
    if (c == 0x33)
        for (uint32_t i = 0; i < 8; i++) ow_give(ow_id[i]);
    else if (c == 0x55)
        for (uint32_t i = 0; i < 8; i++) ok &= ow_take() == ow_id[i];
    else if (c == 0xf0)                         // search: the bit, its complement, and the host's choice
        for (uint32_t i = 0; ok && i < 64; i++) {
            uint32_t v = ow_id[i >> 3] >> (i & 7) & 1;
            ow_bit(v);
            ow_bit(!v);
            ok = ow_bit(1) == v;
        }
    else ok = 0;
    return ok && !ow_reset;
}
static void ow_function(void);
static void ow_device(uint32_t hart) {
    uint32_t c = 0;
    for (uint32_t i = 0; i < 7; i++)
        c = pe_crc(c ^ ow_id[i], 0x8c, 8, 0);
    ow_id[7] = c;
    PINS_PIN(11) = PIN_FW(hart) | PIN_OD;
    PINS_EV(0) = 11 | 2u << 4;
    busy_init(hart);
    HALT_BOUND_MS(60);
    for (;;) {
        PINS_OUT = 0;
        while (!ow_reset)
            ow_rise(ow_fall());
        PINS_OUT = BUSY;
        ow_reset = 0;
        pause_for(US(30));
        PINS_OUT = BUSY | UIO(3);               // here I am
        pause_for(US(120));
        PINS_OUT = BUSY;
        pause_for(20);
        PINS_EVSTAT = 1;
        if (ow_chosen()) ow_function();
    }
}
