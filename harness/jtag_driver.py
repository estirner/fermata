"""A JTAG master in cocotb, for tests of the debug transport without OpenOCD.

Builds each scan as one batch for the testbench's jtag_player, which holds
each TCK level for JTAG_HALF core clocks. `dmi(op, addr, data, idle)` runs one
RISC-V DMI scan (op 1 read, 2 write, 0 nop) followed by `idle` cycles in
Run-Test/Idle and returns (status, addr, data) of the scan's capture.
"""
from jtag_player import SAMPLE, Player

IR_IDCODE, IR_DTMCS, IR_DMI = 0x01, 0x10, 0x11


class JtagDriver:
    def __init__(self, dut, irlen=5, abits=7):
        self.player = Player(dut)
        self.irlen, self.abits = irlen, abits
        self.ir = None

    @staticmethod
    def _bit(cmds, tms, tdi=0, sample=False):
        """One TCK cycle: set TMS/TDI with TCK low, sample TDO, rising edge, falling edge."""
        v = tms << 1 | tdi
        cmds.append(v)
        if sample:
            cmds.append(SAMPLE)
        cmds += [0x4 | v, v]

    async def reset(self):
        cmds = []
        for _ in range(6):
            self._bit(cmds, 1)
        self._bit(cmds, 0)                        # Run-Test/Idle
        await self.player.run(cmds)
        self.ir = None

    async def _shift(self, value, n, ir, idle=0):
        cmds = []
        self._bit(cmds, 1)                        # Select-DR
        if ir:
            self._bit(cmds, 1)                    # Select-IR
        self._bit(cmds, 0)                        # Capture
        self._bit(cmds, 0)                        # Shift
        for i in range(n):
            self._bit(cmds, 1 if i == n - 1 else 0, (value >> i) & 1, sample=True)
        self._bit(cmds, 1)                        # Update
        for _ in range(1 + idle):
            self._bit(cmds, 0)                    # Run-Test/Idle
        bits = await self.player.run(cmds)
        return sum(b << i for i, b in enumerate(bits))

    async def idle(self, n):
        cmds = []
        for _ in range(n):
            self._bit(cmds, 0)
        await self.player.run(cmds)

    async def set_ir(self, ir):
        if self.ir != ir:
            await self._shift(ir, self.irlen, True)
            self.ir = ir

    async def dr(self, value, n):
        return await self._shift(value, n, False)

    async def dmi(self, op, addr=0, data=0, idle=0):
        await self.set_ir(IR_DMI)
        w = self.abits + 34
        r = await self._shift((addr << 34) | ((data & 0xffffffff) << 2) | op, w, False, idle)
        return r & 3, r >> 34, (r >> 2) & 0xffffffff
