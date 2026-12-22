#!/usr/bin/env python3
"""Generate the fermata_lane scenarios: one command file and one expectation
file per check, both in the vectors directory.

Every scenario drives lane 0 (depths 6/8/1, low-speed USB) or lane 1
(depths 2/2/0, 10BASE-T) of tests/tb_lane.v through the bus and the line.
Reply waveforms are predicted here from specs/lane.md's settings; the
checker (tests/check_lane.py) decodes the capture and compares.
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lane_proto import (                                   # noqa: E402
    bits_lsb, bits_to_int, crc_ok, crc_state, entry_value, eth_frame_bits,
    eth_crc32, eth_line, m24_of, pat_ok, slots_hex_of, stuff, tx_slots, \
    unit_words,
    usb_data, usb_line, usb_sync, usb_token, PID_DATA0, PID_DATA1, PID_IN,
    PID_OUT, PID_SETUP,
)

USB_BIT = 40                       # one low-speed bit: 40 clocks at 60 MHz
ETH_HALF = 3                       # one 10BASE-T half-bit: 3 clocks
USB_ADDR = 5
USB_EP = 2


# --------------------------------------------------------------------------
# Scenario recorder
# --------------------------------------------------------------------------
class Stim:
    def __init__(self, name, lane):
        self.name = name
        self.lane = lane
        self.cmds = []
        self.seq = 0
        self.cap_lo = 0
        self.cap_hi = 2147483647
        self.exp = {
            "name": name,
            "lane": lane,
            "pulses_only": False,
            "packets": [],
            "levels": [],
            "counts": [],
            "pulses": [],
            "reply_delay": [],
            "rx_words": [],
            "notes": [],
        }

    def _add(self, t, text):
        self.seq += 1
        self.cmds.append((t, self.seq, text))

    def w(self, t, addr, data, lane=None):
        ln = self.lane if lane is None else lane
        self._add(t, "W %d %d %02x %08x 0" % (ln, t, addr, data & 0xFFFFFFFF))

    def r(self, t, addr, exp, mask=0xFFFFFFFF, lane=None, op="R"):
        ln = self.lane if lane is None else lane
        self._add(t, "%s %d %d %02x %08x %08x"
                  % (op, ln, t, addr, exp & 0xFFFFFFFF, mask & 0xFFFFFFFF))

    def q(self, t, addr, exp, mask=0xFFFFFFFF, lane=None):
        self.r(t, addr, exp, mask, lane, op="Q")

    def x(self, t, a, b, lane=None):
        ln = self.lane if lane is None else lane
        self._add(t, "X %d %d %d %d 0" % (ln, t, a & 1, b & 1))

    def p(self, t, addr, data, lane=None):
        ln = self.lane if lane is None else lane
        self._add(t, "P %d %d %02x %08x 0" % (ln, t, addr, data & 0xFFFFFFFF))

    def k(self, t, v, lane=None):
        ln = self.lane if lane is None else lane
        self._add(t, "K %d %d %d 0 0" % (ln, t, v & 1))

    def sel(self, t, v, lane=None):
        ln = self.lane if lane is None else lane
        self._add(t, "S %d %d %d 0 0" % (ln, t, v & 1))

    def loop(self, t, v, lane=None):
        ln = self.lane if lane is None else lane
        self._add(t, "L %d %d %d 0 0" % (ln, t, v & 1))

    def sample(self, sig, t, val):
        self.exp.setdefault("samples", []).append(
            {"sig": sig, "t": t, "val": val})

    def end(self, t):
        self._add(t, "T %d %d 0 0 0" % (self.lane, t))

    # expectations -----------------------------------------------------
    def packet(self, lo, hi, period, syms, decode=None, data_slots=None,
               pid=None):
        e = {"lo": lo, "hi": hi, "period": period, "n": len(syms),
             "slots": slots_hex_of(syms)}
        if decode:
            e["decode"] = decode
            e["data_slots"] = len(syms) if data_slots is None else data_slots
        if pid is not None:
            e["pid"] = pid
        self.exp["packets"].append(e)

    def level(self, sig, lo, hi, val):
        self.exp["levels"].append({"sig": sig, "lo": lo, "hi": hi,
                                   "val": val})

    def count(self, sig, lo, hi, n, width=None):
        self.exp["counts"].append({"sig": sig, "lo": lo, "hi": hi, "n": n,
                                   "width": width})

    def pulses(self, lo, hi, period, width, n):
        self.exp["pulses"].append({"lo": lo, "hi": hi, "period": period,
                                   "width": width, "n": n})

    def reply_after_tend(self, packet, add, tol):
        self.exp["reply_delay"].append({"packet": packet, "add": add,
                                        "tol": tol})

    def rx_word_bits(self, bits, allow_extra, extra_val=0, **flags):
        self.exp["rx_words"].append({"bits": "".join(str(b) for b in bits),
                                     "allow_extra": allow_extra,
                                     "extra_val": extra_val,
                                     "flags": flags})

    def write(self, outdir):
        self.cmds.sort(key=lambda c: (c[0], c[1]))
        with open(os.path.join(outdir, self.name + ".stim"), "w") as f:
            for c in self.cmds:
                f.write(c[2] + "\n")
        with open(os.path.join(outdir, self.name + ".exp"), "w") as f:
            json.dump(self.exp, f, indent=1)
        with open(os.path.join(outdir, self.name + ".win"), "w") as f:
            f.write("%d %d\n" % (self.cap_lo, self.cap_hi))
        return self.name


def write_regs(s, t, regs, step=2):
    for i, (a, v) in enumerate(regs):
        s.w(t + i * step, a, v)
    return t + len(regs) * step


# --------------------------------------------------------------------------
# USB settings of section 10 (lane 0)
# --------------------------------------------------------------------------
def usb_cfg_base(trig_in=False, delay=200, window=720, mblen=87):
    cfg = (2 | (6 << 2) | (1 << 7) | (1 << 9) | (1 << 11) | (1 << 13) |
           (1 << 14))
    hunt = 0x80 | (7 << 8) | (8 << 12) | (0 << 16) | (15 << 20) | (15 << 24)
    tail = 0x20 | (3 << 16)          # (0,0),(0,0),(0,1), TAILN 3
    times = (38 << 8) | (delay << 16)
    win = window | (mblen << 16)
    crccfg = 4 | (1 << 5) | (15 << 8) | (1 << 12) | (8 << 16)
    act = {0: 0, 1: 0x156, 2: 0, 3: 0x180, 4: 0, 5: 0, 6: 0, 7: 0,
           8: 0, 9: 0x349, 10: 0, 11: 0x180, 12: 0, 13: 0x37f, 14: 0,
           15: 0}
    if trig_in:
        act[9] |= 1 << 10
    actw = [act[2 * i] | (act[2 * i + 1] << 16) for i in range(8)]
    regs = [
        (0x00, cfg), (0x01, 419430), (0x02, hunt), (0x03, tail),
        (0x04, times), (0x05, win), (0x06, 0), (0x07, crccfg),
        (0x08, 0x14), (0x09, 0x06), (0x0A, 0xA001 | (0xB001 << 16)),
        (0x0B, USB_ADDR << 8), (0x0C, 0x007F00),
        (0x0D, (USB_ADDR << 8) | (USB_EP << 15)), (0x0E, 0x0007FF00),
        (0x0F, 0x5A80 | (0xD280 << 16)),
    ] + [(0x10 + i, actw[i]) for i in range(8)] + [(0x00, cfg | (1 << 10))]
    return regs


def usb_host(s, t0, unit_bits, idle=(0, 1)):
    """Drive one host packet (SYNC + unit, bit-stuffed) and its EOP.
    Returns (t_after_eop, t_eop_se0_start, t_tail_end)."""
    raw = usb_sync() + list(unit_bits)
    stuffed, _ = stuff(raw, 6, False)
    ev, t_after = usb_line(stuffed, t0, USB_BIT, idle)
    for (t, a, b) in ev:
        s.x(t, a, b)
    t_se0 = t0 + len(stuffed) * USB_BIT
    return t_after, t_se0, t_after


def usb_reply(word, tail=0x20, tailn=3):
    sb, syms = tx_slots(bits_lsb(word, 16), 2, 6, False, 0, 1, 1,
                        tail, tailn)
    return syms


def reply_pid(word):
    return bits_to_int(bits_lsb(word, 16)[8:16]) & 0xF


def usb_fifo_entries(bits):
    out = []
    for i in range(0, len(bits), 16):
        ch = bits[i:i + 16]
        out.append((bits_to_int(ch), len(ch)))
    return out


def usb_fifo_write(s, t, bits, step=2):
    ents = usb_fifo_entries(bits)
    for i, (data, nb) in enumerate(ents):
        s.w(t + i * step, 0x18, ((nb - 1) << 16) | data)
    return t + len(ents) * step


# --------------------------------------------------------------------------
# lane_bus: register file, read timing, FIFO read-outs, status
# --------------------------------------------------------------------------
def sc_lane_bus(outdir):
    s = Stim("lane_bus", 0)
    s.x(1, 0, 1)                       # USB idle: J
    # reset values
    s.r(20, 0x1B, 0x00004400)          # hunting, at_safe
    s.r(24, 0x18, 6)                   # TXD free
    s.r(28, 0x19, 0)                   # not busy, not armed
    s.q(32, 0x1A, 0)                   # RXD empty
    s.r(36, 0x1D, 0)                   # UNIT
    s.r(40, 0x1C, 0)                   # TSTAMP
    s.r(44, 0x1E, 0)                   # MBOX0
    s.r(48, 0x1F, 0)                   # MBOX1
    s.level("at_safe", 10, 60, 1)
    s.level("ev", 10, 60, 0b0010)      # TX space, no RX, no ENDED, no MBFULL

    regs = [
        (0x00, 0x00006E9A), (0x01, 0x00123456), (0x02, 0x0FF08780),
        (0x03, 0x00030020), (0x04, 0x00C82600), (0x05, 0x005702D0),
        (0x06, 0x00551A2B), (0x07, 0x00013127), (0x08, 0xEDB88320),
        (0x09, 0xDEBB20E3), (0x0A, 0xA001B001), (0x0B, 0x00000500),
        (0x0C, 0x04007F00), (0x0D, 0x00010500), (0x0E, 0x0007FF00),
        (0x0F, 0xD2805A80),
        (0x10, 0x01560000), (0x11, 0x01800000), (0x12, 0x00000000),
        (0x13, 0x00000000), (0x14, 0x03490000), (0x15, 0x01800000),
        (0x16, 0x037F0000), (0x17, 0x00000000),
    ]
    t = write_regs(s, 100, regs)
    for i, (a, v) in enumerate(regs):
        s.r(t + 6 * i, a, v)
    t += 6 * len(regs)

    # read-after-write in the same clock: the value registered for an X read
    # of raddr reflects a W access in the same clock
    t += 20
    s.w(t, 0x01, 0x00ABCDEF)
    s.r(t, 0x01, 0x00ABCDEF)
    # and a plain read one clock later sees the stored value
    s.r(t + 6, 0x01, 0x00ABCDEF)

    # TXD/TXGO: two entries, free count, arming
    t += 20
    s.r(t, 0x18, 6)
    s.w(t + 6, 0x18, (16 - 1) << 16 | 0x5A80)
    s.w(t + 8, 0x18, (8 - 1) << 16 | 0x12)
    s.r(t + 12, 0x18, 4)
    s.q(t + 18, 0x18, 4)
    s.r(t + 24, 0x19, 0)
    s.w(t + 30, 0x19, 1 << 17)                 # arm
    s.r(t + 36, 0x19, 0x2)
    s.r(t + 42, 0x1B, 0x00005400)              # armed + hunting + at_safe
    s.w(t + 48, 0x19, 1 << 18)                 # disarm
    s.r(t + 54, 0x19, 0x0)
    s.r(t + 60, 0x1B, 0x00004400)

    # a peek of RXD does not pop, and an empty FIFO reads 0
    s.q(t + 66, 0x1A, 0)
    s.r(t + 72, 0x1A, 0)
    # STAT write-1-to-clear of the sticky flags
    s.w(t + 78, 0x1B, 0x03F0)
    s.r(t + 84, 0x1B, 0x00004400)
    # TXOVF: fill the six entries then one more
    for i in range(6):
        s.w(t + 100 + 4 * i, 0x18, 0x0000 | i)
    s.r(t + 130, 0x18, 0)
    s.w(t + 136, 0x18, 0x0000)
    s.r(t + 142, 0x1B, 0x00004420)             # TXOVF
    s.w(t + 148, 0x1B, 0x0020)                 # clear TXOVF
    s.r(t + 154, 0x1B, 0x00004400)
    s.end(t + 200)
    return s.write(outdir)


# --------------------------------------------------------------------------
# lane_tx: packets, stuffing, TXGO now and at a cycle, TXOVF
# --------------------------------------------------------------------------
def sc_lane_tx(outdir):
    s = Stim("lane_tx", 0)
    s.x(1, 0, 1)
    t = write_regs(s, 100, usb_cfg_base())
    t += 40

    # packet 1: a whole low-speed DATA packet in six entries
    payload = [0x11, 0xFF, 0x00, 0x55, 0xAA, 0x80, 0x01, 0x7E]
    raw = usb_sync() + usb_data(PID_DATA0, payload)
    s.r(t, 0x18, 6)
    t2 = usb_fifo_write(s, t + 6, raw)
    s.r(t2, 0x18, 0)
    s.w(t2 + 2, 0x19, 0)                       # TXGO now
    start = t2 + 3
    s.packet(start, start, USB_BIT,
             tx_slots(raw, 2, 6, False, 0, 1, 1, 0x20, 3)[1],
             decode="usb_frame",
             data_slots=len(tx_slots(raw, 2, 6, False, 0, 1, 1, 0x20, 3)[0]))
    # during the packet: busy, hunting, not at_safe (at_safe is a
    # register one clock behind, so it falls one clock after the start)
    s.r(start + 40, 0x1B, 0x00000C00)
    s.level("at_safe", start + 1, start + 900, 0)
    end1 = start + (len(tx_slots(raw, 2, 6, False, 0, 1, 1, 0x20, 3)[1]) *
                    USB_BIT)
    s.level("at_safe", end1 + 6, end1 + 60, 1)
    s.r(start + 60, 0x19, 0x1)                 # busy

    # packet 2: a reply word started by an "at cycle" TXGO
    t = end1 + 200
    s.w(t, 0x18, (16 - 1) << 16 | 0x5A80)
    target = t + 60
    s.w(t + 4, 0x19, (1 << 16) | (target & 0xFFFF))
    s.r(t + 20, 0x19, 0x0)                     # not started yet
    syms = usb_reply(0x5A80)
    s.packet(target + 1, target + 1, USB_BIT, syms, decode="usb_pid", pid=0xA)
    end2 = target + 1 + len(syms) * USB_BIT

    # packet 3: two entries, TXOVF on a full FIFO, then drain
    t = end2 + 200
    s.w(t, 0x18, (16 - 1) << 16 | 0xAAAA)
    s.w(t + 2, 0x18, (16 - 1) << 16 | 0x5555)
    s.w(t + 4, 0x18, (16 - 1) << 16 | 0x0F0F)  # overflows (depth 6 is not
    s.w(t + 6, 0x18, (16 - 1) << 16 | 0x0F0F)  # full: only six fit)
    s.w(t + 8, 0x18, (16 - 1) << 16 | 0x0F0F)
    s.w(t + 10, 0x18, (16 - 1) << 16 | 0x0F0F)
    s.r(t + 14, 0x1B, 0x00004400)              # six entries fit, no overflow
    s.r(t + 20, 0x18, 0)
    s.w(t + 24, 0x18, (16 - 1) << 16 | 0x0F0F)  # seventh: TXOVF
    s.r(t + 30, 0x1B, 0x00004420)
    s.w(t + 34, 0x19, 0)                       # drain
    bits3 = []
    for w in (0xAAAA, 0x5555, 0x0F0F, 0x0F0F, 0x0F0F, 0x0F0F):
        bits3 += bits_lsb(w, 16)
    syms3 = tx_slots(bits3, 2, 6, False, 0, 1, 1, 0x20, 3)[1]
    s.packet(t + 35, t + 35, USB_BIT, syms3)
    # the lines return to the idle level between packets
    s.level("ev", t + 35 + 4, t + 35 + 4, 0b0010)

    # packet 4: TXGO bit 19 flushes the FIFO (spec 1.1), bit 18 disarms
    t = t + 35 + len(syms3) * USB_BIT + 300
    s.w(t, 0x18, (16 - 1) << 16 | 0x1111)
    s.w(t + 2, 0x18, (16 - 1) << 16 | 0x2222)
    s.w(t + 4, 0x18, (16 - 1) << 16 | 0x3333)
    s.r(t + 8, 0x18, 3)
    s.w(t + 12, 0x19, 1 << 19)                 # flush
    s.r(t + 16, 0x18, 6)
    s.w(t + 20, 0x18, (16 - 1) << 16 | 0x4444)
    s.w(t + 22, 0x19, 1 << 17)                 # arm
    s.r(t + 26, 0x19, 0x2)
    s.w(t + 30, 0x19, (1 << 18) | (1 << 19))   # disarm and flush together
    s.r(t + 36, 0x19, 0x0)
    s.r(t + 40, 0x18, 6)
    s.level("tx", t + 20, t + 120, 0)

    # a flush during a packet is ignored: the packet still reaches its tail
    t2 = t + 200
    for k in range(3):
        s.w(t2 + 2 * k, 0x18, (16 - 1) << 16 | (0xA0A0 + k))
    s.w(t2 + 8, 0x19, 0)
    bits4 = []
    for w in (0xA0A0, 0xA0A1, 0xA0A2):
        bits4 += bits_lsb(w, 16)
    syms4 = tx_slots(bits4, 2, 6, False, 0, 1, 1, 0x20, 3)[1]
    s.packet(t2 + 9, t2 + 9, USB_BIT, syms4)
    s.w(t2 + 300, 0x19, 1 << 19)               # ignored: transmitting
    s.end(t2 + 9 + len(syms4) * USB_BIT + 200)
    return s.write(outdir)


# --------------------------------------------------------------------------
# lane_usb_in: NAK to IN, silence elsewhere, trig
# --------------------------------------------------------------------------
def sc_lane_usb_in(outdir):
    s = Stim("lane_usb_in", 0)
    s.x(1, 0, 1)
    regs = usb_cfg_base(trig_in=True)
    t = write_regs(s, 100, regs)
    tok = usb_token(PID_IN, USB_ADDR, USB_EP)

    # 1. a good IN token to our endpoint: NAK after DELAY
    t0 = 1000
    t_after, t_se0, _ = usb_host(s, t0, tok)
    s.packet(t0 + 1284 + 202, t0 + 1284 + 202, USB_BIT,
             usb_reply(0x5A80), decode="usb_pid", pid=0xA)
    s.reply_after_tend(0, 202, 0)
    # USB allows 2 to 6.5 bit times between the two packets
    eop_end = t0 + 32 * USB_BIT + 2 * USB_BIT
    s.level("tx", eop_end + 80, t0 + 1284 + 201, 0)
    s.level("at_safe", t0 + 400, t0 + 1200, 0)    # a unit is running
    s.level("at_safe", t0 - 100, t0 + 200, 1)
    s.level("at_safe", t0 + 1300, t0 + 1400, 0)   # owes the reply
    s.count("trig", t0, t0 + 1500, 1, 1)
    s.r(t0 + 1300, 0x1C, ((t0 + 1284) << 16) | (t0 + 303), 0x00030003)
    s.r(t0 + 1310, 0x1D, (1 << 19) | (1 << 17) | (1 << 16) | (9 << 12) | 24,
        0x001FFFFF)
    s.r(t0 + 1320, 0x1B, 0x00000600, 0x00004FFF)  # ended + hunting
    s.w(t0 + 1330, 0x1B, 0x0200)                 # clear ENDED
    s.level("ev", t0 + 1340, t0 + 1400, 0b0010)

    # 2. a token for another address: ignored
    t1 = 4000
    usb_host(s, t1, usb_token(PID_IN, 6, USB_EP))
    s.r(t1 + 1300, 0x1D, (1 << 17) | (9 << 12) | 24, 0x001FFFFF)
    s.count("trig", t1, t1 + 1400, 0, 1)
    s.level("tx", t1 + 1400, t1 + 2200, 0)

    # 3. our address but a bad CRC5: no reply
    t2 = 7000
    bad = usb_token(PID_IN, USB_ADDR, USB_EP)
    bad = bad[:-5] + [1 - bad[-5]] + bad[-4:]
    usb_host(s, t2, bad)
    s.r(t2 + 1300, 0x1D, (1 << 19) | (1 << 16) | (9 << 12) | 24,
        0x001FFFFF)
    s.count("trig", t2, t2 + 1400, 0, 1)
    s.level("tx", t2 + 1400, t2 + 2200, 0)

    # 4. our address, another endpoint: still a NAK (the reply needs no arm)
    t3 = 10000
    usb_host(s, t3, usb_token(PID_IN, USB_ADDR, 3))
    s.packet(t3 + 1284 + 202, t3 + 1284 + 202, USB_BIT,
             usb_reply(0x5A80), decode="usb_pid", pid=0xA)
    s.end(t3 + 3000)
    return s.write(outdir)


# --------------------------------------------------------------------------
# lane_usb_armed: the armed packet, used up, only on its endpoint
# --------------------------------------------------------------------------
def sc_lane_usb_armed(outdir):
    s = Stim("lane_usb_armed", 0)
    s.x(1, 0, 1)
    t = write_regs(s, 100, usb_cfg_base())
    arm_bits = bits_lsb(0x5A80, 16) + bits_lsb(0x1234, 16)
    syms_arm = tx_slots(arm_bits, 2, 6, False, 0, 1, 1, 0x20, 3)[1]
    nak = usb_reply(0x5A80)

    # arm a 32-bit packet
    t = 600
    usb_fifo_write(s, t, arm_bits)
    s.w(t + 6, 0x19, 1 << 17)
    s.r(t + 12, 0x19, 0x2)
    s.r(t + 18, 0x18, 4)

    # TXGO while armed is ignored
    s.w(t + 30, 0x19, 0)
    s.level("tx", t + 30, t + 200, 0)
    s.r(t + 60, 0x19, 0x2)                    # still armed, not busy

    # an IN to another endpoint: NAK, arm survives
    t1 = 2000
    usb_host(s, t1, usb_token(PID_IN, USB_ADDR, 3))
    s.packet(t1 + 1284 + 202, t1 + 1284 + 202, USB_BIT, nak, decode="usb_pid", pid=0xA)
    s.r(t1 + 1400, 0x19, 0x2)

    # an IN to our endpoint: the armed packet, then not armed
    t2 = 6000
    usb_host(s, t2, usb_token(PID_IN, USB_ADDR, USB_EP))
    s.packet(t2 + 1284 + 202, t2 + 1284 + 202, USB_BIT,
             syms_arm, decode="usb_pid", pid=0xA, data_slots=16)
    s.r(t2 + 3000, 0x19, 0x0)
    s.r(t2 + 3010, 0x18, 6)

    # a second IN: NAK again
    t3 = 10000
    usb_host(s, t3, usb_token(PID_IN, USB_ADDR, USB_EP))
    s.packet(t3 + 1284 + 202, t3 + 1284 + 202, USB_BIT, nak, decode="usb_pid", pid=0xA)
    s.end(t3 + 3000)
    return s.write(outdir)


# --------------------------------------------------------------------------
# lane_usb_setup: ACCEPT into the mailbox, ACK, no FIFO entry
# --------------------------------------------------------------------------
def sc_lane_usb_setup(outdir):
    s = Stim("lane_usb_setup", 0)
    s.x(1, 0, 1)
    t = write_regs(s, 100, usb_cfg_base())
    ack = usb_reply(0xD280)
    payload = [0x10, 0x32, 0x54, 0x76, 0x98, 0xBA, 0xDC, 0xFE]
    data0 = usb_data(PID_DATA0, payload)
    mbox0 = 0x76543210
    mbox1 = 0xFEDCBA98
    # the DATA0 unit is 96 line bits (one stuffed), so its EOP is 3880
    # clocks after the packet's start and the end event four clocks later
    DEND = 3884

    def pair(t0, unit):
        # SETUP token, a short gap, the DATA0 packet
        usb_host(s, t0, usb_token(PID_SETUP, USB_ADDR, USB_EP))
        t_d = t0 + 1560
        usb_host(s, t_d, unit)
        return t_d

    # 1. a good SETUP + DATA0: ACK, mailbox, no RX entry
    t_d = pair(1000, data0)
    s.packet(t_d + DEND + 202, t_d + DEND + 202, USB_BIT, ack, decode="usb_pid", pid=0x2)
    s.reply_after_tend(0, 202, 0)
    s.level("at_safe", 1000 + 1290, 1000 + 1500, 0)     # awaiting
    s.level("at_safe", t_d + 3600, t_d + DEND - 100, 0)  # in the data unit
    s.r(t_d + 4000, 0x1E, mbox0)
    s.r(t_d + 4006, 0x1F, mbox1)
    s.r(t_d + 4020, 0x1B, 0x00000700, 0x000047FF)  # MBFULL, ended, hunting
    s.r(t_d + 4030, 0x1D, (3 << 12) | (1 << 18) | 88, 0x001FFFFF)
    s.r(t_d + 4036, 0x1C, (t_d + DEND) << 16, 0xFFFF0000)
    # MBOX1's write clears MBFULL
    s.w(t_d + 4100, 0x1F, 0x0)
    s.r(t_d + 4110, 0x1B, 0x00000600, 0x000047FF)

    # 2. a newer SETUP replaces an unread mailbox
    t_d2 = pair(8000, data0)
    s.packet(t_d2 + DEND + 202, t_d2 + DEND + 202, USB_BIT, ack, decode="usb_pid", pid=0x2)
    s.r(t_d2 + 4000, 0x1E, mbox0)
    s.r(t_d2 + 4020, 0x1B, 0x00000700, 0x000047FF)
    s.w(t_d2 + 4100, 0x1F, 0x0)

    # 3. a SETUP whose DATA0 has a bad CRC16: nothing stored, no ACK
    bad = list(data0)
    bad[-3] = 1 - bad[-3]
    t_d3 = pair(16000, bad)
    s.level("tx", t_d3 + DEND + 100, t_d3 + DEND + 400, 0)
    s.r(t_d3 + 4000, 0x1E, mbox0)
    s.r(t_d3 + 4020, 0x1B, 0x00004600, 0x000047FF)
    s.end(t_d3 + 4400)
    return s.write(outdir)


# --------------------------------------------------------------------------
# lane_usb_out: OUT + DATA, both in the FIFO, ACK, then OVERRUN
# --------------------------------------------------------------------------
def sc_lane_usb_out(outdir):
    s = Stim("lane_usb_out", 0)
    s.x(1, 0, 1)
    t = write_regs(s, 100, usb_cfg_base())
    ack = usb_reply(0xD280)
    payload = [0x01, 0x23, 0x45, 0x67, 0x89, 0xAB, 0xCD, 0xEF]
    out_tok = usb_token(PID_OUT, USB_ADDR, USB_EP)
    data1 = usb_data(PID_DATA1, payload)
    nline = len(stuff(usb_sync() + list(data1), 6, False)[0])
    L = 4 + nline * USB_BIT          # end event, relative to the packet start

    tok_w = unit_words(out_tok, 15, False)
    dat_w = unit_words(data1, 15, False)
    tok_pat = pat_ok(m24_of(out_tok), 24, USB_ADDR << 8, 0x7F00, 1, 0)
    dat_pat = pat_ok(m24_of(data1), 88, USB_ADDR << 8, 0x7F00, 1, 0)
    tok_ca = crc_ok(out_tok, 8, 5, 0x14, 1, 0x06, False)[0]
    tok_cb = crc_ok(out_tok, 8, 16, 0xA001, 1, 0xB001, False)[0]
    dat_ca = crc_ok(data1, 8, 5, 0x14, 1, 0x06, False)[0]
    dat_cb = crc_ok(data1, 8, 16, 0xA001, 1, 0xB001, False)[0]

    def entries():
        out = []
        for i, (d, nb) in enumerate(tok_w):
            nm = 1 if i == len(tok_w) - 1 else 0
            out.append(entry_value(d, nb, nm, tok_pat if nm else 0,
                                   tok_ca if nm else 0, tok_cb if nm else 0,
                                   0))
        for i, (d, nb) in enumerate(dat_w):
            nm = 1 if i == len(dat_w) - 1 else 0
            out.append(entry_value(d, nb, nm, dat_pat if nm else 0,
                                   dat_ca if nm else 0, dat_cb if nm else 0,
                                   0))
        return out

    # 1. OUT then DATA1: ACK and both units in the FIFO
    t0 = 1000
    usb_host(s, t0, out_tok)
    t_d = t0 + 1560
    usb_host(s, t_d, data1)
    s.packet(t_d + L + 202, t_d + L + 202, USB_BIT, ack, decode="usb_pid", pid=0x2)
    s.reply_after_tend(0, 202, 0)
    s.level("at_safe", t0 + 1290, t0 + 1500, 0)
    s.level("ev", t_d + L + 30, t_d + L + 40, 0b0111)
    s.level("at_safe", t_d + L + 20, t_d + L + 150, 0)
    s.r(t_d + L + 20, 0x1C, (t_d + L) << 16, 0xFFFF0000)
    s.r(t_d + L + 26, 0x1D, (1 << 18) | (11 << 12) | 88, 0x001FFFFF)
    # a read without the strobe does not pop: two peeks see the same head
    s.q(t_d + L + 28, 0x1A, 0x80000000 | entries()[0])
    s.q(t_d + L + 34, 0x1A, 0x80000000 | entries()[0])
    idx = 0
    for v in entries():
        s.r(t_d + L + 40 + idx, 0x1A, 0x80000000 | v)
        idx += 6
    s.r(t_d + L + 40 + idx, 0x1A, 0)                 # empty, no pop
    s.r(t_d + L + 40 + idx + 6, 0x1B, 0x00000600)
    s.level("ev", t_d + L + 40 + idx + 10, t_d + L + 40 + idx + 20, 0b0110)

    # 2. the same again, and this time the FIFO stays full
    t1 = 8000
    usb_host(s, t1, out_tok)
    t_d2 = t1 + 1560
    usb_host(s, t_d2, data1)
    s.packet(t_d2 + L + 202, t_d2 + L + 202, USB_BIT, ack, decode="usb_pid", pid=0x2)
    s.r(t_d2 + L + 60, 0x1B, 0x00000608)

    # 3. a third pair: every push meets a full FIFO, so OVERRUN and drops
    t2 = 16000
    usb_host(s, t2, out_tok)
    t_d3 = t2 + 1560
    usb_host(s, t_d3, data1)
    s.packet(t_d3 + L + 202, t_d3 + L + 202, USB_BIT, ack, decode="usb_pid", pid=0x2)
    s.r(t_d3 + L + 60, 0x1B, 0x00000618)             # OVERRUN, still 8
    s.w(t_d3 + L + 80, 0x1B, 0x0010)                 # clear OVERRUN
    s.r(t_d3 + L + 90, 0x1B, 0x00000608)

    # an OUT token with no DATA behind it: the await expires silently
    t9 = t_d3 + L + 2000
    usb_host(s, t9, out_tok)
    s.level("at_safe", t9 + 1300, t9 + 1900, 0)
    s.level("at_safe", t9 + 2100, t9 + 2400, 1)
    s.r(t9 + 2150, 0x1B, 0x00004400, 0x00006400)
    s.level("tx", t9 + 1300, t9 + 2600, 0)
    s.end(t9 + 2700)
    return s.write(outdir)


# --------------------------------------------------------------------------
# lane_usb_parked: the parked column
# --------------------------------------------------------------------------
def sc_lane_usb_parked(outdir):
    s = Stim("lane_usb_parked", 0)
    s.x(1, 0, 1)
    t = write_regs(s, 100, usb_cfg_base())
    nak = usb_reply(0x5A80)
    ack = usb_reply(0xD280)
    payload = [0xA0, 0xB1, 0xC2, 0xD3, 0xE4, 0xF5, 0x06, 0x17]
    data0 = usb_data(PID_DATA0, payload)
    data1 = usb_data(PID_DATA1, payload)
    L = 4 + len(stuff(usb_sync() + list(data0), 6, False)[0]) * USB_BIT
    arm_bits = bits_lsb(0x5A80, 16) + bits_lsb(0x1234, 16)
    arm_syms = tx_slots(arm_bits, 2, 6, False, 0, 1, 1, 0x20, 3)[1]

    # arm a packet and park
    t = 400
    usb_fifo_write(s, t, arm_bits)
    s.w(t + 6, 0x19, 1 << 17)
    s.k(t + 10, 1)
    s.level("at_safe", t + 20, t + 300, 1)

    # IN: NAK, and the arm is untouched
    t1 = 1000
    usb_host(s, t1, usb_token(PID_IN, USB_ADDR, USB_EP))
    s.packet(t1 + 1284 + 202, t1 + 1284 + 202, USB_BIT, nak, decode="usb_pid", pid=0xA)
    s.r(t1 + 2700, 0x19, 0x2)

    # OUT + DATA1: NAK after the data, and nothing enters the FIFO
    t2 = 4000
    usb_host(s, t2, usb_token(PID_OUT, USB_ADDR, USB_EP))
    t_d = t2 + 1560
    usb_host(s, t_d, data1)
    s.packet(t_d + L + 202, t_d + L + 202, USB_BIT, nak, decode="usb_pid", pid=0xA)
    s.r(t_d + L + 30, 0x1B, 0x00000600, 0x000047FF)

    # SETUP + DATA0: still accepted into the mailbox, with ACK
    t3 = 11000
    usb_host(s, t3, usb_token(PID_SETUP, USB_ADDR, USB_EP))
    t_d3 = t3 + 1560
    usb_host(s, t_d3, data0)
    s.packet(t_d3 + L + 202, t_d3 + L + 202, USB_BIT, ack, decode="usb_pid", pid=0x2)
    s.r(t_d3 + L + 30, 0x1E, 0xD3C2B1A0)
    s.r(t_d3 + L + 36, 0x1F, 0x1706F5E4)
    s.r(t_d3 + L + 50, 0x1B, 0x00000700, 0x000047FF)

    # unpark: the arm is still there, so the IN sends the armed packet
    t4 = t_d3 + L + 1000
    s.k(t4, 0)
    t5 = t4 + 200
    usb_host(s, t5, usb_token(PID_IN, USB_ADDR, USB_EP))
    s.packet(t5 + 1284 + 202, t5 + 1284 + 202, USB_BIT, arm_syms,
             decode="usb_pid", pid=0xA, data_slots=16)
    s.r(t5 + 1284 + 200 + len(arm_syms) * USB_BIT + 40, 0x19, 0x0)
    s.end(t5 + 1284 + 200 + len(arm_syms) * USB_BIT + 200)
    return s.write(outdir)


# --------------------------------------------------------------------------
# lane_usb_reset: SE0 longer than RESETLEN x 4
# --------------------------------------------------------------------------
def sc_lane_usb_reset(outdir):
    s = Stim("lane_usb_reset", 0)
    s.x(1, 0, 1)
    t = write_regs(s, 100, usb_cfg_base())
    nak = usb_reply(0x5A80)

    # a short SE0 (100 clocks) is not a reset
    t = 600
    s.x(t, 0, 0)
    s.x(t + 100, 0, 1)
    s.r(t + 200, 0x1B, 0x00004400)
    # a long one is
    t2 = 1200
    s.x(t2, 0, 0)
    s.x(t2 + 300, 0, 1)
    s.r(t2 + 400, 0x1B, 0x00004440)            # BUSRESET
    s.r(t2 + 420, 0x1B, 0x00004440)            # sticky
    s.w(t2 + 430, 0x1B, 0x0040)                # clear it
    s.r(t2 + 440, 0x1B, 0x00004400)
    # the lane still answers after all this
    t3 = 2000
    usb_host(s, t3, usb_token(PID_IN, USB_ADDR, USB_EP))
    s.packet(t3 + 1284 + 202, t3 + 1284 + 202, USB_BIT, nak, decode="usb_pid", pid=0xA)
    s.end(t3 + 2600)
    return s.write(outdir)


# --------------------------------------------------------------------------
# lane_sched_safe: 1.3, a start scheduled by TXGO bit 16 counts against
# at_safe, an armed packet does not
# --------------------------------------------------------------------------
def sc_lane_sched_safe(outdir):
    s = Stim("lane_sched_safe", 0)
    s.x(1, 0, 1)
    t = write_regs(s, 100, usb_cfg_base())
    syms = usb_reply(0x5A80)

    # A: a one-word packet started by a TXGO cycle in the future
    tA = 600
    s.w(tA, 0x18, (16 - 1) << 16 | 0x5A80)
    target = tA + 400
    s.w(tA + 2, 0x19, (1 << 16) | (target & 0xFFFF))
    s.packet(target + 1, target + 1, USB_BIT, syms, decode="usb_pid",
             pid=0xA)
    endA = target + 1 + len(syms) * USB_BIT
    s.level("at_safe", tA - 300, tA + 2, 1)      # before the write
    s.level("at_safe", tA + 6, target, 0)        # scheduled, not started
    s.level("at_safe", target + 2, endA - 4, 0)  # transmitting
    s.level("at_safe", endA + 3, endA + 400, 1)  # hunting again
    s.r(target + 100, 0x18, 6)                   # the entry has left
    s.r(target + 120, 0x1B, 0x00000C00)          # busy and hunting, no safe

    # B: the same packet only armed: it waits for its IN, so at_safe stays 1
    tB = endA + 600
    s.w(tB, 0x18, (16 - 1) << 16 | 0x5A80)
    s.w(tB + 2, 0x19, 1 << 17)                   # arm, no start
    s.r(tB + 40, 0x19, 0x2)                      # armed, not busy
    s.r(tB + 60, 0x1B, 0x00005400)               # armed, hunting, at_safe
    s.level("at_safe", tB + 4, tB + 1500, 1)
    s.level("tx", tB + 4, tB + 1500, 0)          # nothing is sent
    s.level("at_safe", tB + 1600, tB + 2100, 1)  # and while parked too
    s.k(tB + 1550, 1)
    s.k(tB + 2150, 0)
    s.r(tB + 2200, 0x19, 0x2)                    # the arm survived
    s.end(tB + 2400)
    return s.write(outdir)


# --------------------------------------------------------------------------
# 10BASE-T settings (lane 1)
# --------------------------------------------------------------------------
def eth_cfg(pulse_word, rxen=1):
    cfg = 3 | (rxen << 10) | (2 << 11) | (1 << 15)
    hunt = 0xD5 | (7 << 8) | (8 << 12) | (4 << 16) | (11 << 20) | (15 << 24)
    tail = 0x555 | (6 << 16)
    crccfg = 31 | (1 << 5)
    return [
        (0x00, cfg), (0x01, 5592405), (0x02, hunt), (0x03, tail),
        (0x04, 3), (0x05, 0), (0x06, pulse_word), (0x07, crccfg),
        (0x08, 0xEDB88320), (0x09, 0xDEBB20E3), (0x0A, 0),
        (0x0B, 0), (0x0C, 0), (0x0D, 0), (0x0E, 0), (0x0F, 0),
        (0x10, 0), (0x11, 0), (0x12, 0), (0x13, 0), (0x14, 0), (0x15, 0),
        (0x16, 0), (0x17, 0),
    ]


def eth_packet_bits(payload_len=43, seed=1):
    dst = [0x01, 0x02, 0x03, 0x04, 0x05, 0x06]
    src = [0x0A, 0x0B, 0x0C, 0x0D, 0x0E, 0x0F]
    payload = [(seed * 7 + i * 13) & 0xFF for i in range(payload_len)]
    frame = eth_frame_bits(dst, src, payload)
    pre = []
    for _ in range(7):
        pre += bits_lsb(0x55, 8)
    pre += bits_lsb(0xD5, 8)
    return pre + frame, frame


def eth_packet_syms(bits):
    st, syms = tx_slots(bits, 3, 0, False, 0, 0, 0, 0x555, 6)
    return syms


def sc_lane_eth_tx(outdir):
    s = Stim("lane_eth_tx", 1)
    s.x(1, 0, 0)
    t = write_regs(s, 100, eth_cfg(0x00551A2B))
    bits, frame = eth_packet_bits()
    ents = usb_fifo_entries(bits)
    syms = eth_packet_syms(bits)

    # lane 1's TX FIFO is two deep: stream the entries, one every 96 clocks
    t = 600
    s.w(t, 0x18, ((ents[0][1] - 1) << 16) | ents[0][0])
    s.w(t + 2, 0x18, ((ents[1][1] - 1) << 16) | ents[1][0])
    s.w(t + 4, 0x19, 0)                        # TXGO now
    start = t + 5
    for k in range(2, len(ents)):
        s.w(t + 100 + 96 * (k - 2), 0x18, ((ents[k][1] - 1) << 16) |
            ents[k][0])
    s.packet(start, start, ETH_HALF, syms, decode="eth_frame",
             data_slots=2 * len(bits))
    end = start + len(syms) * ETH_HALF
    # CD = 1: an edge on rx_a while transmitting sets COLL
    s.x(start + 200, 1, 0)
    s.x(start + 206, 0, 0)
    s.r(start + 300, 0x1B, 0x00000C80)         # COLL + tx busy + hunting
    s.w(start + 350, 0x1B, 0x0080)             # clear COLL
    s.r(start + 380, 0x1B, 0x00000C00)
    s.level("at_safe", start + 100, end - 100, 0)
    s.level("at_safe", end + 100, end + 400, 1)
    s.r(start + 200, 0x1B, 0x00000C00)
    s.r(end + 500, 0x1B, 0x00004400)
    s.end(end + 900)
    return s.write(outdir)


def sc_lane_eth_rx(outdir):
    s = Stim("lane_eth_rx", 1)
    s.x(1, 0, 0)
    t = write_regs(s, 100, eth_cfg(0x00551A2B))
    bits, frame = eth_packet_bits(payload_len=43, seed=2)
    t0 = 600
    ev, t_after = eth_line(frame, t0, ETH_HALF)
    for (tt, a, b) in ev:
        s.x(tt, a, b)
    # poll RXD while the frame arrives: the FIFO is two entries deep, so a
    # word every 16 bit times is read soon after it is pushed
    t = t0 + 380
    t_end = t_after + 400
    while t < t_end:
        s.r(t, 0x1A, 0, 0x0)
        t += 6
    s.rx_word_bits(frame, 8, last=1, crca=1, err=0)
    s.r(t_end - 200, 0x1B, 0x00004400, 0x00004400)
    s.end(t_end)
    return s.write(outdir)


def sc_lane_eth_pulse(outdir):
    s = Stim("lane_eth_pulse", 1)
    s.x(1, 0, 0)
    # PEN = 1, PPER = 99, PW = 2, PSYM = (1,0)
    regs = eth_cfg(99 | (2 << 16) | (1 << 20) | (1 << 22))
    t = write_regs(s, 100, regs)
    s.exp["pulses_only"] = True
    s.pulses(200, 200 + 3 * 1600 + 200, 1600, 3, 3)
    s.level("at_safe", 200, 3000, 1)
    s.r(600, 0x1B, 0x00004400)
    # the generator keeps the link up whether the owner runs or is parked
    s.k(5000, 1)
    s.pulses(5200, 5200 + 3199, 1600, 3, 2)
    s.end(5200 + 3 * 1600)
    return s.write(outdir)


def sc_lane_eth_pulse16(outdir):
    s = Stim("lane_eth_pulse16ms", 1)
    s.x(1, 0, 0)
    regs = eth_cfg(59999 | (5 << 16) | (1 << 20) | (1 << 22))
    t = write_regs(s, 100, regs)
    # PULSE is the seventh register written, so PEN takes effect two clocks
    # after its write and the first period counts from the clock after that
    pen0 = 100 + 6 * 2 + 2
    lo = pen0 + 960000 - 20
    hi = lo + 120
    s.cap_lo = lo - 40
    s.cap_hi = hi + 40
    s.exp["pulses_only"] = True
    s.pulses(lo, hi, 960000, 6, 1)
    s.end(hi + 40)
    return s.write(outdir)


# --------------------------------------------------------------------------
# lane_full0: 1.4, lane 1 without the reply engine
# --------------------------------------------------------------------------
def full0_cfg():
    cfg = (1 | (0 << 2) | (0 << 6) | (0 << 7) | (1 << 8) | (1 << 9) |
           (1 << 10))
    hunt = 0x00 | (0 << 8) | (8 << 12) | (0 << 16) | (15 << 20) | (7 << 24)
    crccfg = 4 | (1 << 5)
    return [
        (0x00, cfg), (0x01, 419430), (0x02, hunt), (0x03, 0),
        (0x04, 200 << 16), (0x05, 0), (0x06, 0), (0x07, crccfg),
        (0x08, 0x14), (0x09, 0x06), (0x0a, 0),
        (0x0b, 0), (0x0c, 0), (0x0d, 0), (0x0e, 0), (0x0f, 0),
        (0x10, 0), (0x11, 0), (0x12, 0), (0x13, 0), (0x14, 0), (0x15, 0),
        (0x16, 0), (0x17, 0),
    ]


def uart_line(s, t0, byte):
    """start 0, eight data bits LSB first, stop 1, NRZ on rx_a."""
    bits = [0] + bits_lsb(byte, 8) + [1]
    a = 1
    for k, b in enumerate(bits):
        if b != a:
            s.x(t0 + k * USB_BIT, b, 1)
            a = b
    return t0 + len(bits) * USB_BIT


def sc_lane_full0(outdir):
    s = Stim("lane_full0", 1)
    s.x(1, 1, 1)
    t = write_regs(s, 100, full0_cfg())

    # the reply engine's registers ignore writes and read 0
    t = 200
    gated = [(0x0A, 0xDEADBEEF), (0x0D, 0x00ABCDEF), (0x0E, 0x00FEDCBA),
             (0x0F, 0xFFFFFFFF)]
    gated += [(0x10 + i, 0x7FFF7FFF) for i in range(8)]
    for i, (a, v) in enumerate(gated):
        s.w(t + 2 * i, a, v)
    t2 = t + 2 * len(gated) + 20
    for i, (a, v) in enumerate(gated):
        s.r(t2 + 8 * i, a, 0)
    # the rest of the matcher and CRC A still store
    t3 = t2 + 8 * len(gated) + 20
    s.w(t3, 0x0B, 0x00000040)                  # MATCH0
    s.w(t3 + 2, 0x0C, 0x00000040)              # CARE0 (bit 6)
    s.w(t3 + 4, 0x08, 0x00000014)              # CRCA_POLY
    s.r(t3 + 10, 0x0B, 0x00000040)
    s.r(t3 + 18, 0x0C, 0x00000040)
    s.r(t3 + 26, 0x08, 0x00000014)
    s.r(t3 + 34, 0x00, 0x00000701)             # CFG stored whole

    # two units arrive: both reach the FIFO (the ACT entry that would have
    # had QUIET set was ignored) and both pulse trig
    uart_line(s, 600, 0x40)
    t_after = uart_line(s, 1080, 0xC0)
    s.count("trig", 600, 1700, 2, 1)
    for k, byte in enumerate((0x40, 0xC0)):
        ca = crc_ok(bits_lsb(byte, 8), 0, 5, 0x14, 1, 0x06, False)[0]
        v = entry_value(byte, 8, 1, 1, ca, 0, 0)
        s.r(1600 + 10 * k, 0x1A, 0x80000000 | v)
    s.r(1640, 0x1A, 0)
    s.r(1660, 0x1D, (1 << 19) | (1 << 16) | 8, 0x001DFFFF)

    # TXGO bit 17 arms nothing
    tA = 1800
    s.w(tA, 0x18, (16 - 1) << 16 | 0x1234)
    s.w(tA + 2, 0x19, 1 << 17)                 # arm: ignored
    s.r(tA + 20, 0x19, 0x0)                    # not armed, not busy
    s.r(tA + 30, 0x1B, 0x00004000, 0x00005000)  # armed bit clear, safe
    s.r(tA + 40, 0x18, 1)                      # the entry is still there
    s.level("tx", tA, tA + 300, 0)             # and nothing is sent
    s.w(tA + 60, 0x19, 1 << 19)                # flush it
    s.r(tA + 80, 0x18, 2)
    s.end(tA + 400)
    return s.write(outdir)


# --------------------------------------------------------------------------
# alien settings: a CAN-like any-level stuffing with an MSB-first CRC-15
# --------------------------------------------------------------------------
def can_frame_bits(nbytes=5):
    """SOF, 11-bit id, RTR, 4-bit DLC, nbytes of data, 15-bit CRC (MSB
    first, zero residue), so the unit's length is 72 bits."""
    body = [0]                       # SOF, dominant
    body += bits_lsb(0x123, 11)      # identifier
    body += [0]                      # RTR
    body += bits_lsb(nbytes, 4)      # DLC
    data = [(0x30 + 7 * i) & 0xFF for i in range(nbytes)]
    dbits = []
    for b in data:
        dbits += bits_lsb(b, 8)
    body += dbits
    # the CRC bits: the register value appended MSB first leaves residue 0
    s = crc_state(body, 15, 0x4599, 0, True)
    crc = [(s >> (14 - i)) & 1 for i in range(15)]
    return body + crc, data


