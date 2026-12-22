"""A minimal USB/IP client that plays the kernel's part, for checking the server
without root: list, import, then a few URBs on the same socket, as vhci_hcd
would send them after `usbip attach`.

usage: python harness/usbip_client.py [port]
"""
import socket
import struct
import sys

import descriptors as D
from usbip_server import (CMD_SUBMIT, CMD_UNLINK, DEV, HDR, IFACE, OP_HDR, OP_REP_DEVLIST, OP_REP_IMPORT,
                          OP_REQ_DEVLIST, OP_REQ_IMPORT, OP_VERSION, RET_SUBMIT, RET_SUBMIT_S, RET_UNLINK,
                          RET_UNLINK_S, SUBMIT, recv_exact)


def connect(port):
    s = socket.create_connection(('127.0.0.1', port), timeout=60)
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    return s


def submit(s, seq, ep, direction, setup=b'\0' * 8, length=0, data=b''):
    s.sendall(HDR.pack(CMD_SUBMIT, seq, 0x10002, direction, ep) + SUBMIT.pack(0, length, 0, 0, 10, setup) + data)


def ret(s):
    cmd, seq, _, _, _ = HDR.unpack(recv_exact(s, HDR.size))
    if cmd == RET_SUBMIT:
        status, actual, _, _, _ = RET_SUBMIT_S.unpack(recv_exact(s, RET_SUBMIT_S.size))
        return seq, status, recv_exact(s, actual) if actual > 0 else b''
    assert cmd == RET_UNLINK, cmd
    (status,) = RET_UNLINK_S.unpack(recv_exact(s, RET_UNLINK_S.size))
    return seq, status, None


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 3240
    s = connect(port)
    s.sendall(OP_HDR.pack(OP_VERSION, OP_REQ_DEVLIST, 0))
    _, code, status = OP_HDR.unpack(recv_exact(s, OP_HDR.size))
    (n,) = struct.unpack('>I', recv_exact(s, 4))
    rec = DEV.unpack(recv_exact(s, DEV.size))
    ifs = [IFACE.unpack(recv_exact(s, IFACE.size)) for _ in range(rec[-1])]
    s.close()
    assert code == OP_REP_DEVLIST and status == 0 and n == 1
    busid = rec[1].rstrip(b'\0').decode()
    print(f'devlist: {busid} {rec[5]:04x}:{rec[6]:04x} speed {rec[4]} interfaces {ifs}')
    assert (rec[5], rec[6], rec[4]) == (D.VID, D.PID_, 1) and ifs == [(3, 0, 0)]

    s = connect(port)
    s.sendall(OP_HDR.pack(OP_VERSION, OP_REQ_IMPORT, 0) + busid.encode().ljust(32, b'\0'))
    _, code, status = OP_HDR.unpack(recv_exact(s, OP_HDR.size))
    assert code == OP_REP_IMPORT and status == 0
    recv_exact(s, DEV.size)
    print('imported')
    checks = [
        (1, 0, 1, bytes([0x80, 6, 0, 1, 0, 0, 64, 0]), 64, b'', D.DEVICE),
        (2, 0, 1, bytes([0x80, 6, 0, 2, 0, 0, 255, 0]), 255, b'', D.CONFIG),
        (3, 0, 0, bytes([0x00, 9, 1, 0, 0, 0, 0, 0]), 0, b'', b''),
        (4, 0, 1, bytes([0x81, 6, 0, 0x22, 0, 0, 64, 0]), 64, b'', D.REPORT),
        (5, 0, 1, bytes([0x80, 6, 0, 6, 0, 0, 10, 0]), 10, b'', None),          # qualifier: stall
        (6, 1, 1, b'\0' * 8, 8, b'', bytes([0, 0, 0, 0]) + b'PE!\n'),
    ]
    for seq, ep, d, setup, length, data, want in checks:
        submit(s, seq, ep, d, setup, length, data)
        rseq, status, got = ret(s)
        assert rseq == seq
        if want is None:
            assert status == -32, status
        else:
            assert status == 0 and got == want, (seq, status, got.hex() if got else got)
        print(f'URB {seq}: status {status}, {len(got or b"")} bytes ok')
    submit(s, 7, 1, 1, b'\0' * 8, 8)
    s.sendall(HDR.pack(CMD_UNLINK, 8, 0x10002, 0, 1) + struct.pack('>I24x', 7))
    replies = sorted([ret(s), ret(s)])
    print('submit then unlink:', replies)
    s.close()
    print('client: all checks passed')


if __name__ == '__main__':
    main()
