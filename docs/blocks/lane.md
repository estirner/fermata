# Block spec: `fermata_lane`, a programmable serial lane

Version 1.7, 2026-12-22 (1.7 says that RXLEN may change inside a chip select; 1.6 fixes five points the blind suite's round on 1.5 found open: what AVG truncates, when a pushed entry shows, when a reply starts, a Manchester pair with equal halves inside a unit, and what one clock behind means for `at_safe`; 1.5 adds what a real line and a clock line need: SE0LEN and the pair's held level, AVG, DUPLEX, CLKIN, CLKPOL, CLKOUT, ENDMODE 3 and `rx_sel`; every one of them is off when its field is 0, and the lane is then the 1.4 lane, proven in `formal/lane15`; 1.1 adds TXGO bit 19, flush; 1.4 adds the parameter FULL, lane 1 without the reply engine, for area; 1.3 counts a scheduled start against `at_safe`, found by proof 2; 1.2 states the transmit timing, when an entry leaves the TX FIFO, and that bits outside a register's fields read 0, after the blind suite's first run against the RTL). Fermata has two lanes. Lane 0 serves low-speed USB and
lane 1 10BASE-T in half duplex, but nothing in a lane is specific to either:
firmware chooses the line code, rate, start pattern, end rule, CRCs and the
automatic replies, so the same block can carry protocols the chip was not
designed for (CAN's any-level stuffing and MSB-first CRC, UART framing, DMX,
Manchester at other rates, and with a clock line SPI and its relatives as
master or target). Section 10 gives the settings.