def can_cfg():
    cfg = (1 | (5 << 2) | (1 << 5) | (0 << 6) | (0 << 7) | (1 << 8) |
           (1 << 9) | (1 << 10) | (2 << 11))
    hunt = 0xA5 | (7 << 8) | (8 << 12) | (0 << 16) | (15 << 20) | (15 << 24)
    crccfg = 14 | (0 << 5) | (1 << 6)          # CAW 14, init 0, MSB
    return [
        (0x00, cfg), (0x01, 419430), (0x02, hunt), (0x03, 0),
        (0x04, 6), (0x05, 0), (0x06, 0), (0x07, crccfg),
        (0x08, 0x4599), (0x09, 0), (0x0A, 0),
        (0x0B, 0), (0x0C, 0), (0x0D, 0), (0x0E, 0), (0x0F, 0),
        (0x10, 0), (0x11, 0), (0x12, 0), (0x13, 0), (0x14, 0), (0x15, 0),
        (0x16, 0), (0x17, 0),
    ]


def can_line(bits, t0, t_after_low=120):
    """NRZ on rx_a with any-level stuffing already applied, idle 1."""
    ev = []
    a = 1
    t = t0
    for b in bits:
        if b != a:
            ev.append((t, b, 1))
            a = b
        t += USB_BIT
    if a != 1:
        ev.append((t, 1, 1))
    return ev, t


