"""The gallery's judges: sigrok's protocol decoders on the wire log of
sim/test_gallery.py (tb_chip's pads, as VCD through sim/wirelog.py).

usage: python3 sim/gallery_judge.py [sim/gallery | sim/gallery2 | sim/gallery3]   (after sim/run.py of the same name)

Reads <dir>/wire.log and <dir>/marks.json (the test's time marks), writes one
VCD per protocol, sigrok's annotations in <dir>/sigrok.txt and the verdicts
in <dir>/verdict.json, and exits 1 if any judge disagrees.
"""
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import wirelog as W  # noqa: E402

CH = {'TX': W.UO + 2, 'RX': W.UI + 4, 'SCK': W.UO + 3, 'MOSI': W.UO + 4, 'CS': W.UO + 5, 'MISO': W.UI + 5,
      'CAN': W.UIO + 5, 'LED': W.UO + 6, 'HALTREQ1': W.REQ + 1, 'HALTED1': W.HALTED + 1,
      'HALTREQ2': W.REQ + 2, 'HALTED2': W.HALTED + 2}


def sigrok(vcd, *decoders):
    """sigrok-cli with the system's own Python (a simulator's venv variables
    would make libsigrokdecode load the wrong standard library)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith('PYTHON') and k != 'VIRTUAL_ENV'}
    cmd = ['sigrok-cli', '-I', 'vcd', '-i', vcd]
    for d in decoders:
        cmd += ['-P', d]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=900, env=env)
    if r.returncode:
        raise RuntimeError(f'sigrok-cli {decoders}: {r.stderr.strip()[:400]}')
    return [line for line in r.stdout.splitlines() if line.strip()]


def judge(d):
    log = os.path.join(d, 'wire.log')
    with open(os.path.join(d, 'marks.json')) as f:
        marks = json.load(f)
    out, v = {}, {}

    def vcd(name, chans, t0=0, t1=None):
        p = os.path.join(d, name + '.vcd')
        W.to_vcd(log, p, {c: CH[c] for c in chans}, t0, t1)
        return p

    vcd('gallery', list(CH))
    # UART: the line the bench sent, and the capitals back
    out['uart'] = ua = sigrok(vcd('uart', ['TX', 'RX'], marks['uart'][0] - 20000, marks['uart'][1]),
                              'uart:rx=RX:tx=TX:baudrate=115200:format=ascii')
    txt = {'RX': '', 'TX': ''}
    rows = {}                                   # one sigrok run per annotation row: RX data, TX data
    for row in ('rx-data', 'tx-data'):
        rows[row] = sigrok_rows(vcd('uart', ['TX', 'RX'], marks['uart'][0] - 20000, marks['uart'][1]),
                                'uart:rx=RX:tx=TX:baudrate=115200:format=ascii', 'uart=' + row)
    txt['RX'] = ''.join(decode_char(x) for x in rows['rx-data'])
    txt['TX'] = ''.join(decode_char(x) for x in rows['tx-data'])
    uerr = [x for x in ua if re.search(r'error', x, re.I)]
    v['uart'] = dict(rx=txt['RX'], tx=txt['TX'], errors=uerr,
                     ok=txt['RX'].startswith('hello, fermata') and 'HELLO, FERMATA' in txt['TX'] and not uerr)

    # SPI: the flash's JEDEC ID read, through spi and spiflash
    out['spi'] = sa = sigrok(vcd('spi', ['SCK', 'MOSI', 'CS', 'MISO'], 0, marks['end']),
                             'spi:clk=SCK:mosi=MOSI:miso=MISO:cs=CS,spiflash')     # a comma stacks decoders
    ids = [x for x in sa if x.startswith('spiflash') and re.search(r'ID|Manufacturer|Memory type|Device', x)]
    man = [x for x in ids if 'Manufacturer ID' in x]
    v['spi'] = dict(lines=ids[:5], reads=len(man),
                    ok=bool(man) and all(x.endswith('0xef') for x in man) and
                    any('Memory type: 0x40' in x for x in ids) and any('Device ID: 0x18' in x for x in ids))

    # CAN: every frame complete with a good CRC, except the one the forced halt cut
    out['can'] = ca = sigrok(vcd('can', ['CAN'], 0, marks['end']), 'can:can_rx=CAN:nominal_bitrate=500000')
    frames, cur = [], None
    for x in ca:
        m = re.match(r'can-1: ([^:]*)(?:: (.*))?$', x)
        if not m:
            continue
        k, val = m.groups()
        if k == 'Start of frame':
            cur = dict(data=[])
            frames.append(cur)
        elif cur is None:
            continue
        elif k.startswith('Identifier:'):
            pass
        elif k == 'Identifier':
            cur['id'] = int(val.split()[0])
        elif k == 'Data length code':
            cur['dlc'] = int(val)
        elif k.startswith('Data byte'):
            cur['data'].append(int(val, 16))
        elif k.startswith('CRC-15 sequence'):
            cur['crc'] = int(val, 16)
        elif k == 'ACK slot':
            cur['ack'] = val
    if frames and 'crc' not in frames[-1]:      # a frame still under way when the capture ends
        frames.pop()
    good, damaged = [], []
    for f in frames:
        ok = 'crc' in f and 'id' in f and f['crc'] == crc15(can_bits(f['id'], f['data']))
        (good if ok and f.get('ack') == 'ACK' else damaged).append(f)
    seq = [f['data'][0] << 8 | f['data'][1] for f in good if len(f['data']) >= 2]
    v['can'] = dict(frames=len(frames), good=len(good), damaged=[(f.get('data'), f.get('ack')) for f in damaged],
                    sequence=seq,
                    ok=len(frames) >= 8 and len(damaged) == 1 and
                    sorted(b - a for a, b in zip(seq, seq[1:])) == [1] * (len(seq) - 2) + [2])

    # WS2812
    out['ws2812'] = la = sigrok(vcd('ws2812', ['LED'], 0, marks['end']), 'rgb_led_ws281x:din=LED')
    rgb = [x.split(': ')[-1].strip().lower() for x in la if '#' in x]
    want = ['#ff0000', '#00ff00', '#0000ff']
    frames = [rgb[i:i + 3] for i in range(0, len(rgb) - 2, 3)]   # a frame cut by the capture's end is left out
    rot = [[want[(k + j) % 3] for j in range(3)] for k in range(3)]
    in_order = all(f == rot[i % 3] for i, f in enumerate(frames))
    v['ws2812'] = dict(leds=len(rgb), frames=len(frames), first=rgb[:6], ok=len(frames) >= 3 and in_order)
    v['halts'] = halts(log)

    with open(os.path.join(d, 'sigrok.txt'), 'w') as f:
        for name, lines in out.items():
            f.write(f'## {name}\n' + '\n'.join(lines) + '\n')
    with open(os.path.join(d, 'verdict.json'), 'w') as f:
        json.dump(v, f, indent=1)
    return v


def halts(log):
    """The halt experiments, from the wire log alone: when the debug module's
    halt request reached the hart (HALTREQ) and when the hart halted (HALTED),
    against the CAN frames and SPI's chip select on the same wire."""
    bit = 2000                                  # ns, a CAN bit
    can = W.edges(log, CH['CAN'])
    # frames: (SOF, the end of the chip's transmission, the last edge). The
    # chip drives SOF to the CRC; then come the CRC delimiter (recessive), the
    # ACK slot that the bench node pulls dominant for one bit, and EOF, so the
    # chip's part ends one bit before the ACK's falling edge.
    frames = []
    for i, (t, x) in enumerate(can):
        if x == 0 and (i == 0 or t - can[i - 1][0] >= 10 * bit):
            j = i
            while j + 1 < len(can) and can[j + 1][0] - can[j][0] < 7 * bit:
                j += 1
            acked = j - i >= 2 and can[j - 1][1] == 0 and abs(can[j][0] - can[j - 1][0] - bit) < bit / 4
            frames.append((t, can[j - 1][0] - bit if acked else can[j][0], can[j][0]))
    req2 = [t for t, x in W.edges(log, CH['HALTREQ2']) if x == 1]
    hal2 = [t for t, x in W.edges(log, CH['HALTED2']) if x == 1 and t > 1000]
    cs = W.edges(log, CH['CS'])
    req1 = [t for t, x in W.edges(log, CH['HALTREQ1']) if x == 1]
    hal1 = [t for t, x in W.edges(log, CH['HALTED1']) if x == 1 and t > 1000]

    def frame_at(t):
        return next((f for f in frames if f[0] <= t <= f[2]), None)

    def level_at(edges, t):
        return next((x for tt, x in reversed(edges) if tt <= t), None)

    out = {}
    if len(req2) >= 2:
        for name, r in (('can_polite', req2[0]), ('can_forced', req2[1])):
            f = frame_at(r)
            h = next((t for t in hal2 if t >= r), None)
            out[name] = dict(request_ns=r, halted_ns=h, frame_sof_ns=f and f[0], chip_tx_end_ns=f and f[1],
                             request_during_tx=f is not None and r < f[1],
                             halted_after_tx=f is not None and h is not None and h >= f[1])
        p, q = out['can_polite'], out['can_forced']
        p['ok'] = p['request_during_tx'] and p['halted_after_tx']
        q['ok'] = q['request_during_tx'] and not q['halted_after_tx']
    if req1:
        r = req1[0]
        h = next((t for t in hal1 if t >= r), None)
        rise = next((t for t, x in cs if x == 1 and t >= r), None)
        out['spi_polite'] = dict(request_ns=r, halted_ns=h, cs_low_at_request=level_at(cs, r) == 0, cs_rise_ns=rise,
                                 ok=level_at(cs, r) == 0 and h is not None and rise is not None and h >= rise)
    out['ok'] = len(out) == 3 and all(x['ok'] for x in out.values())
    return out


