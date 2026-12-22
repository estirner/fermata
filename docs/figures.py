#!/usr/bin/env python3
"""Draws docs/pause.svg from docs/data/pause.json (sim/run.py figure) and
docs/haltmap.svg from docs/data/haltmap-hid-in.json (sim/run.py haltmap)."""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
INK, INK2, RULE, BAND = '#16202a', '#4a5866', '#d7dee5', '#eef3f7'
OK, NAK, HALT = '#0e7490', '#c2410c', '#e3e8ee'
BIT = 2 / 3                                 # us, a low-speed USB bit
W = 960


class Svg:
    def __init__(self, h, title):
        self.h, self.b = h, [f'<rect width="{W}" height="{h}" fill="#ffffff"/>']
        self.title = title

    def rect(self, x, y, w, h, fill, r=3, extra=''):
        self.b.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{r}" fill="{fill}" {extra}/>')

    def line(self, x1, y1, x2, y2, c=RULE, w=1, extra=''):
        self.b.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{c}" stroke-width="{w}" {extra}/>')

    def text(self, x, y, s, c=INK, size=13, anchor='start', weight=400, halo=False):
        h = 'stroke="#ffffff" stroke-width="5" paint-order="stroke" ' if halo else ''
        self.b.append(f'<text x="{x:.1f}" y="{y:.1f}" fill="{c}" font-size="{size}" text-anchor="{anchor}" {h}'
                      f'font-weight="{weight}">{s}</text>')

    def save(self, name):
        with open(os.path.join(HERE, name), 'w') as f:
            f.write(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {self.h}" role="img" '
                    f'font-family="system-ui, -apple-system, \'Segoe UI\', sans-serif"><title>{self.title}</title>\n'
                    + '\n'.join(self.b) + '\n</svg>\n')


def pause():
    d = json.load(open(os.path.join(HERE, 'data', 'pause.json')))
    req, off, on = (d['halt'][k] / 1e3 for k in ('request', 'halted', 'running'))     # us
    s = Svg(500, 'A USB hart halted in a debugger for 3.7 ms while the USB host and the network carry on')
    L, R = 190, 930
    x = lambda us: L + 12 + (R - L - 24) * us / 11600

    s.text(30, 34, 'The debugger stops the USB firmware. The conversation goes on.', size=17, weight=600)
    y0 = 62
    s.rect(x(off), y0 - 2, x(on) - x(off), 176, HALT, 0)
    # poll 4 opens into the lower panel (drawn first, behind everything)
    p = d['polls'][4]
    t0 = p['t'] / 1e3
    z = lambda us: L + 12 + (R - L - 24) * us / 122
    top = 318
    s.line(x(t0) - 20, y0 + 88, z(0) - 12, top - 22, '#b8c3cd')
    s.line(x(t0) + 20, y0 + 88, z(122) + 12, top - 22, '#b8c3cd')
    # hart 0
    s.text(30, y0 + 25, 'Hart 0: USB firmware', weight=600)
    s.rect(x(-60), y0 + 8, x(off) - x(-60), 26, OK)
    s.rect(x(on), y0 + 8, x(11700) - x(on), 26, OK)
    s.text((x(-60) + x(off)) / 2, y0 + 26, 'running', '#ffffff', anchor='middle')
    s.text((x(on) + x(11700)) / 2, y0 + 26, 'running', '#ffffff', anchor='middle')
    s.text((x(off) + x(on)) / 2, y0 + 26, f'halted for {(on - off) / 1e3:.1f} ms', anchor='middle', weight=600)
    # USB
    y = y0 + 58
    s.text(30, y + 17, 'USB, the host asks', weight=600)
    s.text(30, y + 34, 'for a report every ms', INK2, 12)
    for p in d['polls']:
        c = x(p['t'] / 1e3)
        nak = p['answer'] == 'NAK'
        s.rect(c - 20, y + 4, 40, 26, '#ffffff' if nak else OK, extra=f'stroke="{NAK if nak else OK}" stroke-width="1.5"')
        s.text(c, y + 21.5, 'NAK' if nak else f'#{p["count"]}', NAK if nak else '#ffffff', 12, 'middle', 600)
    # Ethernet
    y = y0 + 116
    s.text(30, y + 17, 'Hart 1: Ethernet', weight=600)
    s.text(30, y + 34, 'a ping every ms', INK2, 12)
    for p in d['pings']:
        c = x(p['t'] / 1e3)
        s.rect(c - 20, y + 4, 40, 26, OK if p['ok'] else '#ffffff', extra=f'stroke="{OK if p["ok"] else NAK}" stroke-width="1.5"')
        s.text(c, y + 21.5, 'reply', '#ffffff', 12, 'middle', 600)
    # axis
    y = y0 + 180
    s.line(x(-60), y, x(11700), y, INK2)
    for ms in range(12):
        s.line(x(ms * 1000), y, x(ms * 1000), y + 5, INK2)
        s.text(x(ms * 1000), y + 19, f'{ms}' if ms else '0 ms', INK2, 12, 'middle', halo=True)

    # the packet that was on the wire
    p = d['polls'][4]
    s.rect(z(0) - 12, top - 22, z(122) - z(0) + 24, 142, '#ffffff', 4, f'stroke="{RULE}"')
    s.text(30, top + 6, 'Poll 4, close up', weight=600)
    s.text(30, top + 23, '122 us', INK2, 12)
    s.text(30, top + 48, 'Host sends', INK2, 12)
    s.text(30, top + 88, 'Chip sends', INK2, 12)
    s.rect(z(off - t0), top - 21, z(122) + 11 - z(off - t0), 140, HALT, 0)
    for t, way, hexa in p['packets']:
        n = len(hexa) // 2
        us = (8 + 8 * n) * BIT                    # SYNC and data; the log has the host's start and the chip's end
        t = t / 1e3 - t0
        a = t + BIT if way == 'h2d' else t - us - 3.5 * BIT
        label = {'69': 'IN: a report?', 'd2': 'ACK', '4b': f'report #{p["count"]}', 'c3': f'report #{p["count"]}'}[hexa[:2]]
        yy = top + 30 if way == 'h2d' else top + 70
        s.rect(z(a), yy, z(a + us) - z(a), 26, '#7a8794' if way == 'h2d' else OK)
        s.text(z(a + us / 2), yy + 17.5, label, '#ffffff', 12, 'middle', 600)
    s.line(z(req - t0), top - 2, z(req - t0), top + 108, NAK, 2, 'stroke-dasharray="4 3"')
    s.text(z(req - t0) - 6, top - 5, 'halt requested', NAK, 12, 'end', 600)
    s.line(z(off - t0), top - 2, z(off - t0), top + 108, INK, 2)
    s.text(z(off - t0) + 6, top - 5, 'hart stops', INK, 12, 'start', 600)
    s.text(30, 466, f'The request arrives in the middle of a packet. The hart stops {off - req:.0f} us later, when the packet '
                    'and its ACK are over. From then on its lane answers', INK2, 13)
    s.text(30, 484, 'NAK ("nothing new, ask again") by itself, and report #5 follows report #4. Measured on the RTL: '
                    'sim/run.py figure.', INK2, 13)
    s.save('pause.svg')


