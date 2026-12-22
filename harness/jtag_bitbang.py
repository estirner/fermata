"""OpenOCD's remote_bitbang protocol, served from the simulation (cocotb).

OpenOCD connects with `adapter driver remote_bitbang` and sends one ASCII
byte per pin change: '0'-'7' set TCK, TMS and TDI (bits 2, 1, 0); 'R' asks
for TDO, answered with '0' or '1'; 'r'-'u' set TRST and SRST; 'B'/'b' blink;
'Q' quits. Each batch that arrives goes to the testbench's jtag_player in one
piece (harness/jtag_player.py), which holds each TCK level for JTAG_HALF core
clocks (8 by default, so TCK = clk/16, inside the clk/15 limit of a chip
that samples TCK in the core clock).

The server never blocks the simulator: `run` polls its socket between clock
edges, and `pending()` tells the caller's idle loop whether the debugger has
work waiting, so that a loop which would otherwise sleep can advance time.
"""
import select
import socket
import time

import cocotb
from cocotb.triggers import Timer

from jtag_player import SAMPLE, Player


class JtagBitbang:
    def __init__(self, dut, port=44853, log=print):
        self.dut = dut
        self.player = Player(dut)
        self.log = log
        self.lsock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.lsock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.lsock.bind(('127.0.0.1', port))
        self.lsock.listen(1)
        self.lsock.setblocking(False)
        self.conn = None
        self.inbuf = b''
        self.busy = False               # inside a batch: its rest still needs simulated time
        self.tck_cycles = 0
        self.batches = 0
        self.t_play = 0.0              # wall time inside the player
        self.t_sent = None
        self.t_peer = 0.0              # wall time from a reply to the next batch
        self.samples = 0
        self.connections = 0

    def socks(self):
        return [self.conn] if self.conn else [self.lsock]

    def pending(self, timeout=0.0):
        """True while a batch is in progress, or a socket is readable within `timeout` s."""
        if self.busy or self.inbuf:
            return True
        r, _, _ = select.select(self.socks(), [], [], timeout)
        return bool(r)

    def _accept(self):
        try:
            self.conn, peer = self.lsock.accept()
        except BlockingIOError:
            return
        self.conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.conn.setblocking(False)
        self.connections += 1
        self.log(f'remote_bitbang: OpenOCD connected from {peer[0]}:{peer[1]}')

    def _recv(self):
        try:
            data = self.conn.recv(65536)
        except BlockingIOError:
            return
        if not data:
            self.log('remote_bitbang: OpenOCD disconnected')
            self.conn.close()
            self.conn = None
            return
        self.inbuf += data

    def _send(self, out):
        if out and self.conn:
            self.conn.setblocking(True)
            self.conn.sendall(bytes(out))
            self.conn.setblocking(False)

    async def run(self):
        while True:
            if self.conn is None:
                self._accept()
            if self.conn is not None and not self.inbuf:
                self._recv()
            if not self.inbuf:
                await Timer(1, unit='us')     # one wakeup; ClockCycles would wake Python every clock
                continue
            data, self.inbuf = self.inbuf, b''
            self.busy = True
            cmds, quit_ = [], False
            for c in data:
                if 0x30 <= c <= 0x37:
                    cmds.append(c - 0x30)
                    self.tck_cycles += (c - 0x30) >> 2
                elif c == 0x52:                       # 'R'
                    cmds.append(SAMPLE)
                elif c == 0x51:                       # 'Q'
                    quit_ = True
                    break
                # 'B', 'b', 'r'-'u' (TRST and SRST are not wired) are accepted and ignored
            self.batches += 1
            self.samples += cmds.count(SAMPLE)
            t0 = time.perf_counter()
            if self.t_sent is not None:
                self.t_peer += t0 - self.t_sent
            bits = await self.player.run(cmds)
            self.t_play += time.perf_counter() - t0
            self._send(bytes(0x30 + b for b in bits))
            self.t_sent = time.perf_counter()
            if quit_ and self.conn:
                self.conn.close()
                self.conn = None
            self.busy = False

    def close(self):
        if self.conn:
            self.conn.close()
        self.lsock.close()


def start(dut, **kw):
    srv = JtagBitbang(dut, **kw)
    cocotb.start_soon(srv.run())
    return srv
