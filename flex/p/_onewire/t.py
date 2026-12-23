"""The framework's own trial: a 1-Wire host."""
import peers
MS, SPAN_US, firmware, STEP_NS = 14, 2500, ('got', 'absent'), 100
JUDGE = {'ow': ({'O': 'uio3'}, 'onewire_link:owr=O,onewire_network')}


def peers_(b, D):
    def script(d):
        b.result.setdefault('cmd', []).append(((yield from d.take()), (yield from d.take())))
        yield from d.give(D[1])
        yield from d.give(D[2])
    return [peers.OneWireDevice(b, script).run()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['ow']]
    assert all(c == (0xcc, D[0]) for c in res['cmd']), res['cmd']
    assert res['fw']['got'] == D[1] | D[2] << 8 and not res['fw']['absent'], res['fw']
    print([y for y in x if 'Bit' not in y][:12])
    return len(res['cmd'])
