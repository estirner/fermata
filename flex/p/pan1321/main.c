// The host of a Panasonic PAN1321 Bluetooth module on a UART at 115200 baud:
// out on uo[0], in on ui[3]. Resets the module, gives it a PIN and a name,
// lets partners connect, then sends the payload over the link, again and
// again; it waits for the module's answer to each command.
#include "flex.h"
#define UART_BIT HZ(115200)
#include "uart_out.h"
static const uint8_t data[16] = {DRAW_BYTES};
volatile uint32_t answers, refused;

static void text(const char *s) { while (*s) uart_put(*s++, 1); }
static void end(const char *expect) {           // the end of a command, and its answer
    uart_put('\r', 1);
    uart_put('\n', 1);
    uint32_t ok = 1, last = 0;
    while (last != '\n') {
        pe_wait_ev(EV_L0_RX);
        last = LANE(0, L_RXD) & 0xff;
        if (*expect) ok &= last == (uint8_t)*expect++;
    }
    answers += ok;
    refused += !ok;
    PINS_OUT = UO(0);
    pause_for(US(500));
}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    uart_init(0);
    HALT_BOUND_MS(20);
    PINS_OWN = OWN_LANE0(0);
    PINS_LANEIN = 3;
    LANE(0, L_CFG) = 0;
    LANE(0, L_RATE) = RATE(115200);
    LANE(0, L_HUNT) = 1u | 1u << 8 | 8u << 12 | 15u << 20 | 7u << 24;
    LANE(0, L_CFG) = 1u | 1u << 8 | 1u << 10;
    pause_for(US(500));
    text("AT+JRES"); end("ROK");
    text("AT+JSEC=3,1,1,04,2718"); end("OK");
    text("AT+JSLN=07,Fermata"); end("OK");
    text("AT+JAAC=1"); end("OK");
    for (;;) {
        text("AT+JSDA=016,");
        for (uint32_t i = 0; i < 16; i++) uart_put(data[i], 1);
        end("OK");
    }
}
