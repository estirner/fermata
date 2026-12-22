"""Protocol encoders and decoders for the fermata_lane suite.

Everything here is written from the references specs/lane.md names: USB 2.0
chapters 7 and 8 (SYNC, NRZI, bit stuffing, EOP, PIDs, CRC5, CRC16),
IEEE 802.3 clause 14 (Manchester, preamble, SFD, CRC-32, TP_IDL) and the CRC
catalogue's parameter sets.  The lane's own CRC rule (section 5: run the
register over the unit bits from CRCSTART, latch "state == RES" after a bit
that brings the bit count to a multiple of 8) is modelled bit by bit here.
"""

# --------------------------------------------------------------------------
# CRC, exactly as section 5 defines the lane's checkers
# --------------------------------------------------------------------------

def crc_step(state, bit, width, poly, msb):
    if msb:
        f = ((state >> (width - 1)) & 1) ^ bit
        return ((state << 1) ^ (poly if f else 0)) & ((1 << width) - 1)
    f = (state & 1) ^ bit
    return (state >> 1) ^ (poly if f else 0)


def crc_state(bits, width, poly, init, msb):
    s = ((1 << width) - 1) if init else 0
    for b in bits:
        s = crc_step(s, b, width, poly, msb)
    return s


def crc_ok(bits, crcstart, width, poly, init, res, msb):
    """The lane's crc_ok for a unit: the value latched by the last bit that
    brought the bit count to a multiple of 8 (only bits from CRCSTART on are
    fed to the register)."""
    s = ((1 << width) - 1) if init else 0
    ok = 0
    for i, b in enumerate(bits):
        if i >= crcstart:
            s = crc_step(s, b, width, poly, msb)
            if (i + 1) % 8 == 0:
                ok = 1 if s == res else 0
    return ok, s


# --------------------------------------------------------------------------
# Bit helpers
# --------------------------------------------------------------------------

def bits_lsb(value, n):
    return [(value >> i) & 1 for i in range(n)]


def bits_to_int(bits):
    v = 0
    for i, b in enumerate(bits):
        if b:
            v |= 1 << i
    return v


def int_to_bits16(value, n):
    return [(value >> i) & 1 for i in range(n)]


# --------------------------------------------------------------------------
# Bit stuffing (section 3)
# --------------------------------------------------------------------------

def stuff(bits, count, any_level):
    """Insert stuffed bits.  Returns (stuffed, is_stuffed) where is_stuffed
    marks the inserted positions."""
    if count == 0:
        return list(bits), [False] * len(bits)
    out, mark = [], []
    run, run_val = 0, 0
    for b in bits:
        same = (b == run_val) if any_level else bool(b)
        if same:
            run += 1
        else:
            run = 1 if any_level else 0
        run_val = b
        out.append(b)
        mark.append(False)
        if count and run == count:
            # the stuffed bit, complement for CAN, 0 for USB
            sb = (0 if run_val else 1) if any_level else 0
            out.append(sb)
            mark.append(True)
            run = 1 if any_level else 0
            run_val = sb
    return out, mark


def unstuff(bits, count, any_level):
    """Receiver side of the rule: returns (data bits, stuff_error)."""
    if count == 0:
        return list(bits), False
    out = []
    run, run_val = 0, 0
    err = False
    i = 0
    while i < len(bits):
        b = bits[i]
        if run == count:
            want = (0 if not any_level else (0 if run_val else 1))
            if b != want:
                err = True
            run = 1 if any_level else 0
            run_val = b
        else:
            out.append(b)
            same = (b == run_val) if any_level else bool(b)
            run = run + 1 if same else (1 if any_level else 0)
            run_val = b
        i += 1
    return out, err


# --------------------------------------------------------------------------
# Line codes: the symbols a transmitter drives, one per tick
# --------------------------------------------------------------------------

def symbols_nrz(bits, diffout, idle_b):
    """[(a, b)] for each bit, NRZ."""
    return [(b, (1 - b) if diffout else idle_b) for b in bits]


def symbols_nrzi(bits, idle_a, diffout, idle_b):
    level = idle_a
    out = []
    for b in bits:
        if b == 0:
            level ^= 1
        out.append((level, (1 - level) if diffout else idle_b))
    return out


