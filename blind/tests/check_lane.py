#!/usr/bin/env python3
"""Check one fermata_lane scenario: decode the capture, compare it with the
expectations the generator wrote, and combine that with the testbench's own
bus-read tally into a single PASS/FAIL line in the format of README.md.

  check_lane.py <name> <exp> <capture> <regs> <tb output>
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lane_proto import (                                          # noqa: E402
    CAP_OE, CAP_SAFE, CAP_TRIG, CAP_TXA, CAP_TXB, cap_bit, cap_ev,
    cap_sym, check_packet, decode_can_frame, decode_eth_frame,
    decode_usb_frame, decode_usb_pid, load_capture, load_regs,
    slots_from_hex, tx_runs,
)


def sig_val(v, sig):
    if sig == "at_safe":
        return (v >> CAP_SAFE) & 1
    if sig == "trig":
        return (v >> CAP_TRIG) & 1
    if sig == "tx":
        return (v >> CAP_OE) & 1
    if sig == "txa":
        return (v >> CAP_TXA) & 1
    if sig == "txb":
        return (v >> CAP_TXB) & 1
    if sig == "sel":
        return (v >> CAP_SEL) & 1
    if sig == "rxa":
        return (v >> 9) & 1
    if sig == "ev":
        return cap_ev(v)
    raise SystemExit("unknown signal " + sig)


def pulse_starts(vals, sig, lo, hi):
    out = []
    cur = None
    for t in range(lo, hi + 1):
        if t not in vals:
            continue
        on = sig_val(vals[t], sig) != 0
        if on and cur is None:
            cur = t
        elif not on and cur is not None:
            out.append((cur, t - cur))
            cur = None
    if cur is not None:
        out.append((cur, hi - cur + 1))
    return out


def packet_slots(vals, span, period, n):
    """The n slot symbols the capture shows."""
    t0, t1 = span
    d0 = t0 + n * period - 1 - t1
    out = []
    for k in range(n):
        b = t0 + k * period - d0
        if b < t0:
            b = t0
        out.append(cap_sym(vals[b]))
    return out


def slots_of(p):
    out = slots_from_hex(p["slots"])
    return out[:p["n"]]


def main():
    name, expf, capf, regsf, tbf = sys.argv[1:6]
    with open(expf) as f:
        exp = json.load(f)
    lane = exp["lane"]
    probs = []

    tbfails = None
    for line in open(tbf):
        if line.startswith("LANE_TB_DONE"):
            tbfails = int(line.split()[1])
    if tbfails is None:
        probs.append("testbench did not finish")
    elif tbfails:
        probs.append("%d testbench read mismatch(es), listed above" % tbfails)

    vals = load_capture(capf, lane)
    regs = load_regs(regsf)
    runs = tx_runs(vals)

    pk = exp["packets"]
    # a reply checked cycle by cycle through "samples" (SPI: the symbols
    # are not evenly spaced) declares no packet spans to decode
    if exp.get("pulses_only") or exp.get("no_pkts"):
        pk = []
        runs = []
    elif len(runs) != len(pk):
        pass
    if len(runs) != len(pk):
        probs.append("%d transmitted packet(s), expected %d (start cycles %s)"
                     % (len(runs), len(pk), [r[0] for r in runs]))
    for i, p in enumerate(pk):
        if i >= len(runs):
            break
        sp = runs[i]
        if not (p["lo"] <= sp[0] <= p["hi"]):
            probs.append("packet %d starts at %d, expected %d..%d"
                         % (i, sp[0], p["lo"], p["hi"]))
        for x in check_packet(vals, sp, p["period"],
                              slots_of(p))[:3]:
            probs.append("packet %d: %s" % (i, x))
        if p.get("decode"):
            ds = packet_slots(vals, sp, p["period"],
                              p["n"])[:p["data_slots"]]
            kind = p["decode"]
            if kind == "usb_pid":
                ok, why = decode_usb_pid(ds)
                if ok and "pid" in p and                         p["pid"] != int(why.split()[1], 16):
                    ok, why = False, "PID 0x%x, expected 0x%x" % (
                        int(why.split()[1], 16), p["pid"])
            elif kind == "usb_frame":
                ok, why = decode_usb_frame(ds, p["data_slots"])
            elif kind == "eth_frame":
                ok, why = decode_eth_frame(ds)
            elif kind == "can_frame":
                ok, why = decode_can_frame(ds)
            else:
                ok, why = False, "unknown decoder"
            if not ok:
                probs.append("packet %d decode: %s" % (i, why))

    for sm in exp.get("samples", []):
        if sm["t"] not in vals:
            probs.append("%s sample at cycle %d not captured"
                         % (sm["sig"], sm["t"]))
            continue
        got = sig_val(vals[sm["t"]], sm["sig"])
        if got != sm["val"]:
            probs.append("%s at cycle %d is 0x%x, expected 0x%x"
                         % (sm["sig"], sm["t"], got, sm["val"]))

    for lv in exp["levels"]:
        for t in range(lv["lo"], min(lv["hi"], lv["lo"] + 100000) + 1):
            if t not in vals:
                continue
            got = sig_val(vals[t], lv["sig"])
            if got != lv["val"]:
                probs.append("%s at cycle %d is 0x%x, expected 0x%x"
                             % (lv["sig"], t, got, lv["val"]))
                break

    for c in exp["counts"]:
        ps = pulse_starts(vals, c["sig"], c["lo"], c["hi"])
        if len(ps) != c["n"]:
            probs.append("%s: %d pulse(s) in %d..%d, expected %d (at %s)"
                         % (c["sig"], len(ps), c["lo"], c["hi"], c["n"],
                            [p[0] for p in ps]))
        if c.get("width"):
            for (t, w) in ps:
                if w != c["width"]:
                    probs.append("%s pulse at %d is %d clocks, expected %d"
                                 % (c["sig"], t, w, c["width"]))

    for c in exp["pulses"]:
        ps = pulse_starts(vals, "tx", c["lo"], c["hi"])
        if len(ps) != c["n"]:
            probs.append("link pulses: %d in %d..%d, expected %d (at %s)"
                         % (len(ps), c["lo"], c["hi"], c["n"],
                            [p[0] for p in ps]))
        for (t, w) in ps:
            if w != c["width"]:
                probs.append("link pulse at %d is %d clocks, expected %d"
                             % (t, w, c["width"]))
        if len(ps) >= 2 and ps[1][0] - ps[0][0] != c["period"]:
            probs.append("link pulse period %d clocks, expected %d"
                         % (ps[1][0] - ps[0][0], c["period"]))

    for rd in exp["reply_delay"]:
        tend = None
        for (cyc, ln, addr, v) in regs:
            if ln == lane and addr == 0x1C and tend is None:
                tend = v >> 16
                break
        if tend is None:
            probs.append("no TSTAMP read for the reply delay")
            continue
        if rd["packet"] >= len(runs):
            probs.append("packet %d missing for the reply delay" % rd["packet"])
            continue
        want = tend + rd["add"]
        got = runs[rd["packet"]][0]
        if abs(got - want) > rd["tol"]:
            probs.append("packet %d follows TEND=%d by %d clocks, expected "
                         "DELAY=%d +-%d" % (rd["packet"], tend, got - tend,
                                            rd["add"], rd["tol"]))

    for rw in exp["rx_words"]:
        want = [int(ch) for ch in rw["bits"]]
        got_bits = []
        entries = []
        for (cyc, ln, addr, v) in regs:
            if ln != lane or addr != 0x1A or not (v & 0x80000000):
                continue
            nbits = ((v >> 16) & 0xF) + 1
            data = v & 0xFFFF
            entries.append((cyc, v, nbits, data, (v >> 20) & 1,
                            (v >> 21) & 1, (v >> 22) & 1, (v >> 23) & 1,
                            (v >> 24) & 1))
            got_bits += [(data >> i) & 1 for i in range(nbits)]
        if not entries:
            probs.append("no RXD entries read")
            continue
        nwant = len(want)
        extra = len(got_bits) - nwant
        if extra < 0 or extra > rw["allow_extra"]:
            probs.append("received %d unit bits, expected %d + 0..%d"
                         % (len(got_bits), nwant, rw["allow_extra"]))
        else:
            if got_bits[:nwant] != want:
                first = next(i for i in range(nwant) if got_bits[i] != want[i])
                probs.append("received bit %d is %d, expected %d"
                             % (first, got_bits[first], want[first]))
            xv = rw.get("extra_val", 0)
            if any(b != xv for b in got_bits[nwant:]):
                probs.append("the %d trailing bit(s) are not %d"
                             % (extra, xv))
        for (cyc, v, nbits, data, last, pat, crca, crcb, err) in entries[:-1]:
            if nbits != 16:
                probs.append("entry at cycle %d has %d bits, expected 16"
                             % (cyc, nbits))
            if last:
                probs.append("entry at cycle %d has last set early" % cyc)
        (cyc, v, nbits, data, last, pat, crca, crcb, err) = entries[-1]
        if not last:
            probs.append("the last entry (cycle %d) has last clear" % cyc)
        for key, val in rw.get("flags", {}).items():
            if val is None:
                continue
            got = {"last": last, "pat": pat, "crca": crca, "crcb": crcb,
                   "err": err}[key]
            if got != val:
                probs.append("the last entry's %s is %d, expected %d"
                             % (key, got, val))

    if probs:
        for x in probs[:20]:
            print("FAIL %s: %s" % (name, x))
        if len(probs) > 20:
            print("FAIL %s: %d more" % (name, len(probs) - 20))
    else:
        print("PASS %s" % name)


if __name__ == "__main__":
    main()
