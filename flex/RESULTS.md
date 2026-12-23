# Results of the flexibility trial

Written by `report.py` from `results/`. The rules and the columns are explained in [README.md](README.md). "Longest wait" is the longest of the six halts: how long the debugger waited for the unit on the wire to end.

Round 6753012 of drand, 2026-12-23 10:23:00 UTC, gave `b1f9f5b1b791763cc5f8331750400d686b0e35ae6c7b836d981b6247a79c3c3a`.

**The trial: 24 of 24** speak, pause and refuse a wrong bit. Of the other 58 in the drawn order, 0 were attempted and 0 pass.

## The trial: the first 24 drawn

| # | Decoder | Protocol | speaks | pauses | wrong bit | longest wait (µs) | What the chip does |
|---|---|---|---|---|---|---|---|
| 1 | [`rc_encode`](p/rc_encode) | Remote control encoder | yes | yes | refused | 12,425 | PT2262 remote control encoder (Princeton Technology datasheet), at the 76 kHz oscillator of its infrared circuit: the encoder. |
| 2 | [`sdcard_sd`](p/sdcard_sd) | Secure Digital card (SD mode) | yes | yes | refused | 10,258 | SD card in SD mode (SD Physical Layer Simplified Specification: 400 kHz while identifying, up to 25 MHz after): the host, at 400 kHz throughout, on one data line. The bench is an SDHC card, which checks every CRC and keeps the block. |
| 3 | [`pca9571`](p/pca9571) | NXP PCA9571 | yes | yes | refused | 162 | NXP PCA9571 output expander over I2C (its datasheet; UM10204, standard mode, 100 kHz): the host. The bench is the expander. |
| 4 | [`am230x`](p/am230x) | Aosong AM230x/DHTxx/RHTxx | yes | yes | refused | 5,544 | Aosong AM2302 (DHT22) humidity and temperature sensor, single-wire bus (its datasheet): the sensor. The bench is the host, which asks for a reading with a 2 ms start pulse. |
| 5 | [`stepper_motor`](p/stepper_motor) | Stepper motor position / speed | yes | yes | refused | 1,683 | Step and direction for a stepper motor driver (TI DRV8825: pulses of 1.9 us or more, up to 250 kHz): the controller, at 50,000 steps a second. A halt waits for the end of the move: a motor stopped dead between two steps loses its place. |
| 6 | [`rgb_led_spi`](p/rgb_led_spi) | RGB LED string decoder (SPI) | yes | yes | refused | 20 | WS2801 RGB LED string (World Semi datasheet: clock up to 25 MHz, 500 us of low clock latches): the controller, at 7.5 MHz. |
| 7 | [`tca6408a`](p/tca6408a) | Texas Instruments TCA6408A | yes | yes | refused | 426 | TI TCA6408A input and output expander over I2C (SCPS192; UM10204, standard mode, 100 kHz): the host. The bench is the expander. |
| 8 | [`swim`](p/swim) | STM8 SWIM bus | yes | yes | refused | 5,733 | SWIM, the STM8's single-wire debug port (ST UM0470, low speed: 22 clocks of 8 MHz a bit): the programmer. The bench is an STM8 with 16 bytes of RAM at address 0. |
| 9 | [`dsi`](p/dsi) | Digital Serial Interface | yes | yes | refused | 19,296 | DSI, the Digital Serial Interface of lighting ballasts (Tridonic; 1200 baud Manchester, as sigrok's decoder times it): the controller. |
| 10 | [`seven_segment`](p/seven_segment) | 7-segment display | yes | yes | refused | 764 | Seven-segment display, common cathode, 1 ms a digit (a display's usual refresh; it has no standard): the driver. |
| 11 | [`graycode`](p/graycode) | Gray code and rotary encoder | yes | yes | refused | 1,263 | A rotary encoder: two-bit Gray code in quadrature (no standard; 50,000 steps a second, a fast optical encoder): the encoder. |
| 12 | [`eeprom93xx`](p/eeprom93xx) | 93xx Microwire EEPROM | yes | yes | refused | 225 | 93C66 EEPROM over Microwire (Microchip 93LC66: 1 MHz at 3.3 V): the host, at 500 kHz. The bench is the EEPROM; it takes 100 us to program a word (a real one takes milliseconds). |
| 13 | [`enc28j60`](p/enc28j60) | Microchip ENC28J60 | yes | yes | refused | 25 | Microchip ENC28J60 Ethernet controller over SPI (its datasheet: mode 0, up to 20 MHz; the errata want at least 8): the host, at 10 MHz. The bench is the controller. |
| 14 | [`eeprom24xx`](p/eeprom24xx) | 24xx I²C EEPROM | yes | yes | refused | 1,470 | 24LC64 I2C EEPROM (Microchip datasheet; UM10204, standard mode, 100 kHz): the host. The bench is the EEPROM, busy for 1 ms after a page write. |
| 15 | [`t55xx`](p/t55xx) | RFID T55xx | yes | yes | refused | 11,687 | T5557/ATA5577 RFID tags at 125 kHz (Atmel datasheet: standard write mode, 16 to 31 field clocks for a 0, 48 to 63 for a 1): the writer. |
| 16 | [`tlc5620`](p/tlc5620) | Texas Instruments TLC5620 | yes | yes | refused | 37 | Texas Instruments TLC5620 quad DAC (datasheet: 1 MHz clock, 11-bit words, LOAD and LDAC): the controller, at 1 MHz. |
| 17 | [`z80`](p/z80) | Zilog Z80 CPU | yes | yes | refused | 19 | The bus of a Z80 processor (Zilog UM0080; a Z84C00 may run at any clock up to 6 MHz): the processor, at 500 kHz (at 1 MHz this firmware did not keep the exact number of clocks an instruction takes). It runs a program from the bench's memory that pushes and pops every register. The chip has no pins for the address: two 74HC574 registers outside it hold that, the bench models them, and the judge sees data and control only. |
| 18 | [`hdcp`](p/hdcp) | HDCP over HDMI | yes | yes | refused | 43,043 | HDCP 2.2 on HDMI's DDC bus (Digital Content Protection LLC, "HDCP 2.2 on HDMI", section 2.14; 100 kHz I2C): the display's side of the message exchange, with no cryptography: the payload stands where the certificate, random numbers and hashes go. sigrok's HDCP decoder names the messages and its I2C decoder reads the payload. The bench is the source. |
| 19 | [`mrf24j40`](p/mrf24j40) | Microchip MRF24J40 | yes | yes | refused | 5 | Microchip MRF24J40 IEEE 802.15.4 radio over SPI (its datasheet: mode 0, up to 10 MHz): the host, at 10 MHz. The bench is the radio; what it sends comes back. |
| 20 | [`ds1307`](p/ds1307) | Dallas DS1307 | yes | yes | refused | 2,152 | Dallas DS1307 real-time clock (its datasheet; 100 kHz I2C): the clock chip. The bench is the host: it sets the control register and reads time and RAM. |
| 21 | [`mlx90614`](p/mlx90614) | Melexis MLX90614 | yes | yes | refused | 352 | Melexis MLX90614 infrared thermometer (its datasheet; SMBus word read with a check byte, 100 kHz): the sensor. The bench is the host. sigrok's MLX90614 decoder reads a temperature only when the host sends address byte 0x00 again before the data, as in sigrok's own capture of a real sensor; the datasheet's read (0xB5) is judged by its I2C decoder. |
| 22 | [`iec`](p/iec) | Commodore bus | yes | yes | refused | 1,038 | Commodore's serial IEEE-488 bus (IEC; timing from the "Commodore 64 Programmer's Reference Guide", serial bus timing): the computer, as talker and as listener. The bench is disk drive 8, which keeps what channel 2 gets and gives it back. |
| 23 | [`mdio`](p/mdio) | Management Data Input/Output | yes | yes | refused | 28 | MDIO, the management interface of Ethernet PHYs (IEEE 802.3 clauses 22 and 45; MDC at 2.5 MHz, its limit): the station (MAC) side. The bench is the PHY. |
| 24 | [`ook`](p/ook) | On-off keying | yes | yes | refused | 24,044 | On-off keying with Manchester code, as the keying input of a 433 MHz transmitter sees it (no standard fixes a rate; 4 kbit/s): the transmitter. |

## The brief's own suggestions, not drawn

| # | Decoder | Protocol | speaks | pauses | wrong bit | longest wait (µs) | What the chip does |
|---|---|---|---|---|---|---|---|
|  | [`jtag`](p/jtag) | JTAG | yes | yes | refused | 47 | JTAG (IEEE 1149.1), the probe. The bench is a TAP with IDCODE, a 32-bit user register and BYPASS. |
|  | [`swd`](p/swd) | Serial Wire Debug | yes | yes | refused | 60 | Serial Wire Debug (ARM IHI 0031, ADIv5), the probe. The bench is a target: a debug port and a memory access port. |
|  | [`ps2`](p/ps2) | PS/2 | yes | yes | refused | 714 | PS/2 (IBM's keyboard interface), the keyboard. The bench is the host: it takes the codes, and twice holds the clock, asks to send and gives the keyboard a command (0xED, then the lamps), which must answer 0xFA. |

## The rest, in the drawn order

| # | Decoder | Protocol | speaks | pauses | wrong bit | longest wait (µs) | What the chip does |
|---|---|---|---|---|---|---|---|
| 25 | `modbus` | Modbus RTU over RS232/RS485 | not attempted | | | | |
| 26 | `dcf77` | DCF77 time protocol | not attempted | | | | |
| 27 | `wiegand` | Wiegand interface | not attempted | | | | |
| 28 | `tdm_audio` | Time division multiplex audio | not attempted | | | | |
| 29 | `xfp` | 10 Gigabit Small Form Factor Pluggable Module (XFP) | not attempted | | | | |
| 30 | `ade77xx` | Analog Devices ADE77xx | not attempted | | | | |
| 31 | `jtag_stm32` | Joint Test Action Group / ST STM32 | not attempted | | | | |
| 32 | `em4100` | RFID EM4100 | not attempted | | | | |
| 33 | `cec` | HDMI-CEC | not attempted | | | | |
| 34 | `sda2506` | Siemens SDA 2506-5 | not attempted | | | | |
| 35 | `midi` | Musical Instrument Digital Interface | not attempted | | | | |
| 36 | `rtc8564` | Epson RTC-8564 JE/NB | not attempted | | | | |
| 37 | `cfp` | 100 Gigabit C form-factor pluggable | not attempted | | | | |
| 38 | `pwm` | Pulse-width modulation | not attempted | | | | |
| 39 | `nrf24l01` | Nordic Semiconductor nRF24L01(+) | not attempted | | | | |
| 40 | `avr_pdi` | Atmel Program and Debug Interface | not attempted | | | | |
| 41 | `aud` | Advanced User Debugger | not attempted | | | | |
| 42 | `edid` | Extended Display Identification Data | not attempted | | | | |
| 43 | `ds243x` | Maxim DS2432/3 | not attempted | | | | |
| 44 | `em4305` | RFID EM4205/EM4305 | not attempted | | | | |
| 45 | `sdcard_spi` | Secure Digital card (SPI mode) | not attempted | | | | |
| 46 | `arm_tpiu` | ARM Trace Port Interface Unit | not attempted | | | | |
| 47 | `ssi32` | Synchronous Serial Interface (32bit) | not attempted | | | | |
| 48 | `qi` | Qi charger protocol | not attempted | | | | |
| 49 | `rfm12` | HopeRF RFM12 | not attempted | | | | |
| 50 | `amulet_ascii` | Amulet LCD ASCII | not attempted | | | | |
| 51 | `avr_isp` | AVR In-System Programming | not attempted | | | | |
| 52 | `ds2408` | Maxim DS2408 | not attempted | | | | |
| 53 | `nes_gamepad` | Nintendo Entertainment System gamepad | not attempted | | | | |
| 54 | `maple_bus` | SEGA Maple bus | not attempted | | | | |
| 55 | `mxc6225xu` | MEMSIC MXC6225XU | not attempted | | | | |
| 56 | `ir_rc5` | IR RC-5 | not attempted | | | | |
| 57 | `lpc` | Low Pin Count | not attempted | | | | |
| 58 | `ook_oregon` | Oregon Scientific | not attempted | | | | |
| 59 | `jtag_ejtag` | Joint Test Action Group / EJTAG (MIPS) | not attempted | | | | |
| 60 | `ac97` | Audio Codec '97 | not attempted | | | | |
| 61 | `lin` | Local Interconnect Network | not attempted | | | | |
| 62 | `usb_power_delivery` | USB Power Delivery | not attempted | | | | |
| 63 | `st7735` | Sitronix ST7735 | not attempted | | | | |
| 64 | `pan1321` | Panasonic PAN1321 | not attempted | | | | |
| 65 | `mcs48` | Intel MCS-48 | not attempted | | | | |
| 66 | `cc1101` | Texas Instruments CC1101 | not attempted | | | | |
| 67 | `arm_itm` | ARM Instrumentation Trace Macroblock | not attempted | | | | |
| 68 | `adns5020` | Avago ADNS-5020 | not attempted | | | | |
| 69 | `ieee488` | IEEE-488 GPIB/HPIB/IEC | not attempted | | | | |
| 70 | `miller` | Miller encoding | not attempted | | | | |
| 71 | `ir_rc6` | IR RC-6 | not attempted | | | | |
| 72 | `x2444m` | Xicor X2444M/P | not attempted | | | | |
| 73 | `morse` | Morse code | not attempted | | | | |
| 74 | `adf435x` | Analog Devices ADF4350/1 | not attempted | | | | |
| 75 | `ds28ea00` | Maxim DS28EA00 1-Wire digital thermometer | not attempted | | | | |
| 76 | `atsha204a` | Microchip ATSHA204A | not attempted | | | | |
| 77 | `max7219` | Maxim MAX7219/MAX7221 | not attempted | | | | |
| 78 | `nunchuk` | Nintendo Wii Nunchuk | not attempted | | | | |
| 79 | `microwire` | Microwire | not attempted | | | | |
| 80 | `flexray` | FlexRay | not attempted | | | | |
| 81 | `spdif` | Sony/Philips Digital Interface Format | not attempted | | | | |
| 82 | `arm_etmv3` | ARM Embedded Trace Macroblock v3 | not attempted | | | | |
