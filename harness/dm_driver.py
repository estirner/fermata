"""The RISC-V debug module (Hazard3's, debug specification 0.13.2) from cocotb,
through jtag_driver's DMI scans, without OpenOCD: halt, resume, register reads
and a firmware loader, for tests that must run where OpenOCD's wall-clock
timeouts cannot (the gate-level netlist).

`load()` streams words through the two-word program buffer
(`sw s1, 0(s0)`; `addi s0, s0, 4`) with abstractauto re-running the command on
every write of data0, so a word costs one DMI scan. A halted hart may store to
the instruction SRAM (fermata_core.v's debug buffer), so the same path fills
both SRAMs, as OpenOCD's load_image does.
"""
import struct

from elf import elf_segments  # noqa: F401  tests import it from here
from jtag_driver import IR_DTMCS, JtagDriver

DATA0, DMCONTROL, DMSTATUS, HAWINDOW, ABSTRACTCS, COMMAND, ABSTRACTAUTO = 0x04, 0x10, 0x11, 0x15, 0x16, 0x17, 0x18
PROGBUF0, PROGBUF1 = 0x20, 0x21
DMACTIVE, HASEL, RESUMEREQ, HALTREQ = 1, 1 << 26, 1 << 30, 1 << 31
ALLHALTED, ALLRUNNING, ALLRESUMEACK = 1 << 9, 1 << 11, 1 << 17
SW_S1_S0, ADDI_S0_4 = 0x00942023, 0x00440413                 # sw s1, 0(s0); addi s0, s0, 4
IDLE = 5                                                      # Run-Test/Idle cycles a DMI access needs


def access_reg(regno, write=False, postexec=False, transfer=True):
    """An abstract command (cmdtype 0) moving 32 bits between data0 and a register."""
    return (2 << 20) | (postexec << 18) | (transfer << 17) | (write << 16) | regno


class DebugModule:
    def __init__(self, dut):
        self.j = JtagDriver(dut)

    async def start(self):
        await self.j.reset()
        await self.j.set_ir(IR_DTMCS)
        await self.j.dr(1 << 16, 32)                           # dmireset
        await self.write(DMCONTROL, DMACTIVE)

    async def write(self, addr, data):
        await self.j.dmi(2, addr, data, IDLE)

    async def read(self, addr):
        await self.j.dmi(1, addr, 0, IDLE)
        st, _, d = await self.j.dmi(0, 0, 0, IDLE)
        assert st == 0, f'DMI read of {addr:#x}: status {st}'
        return d

    async def select(self, hart=0, mask=0, extra=0):
        """Select one hart, or hart 0 plus a hart array mask."""
        if mask:
            await self.write(HAWINDOW, mask)
        await self.write(DMCONTROL, DMACTIVE | (hart << 16) | (HASEL if mask else 0) | extra)

    async def until(self, bits, what, tries=20):
        for _ in range(tries):                                 # a halt may wait out a pe.wait
            st = await self.read(DMSTATUS)
            if st & bits == bits:
                return st
        raise AssertionError(f'dmstatus {st:#x}: {what}')

    async def command(self, cmd):
        await self.write(COMMAND, cmd)
        await self.check()

    async def check(self):
        for _ in range(20):
            cs = await self.read(ABSTRACTCS)
            if not cs & (1 << 12):                             # busy
                break
        assert not cs & (1 << 12) and (cs >> 8) & 7 == 0, f'abstractcs {cs:#x}'

    async def gpr(self, n):
        await self.command(access_reg(0x1000 | n))
        return await self.read(DATA0)

    async def _save(self):
        """s0 and s1 of the selected hart: the program buffer uses them, as OpenOCD's does."""
        return await self.gpr(8), await self.gpr(9)

    async def _restore(self, saved):
        for n, v in zip((8, 9), saved):
            await self.write(DATA0, v)
            await self.command(access_reg(0x1000 | n, write=True))

    async def load(self, segments):
        """Write each (address, bytes) segment through the selected halted hart (its s0, s1 kept)."""
        saved = await self._save()
        await self.write(PROGBUF0, SW_S1_S0)
        await self.write(PROGBUF1, ADDI_S0_4)
        words = 0
        for addr, seg in segments:
            vals = struct.unpack(f'<{len(seg) // 4}I', seg)
            await self.write(DATA0, addr)
            await self.command(access_reg(0x1008, write=True))                  # s0 = address
            await self.write(DATA0, vals[0])
            await self.command(access_reg(0x1009, write=True, postexec=True))   # s1 = word, store, s0 += 4
            await self.write(ABSTRACTAUTO, 1)                                    # autoexecdata[0]
            for v in vals[1:]:
                await self.write(DATA0, v)
            await self.write(ABSTRACTAUTO, 0)
            await self.check()
            words += len(vals)
        await self._restore(saved)
        return words

    # ---- program-buffer helpers (the selected hart must be halted) ----

    async def run_progbuf(self, i0, i1=0x00100073):              # second word: ebreak
        await self.write(PROGBUF0, i0)
        await self.write(PROGBUF1, i1)
        await self.command(access_reg(0x1008, transfer=False, postexec=True))

    async def set_s0(self, v):
        await self.write(DATA0, v & 0xffffffff)
        await self.command(access_reg(0x1008, write=True))

    async def csr_read(self, csr):
        saved = await self._save()
        await self.run_progbuf(csr << 20 | 2 << 12 | 8 << 7 | 0x73)            # csrrs s0, csr, x0
        v = await self.gpr(8)
        await self._restore(saved)
        return v

    async def csr_write(self, csr, v):
        saved = await self._save()
        await self.set_s0(v)
        await self.run_progbuf(csr << 20 | 8 << 15 | 1 << 12 | 0x73)           # csrrw x0, csr, s0
        await self._restore(saved)

    async def mem_read(self, addr):
        saved = await self._save()
        await self.set_s0(addr)
        await self.run_progbuf(8 << 15 | 2 << 12 | 8 << 7 | 0x03)              # lw s0, 0(s0)
        v = await self.gpr(8)
        await self._restore(saved)
        return v

    async def halt(self, hart, tries=20):
        await self.select(hart, extra=HALTREQ)
        st = await self.until(ALLHALTED, f'hart {hart} did not halt', tries)
        await self.select(hart)
        return st

    async def resume(self, hart):
        """Resume one hart; resumeack only, since a step may halt it again at once."""
        await self.select(hart, extra=RESUMEREQ)
        await self.until(ALLRESUMEACK, f'hart {hart} did not resume')
        await self.select(hart)

    async def halted(self, hart):
        await self.select(hart)
        return bool(await self.read(DMSTATUS) & ALLHALTED)