def symbols_man(bits):
    out = []
    for b in bits:
        out.append((1 - b, b))          # first half
        out.append((b, 1 - b))          # second half
    return out


def symbols_raw(bits):
    out = []
    for i in range(0, len(bits), 2):
        hi = bits[i]
        lo = bits[i + 1] if i + 1 < len(bits) else 0
        out.append((hi, lo))
    return out


def symbols_tail(tail, tailn):
    return [((tail >> (2 * k)) & 1, (tail >> (2 * k + 1)) & 1)
            for k in range(tailn)]


def tx_slots(bits, code, count, any_level, idle_a, idle_b, diffout,
             tail, tailn):
    """The full symbol sequence of a transmitted packet: the data bits with
    their stuffed bits, then the tail."""
    sb, _ = stuff(bits, count, any_level)
    if code == 0:
        syms = symbols_raw(sb)
    elif code == 1:
        syms = symbols_nrz(sb, diffout, idle_b)
    elif code == 2:
        syms = symbols_nrzi(sb, idle_a, diffout, idle_b)
    else:
        syms = symbols_man(sb)
    return sb, syms + symbols_tail(tail, tailn)


# --------------------------------------------------------------------------
# USB (low speed): SYNC, PIDs, tokens, data packets
# --------------------------------------------------------------------------

PID_OUT, PID_IN, PID_SETUP = 0x1, 0x9, 0xD
PID_DATA0, PID_DATA1, PID_ACK, PID_NAK = 0x3, 0xB, 0x2, 0xA
PID_STALL = 0xE


def pid_byte(pid):
    """The 8 bits of a PID byte, LSB first."""
    return bits_lsb((~pid & 0xF) << 4 | (pid & 0xF), 8)


def usb_sync():
    return [0, 0, 0, 0, 0, 0, 0, 1]


def usb_crc5(bits11):
    """The five CRC bits a token carries: the complement of the register,
    LSB first (the lane's residue is then 0x06)."""
    s = crc_state(bits11, 5, 0x14, 1, False)
    return bits_lsb(~s & 0x1F, 5)


def usb_crc16(bits):
    s = crc_state(bits, 16, 0xA001, 1, False)
    return bits_lsb(~s & 0xFFFF, 16)


def usb_token(pid, addr, ep):
    """Unit bits of a token: PID, address, endpoint, CRC5 (= 24 bits).
    The SYNC is not part of the unit."""
    body = bits_lsb(addr & 0x7F, 7) + bits_lsb(ep & 0xF, 4)
    return pid_byte(pid) + body + usb_crc5(body)


def usb_data(pid, payload):
    """Unit bits of a DATA packet: PID, 8 payload bytes, CRC16 (= 88 bits)."""
    body = []
    for byte in payload:
        body += bits_lsb(byte, 8)
    return pid_byte(pid) + body + usb_crc16(body)


def usb_line(bits_with_sync, t0, bit_clocks=40, idle=(0, 1),
             eop_clocks=(2 * 40, 40), end_high=True):
    """Drive schedule for a host packet on (rx_a, rx_b): NRZI, then the EOP
    (SE0 for two bit times, then J for one).  Returns [(cycle, a, b)]."""
    a, b = idle
    t = t0
    ev = []
    for bit in bits_with_sync:
        if bit == 0:
            a ^= 1
            b ^= 1
        ev.append((t, a, b))
        t += bit_clocks
    ev.append((t, 0, 0))
    t += eop_clocks[0]
    ev.append((t, idle[0], idle[1]))
    t += eop_clocks[1]
    return ev, t


# --------------------------------------------------------------------------
# Ethernet (10BASE-T): preamble, SFD, Manchester, CRC-32
# --------------------------------------------------------------------------

def eth_crc32(bits):
    s = crc_state(bits, 32, 0xEDB88320, 1, False)
    return bits_lsb(~s & 0xFFFFFFFF, 32)


def eth_frame_bits(dst, src, payload, length=None):
    """Unit bits (after the SFD): destination, source, length/type, payload
    and the FCS, each byte LSB first."""
    if length is None:
        length = len(payload)
    body = []
    for byte in list(dst) + list(src):
        body += bits_lsb(byte, 8)
    body += bits_lsb(length & 0xFFFF, 8)
    body += bits_lsb((length >> 8) & 0xFF, 8)
    for byte in payload:
        body += bits_lsb(byte, 8)
    return body + eth_crc32(body)


