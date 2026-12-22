"""Do the line and clock tests bite? Each mutant of src/fermata_lane.v must fail
the suite named with it. Run from anywhere: sim/mutants.py (about a minute)."""
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = open(os.path.join(ROOT, 'src/fermata_lane.v')).read()
MUTANTS = [
    # suite, testcase, from, to
    ('phy', 'usb_worst', 'diffin && s2[1] == s2[0] ? lvl_q : s2[1]', 's2[1]'),
    ('phy', 'usb_skew', '&& se0_cnt >= {4\'d0, se0len}', ''),
    ('phy', 'usb_worst', '|| (diffin && ubits == mb_bits + 12\'d1)', ''),
    ('phy', 'eth_phy', '{{7{ph_err[7]}}, ph_err, 10\'d0}', '{{4{ph_err[7]}}, ph_err, 13\'d0}'),
    ('sync', 'target_modes', 'ck == ckpol);   // a start', '1\'b1);   // a start'),
    ('sync', 'target_modes', 'wire       rx_edge = ck != ckpol && ck_q == ckpol;', 'wire       rx_edge = ck == ckpol && ck_q != ckpol;'),
    ('sync', 'target_modes', 'act_q = selmode ? head_q : end_q', 'act_q = end_q'),
    # the bug the blind suite found in December
    ('sync', 'target_once', 'word_done && ubits == {8\'d0, wcnt};', 'word_done && ubits[11:4] == 8\'d0;'),
    # the first repair of it, which a new word length in mid-select still fooled
    ('sync', 'target_reword', 'word_done && ubits == {8\'d0, wcnt};', 'dbit && ubits == {8\'d0, rxlen};'),
    ('sync', 'target_duplex', '(desel && sel_q && !armed)', '1\'b0'),
    ('sync', 'target_duplex', 'rxen && (duplex || ', 'rxen && ('),
    ('sync', 'master_modes', 'tx_b <= clkout ? ~ckpol : ~man_bit;', 'tx_b <= ~man_bit;'),
]


def run(m):
    suite, case, a, b = m
    assert SRC.count(a) == 1, a
    with tempfile.TemporaryDirectory() as d:
        for sub in ('src', 'sim', 'harness'):
            os.makedirs(os.path.join(d, sub))
        for f in os.listdir(os.path.join(ROOT, 'harness')):
            if f.endswith('.py'):
                os.symlink(os.path.join(ROOT, 'harness', f), os.path.join(d, 'harness', f))
        for f in os.listdir(os.path.join(ROOT, 'sim')):
            if f.endswith(('.py', '.v', '.vlt')) and f != 'run.py':
                os.symlink(os.path.join(ROOT, 'sim', f), os.path.join(d, 'sim', f))
        os.makedirs(os.path.join(d, 'rtl'))
        open(os.path.join(d, 'sim/run.py'), 'w').write(open(os.path.join(ROOT, 'sim/run.py')).read())
        open(os.path.join(d, 'src/fermata_lane.v'), 'w').write(SRC.replace(a, b))
        r = subprocess.run([sys.executable, 'sim/run.py', suite, '--testcase', case], cwd=d, capture_output=True,
                           text=True, env={**os.environ, 'PHY_N': '10'})
        out = r.stdout + r.stderr
        return 'caught' if ' FAIL ' in out else 'MISSED' if ' PASS ' in out else 'did not run: ' + out[-300:]


if __name__ == '__main__':
    with ThreadPoolExecutor(4) as ex:
        res = list(ex.map(run, MUTANTS))
    for m, r in zip(MUTANTS, res):
        print(f'{r:7} {m[0]}/{m[1]}: {m[2][:60]} -> {m[3][:60]}')
    sys.exit(any(r != 'caught' for r in res))