References: USB 2.0 specification chapters 7 and 8 (NRZI, bit stuffing, SYNC,
EOP, PIDs, CRC5 and CRC16, inter-packet delay, the device's response time);
IEEE 802.3 clause 14 (10BASE-T: Manchester, preamble, SFD, TP_IDL, link
pulses); Greg Cook's CRC catalogue (CRC-5/USB, CRC-16/USB, CRC-32/ISO-HDLC).

## 1. Why the lane answers by itself

The core runs four harts in a fixed rotation, so a hart executes one
instruction every 4 clocks. At 60 MHz a low-speed USB bit is 40 clocks: 10
instructions. A device must start its reply 2 to 6.5 bit times after the end
of the host's packet (USB 2.0 section 7.1.18), which leaves a hart 20 to 65
instructions to see the token, decide, and start a packet whose CRC16 is
already computed. That is possible for a hart doing nothing else, and
impossible for a halted one, which must still NAK every poll. So the lane
holds the replies: a hart prepares them in advance (a NAK and an ACK, and the
next IN packet "armed" in the transmit FIFO), and the lane sends them on the
matching token while the hart runs or while it is halted.

| Transaction (host, then device) | Lane, hart running | Lane, hart halted (parked) |
|---|---|---|
| IN token to us, CRC5 good | armed packet if one is armed for this endpoint, else NAK (R0) | NAK (R0) |
| ... after our DATA packet | waits up to WINDOW for the host's handshake | (no DATA is sent while parked) |
| OUT token to us, then DATA | DATA goes to the RX FIFO; ACK (R1) if its CRC16 is good | NAK (R0) after the DATA |
| SETUP token to us, then DATA0 | DATA0's 8 bytes go to the mailbox; ACK (R1) if CRC16 good | the same (a SETUP may not be NAKed) |
| Token to another address | ignored | ignored |
| SE0 longer than RESET_LEN | bus-reset flag and event | the same |

Ethernet needs no automatic replies: a frame that arrives while lane 1 is
parked is dropped, which Ethernet allows, and the link-pulse generator keeps
the link up whether the hart runs or not.

## 2. Ports

| Port | Width | Dir | Meaning |
|---|---|---|---|
| `clk`, `rst_n` | 1 | in | clock; asynchronous active-low reset (every register to 0) |
| `cycle` | 16 | in | the chip's cycle counter, low 16 bits |
| `raddr` | 5 | in | read address (word within the lane), from the core's X stage |
| `addr` | 5 | in | access address in W |
| `re`, `we` | 1 | in | W read strobe (pops on RXD), W write strobe |
| `wdata` | 32 | in | W write data (32-bit writes only) |
| `rdata` | 32 | out | registered: the value at `raddr`, one clock after `raddr` |
| `rx_a`, `rx_b` | 1 | in | line inputs (USB: D+, D-; Ethernet: the comparator on `rx_a`; SPI: data on `rx_a`, clock on `rx_b`) |
| `rx_sel` | 1 | in | chip select, active low (ENDMODE 3 only) |
| `tx_a`, `tx_b` | 1 | out | line outputs (registered) |
| `tx_oe` | 1 | out | the lane drives the line (registered) |
| `parked` | 1 | in | the lane's owner hart is halted |
| `at_safe` | 1 | out | the lane is between units (section 7) |
| `trig` | 1 | out | one-clock pulse: a unit matched an entry with its trigger bit |
| `ev` | 4 | out | levels for `pe.wait`: {mailbox full, unit ended, TX space, RX data} |

`rdata` follows the core's bus rule: the value registered for an X read of
`raddr` reflects a W access in the same clock (a write's new value; for RXD,
the entry after the pop).

## 3. Bit timing and line codes

A 24-bit phase accumulator advances by RATE every clock; a *tick* is a clock
where it overflows. TX sends one symbol per tick (one bit for NRZ and NRZI,
one half-bit for Manchester). RX synchronises both inputs through two flops,
and samples at its own ticks; an edge on `rx_a` restarts the RX accumulator at
`RSPH << 20` while hunting, or when the accumulator's top four bits lie in
[WLO, WHI] (the resync window).

**Averaged edges (AVG = 1).** A jittered edge that restarts the phase passes
its whole error on. With AVG = 1 only the first edge after a pause (four or
more ticks with no edge) restarts it, and only while hunting; every other edge
inside the window moves it by a fraction of its error: the error is RSPH/16
minus the phase the accumulator reaches in that clock, that phase cut down to a
whole number of 1/256 symbols first; the difference is taken modulo 1 into
[-1/2, 1/2), and the phase moves by 1/8 of it while hunting and 1/64 inside a
unit. The edge's clock
still samples if its phase overflows. A phase pulled below 0 just after a tick
does not tick again until it passes 1.

**A differential pair (SE0LEN != 0).** The receiver's level follows `rx_a`
only while `rx_a` and `rx_b` differ; while they are equal it holds. A
crossover where both lines read low (USB allows 210 ns, TLST in section 7.1.4)
or both high then delays every edge alike and is not taken for a transition.
SE0LEN also sets how long both lines must be low to end a unit (section 4).

**A clock line (CLKIN = 1).** Ticks come from `rx_b`, synchronised, and not
from the accumulators. CLKPOL is the clock's level before the sampling edge:
the receiver samples `rx_a` when `rx_b` goes from CLKPOL to ~CLKPOL (SPI modes
0 and 3: CLKPOL 0; modes 1 and 2: CLKPOL 1), and the transmitter moves to its
next symbol when `rx_b` returns to CLKPOL. A start (TXGO, a scheduled start or
an owed reply) waits until `rx_b` is at CLKPOL, and with ENDMODE 3 until the
chip is selected; the first symbol then goes out at once. `rx_a` and `rx_b`
pass through equal synchronisers, so data that is stable from the sampling
edge until one clock after it is read correctly. The clock's levels must each
last at least two clocks.

**Making the clock (CLKOUT = 1, CODE 1 only).** Each bit takes two ticks of
the accumulator: `tx_a` = bit for both, `tx_b` = CLKPOL in the first half and
~CLKPOL in the second, so the peer samples at the middle of the bit. Idle, the
clock rests at IDLE_B (SPI mode 0: CLKPOL 0, IDLE_B 0; 1: 1, 0; 2: 1, 1; 3: 0,
1). With CLKIN = 1 as well, only the receiver follows `rx_b`: a master routes
its own clock pad back to `rx_b` and samples with the clock the peer saw.

| CODE | TX | RX |
|---|---|---|
| 0 RAW | each tick, `tx_a` = word bit 2k, `tx_b` = bit 2k+1 (two bits per symbol) | not supported |
| 1 NRZ | `tx_a` = bit; `tx_b` = the clock if CLKOUT, else ~bit if DIFFOUT, else IDLE_B | bit = `rx_a` at the tick |
| 2 NRZI | a 0 toggles the level, a 1 keeps it (USB); the level starts at IDLE_A for each packet; `tx_a` = level, `tx_b` = ~level if DIFFOUT | bit = 1 if `rx_a` at this tick equals `rx_a` at the previous tick, else 0 |
| 3 MAN | bit b: first half (`tx_a`, `tx_b`) = (~b, b), second half (b, ~b) | half-bit samples are paired; bit = the second sample; a pair with equal halves gives no bit and shifts the pairing by one half: while hunting this finds the pairing, and after a frame it keeps the idle line from adding a bit |

When not transmitting, (`tx_a`, `tx_b`) = (IDLE_A, IDLE_B) and `tx_oe` = 0,
except while the pulse generator fires (section 8).

**Bit stuffing.** STUFF = 0 turns it off. Otherwise, with STUFFANY = 0, after
STUFF consecutive 1 bits the transmitter inserts a 0 (USB: STUFF = 6); with
STUFFANY = 1, after STUFF consecutive equal bits it inserts the complement
(CAN: STUFF = 5). After a stuffed bit the run is 0 with STUFFANY = 0, and 1
with STUFFANY = 1 (the stuffed bit starts the next run, as CAN counts it). The
run starts at 0 at the start of each packet. If the last data bits of a packet
complete a run, the stuffed bit is still sent before the tail (USB requires
it before EOP). The receiver removes stuffed bits by the same rule; a stuffed
bit with the wrong value sets the unit's stuff-error flag. Stuffing applies to
every TX bit (including a SYNC the firmware sends) and to every RX bit after
the start pattern.

**Bit order.** MSB = 0 sends each TX word from bit 0 upward and packs RX bits
from bit 0 upward; MSB = 1 sends from the word's top valid bit down, and packs
RX words so that the first bit received is the most significant of the bits
in that word.

## 4. Receive

Firmware sets RXEN last, after the pattern and end rule: a lane that hunts
with a half-written configuration can start a unit on idle-line bits, and
with ENDMODE 1 that unit lasts until the next SE0.

RX runs when RXEN = 1 and the lane is not transmitting (half duplex: the
receiver ignores the line from the first TX symbol until 4 clocks after the
tail, and a unit in progress when TX starts is abandoned without an end
event). With DUPLEX = 1 RX runs whenever RXEN = 1, and a start abandons
nothing. While hunting, the last PLEN+1 received bits (PLEN 0..7, before
unstuffing) are compared with PATTERN's low PLEN+1 bits, the oldest bit in
PATTERN's bit 0; only bits received since hunting began count, so a
match needs at least PLEN+1 of them (hunting begins at reset, at each end
condition and when a transmission abandons a unit). A match starts a *unit*: bit 0 of the unit is the next bit
received, and `TSTART` takes `cycle`.

The unit ends by ENDMODE:

| ENDMODE | The unit ends |
|---|---|
| 0 | after RXLEN+1 bits (one word per unit, as a UART frame) |
| 1 | when `rx_a` and `rx_b` are both 0 for SE0LEN + 1 consecutive clocks, or two if SE0LEN < 2 (USB SE0) |
| 2 | after QUIET ticks with no edge on `rx_a` (Ethernet TP_IDL) |
| 3 | when `rx_sel`, synchronised, is high |

**Chip select (ENDMODE 3).** There is no start pattern: a unit starts when the
synchronised `rx_sel` falls (a lane enabled while it is already low waits for
the next fall), and the next bit received is its bit 0. Select must fall at
least two clocks before the first sampling edge. Four things differ from the
other end rules, because the peer expects its answer inside the unit:

- a full word is pushed one clock after its last bit, not when the next bit
  comes, so a unit of whole words ends with no entry of its own: `last` is set
  only on a partial word (or on a full one that completed in the clock select
  rose), and ENDED and UNIT tell the end;
- the action table is asked once, one clock after the unit's first word (its
  first RXLEN+1 bits) is complete, instead of at the end event. `type`,
  `pat_ok` and the CRC flags are those of the bits so far. REPLY works as in
  section 6 (DELAY counts from there); REPLY_NEXT and ACCEPT do nothing.
  Firmware may rewrite RXLEN inside the unit, for an 8-bit command followed by
  16-bit data: the word in progress then ends at the new length, which must
  not be shorter than what has already come, and the table is not asked again;
