// A processor that sets variables in an Amulet LCD module over its ASCII
// protocol, 115200 baud: send on uo[0], receive on ui[4] by lane 0. Numbers
// travel as hexadecimal digits; the module answers each command with the
// command's code plus 16 and the same contents.
#include "flex.h"
#define UART_BIT HZ(115200)
#include "uart_out.h"
static const uint8_t data[16] = {DRAW_BYTES};
static uint8_t line[16];
volatile uint32_t differ, silent, rounds;

static uint32_t digit(uint32_t v) { v &= 15; return v < 10 ? '0' + v : 'A' - 10 + v; }
static void ask(uint32_t n) {                   // sends the line; the answer must repeat it
    for (uint32_t i = 0; i < n; i++)
        uart_put(line[i], 1);
    for (uint32_t i = 0; i < n; i++) {
        if (!(pe_wait(EV_L0_RX, cycle_now() + US(5000)) & EV_L0_RX)) {
            silent++;
            break;
        }
        differ += (LANE(0, L_RXD) & 0xff) != line[i] + (i ? 0 : 0x10);
    }
    pause_for(UART_BIT);                        // the answer's stop bit
    PINS_OUT = UO(0);
    pause_for(US(200));
}
static uint32_t head(uint32_t command, uint32_t address) {
    line[0] = command;
    line[1] = digit(address >> 4);
    line[2] = digit(address);
    return 3;
}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_OWN = OWN_LANE0(0);
    PINS_LANEIN = 4;
    LANE(0, L_CFG) = 0;
    LANE(0, L_RATE) = RATE(115200);
    LANE(0, L_HUNT) = 1u | 1u << 8 | 8u << 12 | 15u << 20 | 7u << 24;   // a stop or idle bit, then the start bit; 8 bits
    LANE(0, L_CFG) = 1u | 1u << 8 | 1u << 10;
    uart_init(0);
    HALT_BOUND_MS(8);
    pause_for(US(200));
    for (;;) {
        uint32_t n;
        for (uint32_t i = 0; i < 8; i++) {      // eight byte variables
            n = head(0xd5, 0x10 + i);
            line[n++] = digit(data[i] >> 4);
            line[n++] = digit(data[i]);
            ask(n);
        }
        for (uint32_t i = 8; i < 16; i += 2) {  // four word variables
            n = head(0xd6, 0x20 + (i >> 1));
            for (uint32_t k = 0; k < 4; k++)
                line[n++] = digit(data[i + (k >> 1)] >> (k & 1 ? 0 : 4));
            ask(n);
        }
        static const char text[] = "Fermata";
        n = head(0xd7, 0x01);                   // a string, up to its zero
        for (uint32_t i = 0; i < sizeof text; i++)
            line[n++] = text[i];
        ask(n);
        rounds++;
    }
}