def eth_line(frame_bits, t0, half_clocks=3, preamble_bytes=7):
    """Host schedule on (rx_a, rx_b): preamble, SFD, frame, then idle.
    Returns [(cycle, a, b)] transitions."""
    bits = []
    for _ in range(preamble_bytes):
        bits += bits_lsb(0x55, 8)
    bits += bits_lsb(0xD5, 8)
    bits += list(frame_bits)
    t = t0
    ev = []
    a = 0
    for bit in bits:
        half = [(1 - bit), bit]
        for level in half:
            if level != a:
                ev.append((t, level, 0))
                a = level
            t += half_clocks
    if a != 0:
        ev.append((t, 0, 0))
    t += half_clocks * 4
    return ev, t


def eth_sfd_start(t0, half_clocks=3, preamble_bytes=7):
    """Cycle at which the SFD's last bit begins (the unit starts after it)."""
    return t0 + (preamble_bytes * 8 + 7) * 2 * half_clocks


# --------------------------------------------------------------------------
# Receiver-side reference: words, flags and type of a unit
# --------------------------------------------------------------------------

def unit_words(bits, rxlen, msb):
    """Pack unit bits into words of rxlen+1 bits, in the lane's format.
    Returns [(data, nbits)]; the last carries the unit's tail."""
    w = rxlen + 1
    out = []
    for base in range(0, len(bits), w):
        chunk = bits[base:base + w]
        data = 0
        if msb:
            for k, b in enumerate(chunk):
                if b:
                    data |= 1 << (len(chunk) - 1 - k)
        else:
            for k, b in enumerate(chunk):
                if b:
                    data |= 1 << k
        out.append((data, len(chunk)))
    return out


def entry_value(data, nbits, last, pat, crca, crcb, err):
    return ((err << 24) | (crcb << 23) | (crca << 22) | (pat << 21) |
            (last << 20) | ((nbits - 1) << 16) | (data & 0xFFFF))


def pat_ok(m24, bits_len, match, care, chknib, toff):
    if bits_len < 1:
        return 0
    chk = 1
    if chknib and toff + 8 <= 24:
        nib = (m24 >> toff) & 0xFF
        chk = 1 if ((nib & 0xF) == ((~nib >> 4) & 0xF)) else 0
    need = 0
    for k in range(24):
        if (care >> k) & 1:
            need = k + 1
    return 1 if (((m24 ^ match) & care) == 0 and bits_len >= need and chk) else 0


def m24_of(bits):
    v = 0
    for i, b in enumerate(bits[:24]):
        if b:
            v |= 1 << i
    return v


# --------------------------------------------------------------------------
# Symbols and capture helpers
# --------------------------------------------------------------------------

def slots_hex_of(syms):
    v = 0
    for i, (a, b) in enumerate(syms):
        v |= ((a & 1) | ((b & 1) << 1)) << (2 * i)
    return format(v, "x")


def slots_from_hex(text):
    v = int(text, 16)
    n = (len(text) * 4 + 1) // 2
    return [((v >> (2 * i)) & 1, (v >> (2 * i + 1)) & 1) for i in range(n)]


CAP_SEL = 12
CAP_PARKED = 11
CAP_RXB = 10
CAP_RXA = 9
CAP_OE = 8
CAP_TXA = 7
CAP_TXB = 6
CAP_SAFE = 5
CAP_TRIG = 4


def cap_sel(v):
    return (v >> CAP_SEL) & 1


def cap_bit(v, bit):
    return (v >> bit) & 1


def cap_sym(v):
    return ((v >> CAP_TXA) & 1, (v >> CAP_TXB) & 1)


def cap_ev(v):
    return v & 0xF


def load_capture(path, lane):
    """{cycle: value} for one lane."""
    out = {}
    with open(path) as f:
        for line in f:
            p = line.split()
            if len(p) >= 3:
                out[int(p[0])] = int(p[1 + lane], 16)
    return out