- TRIG pulses then, too: a wire breakpoint on a command;
- with CLKIN = 1 and CLKOUT = 0, select rising stops the transmitter at once,
  with no tail, drops an owed reply and a start that waits, and empties the TX
  FIFO unless a packet is still armed. Words for the next unit are written
  after it, and TXGO then waits for the next select.

At the end, `TEND` takes `cycle`, the lane returns to hunting, and the *end
event* happens; reply delays (section 6) count from it.

The end event happens one clock after the end condition, and works from the
unit's registered state.

**The RX FIFO.** Unit bits are packed into words of RXLEN+1 bits. Each full
word, and the last partial word of a unit, is pushed as an entry
`{err, crcb_ok, crca_ok, pat_ok, last, nbits-1 (4 bits), data (16 bits)}`
(bits 24..0: data [15:0], nbits-1 [19:16], last [20], pat_ok [21], crca_ok
[22], crcb_ok [23], err [24]); the status flags are meaningful in the last
word of a unit. A push to a full FIFO sets OVERRUN and drops the entry. A
word is not pushed when the lane is parked, when the unit's type entry has
QUIET = 1 (section 6), or when the unit is the data unit of an ACCEPT
(section 6). These are judged as each word is pushed, with the type taken
from the bits received so far (bits not yet received count as 0); a full
word is pushed when the next bit arrives or at the unit's end, so that the
unit's last word carries `last`. A pushed entry is in the FIFO two clocks
later: `ev`, STAT and RXD show it from then on.
Reading RXD returns the head entry with bit 31 set and pops it (the pop
happens with the W read strobe, and only if the value read in X was an
entry); reading an empty FIFO returns 0.