def sc_lane_alien_can(outdir):
    s = Stim("lane_alien_can", 1)
    s.x(1, 1, 1)
    t = write_regs(s, 100, can_cfg())
    frame, data = can_frame_bits()
    pre = bits_lsb(0xA5, 8)          # the hunt pattern, right before the SOF
    st, _ = stuff(pre + frame, 5, True)
    syms = [((b & 1), 1) for b in st]          # NRZ, DIFFOUT 0, IDLE_B 1
    ents = usb_fifo_entries(pre + frame)

    # transmit the frame: two entries in the FIFO, the rest queued and
    # written when TXD reports room, as firmware streams them
    t = 600
    s.w(t, 0x18, ((ents[0][1] - 1) << 16) | ents[0][0])
    s.w(t + 2, 0x18, ((ents[1][1] - 1) << 16) | ents[1][0])
    s.w(t + 4, 0x19, 0)
    start = t + 5
    for k in range(2, len(ents)):
        s.p(start + 2 + 4 * (k - 2), 0x18,
            ((ents[k][1] - 1) << 16) | ents[k][0])
    s.packet(start, start, USB_BIT, syms, decode="can_frame",
             data_slots=len(st))
    end = start + len(syms) * USB_BIT
    s.level("at_safe", end + 100, end + 400, 1)

    # receive the same frame (stuffing applied on the line)
    t1 = end + 800
    ev, t_after = can_line(st, t1)
    for (tt, a, b) in ev:
        s.x(tt, a, b)
    t = t1 + 200
    while t < t_after + 400:
        s.r(t, 0x1A, 0, 0x0)
        t += 6
    s.rx_word_bits(frame, 8, extra_val=1, last=1, crca=1, err=None)
    # the entry's flags: pat_ok, crca_ok and arm_ok; err is left free, the
    # idle run makes the destuffer's rule fire (NOTES.md)
    s.r(t_after + 420, 0x1D,
        (1 << 19) | (1 << 17) | (1 << 16) | (6 << 12), 0x000BF000)
    s.end(t_after + 500)
    return s.write(outdir)