CH2 = {'DALI': W.UO + 2, 'DMX': W.UO + 3, 'IR': W.UO + 4, 'OW': W.UIO + 6}


def judge2(d):
    """The second gallery: DALI, DMX512, IR NEC, 1-Wire."""
    log = os.path.join(d, 'wire.log')
    with open(os.path.join(d, 'marks.json')) as f:
        marks = json.load(f)
    out, v = {}, {}

    def vcd(name, chans):
        p = os.path.join(d, name + '.vcd')
        W.to_vcd(log, p, {c: CH2[c] for c in chans}, 0, marks['end'])
        return p

    vcd('gallery2', list(CH2))
    # DALI: broadcast direct arc power, levels 0x80, 0xfe, 0x00, 0x40 in turn
    # (sigrok's 'active-low' is a bus that idles high, as DALI's does)
    out['dali'] = da = sigrok(vcd('dali', ['DALI']), 'dali:dali=DALI:polarity=active-low')
    levels = [int(x.rsplit(':', 1)[1]) for x in da if 'Arc Power Level:' in x]
    bcast = sum('BROADCAST' in x for x in da)
    seq = [0x80, 0xfe, 0x00, 0x40]
    in_turn = bool(levels) and levels[0] in seq and all(
        b == seq[(seq.index(a) + 1) % 4] for a, b in zip(levels, levels[1:]))
    v['dali'] = dict(levels=levels, broadcast=bcast, ok=len(levels) >= 2 and bcast == len(levels) and in_turn)
    # DMX512: a start code of 0, then channel i = 16 (i - 1) + 15 + packet, no invalid bits
    out['dmx512'] = dx = sigrok(vcd('dmx512', ['DMX']), 'dmx512:dmx=DMX')
    packets, cur = [], None
    for x in dx:
        if x.endswith('Start code'):
            cur = []
            packets.append(cur)
        elif cur is not None and re.match(r'dmx512-1: \d+ / 0x', x):
            cur.append(int(x.split(': ')[1].split(' / ')[0]))
    full = [p for p in packets if len(p) == 513]  # a start code and 512 slots; the capture may cut the last
    good = [p for p in full if p[0] == 0 and not any(p[17:]) and
            all(p[i] == (16 * (i - 1) + 15 + (p[1] - 15)) % 256 for i in range(1, 17))]
    nums = [p[1] - 15 for p in good]
    invalid = sum('Invalid' in x for x in dx)
    v['dmx512'] = dict(packets=len(full), good=len(good), first=[p[:17] for p in good[:1]], invalid=invalid,
                       ok=len(full) >= 2 and len(good) == len(full) and invalid == 0 and
                       all(b - a == 1 for a, b in zip(nums, nums[1:])))
    # IR NEC: address 0x00, command 0x45, with their complements
    out['ir_nec'] = ir = sigrok(vcd('ir_nec', ['IR']), 'ir_nec:ir=IR')
    want = ['Address: 0x00', 'Address#: 0xFF', 'Command: 0x45', 'Command#: 0xBA']
    v['ir_nec'] = dict(lines=[x for x in ir if 'ddress' in x or 'ommand' in x],
                       ok=all(any(x.endswith(w) for x in ir) for w in want) and
                       not any(re.search(r'error|invalid', x, re.I) for x in ir))
    # 1-Wire: presence, READ ROM, the bench device's ROM every time, no timing warnings
    out['onewire'] = ow = sigrok(vcd('onewire', ['OW']), 'onewire_link:owr=OW,onewire_network')
    roms = [x.split('ROM: ')[1] for x in ow if 'onewire_network-1: ROM: ' in x]
    warn = [x for x in ow if re.search(r'not long enough|too short|too long|error', x, re.I)]
    v['onewire'] = dict(roms=len(roms), rom=sorted(set(roms)), warnings=len(warn), firmware=marks.get('fw'),
                        ok=len(roms) >= 3 and set(roms) == {'0x720201efbeadde28'} and not warn)
    with open(os.path.join(d, 'sigrok.txt'), 'w') as f:
        for name, lines in out.items():
            f.write(f'## {name}\n' + '\n'.join(lines) + '\n')
    with open(os.path.join(d, 'verdict.json'), 'w') as f:
        json.dump(v, f, indent=1)
    return v


