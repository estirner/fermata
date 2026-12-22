"""The simulated device, live in the Linux kernel over USB/IP.

The test probes the device on the simulated wire (bus reset, SET_ADDRESS 1,
device and configuration descriptors), exports what it found on
127.0.0.1:3240 and waits for `sudo usbip attach -r 127.0.0.1 -b 1-1`. Every
URB the kernel submits then runs as real packets on the simulated D+/D-:
control transfers on endpoint 0, interrupt transfers on the others, polled
at the endpoint's interval in simulated time. The simulation stands still
while no URB is waiting. The session ends when the device is detached, or
after LIVE_IDLE_S seconds with nothing to do (default 900).

Writes sim/usbip_session.json: every URB with its result, and every packet on
the bus, for replay against the gate-level netlist.
"""
import json
import os

import cocotb
from test_usb_dut import start
from usb_host import ETIMEDOUT
from usbip_live import LiveUsb, probe
from usbip_server import UsbipServer

SIM = os.path.dirname(os.path.abspath(__file__))


@cocotb.test()
async def usbip_live(dut):
    log = dut._log
    host = await start(dut)
    device, interfaces, endpoints = await probe(host, log.info)
    server = UsbipServer(device, interfaces, port=int(os.environ.get('USBIP_PORT', 3240)), log=log.info)
    server.start()
    server.ready.wait(5)
    log.info('READY: run  sudo modprobe vhci-hcd && sudo usbip attach -r 127.0.0.1 -b 1-1')

    live = LiveUsb(host, server, endpoints, log.info)
    await live.run(idle_limit=float(os.environ.get('LIVE_IDLE_S', 900)))

    server.close()
    out = os.path.join(SIM, 'usbip_session.json')
    with open(out, "w") as fh:
        json.dump(dict(urbs=live.record, packets=[(t, d, p.hex()) for t, d, p in host.log]), fh, indent=1)
    log.info(f'session: {dict(live.counts)}; {len(host.log)} packets; written to {out}')
    assert any(r.get('status') == 0 for r in live.record), 'the kernel submitted no successful URB'
    assert not live.counts.get(f'status {ETIMEDOUT}'), 'a transfer timed out on the wire'