# --------------------------------------------------------------------------
# alien settings: UART-like NRZ, ENDMODE 0, one word per unit
# --------------------------------------------------------------------------
def uart_cfg(msb=0):
    cfg = (1 | (0 << 2) | (msb << 6) | (0 << 7) | (1 << 8) | (1 << 9) |
           (1 << 10))
    hunt = 0x00 | (0 << 8) | (8 << 12) | (0 << 16) | (15 << 20) | (7 << 24)
    times = 0
    crccfg = 0
    return [
        (0x00, cfg), (0x01, 419430), (0x02, hunt), (0x03, 0),
        (0x04, times), (0x05, 0), (0x06, 0), (0x07, crccfg),
        (0x08, 0), (0x09, 0), (0x0A, 0),
        (0x0B, 0), (0x0C, 0), (0x0D, 0), (0x0E, 0), (0x0F, 0),
        (0x10, 0), (0x11, 0), (0x12, 0), (0x13, 0), (0x14, 0), (0x15, 0),
        (0x16, 0), (0x17, 0),
    ]


def sc_lane_alien_uart(outdir):
    s = Stim("lane_alien_uart", 0)
    s.x(1, 1, 1)
    t = write_regs(s, 100, uart_cfg(0))
    # two frames, each: start 0, eight data bits LSB first, stop 1
    t0 = 600
    a = 1
    for i, byte in enumerate((0x41, 0xB6)):
        bits = [0] + bits_lsb(byte, 8) + [1]
        for k, b in enumerate(bits):
            if b != a:
                s.x(t0 + k * USB_BIT, b, 1)
                a = b
        t0 += (len(bits) + 2) * USB_BIT
    s.x(t0, 1, 1)
    # the two entries, read in order (word = the eight data bits)
    s.r(t0 + 40, 0x1A, 0x80000000 | (1 << 20) | (7 << 16) | 0x41, 0x811FFFFF)
    s.r(t0 + 60, 0x1A, 0x80000000 | (1 << 20) | (7 << 16) | 0xB6, 0x811FFFFF)
    s.r(t0 + 80, 0x1A, 0)

    # a frame sent with MSB = 1: the entry's top bit goes out first
    t5 = t0 + 400
    cfg1 = (1 | (1 << 6) | (1 << 8) | (1 << 9) | (1 << 10))
    s.w(t5, 0x00, cfg1)
    fb = [0] + bits_lsb(0x5A, 8) + [1]
    word = 0
    for k, b in enumerate(fb):
        word |= b << (len(fb) - 1 - k)
    s.w(t5 + 20, 0x18, ((len(fb) - 1) << 16) | word)
    s.w(t5 + 24, 0x19, 0)
    s.packet(t5 + 25, t5 + 25, USB_BIT, [((b & 1), 1) for b in fb])
    # and a frame received with MSB = 1: the first bit is the word's top bit
    t6 = t5 + 25 + len(fb) * USB_BIT + 200
    rx = [0] + bits_lsb(0x96, 8) + [1]
    a = 1
    for k, b in enumerate(rx):
        if b != a:
            s.x(t6 + k * USB_BIT, b, 1)
            a = b
    s.x(t6 + len(rx) * USB_BIT, 1, 1)
    w = unit_words(rx[1:9], 7, True)[0]
    s.r(t6 + (len(rx) + 3) * USB_BIT, 0x1A,
        0x80000000 | (1 << 20) | (7 << 16) | w[0], 0x811FFFFF)
    s.end(t6 + (len(rx) + 6) * USB_BIT)
    return s.write(outdir)


# --------------------------------------------------------------------------
# 1.5: the new register fields, read back (lane_newregs)
# --------------------------------------------------------------------------
def sc_lane_newregs(outdir):
    s = Stim("lane_newregs", 0)
    s.x(1, 0, 1)
    # HUNT: [28] AVG stores, 29-31 do not
    s.w(20, 0x02, 1 << 28)
    s.r(26, 0x02, 1 << 28)
    s.w(32, 0x02, (0xF << 29) | 0x0FF08780)
    s.r(38, 0x02, 0x0FF08780)
    s.w(44, 0x02, 0x1FF08780)
    s.r(50, 0x02, 0x1FF08780)
    # TIMES: [31:26] SE0LEN stores; every bit is now a field
    s.w(60, 0x04, 63 << 26)
    s.r(66, 0x04, 63 << 26)
    s.w(72, 0x04, 0xFFFFFFFF)
    s.r(78, 0x04, 0xFFFFFFFF)
    s.w(84, 0x04, 1 << 26)
    s.r(90, 0x04, 1 << 26)
    # WIN: [28] DUPLEX, [29] CLKIN, [30] CLKPOL, [31] CLKOUT store,
    # 12-15 and 23-27 still do not
    s.w(100, 0x05, 0xF << 28)
    s.r(106, 0x05, 0xF << 28)
    s.w(112, 0x05, 0xFFFFFFFF)
    s.r(118, 0x05, 0xF07F_0FFF)
    s.w(124, 0x05, 0x0067_0000)
    s.r(130, 0x05, 0x0067_0000)
    # each new field on its own, and the same-clock write/read bypass
    for i, bit in enumerate((28, 29, 30, 31)):
        s.w(140 + 8 * i, 0x05, 1 << bit)
        s.r(146 + 8 * i, 0x05, 1 << bit)
    t = 180
    s.w(t, 0x05, (1 << 31) | 0x123)
    s.r(t, 0x05, (1 << 31) | 0x123)
    # AVG on its own in HUNT through the bypass too
    s.w(t + 10, 0x02, (1 << 28) | 0x15)
    s.r(t + 10, 0x02, (1 << 28) | 0x15)
    s.end(t + 40)
    return s.write(outdir)


