# Block spec: `fermata_pins`, pins, ownership and wire events

Version 1.3, 2026-12-22 (1.3 adds LANEIN's select pins and `l_rx_sel`, and DIR on a lane's `uio` pin; 1.1, after the blind suite's first run: a lane pin ignores PARK; release on an open-drain `uo` pin shows 1; the hold-low rule's latency; 1.2: the reserved codes). The I/O block between the harts, the two lanes and
Tiny Tapeout's pins (`docs/architecture.md` section 3.5): every output pin
has a source, an owner, a park rule and a safepoint condition; open-drain
pins pull low when any part asks, so two harts can hold an I2C conversation
on two pins inside the chip; lanes take their inputs from any pin; six event
slots turn pin edges into `pe.wait` events and wire breakpoints. It also
holds the lanes' owners, and computes each hart's `res_safe` and each lane's
`parked`.

## 1. Pins

Pin index p: 0-7 are `uo[0-7]` (`uo[7]` is JTAG TDO and not configurable),
8-15 are `uio[0-7]`. Inputs: index 0-7 are `ui[0-7]`, 8-15 `uio[0-7]` (the
`uio` pads keep their input live while driving). `ui[0-2]` are JTAG TCK, TMS
and TDI. Every input is synchronised through two flops before firmware,
events or safepoint conditions see it (the lanes synchronise their own).
Every output and output enable leaves through a flop.

## 2. Registers (I/O words 0x00-0x1f, byte address 0xffff_f800 + 4 x word)

| Word | Name | Fields |
|---|---|---|
| 0x00 | OUT | the calling hart's own register: [6:0] for `uo[6:0]`, [15:8] for `uio[7:0]` |
| 0x01 | IN | read: [7:0] `ui`, [15:8] `uio`, synchronised |
| 0x02 | OWN | [2:0] lane 0's owner {enable, hart}, [6:4] lane 1's; read: [11:8] `res_safe` |
| 0x03 | LANEIN | input pin of lane 0's `rx_a` [3:0], lane 0's `rx_b` [7:4], lane 1's `rx_a` [11:8], `rx_b` [15:12]; chip select `rx_sel` of lane 0 [19:16], of lane 1 [23:20] |
| 0x04 | EVSTAT | [5:0] sticky event flags; write 1 to clear |
| 0x05-0x0a | EV0-EV5 | [3:0] pin, [5:4] edge (0 off, 1 rise, 2 fall, 3 either), [9:6] qualifier pin, [10] qualifier level, [11] qualifier enable |
| 0x10-0x1f | PIN0-PIN15 | per output pin p (PIN7 reads 0): [2:0] SRC, [3] OD, [4] DIR, [7:5] owner {enable [7], hart [6:5]}, [9:8] PARK, [10] PL, [12:11] SAFE |

Reset: OUT 0; LANEIN = lane 0 on `uio[0]`, `uio[1]` (8, 9) with select on
`uio[5]` (13), lane 1 on `ui[3]` (3) and `ui[4]` (4) with select on `ui[5]` (5); OWN 0; events off; every PIN 0 (firmware source, hart 0,
push-pull, `uio` pins inputs, no owner). With the reset values `uo[6:0]`
shows hart 0's OUT[6:0], as the spike's GPIO register did.

**SRC**: 0 firmware, 1 lane 0 `tx_a`, 2 lane 0 `tx_b`, 3 lane 1 `tx_a`, 4 lane 1
`tx_b`; 5-7 are reserved and act as 0.

## 3. A pin's output

- **Firmware, push-pull** (SRC 0, OD 0): the level is OUT[owner hart] bit p;
  a `uio` pin drives when DIR = 1.
- **Firmware, open-drain** (SRC 0, OD 1): the pin pulls low when any hart's
  OUT bit p is 1, and is released otherwise (a `uo` pin, which cannot release,
  drives 1).
- **Lane** (SRC 1-4, OD 0): the level is the lane output; a `uio` pin drives
  when the lane's `tx_oe` is 1, or always with DIR = 1 (a clock a lane makes
  must rest at its idle level between packets).
  With OD 1 (DIR ignored) the pin pulls low when the lane
  drives 0 with `tx_oe`.

**Park.** A pin is parked when its owner is enabled and that hart is halted.
A lane pin (SRC 1-4) always follows its lane, which parks by its own rules
(a USB lane keeps NAKing); its PARK field is ignored. For a firmware pin,
while parked, the owner's own contribution (its OUT bit) is replaced by the
park rule; other harts' open-drain pulls still count:

| PARK | Name | The owner's contribution |
|---|---|---|
| 0 | keep | unchanged |
| 1 | hold | level PL (open-drain: pull when PL = 0) |
| 2 | hold low from the next low phase | unchanged until the pin reads low (its synchronised input), then pull or drive low until the owner resumes; the hold reaches the pad through the output flop, so three clocks after the pad first reads low, and at once if it already reads low when the owner halts |
| 3 | release | open-drain: no pull (a `uo` pin, which cannot release, then shows 1 unless another hart pulls); push-pull: a `uio` pin stops driving, a `uo` pin drives PL |

**Safepoint condition.** SAFE 0: always; 1: the pin reads low; 2: the pin
reads high (a `uo` pin reads its own output); 3 is reserved and never safe,
so a wrong value cannot claim a safepoint (the halt then waits for the bound). It counts for the pin's owner.

## 4. Ownership and the core

- `parked` of lane L = its OWN enable and `dbg_halted` of its owner hart.
- `res_safe[h]` (registered) = the AND of `at_safe` of every lane owned by h
  and the SAFE condition of every pin owned by h; 1 when h owns nothing.

## 5. Events

Slot k fires (a one-clock pulse) on the configured edge of its pin, when its
qualifier is off or the qualifier pin is at the qualifier level (an I2C START:
SDA falling while SCL is high). A firing sets EVSTAT bit k. `ext_trig` =
{the six pulses, lane 1's `trig`, lane 0's `trig`}; the core's `pe.wait`
events = {2'b00, EVSTAT, lane 1's `ev`, lane 0's `ev`}.

## 6. Bus

As the lane's (`docs/blocks/lane.md` section 2): `raddr` in X, registered
data for W showing a W write of the same clock; OUT is addressed by the
accessing hart (`per_rhart` in X, `per_hart` in W).
