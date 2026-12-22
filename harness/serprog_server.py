"""A serprog programmer whose SPI bus is a simulation.

serprog is flashrom's serial protocol for programmers
(https://raw.githubusercontent.com/flashrom/flashrom/v1.3.0/Documentation/serprog-protocol.txt).
The thread accepts one client after another, answers the queries itself and
queues what needs the wire: `ops` holds (kind, args, reply) with kind 'spi'
(write bytes, read length), 'delay' (microseconds) or 'speed' (Hz); the
simulation runs it and calls reply(bytes). Between operations the simulation
can stand still, so flashrom's own thinking time costs no simulated time.
"""
import queue
import socket
import struct
import threading

ACK, NAK = b'\x06', b'\x15'
MAX_WR, MAX_RD = 512, 512                       # one operation, bytes (sim/spi_player.v's buffer is 520)
CMDS = {0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x07, 0x08, 0x0b, 0x0e, 0x0f, 0x10, 0x11, 0x12, 0x13, 0x14, 0x15}


class SerprogServer(threading.Thread):
    def __init__(self, port=0):
        super().__init__(daemon=True)
        self.sock = socket.create_server(('127.0.0.1', port))
        self.port = self.sock.getsockname()[1]
        self.ops = queue.Queue()
        self.delay_us = 0

    def run(self):
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            with c:
                try:
                    while self.command(c):
                        pass
                except ConnectionError:
                    pass

    def wire(self, kind, args):
        r = queue.Queue()
        self.ops.put((kind, args, r.put))
        return r.get()

    def command(self, c):
        def take(n):
            buf = b''
            while len(buf) < n:
                x = c.recv(n - len(buf))
                if not x:
                    raise ConnectionError('closed')
                buf += x
            return buf
        op = take(1)[0]
        out = NAK
        if op == 0x00:                          # NOP
            out = ACK
        elif op == 0x01:                        # interface version
            out = ACK + struct.pack('<H', 1)
        elif op == 0x02:                        # supported commands
            m = bytearray(32)
            for x in CMDS:
                m[x // 8] |= 1 << x % 8
            out = ACK + bytes(m)
        elif op == 0x03:
            out = ACK + b'fermata-sim'.ljust(16, b'\0')
        elif op == 0x04:                        # serial buffer
            out = ACK + struct.pack('<H', 0xffff)
        elif op == 0x05:                        # bus types: SPI
            out = ACK + b'\x08'
        elif op == 0x07:                        # operation buffer: delays only
            out = ACK + struct.pack('<H', 64)
        elif op == 0x08:
            out = ACK + MAX_WR.to_bytes(3, 'little')
        elif op == 0x0b:                        # initialise the operation buffer
            self.delay_us = 0
            out = ACK
        elif op == 0x0e:                        # delay, microseconds
            self.delay_us += struct.unpack('<I', take(4))[0]
            out = ACK
        elif op == 0x0f:                        # execute
            self.wire('delay', self.delay_us)
            self.delay_us = 0
            out = ACK
        elif op == 0x10:                        # SYNCNOP
            out = NAK + ACK
        elif op == 0x11:
            out = ACK + MAX_RD.to_bytes(3, 'little')
        elif op == 0x12:                        # set bus type
            out = ACK if take(1)[0] == 0x08 else NAK
        elif op == 0x13:                        # SPI operation
            nw, nr = int.from_bytes(take(3), 'little'), int.from_bytes(take(3), 'little')
            w = take(nw)
            out = ACK + self.wire('spi', (w, nr)) if nw <= MAX_WR and nr <= MAX_RD else NAK
        elif op == 0x14:                        # SPI clock
            hz = struct.unpack('<I', take(4))[0]
            out = ACK + struct.pack('<I', self.wire('speed', hz)) if hz else NAK
        elif op == 0x15:                        # pin drivers on or off: nobody else is on this bus
            take(1)
            out = ACK
        c.sendall(out)
        return True