# --------------------------------------------------------------------------
# 1.5: SE0LEN, the pair's held level and the end rule (lane_se0len)
# --------------------------------------------------------------------------
NRZ_SE0LEN = 16


def se0len_cfg(se0len=NRZ_SE0LEN, endmode=1):
    # NRZ, no stuffing, USB-like hunt (seven 0s then a 1), ENDMODE 1
    cfg = (1 | (0 << 2) | (0 << 7) | (1 << 8) | (0 << 9) | (1 << 10) |
           (endmode << 11))
    hunt = 0x80 | (7 << 8) | (8 << 12) | (0 << 16) | (15 << 20) | (15 << 24)
    times = se0len << 26
    return [
        (0x00, cfg), (0x01, 419430), (0x02, hunt), (0x03, 0),
        (0x04, times), (0x05, 0), (0x06, 0), (0x07, 0),
        (0x08, 0), (0x09, 0), (0x0A, 0),
        (0x0B, 0), (0x0C, 0), (0x0D, 0), (0x0E, 0), (0x0F, 0),
    ] + [(0x10 + i, 0) for i in range(8)]


def sc_lane_se0len(outdir):
    s = Stim("lane_se0len", 0)
    s.x(1, 1, 0)                       # idle: lines differ, level 1
    t = write_regs(s, 100, se0len_cfg())
    tok = [1, 0, 1, 0, 1, 1, 0, 0, 1, 0, 1, 1, 0, 0, 1, 0,
           1, 1, 0, 0, 1, 0, 1, 0]    # 24 data bits
    unit = [0] * 7 + [1] + tok         # SYNC pattern, then the unit

    # unit A: the pair carries each bit (rx_a = bit, rx_b = ~bit, so the
    # lines always differ); mid-packet crossovers of SE0LEN clocks, both
    # low and both high, in the second half of a bit: the level holds,
    # no bit is lost or gained, and the unit does not end
    ev = []
    a = 1                             # the idle level
    t0 = 600
    tt = t0
    for k, b in enumerate(unit):
        if b != a:
            ev.append((tt, b, 1 - b))
            a = b
        if k == 4:                     # both lines low for SE0LEN clocks,
            ev.append((tt + 20, 0, 0))  # mid-bit
            ev.append((tt + 20 + NRZ_SE0LEN, b, 1 - b))
        if k == 10:                    # both lines high for SE0LEN clocks
            ev.append((tt + 20, 1, 1))
            ev.append((tt + 20 + NRZ_SE0LEN, b, 1 - b))
        if k == 16:                     # both lines low, only 1 clock
            ev.append((tt + 20, 0, 0))
            ev.append((tt + 21, b, 1 - b))
        tt += USB_BIT
    for (tx, va, vb) in ev:
        s.x(tx, va, vb)
    # the EOP: SE0 for 2 bit times; the first SE0LEN clocks do not end
    # the unit, the SE0LEN+1th does
    t_se0 = tt
    s.x(t_se0, 0, 0)
    s.x(t_se0 + 2 * USB_BIT, 1, 0)
    # the unit's bits: 32, two whole words, last on the second, no err
    t_end = t_se0 + 2 * USB_BIT + 100
    for i, (wd, nb) in enumerate(unit_words(tok, 15, False)):
        # the flags are meaningful only in the last word; the degenerate
        # CRC configs (POLY 0, RES 0) pass, and MATCH0/CARE0 0 match
        v = entry_value(wd, nb, 1 if i == 1 else 0,
                        1 if i == 1 else 0, 1 if i == 1 else 0,
                        1 if i == 1 else 0, 0)
        s.r(t_end + 6 * i, 0x1A, 0x80000000 | v, 0x81FFFFFF)
    s.r(t_end + 20, 0x1A, 0)
    # hunting again after the EOP
    s.r(t_end + 30, 0x1B, 0x00004600, 0x00004600)

    # unit B: the end threshold.  A short SE0 (SE0LEN clocks, then the
    # idle line) does not end the unit; a full one does.  The idle line
    # (lines differ) feeds 1 bits, so the short SE0 merely adds one.
    t1 = t_end + 400
    a = 1
    for k, b in enumerate([0] * 7 + [1] + [0, 1] * 4):
        if b != a:
            s.x(t1 + k * USB_BIT, b, 1 - b)
            a = b
    t2 = t1 + 16 * USB_BIT
    s.x(t2, 0, 0)                       # SE0LEN clocks of SE0: no end
    s.x(t2 + NRZ_SE0LEN, 1, 0)
    s.r(t2 + NRZ_SE0LEN + 60, 0x1B, 0, 0x00000400)          # in unit
    s.x(t2 + 2 * USB_BIT, 0, 0)         # a full EOP ends it
    s.x(t2 + 2 * USB_BIT + 2 * USB_BIT, 1, 0)
    s.r(t2 + 4 * USB_BIT + 100, 0x1B, 0x00004600, 0x00004600)
    s.end(t2 + 4 * USB_BIT + 200)
    return s.write(outdir)


# --------------------------------------------------------------------------
# 1.5: DUPLEX, a unit survives a transmission (lane_duplex)
# --------------------------------------------------------------------------
def duplex_cfg(duplex=1):
    # NRZ, ENDMODE 1 (the unit ends at the EOP), RXLEN 15, no stuffing
    cfg = (1 | (0 << 2) | (0 << 7) | (1 << 8) | (1 << 9) | (1 << 10) |
           (1 << 11))
    hunt = 0x80 | (7 << 8) | (8 << 12) | (0 << 16) | (15 << 20) | (15 << 24)
    win = duplex << 28
    return [
        (0x00, cfg), (0x01, 419430), (0x02, hunt), (0x03, 0),
        (0x04, 0), (0x05, win), (0x06, 0), (0x07, 0),
        (0x08, 0), (0x09, 0), (0x0A, 0),
        (0x0B, 0), (0x0C, 0), (0x0D, 0), (0x0E, 0), (0x0F, 0),
    ] + [(0x10 + i, 0) for i in range(8)]


def sc_lane_duplex(outdir):
    s = Stim("lane_duplex", 0)
    s.x(1, 1, 1)
    t = write_regs(s, 100, duplex_cfg(1))
    sync = usb_sync()
    unit = [1, 0, 1, 1, 0, 1, 0, 0, 1, 0, 1, 0, 1, 1, 0, 1,
            0, 1, 0, 0]                      # 20 bits, two words

    # the words the unit must produce, unharmed by the transmission
    exp_words = unit_words(unit, 15, False)

    # drive the SYNC + 20 bits; a transmission starts mid-unit
    t0 = 600
    ev = []
    a = 1
    tt = t0
    for b in sync + unit:
        if b != a:
            ev.append((tt, b, 1))
            a = b
        tt += USB_BIT
    for (tx, va, vb) in ev:
        s.x(tx, va, vb)
    t_last = tt

    # the EOP: two clocks of both lines low end the unit (SE0LEN 0)
    s.x(t_last, 0, 0)
    s.x(t_last + 2, 1, 1)

    # TXGO at the 12th unit bit: a two-entry packet goes out while the
    # unit keeps running (DUPLEX = 1)
    t_tx = t0 + (8 + 12) * USB_BIT
    pk_bits = bits_lsb(0xA5C3, 16)
    s.w(t_tx, 0x18, (16 - 1) << 16 | 0xA5C3)
    s.w(t_tx + 2, 0x19, 0)
    syms = tx_slots(pk_bits, 1, 0, False, 1, 1, 0, 0, 0)[1]
    s.packet(t_tx + 3, t_tx + 3, USB_BIT, syms)
    t_pkend = t_tx + 3 + len(syms) * USB_BIT
    # the unit is still running through the transmission, and the lane
    # is not at a safepoint until both the unit and the packet are done
    s.level("at_safe", t_tx, t_pkend, 0)
    s.level("at_safe", t_pkend + 1, t_pkend + 200, 1)
    t_end = t_pkend + 60
    # the degenerate CRC configs pass, and MATCH0/CARE0 0 match; 20
    # bits is not a multiple of 8, so err is set (ENDMODE 1, SE0LEN 0)
    uexp = ((1 << 20) | (1 << 19) | (1 << 18) | (1 << 17) | (1 << 16) |
            (13 << 12) | 20)
    for i, (wd, nb) in enumerate(exp_words):
        lastw = 1 if i == len(exp_words) - 1 else 0
        v = entry_value(wd, nb, lastw, lastw, lastw, lastw, lastw)
        s.r(t_end + 6 * i, 0x1A, 0x80000000 | v, 0x81FFFFFF)
    s.r(t_end + 20, 0x1A, 0)
    s.r(t_end + 30, 0x1D, uexp, 0x001FFFFF)

    # the same with DUPLEX = 0: the start abandons the unit without an
    # end event, no entries, TEND unchanged, and the packet still goes
    t2 = t_end + 400
    s.w(t2, 0x05, 0)                       # DUPLEX off
    t3 = t2 + 200
    ev = []
    a = 1
    tt = t3
    for b in sync + unit:
        if b != a:
            ev.append((tt, b, 1))
            a = b
        tt += USB_BIT
    s.x(tt, 0, 0)                           # the EOP the unit never reaches
    s.x(tt + 2, 1, 1)
    t_tx2 = t3 + (8 + 12) * USB_BIT
    s.w(t_tx2, 0x18, (16 - 1) << 16 | 0x1234)
    s.w(t_tx2 + 2, 0x19, 0)
    syms2 = tx_slots(bits_lsb(0x1234, 16), 1, 0, False, 1, 1, 0, 0, 0)[1]
    s.packet(t_tx2 + 3, t_tx2 + 3, USB_BIT, syms2)
    t_pk2 = t_tx2 + 3 + len(syms2) * USB_BIT
    s.r(t_pk2 + 100, 0x1A, 0)
    s.r(t_pk2 + 106, 0x1B, 0x00004400, 0x00004C00)
    s.r(t_pk2 + 112, 0x1D, uexp, 0x001FFFFF)  # part 1's unit, unchanged
    s.end(t_pk2 + 300)
    return s.write(outdir)
# --------------------------------------------------------------------------
# 1.5: a clock line, SPI (section 10).  Modes: (CLKPOL, IDLE_B).
# --------------------------------------------------------------------------
SPI_MODES = {0: (0, 0), 1: (1, 0), 2: (1, 1), 3: (0, 1)}


def rev8(v):
    return int(format(v, "08b")[::-1], 2)


def spi_match0(cmd, msb):
    """MATCH0's low 8 bits: the command with its first bit in bit 0."""
    return rev8(cmd) if msb else cmd & 0xFF


def spi_type(cmd, msb):
    """The unit type a command byte makes (m[0] the type's bit 0)."""
    m = spi_match0(cmd, msb)
    return m & 0xF


def bits_to_int_msb(bits):
    """MSB = 1 word packing: the first bit is the word's top bit."""
    v = 0
    for b in bits:
        v = (v << 1) | (b & 1)
    return v


def spi_cfg(mode, msb=1, rxlen=7, clkin=1, clkout=0, duplex=1,
            match0=0, care0=0, match1=0, care1=0, delay=3,
            acts=None, idle_b=None, rate=419430):
    clkpol, idb = SPI_MODES[mode]
    if idle_b is not None:
        idb = idle_b
    cfg = 1 | (msb << 6) | (idb << 9) | (1 << 10) | (3 << 11)
    win = ((1 if duplex else 0) << 28 | (1 if clkin else 0) << 29 |
           (clkpol << 30) | (1 if clkout else 0) << 31)
    hunt = rxlen << 24
    times = delay << 16
    crccfg = 0
    regs = [
        (0x00, cfg), (0x01, rate), (0x02, hunt), (0x03, 0),
        (0x04, times), (0x05, win), (0x06, 0), (0x07, crccfg),
        (0x08, 0), (0x09, 0), (0x0A, 0),
        (0x0B, match0), (0x0C, care0), (0x0D, match1), (0x0E, care1),
        (0x0F, 0),
    ]
    actw = [0] * 8
    if acts:
        # ACT words hold the even type in bits 15..0, the odd in 31..16
        for ty, v in acts.items():
            actw[ty >> 1] |= (v << 16) if ty & 1 else v
    regs += [(0x10 + i, actw[i]) for i in range(8)]
    return regs


class SpiClock:
    """The host side of an SPI transaction: drives select, the clock on
    rx_b (sampling edge CLKPOL -> ~CLKPOL, return the other way, each
    level at least two clocks, half periods drawn from a seeded
    sequence so the clock runs at random phases against the lane's
    own) and the data on rx_a.  A raw edge driven at cycle c is seen by
    the lane at stamp c + 2 (the two synchroniser flops)."""

    def __init__(self, s, mode, seed=1):
        self.s = s
        self.clkpol, self.idle_b = SPI_MODES[mode]
        self.rnd = seed
        self.bcmd = []                       # (cycle, rx_b value)

    def bval(self, c):
        """The driven clock level at cycle c."""
        v = self.idle_b
        for (t, x) in self.bcmd:
            if t <= c:
                v = x
            else:
                break
        return v

    def half(self):
        self.rnd = (self.rnd * 1103515245 + 12345) & 0x7FFFFFFF
        return 3 + (self.rnd >> 16) % 4      # 3..6 clocks per level

    def begin(self, t0, select_high_before=True):
        # select falls at t0; the clock rests at IDLE_B
        if select_high_before:
            self.s.sel(t0 - 40, 1)
        self.s.sel(t0, 0)
        self.s.x(t0 - 40, 0, self.idle_b)
        self.bcmd.append((t0 - 40, self.idle_b))
        self.t = t0 + 6                     # the first edge, >= 2 after
        return self.t                        # the synchronised fall

    def bit(self, b, launch=True, last=False):
        """One bit: data on rx_a, the sampling edge, the return edge.
        Returns (the raw sampling-edge cycle, the raw return cycle).
        With last, the transaction ends on its sampling edge, which
        leaves the clock at IDLE_B for the modes whose rest is not
        CLKPOL (resting it later would make another sampling edge)."""
        e = self.t + self.half()
        if last and self.idle_b != self.clkpol:
            if launch:
                self.s.x(self.t, b, self.clkpol)
                self.bcmd.append((self.t, self.clkpol))
            self.s.x(e, b, 1 - self.clkpol)
            self.bcmd.append((e, 1 - self.clkpol))
            self.t = e
            return e, e
        r = e + self.half()
        if launch:
            self.s.x(self.t, b, self.clkpol)
            self.bcmd.append((self.t, self.clkpol))
        self.s.x(e, b, 1 - self.clkpol)
        self.s.x(r, b, self.clkpol)
        self.bcmd.append((e, 1 - self.clkpol))
        self.bcmd.append((r, self.clkpol))
        self.t = r
        return e, r

    def bytes(self, data, msb=1):
        """Drive whole bytes; returns [(sampling edge, return), ...] of
        every bit, MSB first on the wire by default."""
        out = []
        for byte in data:
            bits = [(byte >> (7 - k)) & 1 for k in range(8)] if msb \
                else [(byte >> k) & 1 for k in range(8)]
            for b in bits:
                out.append(self.bit(b))
        return out

    def end(self, t_rise=None):
        """Select rises (ends the unit).  A window whose mode rests at
        CLKPOL leaves the clock there; the others end on their last
        sampling edge (bit(..., last=True))."""
        if t_rise is None:
            t_rise = self.t + 4
        self.s.sel(t_rise, 1)
        return t_rise


