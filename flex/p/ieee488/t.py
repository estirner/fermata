"""IEEE-488, the instrument bus also called GPIB or HP-IB (IEEE 488.1: eight data lines, a handshake of three wires): the controller, talking.
The bench is the instrument that listens, which takes 0.5 to 3 us for each step.
"""
import random

MS, SPAN_US, STEP_NS, firmware = 2, 6, 20, ('absent', 'messages')
PINS = {**{f'D{i + 1}': f'uio{i}' for i in range(8)}, 'DAV': 'uo0', 'EOI': 'uo1', 'ATN': 'uo2', 'IFC': 'uo3', 'REN': 'uo4', 'NRFD': 'ui3',
        'NDAC': 'ui4'}
OPT = ':'.join([f'dio{i}=D{i}' for i in range(1, 9)] + [f'{x.lower()}={x}' for x in ('DAV', 'EOI', 'ATN', 'IFC', 'REN', 'NRFD', 'NDAC')])
JUDGE = {'x': (PINS, f'ieee488:{OPT}:delim=none|ieee488=raw:cmd:laddr:taddr:saddr:eoi:text:warn')}


def peers_(b, D):
    r, rng = b.result, random.Random(488)
    r.update(got=[], listens=False, ifc=0)

    def listener():
        now, addressed = [], False
        b.ui('ui3', 1)
        b.ui('ui4', 0)
        while not b.get('uo3'):                         # all outputs are low until the firmware has set them
            yield b.edge('uo3')
        r['t0'] = b.now + 60
        while b.get('uo3'):
            yield b.edge('uo3')
        t = b.now
        while not b.get('uo3'):
            yield b.edge('uo3')
        r['ifc'] = (b.now - t) / 60
        while True:
            while b.get('uo0'):
                yield b.edge('uo0')
            b.ui('ui3', 0)                              # busy
            v = 255 - sum(b.get(f'uio{i}') << i for i in range(8))
            if not b.get('uo2'):
                addressed = v == 0x25 or addressed and v != 0x3f
            elif addressed:
                now.append(v)
                if not b.get('uo1'):
                    r['got'].append(bytes(now))
                    now = []
            yield b.wait(rng.uniform(30, 180))
            b.ui('ui4', 1)                              # taken
            while not b.get('uo0'):
                yield b.edge('uo0')
            b.ui('ui4', 0)
            yield b.wait(rng.uniform(30, 180))
            b.ui('ui3', 1)                              # ready for the next
    return [listener()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['x']]
    code = 'NUL SOH STX ETX EOT ENQ ACK BEL BS TAB LF VT FF CR SO SI DLE DC1 DC2 DC3 DC4 NAK SYN ETB CAN EM SUB ESC FS GS RS US'.split()
    said = ''.join(chr(v) if 32 <= v < 127 else f'[{code[v] if v < 32 else f"{v:02x}"}]' for v in D)
    say = ['/3f', 'Unlisten', '/55', 'Talk 21', '/25', 'Listen 5'] + [f'{v:02x}' for v in D] + ['EOI', said]
    n = len(res['got'])
    assert n >= 4 and res['got'] == [D] * n and res['ifc'] >= 100, (n, res['got'][:1], res['ifc'])
    assert x[:n * len(say)] == say * n, next((p for p in zip(x, say * n) if p[0] != p[1]), (len(x), n * len(say)))
    assert res['fw']['absent'] == 0 and res['fw']['messages'] in (n, n - 1), res['fw']
    return n * 19
