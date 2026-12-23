// An infrared remote control's light: uo[0] drives the LED, bursts of a carrier
// of IR_CARRIER Hz, on for a third of each period. ir_t is the running time.
#pragma once
static uint32_t ir_t;
static void ir_init(uint32_t hart) { PINS_PIN(0) = PIN_FW(hart); busy_init(hart); }
static void ir_start(void) { ir_t = cycle_now() + 60; PINS_OUT = BUSY; }
static void ir_mark(uint32_t cycles) {
    for (uint32_t i = 0; i < cycles; i++) {
        until(ir_t);
        PINS_OUT = BUSY | UO(0);
        until(ir_t + HZ(3 * IR_CARRIER));
        PINS_OUT = BUSY;
        ir_t += HZ(IR_CARRIER);
    }
}
#define ir_space(cycles) (ir_t += (cycles) * HZ(IR_CARRIER))          // the next burst waits for its time
static void ir_end(void) { until(ir_t); PINS_OUT = 0; }
