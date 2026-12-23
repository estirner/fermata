## How it works

Fermata is a programmable I/O processor whose protocols are firmware. Four RISC-V hardware threads (harts, RV32EC) share
one pipeline in a fixed rotation, so every instruction takes exactly 4 clocks at 60 MHz, and two programmable serial
lanes do the bit work: NRZ, NRZI or Manchester coding, bit stuffing, start-pattern hunting, CRC checks, clocked transfers
as master or target, and prepared replies. It has 4 KB of instruction SRAM and 2 KB of data SRAM.

Its idea is that you can stop any hart in gdb in the middle of a conversation with a real computer, and the conversation
survives. The halt waits for the protocol's next legal pause (a *safepoint*), the wire then keeps doing what the protocol
asks (a USB device answers NAK, a flash chip answers "busy", an I2C sensor stretches the clock), and the other harts do
not miss a clock.

Firmware in this repository speaks low-speed USB (HID, and an I2C adapter), 10BASE-T Ethernet (ARP and ping), I2C, UART,
SPI as a master and as a flash chip, I2S, CAN, DALI, DMX512, 1-Wire, WS2812 and the NEC remote code. After the chip was
frozen, a public random draw put 82 more protocols in order, and firmware for all of them passes (`flex/`).

## How to test

The chip boots with all four harts halted and its memories empty. Everything goes through JTAG: TCK on `ui[0]`, TMS on
`ui[1]`, TDI on `ui[2]`, TDO on `uo[7]` (TCK up to 10 MHz).

1. Set the clock to 60 MHz.
2. Make the demo board's RP2350 the JTAG adapter: run `fw/host/jtag_bridge.py` on it.
3. Build a program with `fw/build.sh fw/hello` (clang with the RISC-V target, and lld).
4. Start OpenOCD with `sim/openocd-fermata.cfg`, connect gdb, `load` and `continue`.

`fw/hello` sends "Fermata 0", "Fermata 1", ... at 1 Mbaud on `uo[2]` and a square wave on `uo[6]` that changes every 100
clocks. Halt hart 0 in gdb: the character on the wire finishes, the line idles, and the square wave does not move by one
clock. Continue, and the text goes on where it stopped. `test/test.py` does the same in simulation, on the RTL and on
the gate-level netlist.

## External hardware

None for `fw/hello`. For the other programs:

- USB (`fw/hid`, `fw/act2`): a USB socket with D+ on `uio[0]`, D- on `uio[1]`, and a 1.5 kOhm resistor from D- to
  `uio[2]` (the pull-up the firmware switches).
- 10BASE-T (`fw/act1`): an Ethernet jack with magnetics; TD+ and TD- from `uo[0]` and `uo[1]` through 47 Ohm each, with
  470 Ohm across the pair; a comparator from the receive pair to `ui[3]`.
- I2C, CAN and 1-Wire: pull-ups (and a CAN transceiver) on `uio[3]` to `uio[6]`.
- SPI flash (`fw/gallery3`): any SPI programmer on SCK `ui[4]`, MOSI `ui[5]`, CS `ui[6]`, MISO `uo[2]`.