`err` = a stuff error, or (ENDMODE 1) a unit whose length is not a multiple
of 8 bits. With SE0LEN != 0 one extra bit is not an error: the first clocks of
an EOP, or a last bit stretched by hubs (USB 2.0 section 7.1.9.1), can pass a
sampling point. The extra bit is pushed like any other; firmware counts whole
bytes.

**Bus reset.** When both inputs are 0 for RESETLEN x 4 consecutive clocks
(RESETLEN != 0), the BUSRESET flag sets (sticky).

## 5. The matcher and the CRC checkers

The first 24 bits of a unit form `m[23:0]` (m[0] the first bit received,
regardless of MSB). At the end event:

- `type` = m[TOFF+3 : TOFF] (TOFF 0..20; m[TOFF] is the type's bit 0);
- `chk_ok` = 1, or with CHKNIB = 1, m[TOFF+7:TOFF+4] == ~m[TOFF+3:TOFF];
- `pat_ok` = ((m ^ MATCH0) & CARE0) == 0, and the unit has at least as many
  bits as CARE0's highest set bit + 1, and `chk_ok`;
- `arm_ok` = ((m ^ MATCH1) & CARE1) == 0 (the armed packet's own match).

**CRC A** (width CAW+1, up to 32) and **CRC B** (width CBW+1, up to 16) run
over every unit bit from bit CRCSTART on, in arrival order. At the unit's
start each state is all ones (INIT = 1) or zero. Per bit `b`:

- LSB mode (xMSB = 0): `f = s[0] ^ b; s = (s >> 1) ^ (f ? POLY : 0)` with the
  polynomial given reflected (CRC-16/USB: 0xA001);
- MSB mode (xMSB = 1): `f = s[W-1] ^ b; s = ((s << 1) ^ (f ? POLY : 0)) & mask`
  with the polynomial as written (CAN: 0x4599).

`crc_ok` is `s == RES` as last evaluated after a bit that brought the unit's
bit count to a multiple of 8, so a stray bit after the last byte (Ethernet's
TP_IDL can add one) does not spoil the check. The constants in section 9 are
in the register's own form.

## 6. The action table, replies and the mailbox

Sixteen entries, one per `type`, each 16 bits (ACT0..ACT7 hold two entries:
the even type in bits 15..0):

| Bits | Field | Meaning |
|---|---|---|
| 1:0 | RUN | action while the owner runs: 0 none, 1 REPLY, 2 REPLY_NEXT, 3 ACCEPT |
| 2 | RSEL_RUN | the reply register for RUN (R0 or R1) |
| 4:3 | PARK | action while parked, same codes |
| 5 | RSEL_PARK | the reply register for PARK |
| 6 | PAT | the action needs `pat_ok` |
| 7 | CRCSEL | the unit's CRC: 0 = A, 1 = B |
| 8 | NEEDCRC | the action needs the selected `crc_ok` |
| 9 | QUIET | do not push this unit to the RX FIFO |
| 10 | TRIG | pulse `trig` when this unit's conditions hold |

At the end event the lane takes the entry for `type`. Its *conditions hold*
when `pat_ok` (if PAT), the selected `crc_ok` (if NEEDCRC) and no stuff error.
If they hold, TRIG pulses `trig` for one clock, and the action (PARK if
`parked`, else RUN) runs:

- **REPLY**: after DELAY clocks the lane sends a reply (if the transmitter is
  busy then, the reply waits for it). Exactly: asked at clock E (the end event,
  whose `cycle` is TEND, or with ENDMODE 3 the clock after the first word's
  last bit), the reply starts at E + DELAY + 1 at the earliest, and its first
  symbol is on the line one clock after that. Running, if a packet is
  armed and `arm_ok`, the reply is the armed TX FIFO contents (the arm is used
  up); otherwise, and always when parked, it is the 16-bit word R[RSEL] as one
  16-bit TX word. A sent armed packet makes the lane *await* for WINDOW
  clocks from the packet's end if AWAITARM = 1; a unit that starts ends that
  await, and runs its own entry's action.
- **REPLY_NEXT**: the lane awaits the next unit for WINDOW clocks from the end
  event. If one starts in time, then when it ends, if its own entry's CRC
  condition holds (its CRCSEL, and its NEEDCRC), the lane sends R[RSEL] after
  DELAY clocks. Running, that next unit goes to the RX FIFO as usual (its own
  QUIET applies).
- **ACCEPT**: like REPLY_NEXT, but the next unit never goes to the RX FIFO; if
  its CRC condition holds and its length is MBLEN+1 bits (or, with SE0LEN !=
  0, one more), its bits 8..71
  replace the mailbox (byte k = unit bits 8+8k .. 15+8k, bit 8+8k the byte's
  LSB), MBFULL sets (a newer one replaces an unread one, as USB requires for
  SETUP), and the lane sends R[RSEL] after DELAY clocks. If the condition
  fails, nothing is stored and nothing is sent.

A unit that arrives while the lane awaits for REPLY_NEXT or ACCEPT is that
next unit, whatever its type; its own entry's action does not run. If the
window passes with no unit, the await ends with no reply.

The *mailbox* is MBOX0 (bytes 0-3, byte 0 in bits 7..0) and MBOX1 (bytes 4-7).
A write to MBOX1 clears MBFULL.

## 7. Transmit, arming, at-safepoint

**The TX FIFO** holds entries `{nbits-1 (4 bits), data (16 bits)}` written to
TXD. A write to a full FIFO sets TXOVF and is dropped.

**Start.** A write to TXGO starts the FIFO now (bit 16 = 0) or when `cycle`
equals bits 15..0 (bit 16 = 1). With bit 17 = 1 the write *arms* the FIFO
instead: the packet waits for a REPLY action with `arm_ok`. A write with bit
18 = 1 disarms. While armed, TXGO starts are ignored. A write with bit 19 = 1
empties the TX FIFO, unless the lane is transmitting (firmware replacing an
armed packet writes bits 18 and 19 together).

**Timing.** A packet's first symbol is on the line from the clock after its
start (the clock after the TXGO write's W strobe, after the TXGO cycle match,
or after an owed reply's DELAY runs out), and every symbol, the first
included, lasts its whole period: the phase accumulator starts at RATE with
the first symbol. `tx_oe` rises with the first symbol and falls when the last
symbol's period ends. A TXGO write with any of bits 16-19 set starts nothing
itself.

**Packet.** The lane sends FIFO entries back to back, each nbits long, in
order; when the FIFO is empty after an entry, it sends TAILN symbols from
TAIL (symbol k is (`tx_a`, `tx_b`) = (TAIL[2k], TAIL[2k+1]), one per tick)
and ends. An entry leaves the FIFO when its first symbol is sent (TXD's free
count and TXOVF follow from that), so firmware streaming a long packet writes
the next entry when TXD reports room. A FIFO that runs dry mid-packet
therefore ends the packet early:
that is the truncation of a forced or exact halt (`docs/architecture.md`
section 1.1). A reply word (R0, R1) is sent the same way, with the tail.

**At-safepoint.** `at_safe` = 1 when the lane is hunting (no unit in
progress), not transmitting, owes no reply (no DELAY count running), has no
start scheduled by a TXGO cycle (bit 16) or waiting for a peer's clock, and is not awaiting. An armed packet
does not count: it waits for its IN, and is not sent while parked. It is a
register, one clock behind those conditions: after a packet, for example, it
rises one clock after `tx_oe` falls.

The pulse generator gives way to a packet: a start during a pulse ends the
pulse.

**Collision.** With CD = 1, an edge on `rx_a` while transmitting sets COLL
(sticky), for half-duplex Ethernet where the receive pair is separate.

## 8. Pulse generator

With PEN = 1 and the lane not transmitting, every (PPER + 1) x 16 clocks the
lane drives (`tx_a`, `tx_b`) = (PSYM[0], PSYM[1]) with `tx_oe` = 1 for PW + 1
clocks (10BASE-T link pulse: about 100 ns positive every 16 ms). The period
counter restarts when a packet ends. It runs whether the owner runs or is
parked.

## 9. Registers

Word addresses within the lane (the I/O block maps lane 0 at I/O words
0x20-0x3f and lane 1 at 0x40-0x5f, i.e. byte addresses 0xffff_f880 and
0xffff_f900). Every register reads back what was written unless noted; bits
outside its named fields are not stored and read 0.

| Word | Name | Fields |
|---|---|---|
| 0x00 | CFG | [1:0] CODE, [4:2] STUFF, [5] STUFFANY, [6] MSB, [7] DIFFOUT, [8] IDLE_A, [9] IDLE_B, [10] RXEN, [12:11] ENDMODE, [13] CHKNIB, [14] AWAITARM, [15] CD |
| 0x01 | RATE | [23:0] phase increment per clock |
| 0x02 | HUNT | [7:0] PATTERN, [10:8] PLEN, [15:12] RSPH, [19:16] WLO, [23:20] WHI, [27:24] RXLEN, [28] AVG |
| 0x03 | TAIL | [15:0] TAIL symbols, [19:16] TAILN (0-8) |
| 0x04 | TIMES | [7:0] QUIET, [15:8] RESETLEN, [25:16] DELAY, [31:26] SE0LEN |
| 0x05 | WIN | [11:0] WINDOW, [22:16] MBLEN, [28] DUPLEX, [29] CLKIN, [30] CLKPOL, [31] CLKOUT |
| 0x06 | PULSE | [15:0] PPER, [19:16] PW, [21:20] PSYM, [22] PEN |
| 0x07 | CRCCFG | [4:0] CAW, [5] A INIT, [6] A MSB, [11:8] CBW, [12] B INIT, [13] B MSB, [20:16] CRCSTART |
| 0x08 | CRCA_POLY | [31:0] |
| 0x09 | CRCA_RES | [31:0] |
| 0x0a | CRCB | [15:0] POLY, [31:16] RES |
| 0x0b | MATCH0 | [23:0] |
| 0x0c | CARE0 | [23:0] CARE0, [28:24] TOFF |
| 0x0d | MATCH1 | [23:0] |
| 0x0e | CARE1 | [23:0] |
| 0x0f | REPLY | [15:0] R0, [31:16] R1 |
| 0x10-0x17 | ACT0-ACT7 | two 16-bit entries each (section 6) |
| 0x18 | TXD | write: push {[19:16] nbits-1, [15:0] data}; read: [3:0] free entries |
| 0x19 | TXGO | write: [15:0] start cycle, [16] at, [17] arm, [18] disarm, [19] flush; read: [0] busy, [1] armed |
| 0x1a | RXD | read: the head entry with [31] = 1, popped (section 4); 0 when empty |
| 0x1b | STAT | read: [3:0] RX entries, [4] OVERRUN, [5] TXOVF, [6] BUSRESET, [7] COLL, [8] MBFULL, [9] ENDED, [10] hunting, [11] tx busy, [12] armed, [13] awaiting, [14] at_safe; write 1 to bits 4-7 or 9 to clear them |
| 0x1c | TSTAMP | read: [15:0] TSTART, [31:16] TEND |
| 0x1d | UNIT | read, the last ended unit: [11:0] length in bits (saturates at 4095), [15:12] type, [16] pat_ok, [17] crca_ok, [18] crcb_ok, [19] arm_ok, [20] err |
| 0x1e | MBOX0 | read: mailbox bytes 0-3 |
| 0x1f | MBOX1 | read: mailbox bytes 4-7; write: clear MBFULL |

ENDED (sticky) sets at every end event. `ev` = {MBFULL, ENDED, TX FIFO not
full, RX FIFO not empty}.

FIFO depths are parameters: `TXD_DEPTH` and `RXD_DEPTH`, up to 8 (lane 0: 6
and 8, a whole low-speed packet with its SYNC out, and an OUT token with its
DATA packet in; lane 1: 2 and 2, streamed).

The parameter `FULL` (lane 0: 1; lane 1: 0) keeps or drops the reply engine.
With `FULL` = 0 the lane has no action table, no prepared replies, no arming,
no MATCH1/CARE1 and no CRC B: those registers ignore writes and read 0, TXGO
bit 17 is ignored, `arm_ok` reads 1 and `crcb_ok` 0, and every unit is pushed
to the RX FIFO (unless parked). A unit's end with `pat_ok` and no stuff error
pulses `trig`. Everything else (line codes, stuffing, hunting, end rules,
CRC A, the matcher MATCH0/CARE0, the FIFOs, timestamps, the pulse generator)
is the same. Lane 1 carries 10BASE-T, which needs no automatic replies, and
saves about 29,000 um2 (2026-11-14 measurement: 107,045 to 78,403).

## 10. Settings for the two protocols

**Low-speed USB, lane 0** (60 MHz; D+ on `rx_a`/`tx_a`, D- on `rx_b`/`tx_b`;
J = (0, 1), K = (1, 0)):

- CFG: CODE 2 (NRZI), STUFF 6, MSB 0, DIFFOUT 1, IDLE (0, 1), RXEN, ENDMODE 1,
  CHKNIB 1, AWAITARM 1.
- RATE = 2^24 / 40 (419430). HUNT: PATTERN 0x80 with PLEN 7 (SYNC: seven 0
  bits then a 1, oldest first), RSPH 8 (sample mid-bit), window WLO 0, WHI 15.
- TAIL: SE0, SE0, J: symbols (0,0), (0,0), (0,1), TAILN 3.
- TIMES: RESETLEN 38 (2.5 us), SE0LEN 16 (both lines low for 17 clocks, 283
  ns: longer than any crossover, 210 ns, and shorter than any EOP a receiver
  must take, 670 ns), DELAY 200 (the reply's SYNC starts 3.5 bit times after
  the host's EOP ends, and 3.3 to 4.5 over the EOP widths USB allows, measured
  in `sim/test_phy.py`; USB allows 2 to 6.5).
- WIN: WINDOW 720 (18 bit times), MBLEN 87 (PID + 8 bytes + CRC16).
- CRCCFG: A = CRC-5/USB (CAW 4, INIT 1, LSB, POLY 0x14, RES 0x06), B =
  CRC-16/USB (CBW 15, INIT 1, LSB, POLY 0xA001, RES 0xB001), CRCSTART 8.
- MATCH0/CARE0: the device address in m[14:8], CARE0 = 0x007f00, TOFF 0.
- MATCH1/CARE1: address and endpoint, m[18:8].
- REPLY: R0 = SYNC + NAK (0x5a80), R1 = SYNC + ACK (0xd280).
- Entries: IN (type 9) RUN REPLY R0, PARK REPLY R0, PAT, CRC A, NEEDCRC,
  QUIET; OUT (type 1) RUN REPLY_NEXT R1, PARK REPLY_NEXT R0, PAT, CRC A,
  NEEDCRC; SETUP (type 13) RUN and PARK ACCEPT R1, PAT, CRC A, NEEDCRC, QUIET;
  DATA0 (3) and DATA1 (11) CRC B, NEEDCRC (their CRC condition for
  REPLY_NEXT and ACCEPT); everything else none.

**10BASE-T, lane 1** (TD+ on `tx_a`, TD- on `tx_b`, the comparator on `rx_a`):

- CFG: CODE 3 (MAN), STUFF 0, MSB 0, IDLE (0, 0), RXEN, ENDMODE 2, CD 1.
- RATE = 2^24 / 3 (half-bit ticks every 3 clocks). HUNT: PATTERN 0xd5 with
  PLEN 7 (SFD), RSPH 13, AVG, window 0..15, RXLEN 15. The target phase 13/16
  puts the tick on the middle clock of the three; with 8 it falls on the last,
  and an edge one clock early hides it. `sim/test_phy.py`: every frame arrives
  with edges moved by up to 12 ns, and most at 13.5 ns (IEEE 802.3's limit).
- TAIL: TP_IDL, six half-bit symbols of (1, 0), TAILN 6.
- TIMES: QUIET 4 (a jittered 100 ns pulse can span three ticks).
- PULSE: PPER 59999 (16 ms), PW 5 (100 ns), PSYM (1, 0), PEN.
- CRCCFG: A = CRC-32/ISO-HDLC (CAW 31, INIT 1, LSB, POLY 0xEDB88320, RES
  0xDEBB20E3), CRCSTART 0.
- Entries: none needed; TRIG on a frame type can set a wire breakpoint.

**SPI target** (data in on `rx_a`, SCK on `rx_b`, chip select on `rx_sel`,
data out on `tx_a`, driven only while the lane transmits):

- CFG: CODE 1, MSB 1, RXEN, ENDMODE 3; WIN: DUPLEX, CLKIN, CLKPOL by mode;
  HUNT: RXLEN 7; CARE0 0xff, MATCH0 the command with its first bit in bit 0.
- An entry for the command's first four bits with REPLY, PAT answers it on the
  next bit: the armed packet, or R0/R1 (always those while parked, so a halted
  flash chip can still answer a status read with "busy"). Commands that need
  the hart are answered with TXD and TXGO, which waits for the clock.
- The answer's first bit is on `tx_a` 8 to 9 clocks after the command's last
  sampling edge, and every later bit 4 clocks after its launch edge:
  `sim/test_sync.py` runs SCK to 5 MHz.

**SPI master** (data out on `tx_a`, SCK on `tx_b`, its pad routed back to
`rx_b`, data in on `rx_a`, the chip select pin routed back to `rx_sel`):

- CFG: CODE 1, MSB 1, IDLE_B by mode, RXEN, ENDMODE 3; WIN: DUPLEX, CLKIN,
  CLKOUT, CLKPOL by mode; HUNT: RXLEN 15.
- RATE = 2^24 x 2 x SCK / 60 MHz; 2^23 gives 15 MHz, tested in all four modes.
## 11. What is not here

Pin routing (`docs/blocks/pins.md`), ownership and the halt itself
(`docs/blocks/safepoint.md`). The lane knows only `parked`.
