// What every image in flex/p shares: the drawn payload, a reference pin that
// shows whether another hart's timing moved, and a pin that says "mid-unit".
#pragma once
#include "fermata.h"
#include "draw.h"                               // DRAW0..DRAW15: 16 random bytes, new for each protocol

// MHZ (draw.h) is the chip's clock: 60 but for the few protocols whose test says otherwise
#define US(x) ((uint32_t)((x) * (double)MHZ))   // clocks in x us, for constants
#define NS(x) ((uint32_t)((x) * (MHZ / 1000.0) + 0.5))
#define HZ(f) ((uint32_t)(MHZ * 1e6 / (f) + 0.5))             // clocks in one period
#define RATE(f) ((uint32_t)((f) / (MHZ * 1e6) * 16777216.0 + 0.5))   // a lane's RATE for f symbols a second

#define UO(n)  (1u << (n))                      // a pin's bit in PINS_OUT
#define UIO(n) (1u << (8 + (n)))
#define UI_IN(n)  (PINS_IN >> (n) & 1)
#define UIO_IN(n) (PINS_IN >> (8 + (n)) & 1)

#define PIN_FW(h)   ((4u | (h)) << 5)           // firmware drives it, owned by hart h (uio: add PIN_DIR)
#define PIN_DIR     (1u << 4)
#define PIN_OD      (1u << 3)                   // open drain: 1 in PINS_OUT pulls low
#define PIN_L0A     1u
#define PIN_L0B     2u
#define PIN_L1A     3u
#define PIN_L1B     4u
#define PARK_HOLD(l) (1u << 8 | (uint32_t)(l) << 10)
#define PARK_LOW    (2u << 8)                   // hold low from the next low phase (stretch a clock)
#define PARK_RELEASE (3u << 8)
#define SAFE_LOW    (1u << 11)                  // a polite halt waits until the pin reads low
#define SAFE_HIGH   (2u << 11)

// The mid-unit flag, uo[5]: high from the first edge of a unit to its last. A
// debugger's halt waits while it is high (the pin's safepoint condition).
// A protocol that needs uo[5], or whose own pins say it, does without.
#define BUSY UO(5)
static inline void busy_init(uint32_t hart) { PINS_PIN(5) = PIN_FW(hart) | SAFE_LOW; }

static inline void until(uint32_t t) { pe_wait(0, t); }
static inline uint32_t or_now(uint32_t t) {     // t, or now when t has passed: a late edge does not cut the next one short
    uint32_t now = cycle_now();
    return (int32_t)(now - t) > 0 ? now : t;
}
static inline void pause_for(uint32_t clocks) { pe_wait(0, cycle_now() + clocks); }

// The longest a polite halt may wait, in ms (up to 69 at 60 MHz); reset gives 2 ms
#define HALT_BOUND_MS(ms) csr_write(0x7c0, MSAFE_BOUND((ms) * (MHZ * 1000u) / 64))

// Hart 3's square wave on uo[6]: a change every 100 clocks, whatever the others do
static inline void reference(void) {
    PINS_PIN(6) = PIN_FW(3);
    uint32_t t = cycle_now(), v = 0;
    for (;;) {
        t += 100;
        pe_wait(0, t);
        PINS_OUT = v ^= UO(6);
    }
}

static inline void sleep_forever(void) { for (;;) pause_for(60000000); }
