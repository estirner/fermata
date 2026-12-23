"""The framework's own trial: an SPI host."""
import peers
MS, SPAN_US, firmware, STEP_NS = 1, 3, ('got',), 5
JUDGE = {'spi': ({'CLK': 'uio5', 'CS': 'uio6', 'MOSI': 'uo3', 'MISO': 'ui7'}, 'spi:clk=CLK:cs=CS:mosi=MOSI:miso=MISO:cpol=1:cpha=1')}


def peers_(b, D):
    p = b.result['p'] = peers.SpiDevice(b, lambda got: D[4 + len(got)], mode=3)
    return [p.run()]


def check(text, D, res):
    x = [y.split(': ', 1)[1] for y in text['spi']]
    fr = [f for f in res['p'].frames]
    assert len(fr) > 4 and all(bytes(f[0]) == D[:4] for f in fr), fr[:3]
    assert res['fw']['got'] == int.from_bytes(D[4:8], 'big'), hex(res['fw']['got'])
    print(x[:8], res['p'].fmax)
    return len(fr)
