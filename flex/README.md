# Protocols this chip was not designed for

The contest asks one thing first: can the chip be reprogrammed for protocols it
was not designed for? Choosing the protocols ourselves would prove little, so a
public random draw chooses them, and the chip is frozen before the draw.

Everything above "Results" was committed before the random value existed.

## The rules

1. **The chip is frozen.** The layout in `gds/` (SHA-256 of the GDS and the
   git tree of `src/` are in `rules.json`) does not change for any protocol
   here. A protocol it cannot speak is reported as a failure.
2. **The pool** is every decoder in sigrok's catalogue (libsigrokdecode, 111
   decoders), less those that four mechanical rules leave out: tools that
   measure or display a signal and name no protocol; protocols this repository
   had already shown; the three the contest's brief names; and one that needs
   more signals than the chip has outputs. `pool.py` applies the rules and
   `pool.json` lists what is out and why. 82 protocols are in.
3. **The draw.** `rules.json` names a future round of drand, a public random
   beacon. Its value sorts the pool (`draw.py`). The first 24 are **the
   trial**, and all 24 are reported whatever happens. The others follow in the
   drawn order until 10 January 2027; those not reached by then are listed as
   not attempted.
4. **The brief's own suggestions** that this repository had not shown (JTAG,
   SWD and PS/2) are done as well, outside the draw and counted apart.
5. **The payload is drawn too**: 16 random bytes per protocol, sent wherever
   the protocol leaves bytes free.
6. **The rate is the protocol's own**, from the source named in its test. A
   protocol that only works more slowly than its standard allows is a failure.
7. **Firmware may be debugged** against the judge like any firmware. What is
   claimed is that the finished program works on the frozen chip, not that the
   first attempt did.

## What a protocol has to show

Each has its own directory in `p/`: `main.c`, the firmware, and `t.py`, the
other side of the wire and what the judge must read. `run.py` runs it three
times on the chip's RTL:

| Column | The chip must |
|---|---|
| **speaks** | send (or answer) so that sigrok's decoder reads the drawn payload back, whole and with no error |
| **pauses** | do the same while a debugger halts its hart six times, each time in the middle of a unit (a frame, a word, a transaction). Every halt must wait for the unit's end, none may be forced, the decoder must still read every unit clean, and a square wave made by another hart must not move by one clock |
| **wrong** | fail: the same firmware with one payload bit flipped must be refused, or the test proves nothing |

The judge is sigrok's decoder, which we did not write. Where a protocol goes
both ways, the bench plays the other side and checks what it receives as well.
Two drivers on one pin at the same time are an error in every run.

    flex/build.sh                  # the simulated chip (Verilator), about 15 s
    python3 flex/run.py            # every protocol
    python3 flex/run.py morse      # one of them

## Results

The draw: drand round 6753012 (23 December 2026, 10:23 UTC); `draw.json` holds
the value, the order and the payloads. The first 24 are the trial.

**All 24 speak, pause and refuse a wrong bit. So do the other 58, the whole
pool,** and JTAG, SWD and PS/2. [`RESULTS.md`](RESULTS.md) has every protocol in
the drawn order, what the chip does in it, and what the judge could and could
not see.

How to read it:

- The chip is the host in some protocols and the device in others; the table
  says which. Where the bench plays a chip, it plays only what the protocol
  needs.
