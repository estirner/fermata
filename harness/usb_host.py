"""A low-speed USB host on the simulated D+/D- lines (cocotb).

It drives `host_oe`, `host_dp`, `host_dm` of the testbench and reads the
resolved `line_dp`, `line_dm` (sim/tb_usb.v resolves the bus). Packets go out
bit by bit at 1.5 Mbit/s of simulated time; replies are sampled in the middle
of each bit after the first K. Transfers return Linux-style status codes:
0, -EPIPE (-32) for a STALL, -ETIMEDOUT (-110) when the device stops
answering. Every transaction is logged in `self.log` as (sim ns, direction,
packet bytes) for replay against the gate-level netlist.
"""
import cocotb
from cocotb.triggers import First, RisingEdge, Timer
from cocotb.utils import get_sim_time

import usb_wire as W

EPIPE, ETIMEDOUT = -32, -110
BIT_PS = 666_667            # 1 / 1.5 Mbit/s
TURNAROUND_BITS = 2         # wait before answering the device
REPLY_TIMEOUT_BITS = 18     # longest a device may take to answer
RETRIES = 3


class UsbHost:
    def __init__(self, tb, bit_ps=BIT_PS):
        self.tb = tb
        self.bit = bit_ps
        self.log = []
        tb.host_oe.value = 0
        tb.host_dp.value = 0
        tb.host_dm.value = 1

    def _now(self):
        return get_sim_time('ns')

    async def idle(self, bits):
        await Timer(bits * self.bit, unit='ps')

    async def bus_reset(self, ms=10.0):
        tb = self.tb
        tb.host_oe.value = 1
        tb.host_dp.value = 0
        tb.host_dm.value = 0
        await Timer(int(ms * 1e9), unit='ps')
        tb.host_dp.value = 0
        tb.host_dm.value = 1
        await self.idle(1)
        tb.host_oe.value = 0
        await self.idle(20)

    async def send(self, pkt):
        tb = self.tb
        self.log.append((self._now(), 'h2d', bytes(pkt)))
        tb.host_oe.value = 1
        tb.host_dp.value, tb.host_dm.value = W.J
        await self.idle(1)
        for dp, dm in W.encode(pkt):
            tb.host_dp.value = dp
            tb.host_dm.value = dm
            await self.idle(1)
        tb.host_oe.value = 0

    async def receive(self, timeout_bits=REPLY_TIMEOUT_BITS):
        """The next packet from the device, parsed, or None on timeout or a damaged packet."""
        tb = self.tb
        t = Timer(timeout_bits * self.bit, unit='ps')
        if await First(RisingEdge(tb.line_dp), t) is t:      # J -> K raises D+
            return None
        await Timer(self.bit // 2, unit='ps')
        states = []
        for _ in range(8 * 16):
            s = (int(tb.line_dp.value), int(tb.line_dm.value))
            states.append(s)
            await self.idle(1)
            if s == W.SE0:
                break
        await self.idle(2)                                   # rest of the EOP
        try:
            pkt = W.decode(states)
            self.log.append((self._now(), 'd2h', pkt))
            return W.parse(pkt)
        except ValueError as e:
            self.log.append((self._now(), 'd2h-bad', str(e).encode()))
            return None

    async def _turnaround(self):
        await self.idle(TURNAROUND_BITS)

    # ---- transactions ----

    async def setup(self, addr, data8):
        for _ in range(RETRIES):
            await self.send(W.token('SETUP', addr, 0))
            await self._turnaround()
            await self.send(W.data_packet('DATA0', data8))
            r = await self.receive()
            if r is not None and r[0] == 'ACK':
                return 0
            await self._turnaround()
        return ETIMEDOUT

    async def in_(self, addr, ep, toggle, nak_limit_ms=50.0):
        """One IN transaction, retried on NAK up to nak_limit_ms of bus time.
        Returns (status, payload, pid name)."""
        t_end = self._now() + nak_limit_ms * 1e6
        fails = naks = 0
        while True:
            await self.send(W.token('IN', addr, ep))
            r = await self.receive()
            if r is None:
                fails += 1
                if fails >= RETRIES:
                    return ETIMEDOUT, b'', None
                await self._turnaround()
                continue
            name, f = r
            if name == 'STALL':
                return EPIPE, b'', name
            if name == 'NAK':
                if self._now() > t_end:
                    return ETIMEDOUT, b'', name
                naks += 1
                # after eight NAKs, poll every 0.5 ms of bus time: a device waiting on a
                # halted hart can NAK for a long time, and each poll costs the simulation
                await self.idle(64 if naks < 8 else 750)
                continue
            await self._turnaround()
            await self.send(W.handshake('ACK'))
            return 0, f['data'], name

    async def out(self, addr, ep, toggle, payload):
        fails = 0
        while True:
            await self.send(W.token('OUT', addr, ep))
            await self._turnaround()
            await self.send(W.data_packet('DATA1' if toggle else 'DATA0', payload))
            r = await self.receive()
            if r is None:
                fails += 1
                if fails >= RETRIES:
                    return ETIMEDOUT
                await self._turnaround()
                continue
            if r[0] == 'ACK':
                return 0
            if r[0] == 'STALL':
                return EPIPE
            await self.idle(64)                              # NAK

    async def control(self, addr, setup8, data_out=b''):
        """A whole control transfer. Returns (status, data read)."""
        setup8 = bytes(setup8)
        wlen = setup8[6] | (setup8[7] << 8)
        st = await self.setup(addr, setup8)
        if st:
            return st, b''
        await self._turnaround()
        data, toggle = b'', 1
        if setup8[0] & 0x80:
            while len(data) < wlen:
                st, chunk, pid = await self.in_(addr, 0, toggle)
                if st:
                    return st, data
                if pid != ('DATA1' if toggle else 'DATA0'):
                    await self._turnaround()                 # a repeat of a packet we already have
                    continue
                data += chunk
                toggle ^= 1
                await self._turnaround()
                if len(chunk) < 8:
                    break
            st = await self.out(addr, 0, 1, b'')             # status stage
            return st, data
        for i in range(0, wlen, 8):
            st = await self.out(addr, 0, toggle, data_out[i:i + 8])
            if st:
                return st, b''
            toggle ^= 1
            await self._turnaround()
        st, chunk, _ = await self.in_(addr, 0, 1)            # status stage: zero-length DATA1
        if st == 0 and chunk:
            return ETIMEDOUT, b''
        return st, b''


def setup_packet(bm, req, value=0, index=0, length=0):
    return bytes([bm, req, value & 0xFF, value >> 8, index & 0xFF, index >> 8, length & 0xFF, length >> 8])
