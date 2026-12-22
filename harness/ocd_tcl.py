"""A client for OpenOCD's Tcl server (port 6666): one command per call."""
import socket

EOT = b'\x1a'


class OpenOcd:
    def __init__(self, host='127.0.0.1', port=6666, timeout=60):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.buf = b''

    def cmd(self, line):
        self.sock.sendall(line.encode() + EOT)
        while EOT not in self.buf:
            data = self.sock.recv(65536)
            if not data:
                raise ConnectionError('OpenOCD closed the Tcl connection')
            self.buf += data
        out, self.buf = self.buf.split(EOT, 1)
        return out.decode(errors='replace')

    def close(self):
        self.sock.close()
