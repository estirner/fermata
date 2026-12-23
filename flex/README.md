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
