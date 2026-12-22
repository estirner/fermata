"""USB/IP server that exports one simulated device to the Linux kernel.

Protocol: https://docs.kernel.org/usb/usbip_protocol.html (all fields
big-endian). `usbip list -r` opens a connection and sends OP_REQ_DEVLIST.
`usbip attach -r HOST -b 1-1` opens a connection, sends OP_REQ_IMPORT itself,
then hands the same socket to the kernel's vhci_hcd, which continues with
USBIP_CMD_SUBMIT / USBIP_CMD_UNLINK on it.

The server thread only parses and queues; the simulation side (a cocotb
coroutine) takes URBs from `urbs`, runs them on the simulated wire and
answers with `ret_submit` / `ret_unlink`. vhci_hcd answers SET_ADDRESS and
port resets itself, so those never arrive here; the simulation addresses the
device once, before export.
"""
import queue
import socket
import struct
import threading

OP_VERSION = 0x0111
OP_REQ_DEVLIST, OP_REP_DEVLIST = 0x8005, 0x0005
OP_REQ_IMPORT, OP_REP_IMPORT = 0x8003, 0x0003
CMD_SUBMIT, CMD_UNLINK, RET_SUBMIT, RET_UNLINK = 1, 2, 3, 4
USB_SPEED_LOW = 1
ECONNRESET = -104

OP_HDR = struct.Struct('>HHI')
DEV = struct.Struct('>256s32sIIIHHHBBBBBB')
IFACE = struct.Struct('>BBBx')
HDR = struct.Struct('>IIIII')            # command, seqnum, devid, direction, ep
SUBMIT = struct.Struct('>Iiiii8s')       # flags, buffer length, start frame, packets, interval, setup
RET_SUBMIT_S = struct.Struct('>iiiii8x')  # status, actual length, start frame, packets, error count
UNLINK = struct.Struct('>I24x')
RET_UNLINK_S = struct.Struct('>i24x')


class Urb:
    def __init__(self, seqnum, devid, direction, ep, flags, length, interval, setup, data):
        self.seqnum, self.devid, self.direction, self.ep = seqnum, devid, direction, ep
        self.flags, self.length, self.interval, self.setup, self.data = flags, length, interval, setup, data

    def __repr__(self):
        d = 'IN' if self.direction else 'OUT'
        return f'URB #{self.seqnum} ep{self.ep} {d} len {self.length} setup {self.setup.hex()}'


def recv_exact(sock, n):
    buf = b''
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError('closed')
        buf += chunk
    return buf


class UsbipServer(threading.Thread):
    """`device`: VID, PID, bcdDevice and class from the device descriptor, plus
    the interface class triples from the configuration descriptor."""

    def __init__(self, device, interfaces, port=3240, busid='1-1', busnum=1, devnum=2, log=print):
        super().__init__(daemon=True)
        self.device, self.interfaces = device, interfaces
        self.port, self.busid, self.busnum, self.devnum = port, busid, busnum, devnum
        self.log = log
        self.urbs = queue.Queue()        # Urb, ('unlink', seqnum, unlink_seqnum), or None when detached
        self.conn = None
        self.send_lock = threading.Lock()
        self.ready = threading.Event()
        self.attached = threading.Event()
        self.sock = None

    def dev_record(self):
        d = self.device
        path = f'/sys/devices/simulated/usb{self.busnum}/{self.busid}'.encode()
        return DEV.pack(path, self.busid.encode(), self.busnum, self.devnum, USB_SPEED_LOW,
                        d['idVendor'], d['idProduct'], d['bcdDevice'], d['bDeviceClass'],
                        d['bDeviceSubClass'], d['bDeviceProtocol'], 0, d['bNumConfigurations'],
                        len(self.interfaces))

    def run(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(('127.0.0.1', self.port))
        self.sock.listen(4)
        self.ready.set()
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            try:
                if self.handle_op(conn):
                    self.serve_urbs(conn)
                    return
            except ConnectionError:
                pass
            finally:
                conn.close()

    def handle_op(self, conn):
        """One OP_REQ_* exchange. True when the connection turns into URB traffic."""
        version, code, _ = OP_HDR.unpack(recv_exact(conn, OP_HDR.size))
        if code == OP_REQ_DEVLIST:
            self.log('usbip: device list requested')
            body = struct.pack('>I', 1) + self.dev_record() + b''.join(IFACE.pack(*i) for i in self.interfaces)
            conn.sendall(OP_HDR.pack(OP_VERSION, OP_REP_DEVLIST, 0) + body)
            return False
        if code == OP_REQ_IMPORT:
            busid = recv_exact(conn, 32).rstrip(b'\0').decode()
            if busid != self.busid:
                self.log(f'usbip: import of unknown busid {busid!r}')
                conn.sendall(OP_HDR.pack(OP_VERSION, OP_REP_IMPORT, 1))
                return False
            conn.sendall(OP_HDR.pack(OP_VERSION, OP_REP_IMPORT, 0) + self.dev_record())
            self.log(f'usbip: {busid} imported, URB traffic follows')
            return True
        self.log(f'usbip: unknown op {code:#06x} (version {version:#06x})')
        return False

    def serve_urbs(self, conn):
        self.conn = conn
        self.attached.set()
        try:
            while True:
                cmd, seqnum, devid, direction, ep = HDR.unpack(recv_exact(conn, HDR.size))
                if cmd == CMD_SUBMIT:
                    flags, length, _, npackets, interval, setup = SUBMIT.unpack(recv_exact(conn, SUBMIT.size))
                    data = recv_exact(conn, length) if (direction == 0 and length > 0) else b''
                    if npackets not in (0, -1, 0xFFFFFFFF):
                        recv_exact(conn, 16 * npackets)   # isochronous descriptors: not used here
                    self.urbs.put(Urb(seqnum, devid, direction, ep, flags, length, interval, setup, data))
                elif cmd == CMD_UNLINK:
                    (target,) = UNLINK.unpack(recv_exact(conn, UNLINK.size))
                    self.urbs.put(('unlink', seqnum, target))
                else:
                    raise ConnectionError(f'unknown command {cmd}')
        except (ConnectionError, OSError) as e:
            self.log(f'usbip: connection ended ({e})')
        finally:
            self.urbs.put(None)

    def ret_submit(self, urb, status, data=b''):
        body = HDR.pack(RET_SUBMIT, urb.seqnum, 0, 0, 0)
        actual = len(data) if urb.direction else (urb.length if status == 0 else 0)
        body += RET_SUBMIT_S.pack(status, actual, 0, 0, 0) + (data if urb.direction else b'')
        with self.send_lock:
            self.conn.sendall(body)

    def ret_unlink(self, seqnum, status):
        with self.send_lock:
            self.conn.sendall(HDR.pack(RET_UNLINK, seqnum, 0, 0, 0) + RET_UNLINK_S.pack(status))

    def close(self):
        if self.sock:
            self.sock.close()