def haltmap():
    d = json.load(open(os.path.join(HERE, 'data', 'haltmap-hid-in.json')))
    runs, span = d['runs'], d['span_bits']
    s = Svg(390, 'How long a halt waits, for a request at every bit of a USB transaction')
    L, R, T, B = 80, 930, 78, 300
    top = 6000
    lo, hi = min(r['offset_bits'] for r in runs), max(r['offset_bits'] for r in runs)
    x = lambda b: L + 8 + (R - L - 16) * (b - lo) / (hi - lo)
    y = lambda c: B - (B - T) * c / top
    s.text(30, 32, f'{len(runs)} halts, one bit later each time: every USB transaction completed', size=17, weight=600)
    s.text(30, 54, 'Clocks from the halt request to the halt (60 clocks = 1 us)', INK2, 13)
    s.rect(x(0), T - 6, x(span) - x(0), B - T + 6, BAND, 0)
    s.text(x(span / 2), T + 10, 'the transaction on the wire', INK2, 12, 'middle')
    for c in range(0, 6001, 2000):
        s.line(L, y(c), R, y(c), RULE)
        s.text(L - 8, y(c) + 4, f'{c:,}', INK2, 12, 'end')
    for r in runs:
        c = OK if r['wait_clocks'] > 40 else NAK
        s.b.append(f'<circle cx="{x(r["offset_bits"]):.1f}" cy="{y(r["wait_clocks"]):.1f}" r="2.6" fill="{c}"/>')
    for b in range(0, int(hi) + 1, 20):
        s.line(x(b), B, x(b), B + 5, INK2)
        s.text(x(b), B + 19, str(b), INK2, 12, 'middle')
    s.text((L + R) / 2, B + 38, 'when the request arrived, in bits from the start of the transaction', INK2, 12, 'middle')
    s.b.append(f'<circle cx="34" cy="{B + 66}" r="4" fill="{OK}"/>')
    s.text(44, B + 70, 'during the transaction: the hart stops when it is over', INK, 13)
    s.b.append(f'<circle cx="424" cy="{B + 66}" r="4" fill="{NAK}"/>')
    s.text(434, B + 70, 'before its token has arrived, or after the end: the hart stops at once', INK, 13)
    s.save('haltmap.svg')


pause()
haltmap()
