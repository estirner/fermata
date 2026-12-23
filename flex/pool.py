"""The pool of protocols for the draw: every decoder in sigrok's catalogue, minus what these rules leave out.

usage: python3 -I flex/pool.py [--decoders /usr/share/libsigrokdecode/decoders]

The rules read only the decoders' own declarations:
  A  tagged 'Util', or made only to display another decoder's output (ook_vis): measures a signal, names no protocol
  B  already shown on this chip before the draw (README.md, 22 December 2026)
  C  named in the contest's brief: done outside the draw, not by chance (jtag, swd, ps2)
  D  needs more signals than the chip has output pins (uo[0-6] and uio[0-7]: 15)
Writes pool.json: what is in, and why each of the others is out.
"""
import argparse
import importlib
import json
import os
import sys
import types

SHOWN = {'can', 'dali', 'dmx512', 'i2c', 'i2s', 'ir_nec', 'lm75', 'onewire_link', 'onewire_network',
         'rgb_led_ws281x', 'spi', 'spiflash', 'uart', 'usb_packet', 'usb_request', 'usb_signalling'}
BRIEF = {'jtag', 'swd', 'ps2'}
PINS = 15


def load(root):
    srd = types.ModuleType('sigrokdecode')
    srd.Decoder = object
    for i, n in enumerate(('OUTPUT_ANN', 'OUTPUT_PYTHON', 'OUTPUT_BINARY', 'OUTPUT_LOGIC', 'OUTPUT_META',
                           'SRD_CONF_SAMPLERATE')):
        setattr(srd, n, i)
    sys.modules['sigrokdecode'] = srd
    sys.path.insert(0, root)
    for d in sorted(os.listdir(root)):
        if d != 'common' and os.path.exists(os.path.join(root, d, '__init__.py')):
            yield d, importlib.import_module(d + '.pd').Decoder


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--decoders', default='/usr/share/libsigrokdecode/decoders')
    a = ap.parse_args()
    pool, out = [], {}
    for name, d in load(a.decoders):
        need = len(getattr(d, 'channels', ()))
        if 'Util' in getattr(d, 'tags', []) or name == 'ook_vis':
            out[name] = 'A: measures or displays a signal, names no protocol'
        elif name in SHOWN:
            out[name] = 'B: shown before the draw'
        elif name in BRIEF:
            out[name] = 'C: named in the brief, done outside the draw'
        elif need > PINS:
            out[name] = f'D: needs {need} signals, the chip has {PINS}'
        else:
            pool.append(dict(name=name, longname=d.longname, inputs=list(d.inputs), channels=need))
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'pool.json'), 'w') as f:
        json.dump(dict(pool=pool, out=out), f, indent=1)
        f.write('\n')
    print(len(pool), 'in the pool;', len(out), 'left out')
    for n, why in out.items():
        print(' ', n, '-', why)


main()
