# Fermata for firmware authors

What a program sees: the harts, the instructions, the memory map, the I/O
registers, the debug features and the toolchain. The blocks' contracts are in
`docs/blocks/`; the design and its reasons in `docs/architecture.md`.

## 1. Harts

Four RV32EC harts (hart IDs 0-3, `mhartid`) share one pipeline in a fixed
rotation: each instruction takes exactly 4 clocks (60 MHz: 15 M instructions
a second per hart), with no caches, stalls, interrupts or branch prediction,
so a program's timing is its instruction count. `pe.wait` is the only
instruction that holds. Every hart starts at 0x0001_0000 after reset; on the
chip as built every hart leaves reset halted, waiting for the debugger to load
the firmware and resume it (`docs/architecture.md` section 3.2).

All harts run in machine mode. There are no interrupts and no trap vectors:
a fault (illegal instruction, misaligned or out-of-range access, `ecall`, an
`ebreak` without `dcsr.ebreakm`) halts the hart with `dcsr.cause` 7 and
`dpc` at the faulting instruction, and the debugger is the trap handler. No
fault address or reason is recorded (there is no `mtval` or `mcause`); the
debugger reads the instruction at `dpc` to tell them apart.

## 2. Instructions

RV32E (16 registers) with the C extension. Of the privileged instructions
only `ebreak`, `ecall` and `wfi` (a no-op) exist; `mret` and the rest are
illegal. Every MISC-MEM encoding with funct3 0 (`fence` with any `fm`,
`pred` and `succ`, `fence.tso` included) or 1 (`fence.i`) is a no-op
(firmware cannot write the instruction SRAM, and nothing caches); other
funct3 values are illegal. Three custom instructions use opcode custom-0
(`0001011`), R-type:

| Instruction | funct3 | funct7 | Effect |
|---|---|---|---|
| `pe.wait rd, rs1, rs2` | 0 | 0 | hold until `(events & rs1) != 0`, or, unless `rs2` is `x0`, until `cycle - rs2 >= 0` (signed); `rd = events & rs1` (0 when the deadline fired) |
| `pe.crc rd, rs1, rs2` | 1 | `{0, msb, 0, 0, n}` | `rd` = n steps of a CRC with state `rs1` and polynomial `rs2`; n = 1, 2, 4, 8 for funct7[1:0] = 0-3; funct7[4] = 1 shifts left (MSB first) |
| `pe.safe` | 2 | 0 | a safepoint poll: halts here if a halt is pending and the hart is in firmware mode (section 6); otherwise a no-op |

`pe.crc` never sees data: firmware XORs it into the state first. For a
reflected CRC of width w the register sits in bits [w-1:0] with the reflected
polynomial (CRC-16/USB: `c = pe_crc(c ^ byte, 0xa001, 8, 0)`); for an
MSB-first CRC of width w it sits in bits [31:32-w] with the normal polynomial
shifted left by 32 - w (`docs/blocks/crc.md`).

`events` (16 bits) are the I/O block's levels: lane 0 [3:0] and lane 1 [7:4]
(each {mailbox full, unit ended, TX FIFO has room, RX FIFO has data}), the
six pin-event flags [13:8].

## 3. CSRs

| CSR | Name | Notes |
|---|---|---|
| 0x301 | `misa` | 0x4080_0014: RV32, C, E, X |
| 0x300 | `mstatus` | reads 0x1800 (MPP = M); writes ignored |
| 0xf11-0xf14 | `mvendorid`, `marchid`, `mimpid`, `mhartid` | `mhartid` = 0-3, the others 0 |
| 0xc00, 0xb00 | `cycle`, `mcycle` | the chip's cycle counter, shared by all harts; it keeps counting in Debug Mode |
| 0xc80, 0xb80 | `cycleh`, `mcycleh` | read 0 |
| 0x7a0 | `tselect` | reads 0: one trigger per hart |
| 0x7a1, 0x7a2, 0x7a4 | `tdata1`, `tdata2`, `tinfo` | the hart's trigger: type 2 (execute address) or type 7 (`tmexttrigger`, wire events); written in Debug Mode only (`docs/blocks/safepoint.md`) |
| 0x7c0 | MSAFE | FW [0], SAFESTEP [1], FORCED [2], BOUND [31:16] (64-clock steps; 1875 = 2 ms at reset) |
| 0x7b0, 0x7b1 | `dcsr`, `dpc` | Debug Mode only |
| 0xbff | `dmdata0` | Debug Mode only: the debug module's data register |

## 4. Memory map

| Address | Size | What |
|---|---|---|
| 0x0000_0000 - 0x0000_07ff | 2 KB | data SRAM: `.rodata`, `.data`, `.bss`, then four 256-byte stacks from the top (hart h below 0x800 - 256 h) |
| 0x0001_0000 - 0x0001_0fff | 4 KB | instruction SRAM; firmware cannot load or store here (a fault), the debugger can |
| 0xffff_f800 - 0xffff_ffff | 2 KB | I/O, 32-bit accesses only |

Both SRAMs are reachable from `x0` with a 12-bit offset (`lw a0, 4(x0)`,
`sw a0, -0x800(x0)`).

## 5. I/O registers

Byte address = 0xffff_f800 + 4 x word. `fw/common/fermata.h` names them.