- Every program fits the chip's 4 KB of instruction memory. The largest is 3.6
  KB (a 24LC64 EEPROM's host), the middle one 1.2 KB.
- A halt waits for the unit's end, and a unit can be long: an HDCP certificate
  is 534 bytes of I2C, 48 ms. Each firmware sets the bound on a halt's wait to
  suit (`HALT_BOUND_MS`; 2 ms after reset, 69 ms at most at 60 MHz).
- Seven run the chip slower than its usual 60 MHz (`MHZ` in the test; on the
  board the RP2350 sets it): DCF77 and Morse at 1 MHz, HDMI-CEC at 4, RC-5,
  RC-6 and the Oregon weather sensor at 16, S/PDIF at 49.152. The bound counts
  clocks, so a slow clock lets a halt wait for a slow message (656 ms in Morse);
  it also keeps the simulation short. S/PDIF needs an audio frequency.
- While its hart is halted a program sends nothing new, so the wire rests where
  its protocol may rest. Where something may not stop, another hart does it and
  the row says so: AC'97's frames, the clock of an ATxmega, the field of an RFID
  reader. A stream without pauses (S/PDIF, PWM) falls silent between two units.
- The debugger here is the bench's own, over the chip's JTAG pins; the acts in
  the main README use OpenOCD and gdb.
- The judge is libsigrokdecode 0.5.3 with sigrok-cli 0.7.2 (Arch Linux packages
  0.5.3-10 and 0.7.2-3). Tests compare its text exactly, so another version may
  word a line differently.

Where the judge falls short, the bench checks the rest against the drawn
payload. The cases found:

| Decoder | What it does |
|---|---|
| `avr_isp` | names only the commands that identify the chip; prints the rest as bytes |
| `lpc` | takes any pin change while the clock is high for another clock, and reads every cycle as a read |
| `cfp` | names the registers, not their contents; the MDIO decoder below it reads those |
| `hdcp` | names the messages, not their contents; the I2C decoder below it reads those |
| `sdcard_sd` | reads the command line, not the data line |
| `sdcard_spi` | never leaves a block command |
| `rfm12` | crashes on the commands that set the frequency and the sync bytes |
| `ds2408` | leaves out the first sample of a channel read |
| `ds28ea00` | calls some commands "TODO" |
| `nunchuk` | reads one register too far from the second sample on, so each sample is judged by itself |
| `mxc6225xu` | prints the acceleration without its sign |
| `mlx90614` | reads a temperature only when the host sends address byte 0x00 again before the data |
| `cc1101` | numbers its rows one too high from the status byte on |
| `atsha204a` | loses the command after a poll that got no answer, so the bench waits instead of polling |
| `jtag_ejtag` | shows the scan before the processor's acknowledgement |
| `ir_rc6` | prints the leader twice when the first address bit equals the toggle bit |
| `arm_itm` | has no name for the synchronisation packet |
| `amulet_ascii` | reads the hexadecimal words of a reply as decimal |
| `morse` | drops an edge that falls on the very sample of its time-out |
| `ps2` | needs a twelfth falling edge to finish a frame, then forgets it |
| `spdif` | counts its first pulse from the start of the recording and needs an edge after the last bit |
| `ssi32` | names fields that no public document describes; the check byte's polynomial is our choice |

What changed after the draw, besides the protocols:

- The log took the `uio` pins one clock later than the `uo` pins; both are now
  logged on the same clock.
- The reported halt waits were too short for long units (the request had left
  the piece of log that was searched). They now come from the whole log.
- An I2C device may name which address bytes ask for a read (one sensor needs
  it), a peer may be told when a transfer ends, a test may set the chip's clock
  (above), and the three runs of a protocol go side by side.
- **The I2C device code could go deaf** (found and corrected on 24 December).
  If the chip came up in the middle of another transfer, it ignored every
  transfer after that, and it misread an address that followed a repeated START
  after traffic to another chip. The bench had never tried either. The new test
  `p/_i2cmid` does; the eight programs that use this code were run again and
  pass.
- **An audit of every clock on the recorded waveforms** found two of the first
  24 too fast for a moment, though they had passed: the SD host reached 1 MHz
  where a card being identified allows 400 kHz, and the TLC5620 controller 1.1
  MHz where the DAC allows 1. Both programs are corrected, and so are five whose
  clocks were uneven or differed from their text (93C66, X2444, LPC, AUD,
  MCS-48). A test now names the highest clock its standard allows (`FASTEST`),
  and one shorter period anywhere in the three runs is a failure.
- Every protocol was run again after the last change.
