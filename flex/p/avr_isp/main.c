// An in-system programmer for AVR microcontrollers, on their SPI pins: SCK
// uio[5] at 125 kHz (the chip runs at 1 MHz from the factory and wants less
// than a quarter of that), MOSI uo[3], MISO ui[7], RESET uio[6]. Identifies an
// ATmega88, erases it, writes the payload to a page of its flash, reads it back.
#include "flex.h"
#define HALF  240u
#define SCK   UIO(5)
#define RESET UIO(6)
#define MOSI  UO(3)
static const uint8_t data[16] = {DRAW_BYTES};
volatile uint32_t differ, refused, signature, rounds;

static uint32_t t;
static uint32_t byte(uint32_t v) {              // the chip samples on the rise and answers after the fall
    uint32_t in = 0;
    for (uint32_t i = 0; i < 8; i++, v <<= 1) {
        uint32_t o = BUSY | (v & 0x80 ? MOSI : 0);
        PINS_OUT = o;
        until(t += HALF);
        in = in << 1 | UI_IN(7);
        PINS_OUT = o | SCK;
        until(t += HALF);
    }
    return in;
}
// An instruction is four bytes; the chip repeats each while the next one goes
// out, and what was asked for comes with the fourth.
static uint32_t instruction(uint32_t a, uint32_t b, uint32_t c, uint32_t d) {
    t = cycle_now() + 60;
    byte(a);
    refused += byte(b) != a;
    refused += byte(c) != b;
    a = byte(d);
    PINS_OUT = 0;
    pause_for(US(20));
    return a;
}
void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    PINS_PIN(3) = PIN_FW(0);
    PINS_OUT = RESET;
    PINS_PIN(13) = PINS_PIN(14) = PIN_FW(0) | PIN_DIR;
    busy_init(0);
    pause_for(US(100));
    for (;;) {
        PINS_OUT = 0;                           // reset, and 20 ms for the chip to settle
        pause_for(US(20000));
        instruction(0xac, 0x53, 0, 0);          // programming enable
        signature = 0;
        for (uint32_t i = 0; i < 3; i++)
            signature = signature << 8 | instruction(0x30, 0, i, 0);
        instruction(0x50, 0, 0, 0);             // the three fuse bytes
        instruction(0x58, 8, 0, 0);
        instruction(0x50, 8, 0, 0);
        instruction(0xac, 0x80, 0, 0);          // chip erase, 9 ms
        pause_for(US(9000));
        for (uint32_t i = 0; i < 16; i++)       // the page buffer: low and high byte of a word
            instruction(i & 1 ? 0x48 : 0x40, 0, i >> 1, data[i]);
        instruction(0x4c, 0, 0x40, 0);          // write it to the page at word 0x40, 4.5 ms
        pause_for(US(4500));
        for (uint32_t i = 0; i < 16; i++)
            differ += instruction(i & 1 ? 0x28 : 0x20, 0, 0x40 + (i >> 1), 0) != data[i];
        rounds++;
        PINS_OUT = RESET;                       // the chip runs what it was given
        pause_for(US(1000));
    }
}
