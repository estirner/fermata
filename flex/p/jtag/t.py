"""JTAG (IEEE 1149.1), the probe. The bench is a TAP with IDCODE, a 32-bit user register and BYPASS."""
import peers

MS, SPAN_US = 1, 25
JUDGE = {'jtag': ({'TDI': 'uo2', 'TDO': 'ui3', 'TCK': 'uo0', 'TMS': 'uo1'}, 'jtag:tdi=TDI:tdo=TDO:tck=TCK:tms=TMS')}
firmware = ('idcode', 'scans', 'readback')


def idcode(D):
    return int.from_bytes(D[4:8], 'little') | 1                 # bit 0 of an IDCODE is always 1


def peers_(b, D):
    b.tap = peers.Tap(b, tck='uo0', tms='uo1', tdi='uo2', tdo='ui3', idcode=idcode(D))
    return [b.tap.run()]


def check(text, D, res):
    user = int.from_bytes(D[:4], 'little')
    tdi = [x for x in text['jtag'] if 'DR TDI: ' in x and '(0x0)' not in x]
    tdo = [x for x in text['jtag'] if 'DR TDO: ' in x]
    assert len(tdi) >= 3 and all(f'(0x{user:x})' in x and x.endswith('32 bits') for x in tdi), tdi[:3]
    ids = tdo[0::2]
    assert all(f'(0x{idcode(D):x})' in x for x in ids), ids[:3]
    assert all(f'(0x{user:x})' in x for x in tdo[3::2]), tdo[:4]        # the scan before's value comes back
    assert res['fw']['idcode'] == idcode(D) and res['fw']['readback'] == user, res['fw']
    return len(tdi) + len(ids)
