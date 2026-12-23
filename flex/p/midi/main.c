// A MIDI keyboard on uo[0] at 31250 baud: a program change, eight notes with
// running status and the timing clock between their bytes, the notes' ends, and
// the payload as a system exclusive message of 32 half bytes.
#include "flex.h"
#define UART_BIT HZ(31250)
#include "uart_out.h"
static const uint8_t data[16] = {DRAW_BYTES};
static void send(const uint8_t *p, uint32_t n) {
    while (n--) uart_put(*p++, n);
}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    uart_init(0);
    HALT_BOUND_MS(20);
    pause_for(US(700));
    for (;;) {
        uint8_t m[4];
        m[0] = 0xc2; m[1] = data[0] & 0x7f;
        send(m, 2);
        m[0] = 0x92;
        for (uint32_t i = 0; i < 8; i++) {      // only the first has its status byte
            m[1] = data[i] & 0x7f;
            m[2] = 0xf8;                        // the timing clock may come between any two bytes
            m[3] = data[i + 8] >> 1 | 1;
            send(i ? m + 1 : m, i ? 3 : 4);
        }
        m[0] = 0xb2; m[1] = 0x7b; m[2] = 0;     // all notes off
        send(m, 3);
        uart_put(0xf0, 1);
        uart_put(0x7d, 1);
        for (uint32_t i = 0; i < 16; i++) {
            uart_put(data[i] >> 4, 1);
            uart_put(data[i] & 15, 1);
        }
        uart_put(0xf7, 0);
        pause_for(US(1000));
    }
}
