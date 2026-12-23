// A UART transmitter by firmware on uo[0] (rests high), 8 data bits, one stop
// bit. UART_BIT is a bit in clocks; uart_put(b, more) keeps BUSY when more
// bytes of the same message follow.
#pragma once
static uint32_t uart_t;
static void uart_init(uint32_t hart) { PINS_PIN(0) = PIN_FW(hart); PINS_OUT = UO(0); busy_init(hart); uart_t = cycle_now(); }
static void uart_put(uint32_t b, uint32_t more) {
    uint32_t w = 1u << 9 | b << 1, t = cycle_now() + 60;
    if ((int32_t)(uart_t - t) > 0) t = uart_t;      // not before the last stop bit has ended
    PINS_OUT = BUSY | UO(0);
    for (uint32_t i = 0; i < 10; i++, w >>= 1) {
        until(t);
        PINS_OUT = BUSY | (w & 1);
        t += UART_BIT;
    }
    uart_t = t;
    if (!more) {
        until(t);
        PINS_OUT = UO(0);
    }
}
