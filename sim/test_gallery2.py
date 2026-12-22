"""The second protocol gallery (fw/gallery2): DALI on lane 0, DMX512 on lane 1,
an IR remote's NEC frame on a pin, and a 1-Wire master reading a DS18B20-style
ROM from a device model in the bench (tb_chip.v), each judged by sigrok's
decoder on the simulated wire (sim/gallery_judge.py, judge2).
"""
import json
import os
import subprocess

import cocotb
from cocotb.triggers import Timer
from cocotb.utils import get_sim_time

from test_usb_dut import start

LOG = os.environ.get('WIRELOG', '')


@cocotb.test()
async def gallery2(dut):
    log = dut._log
    assert LOG, 'run with WIRELOG=<path> (sim/run.py gallery2 sets it)'
    await start(dut, own_clock=True)
    dut.ui_hi.value = 0
    dut.od_ext.value = 0
    dut.eth_rx.value = 0
    from dm_driver import DebugModule
    dm = DebugModule(dut)
    await dm.start()
    for h in range(4):
        if await dm.halted(h):
            await dm.resume(h)
    await Timer(80, unit='ms')             # an NEC frame takes 68 ms
    t_end = get_sim_time('ns')
    # the 1-Wire master's own reading, from its variables
    nm = subprocess.run(['llvm-nm', os.path.join(os.environ['FW_DIR'], 'fw.elf')], capture_output=True,
                        text=True).stdout
    sym = {line.split()[-1]: int(line.split()[0], 16) for line in nm.splitlines() if len(line.split()) == 3}
    await dm.halt(3)
    fw = {v: await dm.mem_read(sym[v]) for v in ('ow_present', 'ow_reads', 'ow_crc_ok', 'ow_rom_lo', 'ow_rom_hi')}
    await dm.resume(3)
    log.info('1-Wire master: ' + ', '.join(f'{k} {v:#x}' for k, v in fw.items()))

    import gallery_judge
    d = os.path.dirname(LOG)
    with open(os.path.join(d, 'marks.json'), 'w') as f:
        json.dump(dict(end=t_end, fw=fw), f)
    v = gallery_judge.judge2(d)
    for k, x in v.items():
        log.info(f'judge {k}: {x}')
    assert fw['ow_reads'] > 0 and fw['ow_crc_ok'] == fw['ow_reads'], fw
    assert fw['ow_rom_lo'] == 0xbeadde28 and fw['ow_rom_hi'] == 0x720201ef, fw
    bad = [k for k, x in v.items() if not x['ok']]
    assert not bad, f'judges disagree: {bad}'