CH3 = {'SCK': W.UI + 4, 'MOSI': W.UI + 5, 'CS': W.UI + 6, 'MISO': W.UO + 2,
       'M_SCK': W.UIO + 5, 'M_CS': W.UIO + 6, 'M_MOSI': W.UO + 3, 'M_MISO': W.UI + 7, 'WS': W.UO + 4}
SINE = [0, 11585, 21406, 27968, 30273, 27968, 21406, 11585, 0, -11585, -21406, -27968, -30273, -27968, -21406, -11585]


def judge3(d):
    """The clocked gallery: a SPI flash chip under flashrom, a SPI master, I2S."""
    log = os.path.join(d, 'wire.log')
    with open(os.path.join(d, 'marks.json')) as f:
        marks = json.load(f)
    out, v = {}, {}

    def vcd(name, chans, t0=0, t1=None):
        p = os.path.join(d, name + '.vcd')
        W.to_vcd(log, p, {n: CH3[c] for n, c in chans.items()}, t0, marks['end'] if t1 is None else t1)
        return p

    def flash(name, chans, t0=0, t1=None):
        out[name] = sigrok(vcd(name, chans, t0, t1), 'spi:clk=SCK:mosi=MOSI:miso=MISO:cs=CS,spiflash')
        return [x.split(': ', 1)[1] for x in out[name] if x.startswith('spiflash')]

    def blocks(lines, what):
        return [(int(m[1], 16), int(m[2]), bytes.fromhex(m[3])) for m in
                (re.match(what + r' \(addr 0x([0-9a-f]+), (\d+) bytes\): ([0-9a-f ]+)$', x) for x in lines) if m]

    # The chip as the flash, over the whole session
    fl = flash('flash', dict(SCK='SCK', MOSI='MOSI', CS='CS', MISO='MISO'))
    ids = []                                                     # every answer to 0x9f; other ID commands read 0
    for i, x in enumerate(fl):
        if x == 'Command: Read identification (RDID)':
            ids.append(' '.join(y.rsplit('0x', 1)[1] for y in fl[i + 1:i + 4] if ': 0x' in y))
    reads, progs = blocks(fl, 'Read data'), blocks(fl, 'Page program')
    erases = [int(m[1], 16) for m in (re.match(r'Erase sector \d+ \(0x([0-9a-f]+)\)$', x) for x in fl) if m]
    v['flash'] = dict(id_reads=len(ids), ids=sorted(set(ids)), reads=len(reads), erases=[hex(a) for a in erases], programs=[(hex(a), n) for a, n, _ in progs],
                      ok=set(ids) == {'c8 40 10'} and erases == [marks['new_page'] & 0xf000] and progs == [(marks['new_page'], 256, bytes.fromhex(marks['text']))] and
                      sum(n for _, n, _ in reads) >= 4 * 4096)
    # The chip as a master, all through it: the same 32 bytes read, the same programmed inverted, and
    # the same pace while the debugger holds hart 0
    ma = flash('master', dict(SCK='M_SCK', MOSI='M_MOSI', CS='M_CS', MISO='M_MISO'))
    reads, progs = blocks(ma, 'Read data'), blocks(ma, 'Page program')
    want = bytes((i ^ (i & 3) << 6 ^ 0x2a ^ 0x5c) & 0xff for i in range(0x100, 0x120))      # tb_chip.v's fl_mem
    starts, prev = [], None
    for t, x in W.edges(log, CH3['M_CS']):
        if x == 0 and (prev is None or t - prev > 1000000):      # the first transaction of a run
            starts.append(t)
        prev = t
    gaps = [b - a for a, b in zip(starts[1:], starts[2:])]
    held = [t for t in starts if marks['halt']['at'] < t < marks['halt']['resumed']]
    v['master'] = dict(runs=len(starts), reads=len(reads), programs=len(progs), during_halt=len(held),
                       period_ns=(min(gaps), max(gaps)),
                       ok=len(reads) > 3 and all(x == (0x100, 32, want) for x in reads) and
                       all(x == (0x200, 32, bytes(b ^ 0xff for b in want)) for x in progs) and
                       abs(len(reads) - len(progs)) <= 1 and len(held) > 2 and max(gaps) - min(gaps) < 1000)
    # I2S: three bursts of 64 stereo frames, among them one while hart 0 is halted
    ws = W.edges(log, CH3['WS'])
    bursts = [t for i, (t, x) in enumerate(ws) if x == 1 and t - ws[i - 1][0] > 1000000 or i == 1]
    pick = [bursts[0], next(t for t in bursts if t > marks['halt']['at']), bursts[-2]]
    good, words = 0, 0
    for k, t in enumerate(pick):
        name = f'i2s{k}'
        out[name] = sigrok(vcd(name, dict(SCK='M_SCK', WS='WS', SD='M_MOSI'), t - 10700, t + 1500000),
                           'i2s:sck=SCK:ws=WS:sd=SD')
        got = [(m[1], int(m[2], 16)) for m in (re.match(r'i2s-1: (Left|Right) channel: ([0-9a-f]+)$', x)
                                               for x in out[name]) if m]
        words += len(got)
        for i, (side, w) in enumerate(got):
            f = i // 2
            good += side == ('Left', 'Right')[i % 2] and w == SINE[(f + 4 * (i % 2)) % 16] & 0xffff
    v['i2s'] = dict(bursts=len(bursts), judged=len(pick), words=words, correct=good, ok=words >= 3 * 126 and good == words)
    with open(os.path.join(d, 'sigrok.txt'), 'w') as f:
        for name, lines in out.items():
            f.write(f'## {name}\n' + '\n'.join(lines) + '\n')
    with open(os.path.join(d, 'verdict.json'), 'w') as f:
        json.dump(v, f, indent=1)
    return v


