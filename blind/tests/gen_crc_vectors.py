#!/usr/bin/env python3
"""Generate CRC test vectors for model/fermata_crc.v (specs/crc.md).

Sources of expected values:

  - a bit-by-bit Python model of the block (used for random vectors),
  - the published check values of Greg Cook's Catalogue of parametrised CRC
    algorithms (reveng.sourceforge.io/crc-catalogue), used for the
    "123456789" tests.  The parameters (width, poly, init, refin, refout,
    xorout) are the catalogue's, transcribed in ALGS below.

Outputs (argv[1], default tests/vectors):

  vec_crc_random.txt   state poly nsel msb expected
  vec_crc_check_8.txt  init poly msb xorout shift check   (one n-step call
  vec_crc_check_4.txt                                     per n bits of each
  vec_crc_check_2.txt                                     byte)
  vec_crc_check_1.txt
"""

import os
import random
import sys

MASK = 0xffffffff
SEED = 0xC0FFEE_2026

# name, width, poly, init, refin, refout, xorout, check
ALGS = [
    ("CRC-32/ISO-HDLC", 32, 0x04c11db7, 0xffffffff, True, True,
     0xffffffff, 0xcbf43926),
    ("CRC-16/USB", 16, 0x8005, 0xffff, True, True, 0xffff, 0xb4c8),
    ("CRC-5/USB", 5, 0x05, 0x1f, True, True, 0x1f, 0x19),
    ("CRC-16/XMODEM", 16, 0x1021, 0x0000, False, False, 0x0000, 0x31c3),
    ("CRC-32/BZIP2", 32, 0x04c11db7, 0xffffffff, False, False,
     0xffffffff, 0xfc891918),
]

DATA = b"123456789"


def reflect(value, width):
    out = 0
    for i in range(width):
        if value >> i & 1:
            out |= 1 << (width - 1 - i)
    return out


def step(s, poly, msb):
    if msb:
        return ((s << 1) & MASK) ^ (poly if (s >> 31) & 1 else 0)
    return (s >> 1) ^ (poly if s & 1 else 0)


def steps(s, poly, msb, count):
    for _ in range(count):
        s = step(s, poly, msb)
    return s


def advance(s, poly, msb, nsel):
    return steps(s, poly, msb, 1 << nsel)


def catalogue_run(alg, n):
    """Drive the block n steps at a time over DATA; return the check value."""
    name, width, poly, init, refin, refout, xorout, check = alg
    if refin:
        p = reflect(poly, width)
        s = init
        place = 0
    else:
        p = (poly << (32 - width)) & MASK
        s = (init << (32 - width)) & MASK
        place = 24
    assert refin == refout, "catalogue final reflection not modelled"
    nsel = {1: 0, 2: 1, 4: 2, 8: 3}[n]
    for byte in DATA:
        s ^= byte << place
        for _ in range(8 // n):
            s = advance(s, p, not refin, nsel)
    value = s if refin else s >> (32 - width)
    return value ^ xorout, p, (init if refin else (init << (32 - width)) & MASK)


def main(argv):
    outdir = argv[1] if len(argv) > 1 else os.path.join(os.path.dirname(
        os.path.abspath(__file__)), "vectors")
    os.makedirs(outdir, exist_ok=True)
    rng = random.Random(SEED)

    # Random vectors over all four nsel values and both msb values.
    lines = []
    interesting = [0x00000000, 0xffffffff, 0xedb88320, 0x04c11db7,
                   0x80050000, 0x10210000, 0x00000001, 0x80000000]
    for _ in range(20000):
        state = rng.getrandbits(32)
        poly = rng.choice(interesting) if rng.random() < 0.25 \
            else rng.getrandbits(32)
        nsel = rng.randrange(4)
        msb = rng.randrange(2)
        expected = advance(state, poly, msb, nsel)
        lines.append("%08x %08x %d %d %08x" % (state, poly, nsel, msb,
                                               expected))
    with open(os.path.join(outdir, "vec_crc_random.txt"), "w") as f:
        f.write("\n".join(lines) + "\n")

    # Catalogue check values, reached with 8, 4, 2 and 1 steps per call.
    for n in (8, 4, 2, 1):
        rows = []
        for alg in ALGS:
            value, p, init = catalogue_run(alg, n)
            name, width, poly, init_raw, refin, refout, xorout, check = alg
            shift = 0 if refin else 32 - width
            if value != check:
                sys.exit("%s: %d-step check gives 0x%x, catalogue says 0x%x"
                         % (name, n, value, check))
            rows.append("%s %08x %08x %d %08x %d %08x"
                        % (name, init, p, 0 if refin else 1, xorout, shift,
                           check))
        with open(os.path.join(outdir, "vec_crc_check_%d.txt" % n), "w") as f:
            f.write("\n".join(rows) + "\n")

    print("crc vectors: 20000 random, catalogue checks verified at 8/4/2/1 steps")


if __name__ == "__main__":
    main(sys.argv)