def load_regs(path):
    """[(cycle, lane, addr, value)]"""
    out = []
    with open(path) as f:
        for line in f:
            p = line.split()
            if len(p) == 4:
                out.append((int(p[0]), int(p[1]), int(p[2], 16),
                            int(p[3], 16)))
    return out


def tx_runs(vals):
    """Maximal runs with tx_oe = 1: [(t_start, t_end)]."""
    out = []
    start = None
    last = None
    for t in sorted(vals):
        if cap_bit(vals[t], CAP_OE):
            if start is None:
                start = t
            last = t
        else:
            if start is not None:
                out.append((start, last))
                start = None
    if start is not None:
        out.append((start, last))
    return out


def check_packet(vals, span, period, expected):
    """Compare a captured packet with the expected symbol sequence."""
    t0, t1 = span
    n = len(expected)
    probs = []
    d0 = t0 + n * period - 1 - t1
    if not (0 <= d0 < period):
        return ["duration %d clocks for %d slots of %d (start %d, end %d)"
                % (t1 - t0 + 1, n, period, t0, t1)]
    for t in range(t0, t1 + 1):
        k = (t - t0 + d0) // period
        if k > n - 1:
            k = n - 1
        got = cap_sym(vals[t])
        if got != expected[k]:
            probs.append("cycle %d slot %d expected %s got %s"
                         % (t, k, expected[k], got))
            if len(probs) >= 6:
                break
    return probs


# --------------------------------------------------------------------------
# Decoders for the transmitted line
# --------------------------------------------------------------------------

def decode_nrzi(slots, idle_a=0):
    """NRZ/NRZI symbols (a, b) to bits: a 0 toggles the level, a 1 keeps it."""
    level = idle_a
    out = []
    for (a, b) in slots:
        out.append(1 if a == level else 0)
        level = a
    return out


def decode_nrz(slots):
    return [a for (a, b) in slots]