# --------------------------------------------------------------------------
# 1.5: ENDMODE 3 word pushes and whole-word ends (lane_spi_word)
# --------------------------------------------------------------------------
def sc_lane_spi_word(outdir):
    s = Stim("lane_spi_word", 0)
    s.x(1, 0, 0)
    s.sel(1, 1)
    cmd = 0x9F
    write_regs(s, 100, spi_cfg(
        0, msb=1, match0=spi_match0(cmd, 1), care0=0xFF))
    data = [cmd, 0x55, 0xC3]
    ty = spi_type(cmd, 1)

    # window A: three whole bytes, select rising exactly at a word
    # boundary.  The word is pushed one clock after its last bit's
    # stamp: the first push turns ev[0] on at that clock and not before
    ck = SpiClock(s, 0, seed=0xA1)
    t0 = 600
    ck.begin(t0)
    edges = ck.bytes(data)
    t_rise = ck.end()
    e8 = edges[7][0]
    # the push happens one clock after the last bit; the entry shows
    # in ev two clocks after that (1.6)
    s.sample("ev", e8 + 3, 0b0010)
    s.sample("ev", e8 + 4, 0b0010)
    s.sample("ev", e8 + 5, 0b0011)
    # the entries: full words, no flags, last clear on every one, and
    # the whole-word unit ends with no entry of its own
    for i, byte in enumerate(data):
        v = entry_value(byte, 8, 0, 0, 0, 0, 0)
        s.r(t_rise + 20 + 8 * i, 0x1A, 0x80000000 | v, 0x81FFFFFF)
    s.r(t_rise + 20 + 8 * 3, 0x1A, 0)
    s.r(t_rise + 80, 0x1B, 0x00004600, 0x00006600)
    s.r(t_rise + 86, 0x1C, ((t_rise + 3) << 16) | (t0 + 2), 0x00FFFFFF)
    # type from the command byte, pat_ok from MATCH0/CARE0, the
    # degenerate CRCs pass, 24 whole bits, no err
    s.r(t_rise + 92, 0x1D,
        (1 << 19) | (1 << 18) | (1 << 17) | (1 << 16) | (ty << 12) | 24,
        0x001FFFFF)
    s.level("at_safe", t0 - 100, t0 + 1, 1)
    s.level("at_safe", t0 + 4, t_rise + 2, 0)
    s.level("at_safe", t_rise + 10, t_rise + 200, 1)

    # window B: twenty bits, select rising mid-word: the partial word is
    # the unit's last entry, with last set
    bits = [1, 0, 1, 0, 1, 1, 0, 0, 1, 0, 1, 0, 1, 1, 0, 0,
            1, 1, 0, 1]
    t1 = t_rise + 400
    ck2 = SpiClock(s, 0, seed=0xB2)
    ck2.begin(t1)
    es = []
    for b in bits:
        es.append(ck2.bit(b)[0])
    t_rise2 = ck2.end()
    for i in range(2):
        v = entry_value(bits_to_int_msb(bits[8 * i:8 * i + 8]), 8, 0,
                        0, 0, 0, 0)
        s.r(t_rise2 + 20 + 8 * i, 0x1A, 0x80000000 | v, 0x81FFFFFF)
    # the partial word: 4 bits, last set, crc flags at the last byte
    v = entry_value(bits_to_int_msb(bits[16:20]), 4, 1, 0, 1, 1, 0)
    s.r(t_rise2 + 40, 0x1A, 0x80000000 | v, 0x81FFFFFF)
    s.r(t_rise2 + 46, 0x1D,
        (1 << 19) | (1 << 18) | (1 << 17) | (5 << 12) | 20, 0x001FFFFF)
    s.r(t_rise2 + 52, 0x1B, 0x00000600, 0x00000607)

    # window C: the select rise lands on the clock the last word
    # completes in, so that word is the unit's last entry
    t1c = t_rise2 + 400
    ck3 = SpiClock(s, 0, seed=0xC3)
    ck3.begin(t1c)
    edges3 = ck3.bytes([cmd, 0x5A, 0xC3])
    t_rise3 = ck3.end(edges3[23][0])   # rise with the last edge
    for i, byte in enumerate((cmd, 0x5A, 0xC3)):
        lastw = 1 if i == 2 else 0
        # the third word completed in the clock select rose: it
        # carries last and the flags, the earlier words do not
        v = entry_value(byte, 8, lastw, lastw, lastw, lastw, 0)
        s.r(t_rise3 + 20 + 8 * i, 0x1A, 0x80000000 | v, 0x81FFFFFF)
    s.r(t_rise3 + 20 + 8 * 3, 0x1A, 0)
    s.r(t_rise3 + 60, 0x1B, 0x00004600, 0x00006600)
    s.r(t_rise3 + 66, 0x1D,
        (1 << 19) | (1 << 18) | (1 << 17) | (1 << 16) |
        (ty << 12) | 24, 0x001FFFFF)
    s.level("at_safe", t_rise3 + 10, t_rise3 + 100, 1)

    # window D: enabled while select is already low, the lane waits
    # for the next fall.  RXEN off, select low, RXEN back on: the bits
    # before the next fall are nothing, and the rise is not a fall
    t1d = t_rise3 + 400
    s.w(t1d, 0x00, 1)                # RXEN off
    s.sel(t1d + 20, 0)                # select low while the lane is off
    s.w(t1d + 40, 0x00, 1 | (1 << 6) | (1 << 10) | (3 << 11))
    ck4 = SpiClock(s, 0, seed=0xD4)
    ck4.t = t1d + 60
    ck4.bcmd.append((t1d + 60, 0))
    s.x(t1d + 60, 1, 0)
    for k in range(8):                # clocked bits, rx_a high: no unit
        ck4.bit(1)
    s.r(t1d + 200, 0x1A, 0)          # nothing was received
    s.r(t1d + 206, 0x1B, 0x00004400, 0x00006400)
    t_fall_d = t1d + 260
    s.sel(t_fall_d, 1)               # the rise: still no unit
    s.sel(t_fall_d + 40, 0)          # the fall the unit waits for
    ck4.t = t_fall_d + 40
    ck4.bcmd.append((t_fall_d + 40, 0))
    ck4.bytes([cmd])
    t_rise4 = ck4.end()
    # the word was pushed one clock after its last bit, well before
    # the rise, so it carries no flags and last is clear
    v = entry_value(cmd, 8, 0, 0, 0, 0, 0)
    s.r(t_rise4 + 20, 0x1A, 0x80000000 | v, 0x81FFFFFF)
    s.r(t_rise4 + 26, 0x1A, 0)
    s.r(t_rise4 + 32, 0x1C, ((t_rise4 + 3) << 16) | (t_fall_d + 42),
        0x00FFFFFF)
    s.end(t_rise4 + 200)
    return s.write(outdir)
# --------------------------------------------------------------------------
# 1.5: the action asked after the first word, and the replies
# (lane_spi_reply)
# --------------------------------------------------------------------------
def sc_lane_spi_reply(outdir):
    s = Stim("lane_spi_reply", 0)
    # the replies are checked cycle by cycle (the clock's half periods
    # vary), so there are no evenly spaced packet spans to decode
    s.exp["no_pkts"] = True
    s.x(1, 0, 0)
    s.sel(1, 1)
    cmd = 0x9F
    ty = spi_type(cmd, 1)
    r0 = 0xA55A
    r1 = 0x3CC3
    # RUN REPLY R0, PARK REPLY R1, PAT, TRIG
    act = 1 | (1 << 3) | (1 << 5) | (1 << 6) | (1 << 10)
    t = write_regs(s, 100, spi_cfg(
        1, msb=1, match0=spi_match0(cmd, 1), care0=0xFF,
        match1=spi_match0(cmd, 1), care1=0xFF, delay=3,
        acts={ty: act}))
    s.w(t, 0x0F, r0 | (r1 << 16))

    def reply_bits(word, n=16):
        """A reply word on the wire: MSB first (MSB = 1)."""
        return [(word >> (n - 1 - k)) & 1 for k in range(n)]

    def window(t0, seed, clock_bits, data=None):
        """One select window: the command byte, then clock_bits more
        clock periods (rx_a carries data[k] if given).  Returns
        (the SpiClock, e8, the return edges, the rise cycle)."""
        ck = SpiClock(s, 1, seed=seed)
        ck.begin(t0)
        edges = ck.bytes([cmd], msb=1)
        e8 = edges[7][0]
        rets = [r for (e, r) in edges]
        for k in range(clock_bits):
            b = data[k] if data else 0
            e, r = ck.bit(b, launch=data is not None)
            rets.append(r)
        t_rise = ck.end()
        return ck, e8, rets, t_rise

    def fire_stamp(ck, e8, delay=3):
        """The reply's start stamp (1.6): asked at clock E (the action,
        stamp e8 + 3), it starts at E + DELAY + 1 at the earliest, at
        the first clock where the synchronised clock is at CLKPOL (the
        raw value two clocks before); the first symbol is on the line
        one clock after that."""
        st = e8 + 2 + 1 + delay + 1
        while ck.bval(st - 2) != ck.clkpol:
            st += 1
        return st

    def expect_reply(ck, fire, bits, rets):
        """bit 0 at the fire stamp, bit k at the k-th return edge after
        it (stamp r + 2, so the capture shows r + 3).  One sample sits
        just after the next sampling edge, before the return: the
        target must not have stepped yet (it steps on the return)."""
        s.sample("txa", fire + 1, bits[0])
        s.sample("tx", fire + 1, 1)
        nxt = [r for r in rets if r + 2 > fire]
        # between a sampling edge and the return that follows it the
        # target still holds the bit the last return gave it; a lane
        # that stepped on the sampling edge instead would already be
        # one bit further (each level lasts at least three clocks,
        # so es + 4 is strictly inside)
        es = [c for (c, v) in ck.bcmd
              if v == 1 - ck.clkpol and c + 2 > fire]
        for j in range(min(len(es), len(bits)) - 1):
            if bits[j] != bits[j + 1]:
                s.sample("txa", es[j] + 4, bits[j])
        for k in range(1, len(bits)):
            s.sample("txa", nxt[k - 1] + 3, bits[k])
        return nxt[len(bits) - 2]

    # window 1: the armed packet answers, and the arm is used up
    t0 = 600
    arm_bits = reply_bits(0x51F3) + reply_bits(0x77, 8)
    s.w(t0 - 200, 0x18, (16 - 1) << 16 | 0x51F3)
    s.w(t0 - 198, 0x18, (8 - 1) << 16 | 0x77)
    s.w(t0 - 196, 0x19, 1 << 17)
    s.r(t0 - 190, 0x19, 0x2)
    ck1, e8, rets1, t_rise1 = window(t0, 0x77, 24)
    fire = fire_stamp(ck1, e8)
    last = expect_reply(ck1, fire, arm_bits, rets1)
    s.level("tx", last + 20, t_rise1 + 10, 0)
    s.r(t_rise1 + 20, 0x19, 0x0)              # the arm is used up
    s.r(t_rise1 + 26, 0x18, 6)                # the FIFO is empty again
    s.count("trig", t0, t_rise1, 1, 1)

    # window 2: no arm, so R0 answers; at_safe owes the reply from the
    # action to the last bit
    t1 = t_rise1 + 300
    ck2, e8b, rets2, t_rise2 = window(t1, 0x88, 16)
    fire2 = fire_stamp(ck2, e8b)
    last2 = expect_reply(ck2, fire2, reply_bits(r0), rets2)
    s.level("tx", last2 + 20, t_rise2 + 10, 0)
    s.count("trig", t1, t_rise2, 1, 1)
    s.level("at_safe", t1 - 100, t1 + 1, 1)
    s.level("at_safe", e8b + 3, last2 + 8, 0)
    s.level("at_safe", last2 + 20, t_rise2 + 4, 1)

    # window 3: another command, no entry for its type: no reply, no trig
    t2 = t_rise2 + 300
    cmd2 = 0x3C
    ck3 = SpiClock(s, 1, seed=0x99)
    ck3.begin(t2)
    ck3.bytes([cmd2], msb=1)
    for k in range(8):
        ck3.bit(0, launch=False)
    t_rise3 = ck3.end()
    s.level("tx", t2, t_rise3 + 60, 0)
    s.count("trig", t2, t_rise3, 0, 1)

    # window 4: parked; an armed packet exists but the reply is the
    # word R1, and the arm survives
    t3 = t_rise3 + 300
    s.w(t3 - 100, 0x18, (16 - 1) << 16 | 0x1234)
    s.w(t3 - 98, 0x19, 1 << 17)
    s.k(t3 - 60, 1)
    ck4, e8c, rets4, t_rise4 = window(t3, 0xAA, 16)
    fire4 = fire_stamp(ck4, e8c)
    last4 = expect_reply(ck4, fire4, reply_bits(r1), rets4)
    s.level("tx", last4 + 20, t_rise4 + 10, 0)
    s.k(t_rise4 + 40, 0)
    s.r(t_rise4 + 60, 0x19, 0x2)             # the arm survived the park
    s.count("trig", t3, t_rise4, 1, 1)

    # window 5: REPLY_NEXT and ACCEPT do nothing with ENDMODE 3: no
    # reply, and no await, so the lane is at a safepoint right after
    t5 = t_rise4 + 300
    nxt = (2 | (1 << 6) | (1 << 10))          # REPLY_NEXT, PAT, TRIG
    regs = spi_cfg(1, msb=1, match0=spi_match0(cmd, 1), care0=0xFF,
                   delay=3, acts={ty: nxt})
    for i, (a, vv) in enumerate(regs):
        s.w(t5 - 200 + 2 * i, a, vv)
    s.w(t5 - 200 + 2 * len(regs), 0x0F, r0 | (r1 << 16))
    ck5 = SpiClock(s, 1, seed=0xBB)
    ck5.begin(t5)
    ck5.bytes([cmd], msb=1)
    for k in range(8):
        ck5.bit(0, launch=False)
    t_rise5 = ck5.end()
    s.level("tx", t5, t_rise5 + 60, 0)        # no reply is sent
    s.count("trig", t5, t_rise5, 1, 1)        # TRIG still pulses
    s.level("at_safe", t_rise5 + 10, t_rise5 + 150, 1)   # no await
    s.r(t_rise5 + 60, 0x1B, 0x00004400, 0x00006400)
    s.end(t_rise5 + 200)
    return s.write(outdir)


