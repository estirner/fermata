"""Safepoints, safe steps and triggers on the whole chip (docs/blocks/safepoint.md),
with fw/safept: hart 1 owns lane 1 and keeps it busy, hart 2 runs in firmware
mode, hart 3 loops through trig_target(), hart 0 has an event slot on ui[4].

A polite halt of hart 1 waits for a gap between its lane's packets; with the
lane never idle and a short bound it is forced (MSAFE.FORCED). Hart 2 halts
exactly at pe.safe. A safe step of hart 1 ends at a gap. An execute trigger
halts hart 3 before trig_target() with cause 2; a tmexttrigger on the ui[4]
event halts hart 0 with cause 2. Runs on the RTL (sim/run.py safept) and, with
the harts booting halted, on a netlist.
"""
import os
import subprocess

import cocotb
from cocotb.triggers import ClockCycles

from test_usb_dut import start

SIM = os.path.dirname(os.path.abspath(__file__))
FW = os.environ.get('FW_DIR', os.path.join(os.path.dirname(SIM), 'fw', 'safept'))
LANE1_STAT = 0xfffff800 + 4 * (0x40 + 0x1b)
TDATA1_EXEC = 2 << 28 | 1 << 27 | 1 << 12 | 1 << 6 | 1 << 2
TDATA1_DISABLED = 2 << 28 | 1 << 27 | 1 << 12


def symbol(name):
    out = subprocess.run(['llvm-nm', os.path.join(FW, 'fw.elf')], capture_output=True, text=True, check=True)
    for line in out.stdout.splitlines():
        addr, _, sym = line.split()
        if sym == name:
            return int(addr, 16)
    raise KeyError(name)


def cause(dcsr):
    return dcsr >> 6 & 7


@cocotb.test()
async def safepoints(dut):
    from dm_driver import DebugModule
    log = dut._log
    await start(dut, own_clock=True)
    dm = DebugModule(dut)
    await dm.start()
    for h in range(4):                                         # the netlist boots halted
        if await dm.halted(h):
            await dm.resume(h)
    await ClockCycles(dut.clk, 6000)

    # 1. Hart 1's halt waits for a gap between lane 1's packets
    await dm.halt(1)
    st = await dm.mem_read(LANE1_STAT)
    dcsr, msafe = await dm.csr_read(0x7b0), await dm.csr_read(0x7c0)
    log.info(f'hart 1 halted: lane 1 STAT {st:#x}, dcsr cause {cause(dcsr)}, MSAFE {msafe:#x}')
    assert st >> 14 & 1 and not st >> 11 & 1, f'lane 1 busy at the halt: STAT {st:#x}'
    assert cause(dcsr) == 3 and not msafe & 4, (cause(dcsr), hex(msafe))

    # 2. A safe step from there ends at the lane's next safepoint
    await dm.csr_write(0x7c0, 2 | 1875 << 16)                  # SAFESTEP
    await dm.csr_write(0x7b0, (dcsr & ~0b111) | 0b111)         # step, prv M
    await dm.resume(1)
    for _ in range(40):
        if await dm.halted(1):
            break
        await ClockCycles(dut.clk, 200)
    st = await dm.mem_read(LANE1_STAT)
    dcsr = await dm.csr_read(0x7b0)
    log.info(f'safe step: cause {cause(dcsr)}, lane 1 STAT {st:#x}')
    assert cause(dcsr) == 4 and st >> 14 & 1, (cause(dcsr), hex(st))
    await dm.csr_write(0x7b0, dcsr & ~0b100)                   # no more steps

    # 3. The lane never idle and a bound of 4 x 64 clocks: the halt is forced
    await dm.load([(symbol('stream'), (1).to_bytes(4, 'little'))])
    await dm.csr_write(0x7c0, 4 << 16)
    await dm.resume(1)
    await ClockCycles(dut.clk, 4000)
    await dm.halt(1)
    msafe, dcsr = await dm.csr_read(0x7c0), await dm.csr_read(0x7b0)
    log.info(f'streaming: MSAFE {msafe:#x}, cause {cause(dcsr)}')
    assert msafe & 4 and cause(dcsr) == 3, hex(msafe)
    await dm.csr_write(0x7c0, 1875 << 16)                      # FORCED written 0 clears it
    assert not (await dm.csr_read(0x7c0)) & 4
    await dm.load([(symbol('stream'), (0).to_bytes(4, 'little'))])
    await dm.resume(1)

    # 4. Firmware mode: hart 2 halts exactly at pe.safe
    await dm.halt(2)
    dpc, dcsr = await dm.csr_read(0x7b1), await dm.csr_read(0x7b0)
    log.info(f'hart 2 halted at {dpc:#x} (at_safe_point {symbol("at_safe_point"):#x}), cause {cause(dcsr)}')
    assert dpc == symbol('at_safe_point') and cause(dcsr) == 3
    await dm.resume(2)

    # 5. Execute trigger on hart 3
    await dm.halt(3)
    await dm.csr_write(0x7a2, symbol('trig_target'))
    await dm.csr_write(0x7a1, TDATA1_EXEC)
    t1 = await dm.csr_read(0x7a1)
    assert t1 == TDATA1_EXEC, hex(t1)
    assert await dm.csr_read(0x7a4) == 0x84
    await dm.resume(3)
    for _ in range(20):
        if await dm.halted(3):
            break
    dpc, dcsr, t1 = await dm.csr_read(0x7b1), await dm.csr_read(0x7b0), await dm.csr_read(0x7a1)
    log.info(f'execute trigger: hart 3 at {dpc:#x}, cause {cause(dcsr)}, tdata1 {t1:#x}')
    assert dpc == symbol('trig_target') and cause(dcsr) == 2 and t1 >> 20 & 1
    await dm.csr_write(0x7a1, 0)
    assert await dm.csr_read(0x7a1) == TDATA1_DISABLED
    await dm.resume(3)

    # 6. tmexttrigger: an edge on ui[4] (event slot 0, input 2) halts hart 0
    await dm.halt(0)
    await dm.csr_write(0x7a1, 7 << 28 | 1 << 27 | 1 << (6 + 2) | 1)
    await dm.resume(0)
    await ClockCycles(dut.clk, 3000)
    assert not await dm.halted(0), 'hart 0 halted before the event'
    dut.ui_hi.value = 0b00010                                  # ui[4] rises
    await ClockCycles(dut.clk, 100)
    assert await dm.halted(0), 'the event did not halt hart 0'
    await dm.select(0)
    dcsr, t1 = await dm.csr_read(0x7b0), await dm.csr_read(0x7a1)
    log.info(f'tmexttrigger: cause {cause(dcsr)}, tdata1 {t1:#x}')
    assert cause(dcsr) == 2 and t1 >> 26 & 1
    await dm.csr_write(0x7a1, 0)
    await dm.resume(0)
    log.info('safepoints: all checks pass')