| Words | Block | Contract |
|---|---|---|
| 0x00-0x1f | pins, ownership, events: per-hart OUT, IN, OWN, LANEIN, EVSTAT, EV0-5, PIN0-15 | `docs/blocks/pins.md` |
| 0x20-0x3f | lane 0 (low-speed USB on `uio[0-1]`) | `docs/blocks/lane.md` |
| 0x40-0x5f | lane 1 (10BASE-T: `uo[0-1]` out, `ui[3]` in) | `docs/blocks/lane.md` |

A read has no side effect except RXD's pop; the I/O block sees an
instruction's write or pop only when the instruction completes.

## 6. Halts and safepoints

A debugger halt, a wire trigger and a safe step are *polite*: they take
effect at the first instruction where every lane and pin the hart owns is
between units, or when MSAFE.BOUND runs out (MSAFE.FORCED records that). With
MSAFE.FW = 1 a polite halt also waits for `pe.safe` or `pe.wait`. An `ebreak`,
an execute trigger and a default step are *exact*. While its owner is halted,
a lane keeps answering by its park actions (a USB lane NAKs and still takes
SETUPs) and each pin follows its park rule. Firmware declares ownership
(PINS_OWN, each PINn's owner) and park rules before it uses a resource.

## 7. Toolchain

    fw/build.sh fw/<image>          # clang -march=rv32ec -mabi=ilp32e, lld

builds `fw.elf`, `fw.dis` and the SRAM images (`imem_even.hex`,
`imem_odd.hex`, `dmem.hex`) from `fw/common/crt0.S` and the image's `*.c`.
An image may ask for `-Os` or `-Oz` in a file `OPT` (the instruction SRAM
holds 4 KB). `fw/common/fermata.h` wraps the custom instructions (`pe_wait`,
`pe_wait_ev`, `pe_crc`, `pe_safe`), the CSRs and the I/O registers.
`fw/common/crt0.S` gives each hart its stack, lets hart 0 clear `.bss`, and
calls `hart_main(hartid)`.

The debug port loads the firmware (`sim/live_spike.py --load`, OpenOCD's
`load_image`; `harness/dm_driver.py` without OpenOCD), so the chip needs no
loader.

## 8. Example programs

| Image | Harts | Shows |
|---|---|---|
| `fw/spike` | all four count; hart 0 on the GPIO pins | the barrel, `pe.wait` deadlines |
| `fw/safept` | hart 1 owns lane 1, hart 2 in firmware mode, hart 3 a trigger target | polite, forced and exact halts, safe steps, both trigger types |
| `fw/hid` | hart 0: a low-speed USB HID device | the lane's automatic replies, armed packets, control transfers |
| `fw/act1` | hart 0 USB HID, hart 1 10BASE-T (ARP, ping) | two protocols on two harts, each halted without disturbing the other |
| `fw/act2` | hart 0 i2c-tiny-usb, hart 1 I2C master, hart 2 an LM75 | three harts, open-drain pins shared inside the chip, clock stretching while halted |
| `fw/gallery` | hart 0 UART (lane 0), hart 1 SPI master (pins), hart 2 CAN 2.0A (lane 1), hart 3 WS2812 | protocols the chip was not designed for; a pin as a safepoint condition (SPI's CS); a hand-scheduled loop timed to the clock (`ws_send`) |
| `fw/gallery2` | hart 0 DALI (lane 0, Manchester), hart 1 DMX512 (lane 1), hart 2 IR NEC (pin), hart 3 1-Wire master (open drain) | more protocols; `pe.crc` for Dallas CRC-8 |

Shared code: `fw/common/usb_dev.c` (a USB device with class hooks),
`hid_class.c`, `tiny_class.c`, `eth_dev.c`, `i2c_master.c`, `lm75.c`.

## 9. Adding a protocol

`flex/p/` holds 85 small programs to start from, each with its test: hosts and
devices, from one bit a second to 12 Mbit/s. A new protocol is one directory
with two files.

1. `main.c` includes `flex.h` (pins, rates, `US()`, `HZ()`) and starts in
   `hart_main(hart)`. Hart 3 makes the reference square wave, unused harts
   sleep.
2. Pick what makes the bits. A **lane** codes and decodes NRZ, NRZI, Manchester
   or raw pairs at a set rate or on a clock line, up to 15 Mbit/s with 16 bits
   prepared at a time; `lib/spi_host.h` and `lib/uart_out.h` are ready made.
   **Firmware on pins** does the rest: `until(t)` holds each edge to a clock,
   and a loop of 25 instructions leaves time for a change every 1.7 us.
3. Say where the protocol may rest. `busy_init(hart)` makes a pin the
   safepoint condition; raise `BUSY` before a unit begins and lower it when the
   wire is at rest. A lane counts as busy by itself while it sends or receives.
   `HALT_BOUND_MS(n)` allows longer units than the 2 ms after reset.
4. `t.py` names the pins and sigrok's decoder (`JUDGE`), plays the other side
   (`peers_`, with ready-made I2C, SPI, 1-Wire and UART peers in `peers.py`) and
   compares what the decoder read with the payload (`check`).

`python3 flex/run.py <name> --keep` runs it and leaves the waveform and the
decoder's text in `flex/build/`. A protocol outside the draw takes a fixed
payload.