def can_bits(ident, data):
    """The CRC-covered bits of a standard data frame: SOF to the last data bit."""
    bits = [0] + [ident >> (10 - i) & 1 for i in range(11)] + [0, 0, 0] + [len(data) >> (3 - i) & 1 for i in range(4)]
    for b in data:
        bits += [b >> (7 - i) & 1 for i in range(8)]
    return bits


def crc15(bits):
    c = 0
    for b in bits:
        f = (c >> 14 & 1) ^ b
        c = (c << 1) & 0x7fff
        if f:
            c ^= 0x4599
    return c


def sigrok_rows(vcd, decoder, ann):
    env = {k: v for k, v in os.environ.items() if not k.startswith('PYTHON') and k != 'VIRTUAL_ENV'}
    r = subprocess.run(['sigrok-cli', '-I', 'vcd', '-i', vcd, '-P', decoder, '-A', ann], capture_output=True,
                       text=True, timeout=900, env=env)
    if r.returncode:
        raise RuntimeError(r.stderr.strip()[:400])
    return [line.split(': ', 1)[1] for line in r.stdout.splitlines() if ': ' in line]


def decode_char(x):
    if len(x) == 1:
        return x
    x = x.strip()
    if len(x) == 1:
        return x
    m = re.match(r'\[([0-9A-Fa-f]{2})\]', x)
    if m:
        return chr(int(m.group(1), 16))
    return {'[CR]': '\r', '[LF]': '\n', '[SP]': ' '}.get(x, x)


if __name__ == '__main__':
    d = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), 'gallery')
    j = {'gallery2': judge2, 'gallery3': judge3}.get(os.path.basename(os.path.normpath(d)), judge)
    print(json.dumps(j(d), indent=1))
