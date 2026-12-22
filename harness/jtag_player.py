"""Python side of sim/jtag_player.v: one batch of JTAG pin commands per call.

A command is 4 bits, {sample, tck, tms, tdi}. `run` packs up to 2048 of them
into the player's command vector, starts it, waits for it to finish and
returns the TDO bits the sample commands took, in order.
"""
from cocotb.triggers import ValueChange

SAMPLE = 0x8
N = 2048


class Player:
    def __init__(self, dut):
        self.dut = dut
        # a batch starts on a change of jp_go, so carry on from where an earlier
        # test in the same simulation left it
        v = dut.jp_go.value
        self.go = int(v) if v.is_resolvable else 0
        dut.jp_go.value = self.go
        dut.jp_ncmds.value = 0
        dut.jp_cmds.value = 0

    async def run(self, cmds):
        dut, out = self.dut, []
        for i in range(0, len(cmds), N):
            chunk = list(cmds[i:i + N])
            if len(chunk) % 2:
                chunk.append(0)
                n = len(chunk) - 1
            else:
                n = len(chunk)
            packed = bytes(chunk[k] | chunk[k + 1] << 4 for k in range(0, len(chunk), 2))
            dut.jp_cmds.value = int.from_bytes(packed, 'little')
            dut.jp_ncmds.value = n
            self.go ^= 1
            dut.jp_go.value = self.go
            await ValueChange(dut.jp_done)
            nres = int(dut.jp_nresults.value)
            if nres:
                # Icarus starts the SRAM models at X, so at gate level a register
                # the firmware never wrote (s0 or s1, saved around a program
                # buffer run) scans out as X; silicon would give some value.
                # Count an unknown bit as 0.
                r = int(''.join('1' if c == '1' else '0' for c in str(dut.jp_results.value)), 2)
                out.extend((r >> j) & 1 for j in range(nres))
        return out
