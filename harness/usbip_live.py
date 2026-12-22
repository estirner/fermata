"""A simulated low-speed USB device, live in the Linux kernel over USB/IP.

`probe` enumerates the device on the simulated wire (bus reset, SET_ADDRESS,
device and configuration descriptors). `LiveUsb.run` then serves the URBs
that the kernel submits through `UsbipServer`: control transfers on endpoint
0, interrupt transfers on the others, polled at the endpoint's interval in
simulated time. When no URB is waiting, `run` calls `idle()`; the default
blocks for up to 0.5 s of wall time on the URB queue, so the simulation
stands still. A caller with other parties on the simulation (a debugger)
passes its own `idle`, which advances simulated time while they have work.
"""
import collections
import queue
import time

from cocotb.utils import get_sim_time

from usb_host import ETIMEDOUT, setup_packet as sp
from usbip_server import ECONNRESET

ADDR = 1


def parse_descriptors(dev, cfg):
    device = dict(idVendor=dev[8] | dev[9] << 8, idProduct=dev[10] | dev[11] << 8,
                  bcdDevice=dev[12] | dev[13] << 8, bDeviceClass=dev[4], bDeviceSubClass=dev[5],
                  bDeviceProtocol=dev[6], bNumConfigurations=dev[17])
    interfaces, endpoints, i = [], {}, 0
    while i + 2 <= len(cfg):
        n, typ = cfg[i], cfg[i + 1]
        if typ == 4:
            interfaces.append((cfg[i + 5], cfg[i + 6], cfg[i + 7]))
        if typ == 5:
            endpoints[cfg[i + 2]] = dict(attrs=cfg[i + 3], size=cfg[i + 4] | cfg[i + 5] << 8, interval=cfg[i + 6])
        i += max(n, 1)
    return device, interfaces, endpoints


async def probe(host, log):
    await host.bus_reset(10.0)
    st, dev = await host.control(0, sp(0x80, 6, 0x0100, 0, 64))
    assert st == 0 and len(dev) == 18, (st, dev.hex())
    st, _ = await host.control(0, sp(0x00, 5, ADDR))
    assert st == 0
    st, cfg = await host.control(ADDR, sp(0x80, 6, 0x0200, 0, 9))
    assert st == 0
    st, cfg = await host.control(ADDR, sp(0x80, 6, 0x0200, 0, cfg[2] | cfg[3] << 8))
    assert st == 0
    device, interfaces, endpoints = parse_descriptors(dev, cfg)
    log(f'probed {device["idVendor"]:04x}:{device["idProduct"]:04x}, interfaces {interfaces}, '
        f'endpoints {endpoints}')
    return device, interfaces, endpoints


class LiveUsb:
    def __init__(self, host, server, endpoints, log):
        self.host, self.server, self.endpoints, self.log = host, server, endpoints, log
        self.waiting = collections.deque()      # URBs not started yet, in arrival order
        self.polling = []                       # interrupt URBs being polled
        self.last_poll = {}                     # endpoint -> sim ns of the last poll
        self.record, self.counts = [], collections.Counter()
        self.detached = False

    def take(self, block):
        try:
            item = self.server.urbs.get(timeout=0.5) if block else self.server.urbs.get_nowait()
        except queue.Empty:
            return False
        if item is None:
            self.detached = True
        elif isinstance(item, tuple):                    # ('unlink', seqnum, target)
            _, seq, target = item
            hit = [u for u in list(self.waiting) + self.polling if u.seqnum == target]
            for u in hit:
                (self.waiting if u in self.waiting else self.polling).remove(u)
            self.server.ret_unlink(seq, ECONNRESET if hit else 0)
            self.record.append(dict(t_ns=get_sim_time('ns'), unlink=target, found=bool(hit)))
            self.counts['unlink'] += 1
        else:
            self.waiting.append(item)
        return True

    def finish(self, urb, status, data=b'', wall=0.0):
        self.server.ret_submit(urb, status, data)
        self.counts[f'status {status}'] += 1
        self.record.append(dict(t_ns=get_sim_time('ns'), seqnum=urb.seqnum, ep=urb.ep,
                                dir='in' if urb.direction else 'out', length=urb.length, setup=urb.setup.hex(),
                                status=status, data=data.hex(), wall_ms=round(wall * 1e3, 1)))
        self.log(f'{urb} -> status {status}, {len(data)} bytes, {wall * 1e3:.0f} ms wall')

    async def default_idle(self):
        return self.take(True)

    async def run(self, idle_limit=900.0, idle=None):
        idle = idle or self.default_idle
        host = self.host
        t_idle = time.monotonic()
        while not self.detached:
            while self.take(False):
                pass
            if self.waiting:
                urb = self.waiting.popleft()
                w0 = time.perf_counter()
                if urb.ep == 0:
                    if urb.setup[0] == 0x00 and urb.setup[1] == 0x05:        # SET_ADDRESS: vhci keeps it
                        self.finish(urb, 0)
                    else:
                        st, data = await host.control(ADDR, urb.setup, urb.data)
                        self.finish(urb, st, data if urb.direction else b'', time.perf_counter() - w0)
                else:
                    self.polling.append(urb)
                t_idle = time.monotonic()
                continue
            if self.polling:
                urb = self.polling[0]
                epaddr = urb.ep | (0x80 if urb.direction else 0)
                interval_ns = self.endpoints.get(epaddr, {}).get('interval', 10) * 1e6
                wait_ns = self.last_poll.get(epaddr, -1e18) + interval_ns - get_sim_time('ns')
                if wait_ns > 0:
                    await host.idle(max(1, int(wait_ns * 1e3 / host.bit)))
                self.last_poll[epaddr] = get_sim_time('ns')
                w0 = time.perf_counter()
                if urb.direction:
                    st, data, pid = await host.in_(ADDR, urb.ep, 0, nak_limit_ms=0)
                    if st == ETIMEDOUT and pid == 'NAK':
                        continue                                          # nothing yet: poll again
                else:
                    st, data = await host.out(ADDR, urb.ep, 0, urb.data), b''
                self.polling.pop(0)
                self.finish(urb, st, data, time.perf_counter() - w0)
                t_idle = time.monotonic()
                continue
            if await idle():
                t_idle = time.monotonic()
            elif time.monotonic() - t_idle > idle_limit:
                self.log(f'no URB for {idle_limit:.0f} s: stopping')
                break