# --------------------------------------------------------------------------
# 1.5: select rising against the transmitter and the FIFO
# (lane_spi_select)
# --------------------------------------------------------------------------
def sc_lane_spi_select(outdir):
    s = Stim("lane_spi_select", 0)
    s.exp["no_pkts"] = True
    s.x(1, 0, 0)
    s.sel(1, 1)
    write_regs(s, 100, spi_cfg(0, msb=1))
    t0 = 400

    # 1. TXGO while selected and the clock resting at CLKPOL: the start
    # goes out at once.  The peer clocks while the target transmits
    # (the target steps on each return edge), and select rising
    # mid-transmission stops it at once, with no tail, and empties the
    # FIFO
    s.sel(t0, 0)
    t_tx = t0 + 40
    s.w(t_tx, 0x18, (16 - 1) << 16 | 0xA5C3)
    s.w(t_tx + 2, 0x18, (16 - 1) << 16 | 0x3C5A)
    s.w(t_tx + 4, 0x19, 0)
    # the packet's bit 0 from t_tx + 5, one bit per 40-clock clock
    # period: sampling edges up, returns down
    for k in range(1, 16):
        s.x(t_tx + 40 * k - 18, 0, 1)
        s.x(t_tx + 2 + 40 * k, 0, 0)
    for k in range(7):
        s.sample("txa", t_tx + 5 + k * 40,
                 (0xA5C3 >> (15 - k)) & 1)
    # select rises mid-packet, during bit 6's period
    t_rise = t_tx + 5 + 6 * 40
    s.sel(t_rise, 1)
    s.x(t_rise + 10, 0, 0)             # the clock rests again
    s.sample("tx", t_rise + 2, 1)      # the stop comes one clock after
    s.sample("tx", t_rise + 3, 0)      # the synchronised rise
    s.sample("txa", t_rise + 3, 0)
    s.r(t_rise + 20, 0x18, 6)          # the FIFO is emptied by the rise
    s.r(t_rise + 26, 0x19, 0)
    s.level("at_safe", t_tx + 2, t_rise + 2, 0)
    s.level("at_safe", t_rise + 10, t_rise + 200, 1)

    # 2. words left in the FIFO, not transmitting: the rise empties them
    t1 = t_rise + 300
    s.w(t1, 0x18, (16 - 1) << 16 | 0x1111)
    s.w(t1 + 2, 0x18, (16 - 1) << 16 | 0x2222)
    s.w(t1 + 4, 0x18, (16 - 1) << 16 | 0x3333)
    s.r(t1 + 10, 0x18, 3)
    s.sel(t1 + 40, 0)                  # a window with the FIFO loaded
    s.sel(t1 + 90, 1)                  # the rise empties it
    s.r(t1 + 130, 0x18, 6)

    # 3. a packet still armed: the rise keeps the FIFO and the arm
    t2 = t1 + 300
    s.w(t2, 0x18, (16 - 1) << 16 | 0x51F3)
    s.w(t2 + 2, 0x18, (8 - 1) << 16 | 0x77)
    s.w(t2 + 4, 0x19, 1 << 17)
    s.r(t2 + 10, 0x19, 0x2)
    s.sel(t2 + 40, 0)
    s.sel(t2 + 90, 1)
    s.r(t2 + 130, 0x18, 4)             # the armed packet is still there
    s.r(t2 + 136, 0x19, 0x2)
    # take the arm back before the next part
    s.w(t2 + 160, 0x19, (1 << 18) | (1 << 19))
    s.r(t2 + 170, 0x18, 6)

    # 4. TXGO while deselected waits for the next select; at_safe
    # stays low until the packet has gone
    t3 = t2 + 300
    s.w(t3, 0x18, (16 - 1) << 16 | 0x1234)
    s.w(t3 + 2, 0x19, 0)               # start: select is high, so it waits
    s.r(t3 + 10, 0x19, 0)
    s.level("at_safe", t3 + 4, t3 + 90, 0)
    s.level("tx", t3, t3 + 90, 0)
    t_fall = t3 + 100
    s.sel(t_fall, 0)                   # the fall releases the start
    for k in range(1, 17):
        s.x(t_fall + 40 * k - 20, 0, 1)
        s.x(t_fall + 40 * k, 0, 0)
    for k in range(16):
        s.sample("txa", t_fall + 3 + k * 40,
                 (0x1234 >> (15 - k)) & 1)
    t_pk_end = t_fall + 3 + 16 * 40
    s.x(t_pk_end + 10, 0, 0)           # the clock rests again
    s.sample("tx", t_pk_end, 0)
    s.r(t_pk_end + 20, 0x18, 6)
    s.sel(t_pk_end + 10, 1)            # the rise ends the open unit
    s.level("at_safe", t_pk_end + 20, t_pk_end + 120, 1)

    # 5. mode 1: a start that waits for the clock.  Select is low and
    # the clock rests at IDLE_B (0), CLKPOL is 1, so TXGO waits; the
    # clock's first rise to CLKPOL lets the packet go at once
    t4 = t_pk_end + 300
    s.w(t4, 0x05, (1 << 28) | (1 << 29) | (1 << 30))   # mode 1
    t5 = t4 + 100
    s.sel(t5, 0)
    t_tx5 = t5 + 20
    s.w(t_tx5, 0x18, (8 - 1) << 16 | 0xAB)
    t_clk = t_tx5 + 40
    s.w(t_tx5 + 2, 0x19, 0)            # waits: the clock is not at CLKPOL
    s.level("tx", t_tx5, t_clk + 2, 0)
    s.level("at_safe", t_tx5 + 4, t_clk + 2, 0)
    s.x(t_clk, 0, 1)                   # the peer raises the clock
    # the return edges (rises to CLKPOL) step the transmitter; the
    # sampling edges fall 20 clocks after each rise
    for j in range(8):
        s.x(t_clk + 20 + 40 * j, 0, 0)
        s.x(t_clk + 40 + 40 * j, 0, 1)
    s.sample("txa", t_clk + 3, (0xAB >> 7) & 1)
    for k in range(1, 8):
        s.sample("txa", t_clk + 3 + k * 40, (0xAB >> (7 - k)) & 1)
    # the last bit's period ends at the next return edge
    t_pk5 = t_clk + 3 + 8 * 40
    s.sample("tx", t_pk5, 0)
    s.x(t_pk5 + 10, 0, 0)              # the clock rests again
    s.r(t_pk5 + 20, 0x18, 6)
    # the unit the select fall opened is still open: at_safe returns
    # only after the select rise ends it
    s.level("at_safe", t_pk5 + 10, t_pk5 + 40, 0)
    s.sel(t_pk5 + 40, 1)
    s.level("at_safe", t_pk5 + 50, t_pk5 + 150, 1)
    s.end(t_pk5 + 200)
    return s.write(outdir)


# --------------------------------------------------------------------------
# 1.5: all four SPI modes, MSB 0 and 1 (lane_spi_modes)
# --------------------------------------------------------------------------
def sc_lane_spi_modes(outdir):
    s = Stim("lane_spi_modes", 0)
    s.exp["no_pkts"] = True
    s.x(1, 0, 0)
    s.sel(1, 1)
    cmd_pat = 0x9F                       # the wire bits are the same in
    ty = spi_type(cmd_pat, 1)            # every mode; only the byte
    r0 = 0xC35A                          # written to MATCH0 differs
    act = 1 | (1 << 3) | (1 << 5) | (1 << 6) | (1 << 10)
    t = 300

    def window(t0, mode, msb, seed):
        cmd = cmd_pat if msb else rev8(cmd_pat)
        ck = SpiClock(s, mode, seed=seed)
        regs = spi_cfg(mode, msb=msb,
                       match0=spi_match0(cmd, msb), care0=0xFF,
                       delay=2, acts={ty: act})
        for i, (a, v) in enumerate(regs):
            s.w(t0 - 200 + 2 * i, a, v)
        s.w(t0 - 200 + 2 * len(regs), 0x0F, r0 | (r0 << 16))
        ck.begin(t0)
        edges = ck.bytes([cmd, 0x5A], msb=msb)
        e8 = edges[7][0]
        rets = [r for (e, r) in edges]
        for k in range(16):
            e, r = ck.bit(0, launch=False, last=(k == 15))
            rets.append(r)
        t_rise = ck.end()
        # the reply: the word R0, in the wire order the CFG's MSB gives
        if msb:
            rbits = [(r0 >> (15 - k)) & 1 for k in range(16)]
        else:
            rbits = [(r0 >> k) & 1 for k in range(16)]
        fire = e8 + 2 + 1 + 2 + 1     # 1.6: E + DELAY + 1
        while ck.bval(fire - 2) != ck.clkpol:
            fire += 1
        s.sample("txa", fire + 1, rbits[0])
        s.sample("tx", fire + 1, 1)
        nxt = [r for r in rets if r + 2 > fire]
        for k in range(1, 16):
            s.sample("txa", nxt[k - 1] + 3, rbits[k])
        s.level("tx", nxt[14] + 20, t_rise + 10, 0)
        # the unit: 16 command bits then 16 reply-period bits (rx_a is
        # low), four whole words, no partial one
        wd = [cmd, 0x5A, 0x00, 0x00]
        for i in range(4):
            v = entry_value(wd[i], 8, 0, 0, 0, 0, 0)
            s.r(t_rise + 30 + 8 * i, 0x1A, 0x80000000 | v, 0x81FFFFFF)
        s.r(t_rise + 30 + 8 * 4, 0x1A, 0)
        s.r(t_rise + 90, 0x1C, ((t_rise + 3) << 16) | (t0 + 2),
            0x00FFFFFF)
        s.count("trig", t0, t_rise, 1, 1)
        s.level("at_safe", t0 - 100, t0 + 1, 1)
        s.level("at_safe", t0 + 4, t_rise + 2, 0)
        s.level("at_safe", t_rise + 10, t_rise + 150, 1)
        return t_rise

    # modes 0 and 2 with MSB 1, modes 1 and 3 with MSB 0: all four
    # (CLKPOL, IDLE_B) combinations and both bit orders, the clock at
    # random phases against the lane's own
    t_r = window(t, 0, 1, 0x11)
    t_r = window(t_r + 400, 1, 0, 0x22)
    t_r = window(t_r + 400, 2, 1, 0x33)
    t_r = window(t_r + 400, 3, 0, 0x44)
    s.end(t_r + 300)
    return s.write(outdir)


# --------------------------------------------------------------------------
# 1.5: the master makes the clock (CLKOUT) and receives through its
# own clock (lane_spi_master)
# --------------------------------------------------------------------------
MASTER_RATE = 1 << 21                   # one tick every 8 clocks
MBIT = 16                               # one bit: two ticks


def master_cfg(mode):
    clkpol, idle_b = SPI_MODES[mode]
    return spi_cfg(mode, msb=1, rxlen=15, clkin=1, clkout=1, duplex=1,
                   idle_b=idle_b, rate=MASTER_RATE)


def sc_lane_spi_master(outdir):
    s = Stim("lane_spi_master", 0)
    s.exp["no_pkts"] = True
    s.x(1, 0, 0)
    s.sel(1, 1)
    s.loop(1, 1)
    data = [1, 0, 1, 1, 0, 1, 1, 1, 1, 1, 1, 0, 0, 1, 0, 1]
    t = 300

    def one(mode, t0):
        regs = master_cfg(mode)
        for i, (a, v) in enumerate(regs):
            s.w(t0 - 200 + 2 * i, a, v)
        clkpol, idle_b = SPI_MODES[mode]
        # the transaction: select falls, TXGO lets the packet go at
        # once, and the peer's answer is driven on rx_a at each bit
        s.sel(t0 - 60, 1)
        s.sel(t0, 0)
        s.w(t0 + 10, 0x18, (16 - 1) << 16 | 0xABCD)
        s.w(t0 + 12, 0x19, 0)            # no wait: the master makes the clock
        p0 = t0 + 13                     # the packet's first symbol
        # the clock: CLKPOL in the first half of each bit, ~CLKPOL in
        # the second; idle at IDLE_B before and after
        s.sample("txb", p0 - 2, idle_b)
        s.sample("tx", p0 - 1, 0)
        for k in range(16):
            s.sample("txb", p0 + k * MBIT + 4, clkpol)
            s.sample("txb", p0 + k * MBIT + 12, 1 - clkpol)
            s.sample("txa", p0 + k * MBIT + 4,
                     (0xABCD >> (15 - k)) & 1)
            # the peer's answer bit, stable across the sampling edge
            s.x(p0 + k * MBIT, data[k], idle_b)
        t_end = p0 + 16 * MBIT           # the last half ends; the next
        s.sample("txb", t_end + 20, idle_b)  # tick ends the packet
        s.sample("tx", t_end + 20, 0)
        s.level("tx", t_end + 4, t_end + 100, 0)
        # the select rise ends the unit; the received word is the
        # peer's answer, MSB first
        s.sel(t_end + 40, 1)
        # a whole 16-bit word: pushed one clock after its last bit, so
        # last is clear (ENDED and UNIT tell the end)
        v = entry_value(bits_to_int_msb(data), 16, 0, 0, 0, 0, 0)
        s.r(t_end + 60, 0x1A, 0x80000000 | v, 0x81FFFFFF)
        s.r(t_end + 66, 0x1A, 0)
        s.r(t_end + 72, 0x1C, ((t_end + 43) << 16) | (t0 + 2),
            0x00FFFFFF)
        s.level("at_safe", t0 - 100, t0 - 1, 1)
        s.level("at_safe", t0 + 12, t_end + 2, 0)
        return t_end

    t_end = one(0, t)
    t_end = one(1, t_end + 400)
    t_end = one(2, t_end + 400)
    t_end = one(3, t_end + 400)
    # CLKOUT without CLKIN, RXEN off: the clock goes out, nothing is
    # received (the receiver would tick on its own accumulator)
    regs = master_cfg(1)
    for i, (a, v) in enumerate(regs):
        s.w(t_end + 200 + 2 * i, a, v)
    s.w(t_end + 200 + 2 * len(regs), 0x05,
        (1 << 28) | (1 << 30) | (1 << 31))   # DUPLEX, CLKPOL, CLKOUT
    s.w(t_end + 202 + 2 * len(regs), 0x00, 0x1841)  # RXEN off
    t5 = t_end + 500
    s.sel(t5, 0)
    s.w(t5 + 10, 0x18, (16 - 1) << 16 | 0x1234)
    s.w(t5 + 12, 0x19, 0)
    p5 = t5 + 13
    for k in range(16):
        s.sample("txb", p5 + k * MBIT + 4, 1)
        s.sample("txb", p5 + k * MBIT + 12, 0)
        s.sample("txa", p5 + k * MBIT + 4, (0x1234 >> (15 - k)) & 1)
    s.sample("txb", p5 + 16 * MBIT + 20, 0)
    s.sample("tx", p5 + 16 * MBIT + 20, 0)
    s.sel(t5 + 16 * MBIT + 60, 1)
    s.r(t5 + 16 * MBIT + 80, 0x1A, 0)
    s.end(t5 + 16 * MBIT + 200)
    return s.write(outdir)


