// The HDCP port of a display (HDMI's DDC bus, I2C address 0x3a): an HDCP 2.2
// receiver as the source sees it on the wire. It takes the source's messages
// at offset 0x60, says in RxStatus how long its answer is, and gives the
// answer at 0x80. No cryptography: the payload stands where the certificate,
// the random numbers and the hashes go.
#include "flex.h"
#include "i2c_dev.h"
static const uint8_t data[16] = {DRAW_BYTES};
static uint32_t offset, sent;
static volatile uint32_t id, size;              // the answer that is waiting: its message id and length, 0 for none
static uint32_t in_id, in_len;
volatile uint32_t in_crc = ~0u, messages;       // CRC-32 over everything the source sent as messages

static uint32_t i2c_select(uint32_t a) { sent = 0; return a >> 1 == 0x3a; }

static uint32_t i2c_put(uint32_t n, uint32_t b) {
    if (n == 0) { offset = b; in_len = 0; return 1; }
    if (offset != 0x60) return 0;
    if (n == 1) in_id = b;
    in_len = n;
    in_crc = pe_crc(in_crc ^ b, 0xedb88320u, 8, 0);
    return 1;
}
static uint32_t i2c_get(uint32_t n) {
    if (offset == 0x80) {
        sent = n + 1;
        if (n == 0) return id;
        if (id == 3 && n > 530) return n == 531 ? 2 : 0;        // RxCaps ends the certificate message: version 2, no repeater
        return n < size ? data[(n - 1) & 15] : 0;
    }
    uint32_t a = offset + n;
    return a == 0x50 ? 4 : a == 0x70 ? size & 255 : a == 0x71 ? size >> 8 : 0;      // HDCP2Version: 2.2; RxStatus
}
static void i2c_done(void) {
    if (in_len) {
        messages++;
        id = in_id == 2 ? 3 : in_id == 5 ? 7 : in_id == 9 ? 10 : 0;     // AKE_Init: the certificate; stored km: H'; LC_Init: L'
        size = id == 3 ? 534 : id ? 33 : 0;
        in_len = 0;
    } else if (sent && sent >= size && offset == 0x80)
        size = 0;
}

void hart_main(uint32_t hart) {
    if (hart == 3) reference();
    if (hart) sleep_forever();
    busy_init(0);
    HALT_BOUND_MS(60);
    i2c_device(0);
}