def decode_man(slots):
    """Manchester half-bit symbols to bits: the second sample of each pair."""
    return [slots[2 * k + 1][0] for k in range(len(slots) // 2)]


def decode_usb_pid(slots):
    """A reply word: SYNC then a PID byte.  Returns (ok, reason)."""
    bits = decode_nrzi(slots)
    if len(bits) < 16:
        return False, "only %d bits" % len(bits)
    if bits[0:8] != [0, 0, 0, 0, 0, 0, 0, 1]:
        return False, "SYNC is %s" % bits[0:8]
    v = bits_to_int(bits[8:16])
    if (v & 0xF) != ((~v >> 4) & 0xF):
        return False, "PID 0x%02x has a bad complement nibble" % v
    return True, "PID 0x%02x" % (v & 0xF)


def decode_usb_frame(slots, count, stuff_n=6):
    """A whole low-speed packet: SYNC, PID, payload, CRC16.  Checks the SYNC,
    the PID complement and the CRC16 residue (section 5's rule)."""
    raw = decode_nrzi(slots)
    bits, serr = unstuff(raw, stuff_n, False)
    if len(bits) < 32:
        return False, "only %d bits after unstuffing" % len(bits)
    if bits[0:8] != [0, 0, 0, 0, 0, 0, 0, 1]:
        return False, "SYNC is %s" % bits[0:8]
    v = bits_to_int(bits[8:16])
    if (v & 0xF) != ((~v >> 4) & 0xF):
        return False, "PID 0x%02x has a bad complement nibble" % v
    # the unit is the packet without its SYNC; CRCSTART skips the PID
    unit = bits[8:]
    ok, state = crc_ok(unit, 8, 16, 0xA001, 1, 0xB001, False)
    if not ok:
        return False, "CRC16 residue 0x%04x" % (state & 0xFFFF)
    return True, "PID 0x%02x, %d bytes, CRC16 good" % (v & 0xF, (len(unit) - 24) // 8)


def decode_eth_frame(slots):
    """Preamble, SFD and a frame whose FCS must check (CRC-32/ISO-HDLC)."""
    if len(slots) % 2:
        return False, "odd number of half-bit symbols"
    bits = decode_man(slots)
    pre = []
    for _ in range(7):
        pre += bits_lsb(0x55, 8)
    pre += bits_lsb(0xD5, 8)
    if bits[:64] != pre:
        return False, "preamble/SFD mismatch"
    frame = bits[64:]
    if len(frame) < 18 * 8:
        return False, "frame is only %d bits" % len(frame)
    ok, state = crc_ok(frame, 0, 32, 0xEDB88320, 1, 0xDEBB20E3, False)
    if not ok:
        return False, "FCS residue 0x%08x" % state
    if len(frame) % 8:
        return False, "frame is not whole bytes"
    return True, "%d byte frame, FCS good" % (len(frame) // 8)


def decode_can_frame(slots, preamble=8):
    """NRZ bits: a preamble the hunt matches, then the frame with its 15-bit
    MSB-first CRC (zero residue)."""
    raw = decode_nrz(slots)
    bits, serr = unstuff(raw, 5, True)
    bits = bits[preamble:]
    ok, state = crc_ok(bits, 0, 15, 0x4599, 0, 0, True)
    if not ok:
        return False, "CRC-15 residue 0x%04x" % state
    return True, "%d bit frame, CRC-15 good" % len(bits)


# --------------------------------------------------------------------------
# 1.5: the AVG = 1 receiver arithmetic, from section 3's words.  A raw
# drive change at cycle c is seen by the receiver at stamp c + 2 (the
# two synchroniser flops); the phase accumulator is 25 bits so a move
# can pull the phase below 0 just after a tick, and it then does not
# tick again until it passes 1.
# --------------------------------------------------------------------------

class AvgReceiver:
    """Mirror of the AVG = 1 phase accumulator and tick rule.  feed()
    takes the raw level of one stamp (the level the receiver sees),
    step() advances one stamp and returns (ticked, sampled_level)."""

    def __init__(self, rate, rsph, wlo, whi):
        self.rate = rate
        self.rsph = rsph
        self.wlo = wlo
        self.whi = whi
        self.acc = 0                    # 1/2^24 units, can go below 0
        self.av_ticks = 0               # ticks since the last edge
        self.prev = None                # the level of the last stamp

    def _wrap_err(self, e):
        """e in 1/2^24 units, taken modulo 1 into [-1/2, 1/2).  The
        caller cuts the reached phase down to a whole number of 1/256
        symbols first (1.6), so e is already a multiple of 1/256."""
        two24 = 1 << 24
        e %= two24
        if e >= two24 // 2:
            e -= two24
        return e >> 16

    def step(self, level, in_unit=False):
        """One stamp; returns (ticked, sampled_level).  in_unit picks
        the move's gain: 1/8 of the error while hunting, 1/64 inside a
        unit; a restart happens only while hunting."""
        edge = self.prev is not None and level != self.prev
        prev_level = self.prev if self.prev is not None else level
        self.prev = level
        # the tick decision comes from the phase as it stood
        acc = self.acc
        ticked = acc >= 0 and acc + self.rate >= (1 << 24)
        moved = False
        if edge:
            first = (not in_unit) and self.av_ticks >= 4
            top = ((acc % (1 << 24)) >> 20) & 0xF
            in_win = self.wlo <= top <= self.whi
            if first:
                # only the first edge after a pause restarts it, and
                # only while hunting
                self.acc = self.rsph << 20
            elif in_win:
                # the error of the phase this clock reaches, that
                # phase cut down to a whole number of 1/256 symbols
                # first; the difference wrapped into [-1/2, 1/2), and
                # the phase itself (uncut) moves by 1/8 of it hunting,
                # 1/64 in a unit
                reach = acc + self.rate
                if reach >= (1 << 24):
                    reach -= (1 << 24)
                cut = reach % (1 << 24) & 0xff0000
                e = self._wrap_err((self.rsph << 20) - cut)
                self.acc = reach + (e << (13 if not in_unit else 10))
                moved = True
            if not moved and not first:
                self.acc = acc + self.rate
                if ticked:
                    self.acc -= (1 << 24)
        else:
            self.acc = acc + self.rate
            if ticked:
                self.acc -= (1 << 24)
        # the tick and edge bookkeeping
        if edge:
            self.av_ticks = 0
        elif ticked:
            self.av_ticks = min(7, self.av_ticks + 1)
        # the bit a tick lands on is the line at the tick's own stamp
        return ticked, level