# --------------------------------------------------------------------------
# 1.5: AVG, averaged edges (lane_avg)
# --------------------------------------------------------------------------
AVG_BIT = 2048                          # the exactness part's bit, clocks
AVG_RATE = (1 << 24) // AVG_BIT         # one tick per bit


def avg_cfg(rate, rsph=13, rxlen=15, avg=1, quiet=3):
    # Manchester, ENDMODE 2 (QUIET ticks), the section-10 hunt
    cfg = (3 | (0 << 2) | (0 << 6) | (0 << 7) | (0 << 8) | (0 << 9) |
           (1 << 10) | (2 << 11) | (1 << 15))
    hunt = (0xD5 | (7 << 8) | (rsph << 12) | (0 << 16) | (15 << 20) |
            (rxlen << 24) | (avg << 28))
    crccfg = 31 | (1 << 5)              # CRC-32/ISO-HDLC, as section 10
    return [
        (0x00, cfg), (0x01, rate), (0x02, hunt), (0x03, 0),
        (0x04, quiet), (0x05, 0), (0x06, 0), (0x07, crccfg),
        (0x08, 0xEDB88320), (0x09, 0xDEBB20E3), (0x0A, 0),
        (0x0B, 0), (0x0C, 0), (0x0D, 0), (0x0E, 0), (0x0F, 0),
    ] + [(0x10 + i, 0) for i in range(8)]


def sc_lane_avg(outdir):
    from lane_proto import AvgReceiver
    s = Stim("lane_avg", 0)
    s.x(1, 0, 0)

    # ---- part A: a preamble locks from any phase, and a frame with
    # jittered edges still arrives (the section-10 settings).  The
    # frame is 128 bits, eight whole words, so the FIFO holds it; the
    # idle bits the QUIET end adds push a ninth entry that overruns,
    # which the drop rule handles
    regs = avg_cfg(5592405)
    write_regs(s, 100, regs)
    payload = [(0x30 + 7 * i) & 0xFF for i in range(12)]
    pbits = []
    for b in payload:
        pbits += bits_lsb(b, 8)
    frame = pbits + eth_crc32(pbits)          # 96 + 32 = 128 bits
    ca = crc_ok(frame, 0, 32, 0xEDB88320, 1, 0xDEBB20E3, False)[0]

    def drive_frame(t0, jitter=None):
        """Preamble, SFD and the 128-bit frame on rx_a (Manchester),
        every edge moved by -1, 0 or +1 clocks when jitter is on.
        Returns the cycle after the trailing idle."""
        line = []
        for _ in range(7):
            line += bits_lsb(0x55, 8)
        line += bits_lsb(0xD5, 8)
        line += frame
        ev = []
        t = t0
        a = 0
        for bit in line:
            for level in (1 - bit, bit):
                if level != a:
                    ev.append((t, level))
                    a = level
                t += ETH_HALF
        if a != 0:
            ev.append((t, 0))
        for (c, v) in ev:
            if jitter is None:
                s.x(c, v, 0)
            else:
                rnd[0] = (rnd[0] * 1103515245 + 12345) & 0x7FFFFFFF
                s.x(c + ((rnd[0] >> 16) % 3) - 1, v, 0)
        return t + 40

    rnd = [1]
    t = 800
    ends = []
    for ph in (0, 1, 2):
        ends.append(drive_frame(t + ph))
        t = ends[-1] + 200
    ends.append(drive_frame(t))              # every edge jittered
    words = unit_words(frame, 15, False)
    assert len(words) == 8
    # 1.6: a pair with equal halves gives no bit, so the idle line
    # after the frame adds none: the unit is the 128 frame bits, and
    # the eighth word, pushed at the QUIET end, is its last word and
    # carries the flags
    for i, te in enumerate(ends):
        for j in range(7):
            wd, nb = words[j]
            v = entry_value(wd, nb, 0, 0, 0, 0, 0)
            s.r(te + 6 * j, 0x1A, 0x80000000 | v, 0x81FFFFFF)
        wd8, _ = words[7]
        v8 = entry_value(wd8, 16, 1, 1, ca, 1, 0)
        s.r(te + 6 * 7, 0x1A, 0x80000000 | v8, 0x81FFFFFF)
        s.r(te + 6 * 8, 0x1A, 0)
        s.r(te + 6 * 9, 0x1B, 0x00004600, 0x00006600)
        # the unit: the 128 frame bits, CRC-32 good, the degenerate
        # CRC B good
        s.r(te + 6 * 10, 0x1D,
            (1 << 19) | (1 << 18) | (1 << 17) | (1 << 16) | 128,
            0x001FFFFF)

    # ---- part B: the exact phase arithmetic, made observable
    # through the match and end stamps.  RSPH is 0, so a move pulls
    # the phase away from the tick point and no later edge re-anchors
    # a disagreeing lane onto the same tick.  The drive: a pause,
    # then a wide blip -- the first edge after the pause, which
    # restarts the phase under every reading -- and a second blip
    # shortly after, whose move, 1/8 of its error, is where the
    # readings disagree; then seven quiet periods, the pattern's 1
    # and the unit's word bits at full periods.  A lane whose
    # arithmetic differs puts its ticks elsewhere: the match happens
    # at another clock (TSTART) and the sixteenth bit lands at
    # another clock (TEND), both of which the check pins exactly
    tB = ends[-1] + 300 * ETH_HALF
    write_regs(s, tB, [
        (0x00, 1 | (1 << 10)),          # NRZ, ENDMODE 0, RXEN
        (0x01, AVG_RATE),
        (0x02, 0x80 | (7 << 8) | (15 << 20) |
           (15 << 24) | (1 << 28)),     # RSPH 0, window 0..15, AVG
        (0x04, 0), (0x05, 0), (0x07, 0), (0x08, 0), (0x09, 0),
    ])
    t_idle = tB + 6                     # the reference starts here
    t_blip = t_idle + 4 * AVG_BIT       # the pause before the blips
    # the wide blip's rise is the first edge after the pause and so
    # restarts the phase; the second blip is not the first and so
    # moves it.  The pre-edge keeps the pattern's rise from being the
    # first edge after a pause too: without it the phase would restart
    # there and the match tick would land one period late, dropping
    # the word's first bit
    blips = [(t_blip, 1), (t_blip + 300, 0),
             (t_blip + 900, 1), (t_blip + 1200, 0)]
    t_bits = t_blip + 8 * AVG_BIT
    blips += [(t_bits + 5 * AVG_BIT, 1),
              (t_bits + 5 * AVG_BIT + 300, 0)]
    stream = [0] * 7 + [1] + bits_lsb(0x5AC3, 16) + [0] * 2
    edges = list(blips)
    a = 0
    for k, b in enumerate(stream):
        if b != a:
            edges.append((t_bits + k * AVG_BIT, b))
            a = b
    for (c, v) in edges:
        s.x(c, v, 1)

    def level_at(c):
        v = 0
        for (dc, dv) in edges:
            if dc <= c:
                v = dv
            else:
                break
        return v

    # the reference (section 3's words, 1.6's cut-down) predicts the
    # match tick and the sixteenth bit's tick exactly
    ref = AvgReceiver(AVG_RATE, 0, 0, 15)
    curs = t_idle
    hist = []
    unit_bits = []
    matched = False
    tstart = None
    tend = None
    stop = t_bits + len(stream) * AVG_BIT + 4 * AVG_BIT
    while curs < stop:
        lvl = level_at(curs - 2)
        ticked, sampled = ref.step(lvl, matched)
        if ticked:
            hist.append(sampled)
            if not matched and len(hist) >= 8 and \
                    hist[-8:] == [0] * 7 + [1]:
                matched = True
                tstart = curs
            elif matched:
                unit_bits.append(sampled)
                if len(unit_bits) == 16:
                    tend = curs + 1      # the end event's stamp
                    break
        curs += 1
    assert matched and tend is not None, "the reference never matched"
    word = bits_to_int(unit_bits)
    v = entry_value(word, 16, 1, 1, 1, 1, 0)
    t_end = t_bits + len(stream) * AVG_BIT + 40
    s.r(t_end, 0x1A, 0x80000000 | v, 0x81FFFFFF)
    s.r(t_end + 6, 0x1A, 0)
    ty = bits_to_int(unit_bits[:4])
    s.r(t_end + 12, 0x1D,
        (1 << 19) | (1 << 18) | (1 << 17) | (1 << 16) | (ty << 12) | 16,
        0x001DFFFF)
    # TSTART at the match tick and TEND one clock after the sixteenth
    # bit's tick, exactly as the reference predicts them
    s.r(t_end + 18, 0x1C, (tend << 16) | tstart, 0x00FFFFFF)
    s.level("at_safe", tB - 100, t_blip - 10, 1)
    s.end(t_end + 100)
    return s.write(outdir)


# --------------------------------------------------------------------------
# 1.5: the one extra bit SE0LEN tolerates, in err and in ACCEPT's
# length (lane_se0len_extra)
# --------------------------------------------------------------------------
def usb_cfg_se0len(delay=200, window=720, mblen=87):
    regs = usb_cfg_base(delay=delay, window=window, mblen=mblen)
    times = (38 << 8) | (delay << 16) | (NRZ_SE0LEN << 26)
    regs[4] = (0x04, times)
    return regs


def sc_lane_se0len_extra(outdir):
    s = Stim("lane_se0len_extra", 0)
    s.x(1, 0, 1)
    t = write_regs(s, 100, usb_cfg_se0len())
    sync = usb_sync()

    # 1. a token of 8k+1 unit bits: not an err (the extra bit tolerance)
    def unit_bits(n):
        body = [1, 0, 1, 0, 1, 1, 0, 0]
        while len(body) < n:
            body.append((len(body) * 3 + 1) & 1)
        return body[:n]

    def drive_unit(t0, bits):
        stuffed, _ = stuff(sync + bits, 6, False)
        ev, t_after = usb_line(stuffed, t0, USB_BIT, (0, 1))
        for (tx, va, vb) in ev:
            s.x(tx, va, vb)
        return t_after

    u41 = unit_bits(41)
    t_after = drive_unit(600, u41)
    # 41 = 8*5+1 bits: not an err, and the type is the first four bits
    s.r(t_after + 60, 0x1D, (5 << 12) | 41, 0x001FFFFF)
    s.r(t_after + 66, 0x1D, 0, 1 << 20)                  # err clear

    # 2. a token of 8k+2 unit bits: an err
    u42 = unit_bits(42)
    t_after = drive_unit(t_after + 400, u42)
    s.r(t_after + 60, 0x1D, (1 << 20) | (5 << 12) | 42, 0x001FFFFF)

    # 3. SETUP then a DATA unit of MBLEN+2 bits: accepted, ACKed
    payload = [0x10, 0x32, 0x54, 0x76, 0x98, 0xBA, 0xDC, 0xFE]
    data0 = usb_data(PID_DATA0, payload)
    # one extra bit: the same value as the last, unless that would make
    # a seventh one in a row (the destuffer would take it for a stuffed
    # bit); then its complement
    run = 0
    for b in data0:
        run = run + 1 if b else 0
    extra = list(data0) + [data0[-1] if run < 6 else 1 - data0[-1]]
    t3 = t_after + 600
    usb_host(s, t3, usb_token(PID_SETUP, USB_ADDR, USB_EP))
    t_d = t3 + 1560
    t_after = drive_unit(t_d, extra)
    # the EOP now needs SE0LEN+1 clocks to end, so the end event (and
    # the reply) comes 15 clocks later than the 1.4 flow; the six RX
    # entries are the two tokens of parts 1 and 2
    L = 4 + len(stuff(sync + extra, 6, False)[0]) * USB_BIT
    # the EOP needs SE0LEN + 1 clocks, so TEND is 15 clocks past the
    # nominal L, and the reply's first symbol at TEND + DELAY + 2
    s.packet(t_d + L + 217, t_d + L + 217, USB_BIT,
             usb_reply(0xD280), decode="usb_pid", pid=0x2)
    s.r(t_d + L + 60, 0x1E, 0x76543210)
    s.r(t_d + L + 66, 0x1F, 0xFEDCBA98)
    s.r(t_d + L + 76, 0x1B, 0x00000706, 0x000047FF)
    s.r(t_d + L + 82, 0x1D, (1 << 18) | (3 << 12) | 89, 0x001FFFFF)
    s.w(t_d + L + 120, 0x1F, 0)

    # 4. a SETUP then MBLEN+3 bits: too long, nothing stored, no ACK,
    # and (an awaited unit) nothing pushed either
    too = list(data0) + list(data0[-2:])
    t4 = t_d + L + 1600               # after the ACK has gone out
    usb_host(s, t4, usb_token(PID_SETUP, USB_ADDR, USB_EP))
    t_d2 = t4 + 1560
    t_after = drive_unit(t_d2, too)
    L2 = 4 + len(stuff(sync + too, 6, False)[0]) * USB_BIT
    s.level("tx", t_d2 + L2 + 100, t_d2 + L2 + 500, 0)
    s.r(t_d2 + L2 + 80, 0x1B, 0x00004606, 0x000047FF)
    s.end(t_d2 + L2 + 200)
    return s.write(outdir)


# --------------------------------------------------------------------------
def main():
    outdir = sys.argv[1] if len(sys.argv) > 1 else "tests/vectors"
    os.makedirs(outdir, exist_ok=True)
    names = []
    for fn in (sc_lane_bus, sc_lane_tx, sc_lane_usb_in, sc_lane_usb_armed,
               sc_lane_sched_safe,
               sc_lane_usb_setup, sc_lane_usb_out, sc_lane_usb_parked,
               sc_lane_usb_reset, sc_lane_eth_tx, sc_lane_eth_rx,
               sc_lane_eth_pulse, sc_lane_eth_pulse16, sc_lane_full0,
               sc_lane_alien_can, sc_lane_alien_uart,
               sc_lane_newregs, sc_lane_se0len, sc_lane_se0len_extra,
               sc_lane_duplex, sc_lane_spi_word, sc_lane_spi_reply, sc_lane_spi_select,
               sc_lane_spi_modes, sc_lane_spi_master, sc_lane_avg):
        names.append(fn(outdir))
    print("\n".join(names))


if __name__ == "__main__":
    main()
