// Firmware for sim/test_safept.py: one hart per kind of halt.
//   hart 0  counts; event slot 0 fires on a rising ui[4] (a tmexttrigger input)
//   hart 1  owns lane 1 and keeps it busy: packets with gaps, or (stream = 1)
//           one endless packet, so a polite halt waits for a gap or is forced
//   hart 2  firmware mode (MSAFE.FW): halts only at pe.safe in at_safe_point()
//   hart 3  loops through trig_target(), the execute trigger's address
#include "fermata.h"

volatile uint32_t counters[4];
volatile uint32_t stream;

__attribute__((noinline)) void at_safe_point(void) { pe_safe(); }
__attribute__((noinline)) void trig_target(void) { __asm__ volatile("nop"); }

void hart_main(uint32_t hart) {
    if (hart == 0) {
        PINS_EV(0) = 4 | (1u << 4);                   // ui[4], rising edge
        for (;;)
            counters[0]++;
    }
    if (hart == 1) {
        PINS_OWN = OWN_LANE1(1);
        LANE(1, L_RATE) = 1u << 20;                   // a bit every 16 clocks
        LANE(1, L_CFG) = 1;                           // NRZ, idle low
        for (;;) {
            if (stream) {                             // never let the FIFO run dry
                while (LANE(1, L_TXD) == 0)
                    ;
                LANE(1, L_TXD) = 15u << 16 | 0xa5a5;
                if (!(LANE(1, L_TXGO) & 1))
                    LANE(1, L_TXGO) = 0;
                continue;
            }
            LANE(1, L_TXD) = 15u << 16 | 0xa5a5;
            LANE(1, L_TXD) = 15u << 16 | 0x5a5a;
            LANE(1, L_TXGO) = 0;
            counters[1]++;
            while (LANE(1, L_TXGO) & 1)               // 512 clocks of packet
                ;
            pe_wait(0, cycle_now() + 300);            // and a gap
        }
    }
    if (hart == 2) {
        csr_write(0x7c0, MSAFE_FW | MSAFE_BOUND(1875));
        for (;;) {
            counters[2]++;
            for (volatile int i = 0; i < 8; i++)
                ;
            at_safe_point();
        }
    }
    for (;;) {
        counters[3]++;
        trig_target();
    }
}
