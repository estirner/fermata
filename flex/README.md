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

**All 24 speak, pause and refuse a wrong bit**, and so do JTAG, SWD and PS/2.
[`RESULTS.md`](RESULTS.md) has every protocol in the drawn order, what the chip
does in it, and what the judge could and could not see.

How to read it:

- The chip is the host in some protocols and the device in others; the table
  says which. Where the bench plays a chip, it plays only what the protocol
  needs.
- A halt waits for the unit's end, and a unit can be long: an HDCP certificate
  is 534 bytes of I2C, 48 ms. Each firmware sets the bound on a halt's wait to
  suit (`HALT_BOUND_MS`; 2 ms after reset, 69 ms at most). The debugger here is
  the bench's own, over the chip's JTAG pins; the acts in the main README use
  OpenOCD and gdb.
- The judge is libsigrokdecode 0.5.3 with sigrok-cli 0.7.2 (Arch Linux packages
  0.5.3-10 and 0.7.2-3). Tests compare its text exactly, so another version may
  word a line differently.

What changed in the bench after the draw, besides the protocols:

- The log took the `uio` pins one clock later than the `uo` pins; both are now
  logged on the same clock.
- The reported halt waits were too short for long units (the request had left
  the piece of log that was searched). They now come from the whole log; every
  protocol was run again.
- An I2C device may name which address bytes ask for a read (one sensor needs
  it), a peer may be told when a transfer ends, and the three runs of a
  protocol go side by side.
