"""The protocol gallery (fw/gallery): four protocols the chip was not designed
for, one per hart, each judged by sigrok's own decoder on the simulated wire
(tb_chip's wire log through sim/wirelog.py):

- UART 115200 8N1 on lane 0: the bench sends a line, the chip echoes it in
  capitals (sigrok: uart on both lines).
- SPI master mode 0 by hand on three pins: the JEDEC ID read of a flash
  model in the bench (sigrok: spi, then spiflash).
- CAN 2.0A at 500 kbit/s on lane 1, a node in the bench acknowledging every
  frame (sigrok: can). A debugger halt requested in the middle of a frame
  waits for the frame's end; then, for contrast, the same halt forced after
  64 clocks cuts the frame, and sigrok sees the damage.
- WS2812 LEDs timed by the barrel (sigrok: rgb_led_ws281x).
"""
import os

import cocotb
from cocotb.triggers import FallingEdge, Timer, with_timeout
from cocotb.utils import get_sim_time

from test_usb_dut import start

UART_BIT_NS = 1e9 / 115200
CAN_BIT_NS = 2000.0
LOG = os.environ.get('WIRELOG', '')
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'gallery')
MSAFE = 0x7c0


def now_ns():
    return get_sim_time('ns')


async def uart_send(dut, text):
    """The bench's UART transmitter on ui[4] (ui_hi[0]); idle high."""
    for c in text.encode():
        bits = [0] + [c >> i & 1 for i in range(8)] + [1]
        for b in bits:
            v = int(dut.ui_hi.value)
            dut.ui_hi.value = (v & ~1) | b
            await Timer(round(UART_BIT_NS * 1000), unit='ps')
        await Timer(round(UART_BIT_NS * 1000), unit='ps')


class CanNode:
    """A CAN node in the bench: it samples uio[5] at mid-bit, removes the
    stuffing, finds the end of the CRC, and pulls the ACK slot dominant.
    It keeps the frames it saw (sequence numbers) as a second check."""

    def __init__(self, dut):
        self.dut = dut
        self.frames = []          # (start ns, id, data bytes, crc_ok)
        self.broken = []          # start ns of frames that ended early
        self.crc = 0

    def crc_bit(self, b):
        f = (self.crc >> 14 & 1) ^ b
        self.crc = (self.crc << 1) & 0x7fff
        if f:
            self.crc ^= 0x4599

    async def run(self):
        dut = self.dut
        while True:
            await FallingEdge(dut.can_bus)
            t0 = now_ns()
            await Timer(CAN_BIT_NS / 2, unit='ns')
            raw, bits, run, last = [], [], 0, None
            self.crc = 0
            need = None
            ok = True
            while True:
                b = int(dut.can_bus.value)
                raw.append(b)
                if run == 5:                      # a stuff bit: must be the complement
                    if b == last:
                        ok = False
                        break
                    run, last = 1, b
                else:
                    run = run + 1 if b == last else 1
                    last = b
                    bits.append(b)
                    if len(bits) <= 19 + 64 and (need is None or len(bits) <= need - 15):
                        self.crc_bit(b)
                    if len(bits) == 19:
                        dlc = int(''.join(map(str, bits[15:19])), 2)
                        need = 19 + 8 * min(dlc, 8) + 15
                    if need is not None and len(bits) == need:
                        break
                await Timer(CAN_BIT_NS, unit='ns')
            if not ok:
                self.broken.append(t0)
                continue
            crc_rx = int(''.join(map(str, bits[-15:])), 2)
            ident = int(''.join(map(str, bits[1:12])), 2)
            data = bytes(int(''.join(map(str, bits[19 + 8 * i:27 + 8 * i])), 2) for i in range((need - 34) // 8))
            # the CRC delimiter, then the ACK slot: pull it for one bit
            await Timer(CAN_BIT_NS * 1.5, unit='ns')
            dut.od_ext.value = int(dut.od_ext.value) | 4
            await Timer(CAN_BIT_NS, unit='ns')
            dut.od_ext.value = int(dut.od_ext.value) & ~4
            self.frames.append((t0, ident, data, crc_rx == self.crc))


async def wait_mid_frame(dut, bits=20):
    """Until a CAN frame is under way: its SOF, then some bits."""
    await with_timeout(FallingEdge(dut.can_bus), 2, 'ms')
    await Timer(CAN_BIT_NS * bits, unit='ns')


@cocotb.test()
async def gallery(dut):
    log = dut._log
    assert LOG, 'run with WIRELOG=<path> (sim/run.py gallery sets it)'
    await start(dut, own_clock=True)
    dut.ui_hi.value = 1                     # the UART line idles high
    dut.od_ext.value = 0
    dut.eth_rx.value = 0
    from dm_driver import DebugModule
    dm = DebugModule(dut)
    await dm.start()
    node = CanNode(dut)
    cocotb.start_soon(node.run())
    for h in range(4):
        if await dm.halted(h):
            await dm.resume(h)
    await Timer(20, unit='us')
    for h in range(4):
        assert not await dm.halted(h), f'hart {h} halted after the start'

    # --- UART: a line in, the capitals back
    await Timer(50, unit='us')
    t_uart = now_ns()
    await uart_send(dut, 'hello, fermata\r')
    await Timer(round(UART_BIT_NS * 10 * 18), unit='ns')
    t_uart_end = now_ns()

    # --- CAN: a polite halt in the middle of a frame
    n_before = len(node.frames)
    await wait_mid_frame(dut)
    t_req = now_ns()
    await dm.halt(2)
    t_halted = now_ns()
    log.info(f'CAN: halt requested {t_req / 1e3:.1f} us, mid-frame; hart 2 halted by {t_halted / 1e3:.1f} us')
    await Timer(600, unit='us')             # halted: no frames
    quiet = [f for f in node.frames if f[0] > t_halted]
    assert not quiet, f'frames while halted: {quiet}'
    # the forced contrast: a bound of 64 clocks, so the halt cannot wait
    await dm.csr_write(MSAFE, 1 << 16)
    await dm.resume(2)
    await wait_mid_frame(dut)
    t_force = now_ns()
    await dm.halt(2)
    st = await dm.csr_read(MSAFE)
    log.info(f'CAN: forced halt requested {t_force / 1e3:.1f} us; MSAFE {st:#x} (FORCED = bit 2)')
    assert st & 4, 'the halt was not forced'
    await Timer(400, unit='us')
    await dm.csr_write(MSAFE, 1875 << 16)   # the reset bound back
    await dm.resume(2)
    await Timer(1200, unit='us')
    # SPI: a polite halt while CS is low waits for the end of the transaction
    while int(dut.spi_cs.value):
        await with_timeout(FallingEdge(dut.spi_cs), 2, 'ms')
    await Timer(5, unit='us')
    t_spi_req = now_ns()
    assert int(dut.spi_cs.value) == 0
    await dm.halt(1)
    cs_at_halt = int(dut.spi_cs.value)
    log.info(f'SPI: halt requested with CS low at {t_spi_req / 1e3:.1f} us; CS {"high" if cs_at_halt else "LOW"} once halted')
    assert cs_at_halt == 1, 'hart 1 halted inside a transaction'
    await dm.resume(1)
    await Timer(500, unit='us')
    t_end = now_ns()

    # --- the judges: sigrok's decoders on the wire log (sim/gallery_judge.py)
    import json
    import gallery_judge
    d = os.path.dirname(LOG)
    with open(os.path.join(d, 'marks.json'), 'w') as f:
        json.dump(dict(uart=[t_uart, t_uart_end], end=t_end, can_req=t_req, can_halted=t_halted, can_force=t_force,
                       spi_req=t_spi_req), f)
    v = gallery_judge.judge(d)
    for k, x in v.items():
        log.info(f'judge {k}: {x}')
    log.info(f'bench CAN node: {len(node.frames)} frames, {sum(not f[3] for f in node.frames)} with a bad CRC, '
             f'{len(node.broken)} cut short; sequence {[f[2][0] << 8 | f[2][1] for f in node.frames]}')
    # the forced halt cut one frame: the bench node sees a stuff error or a wrong CRC there, and nowhere else
    assert sum(not f[3] for f in node.frames) + len(node.broken) == 1, (node.frames, node.broken)
    if os.environ.get('GL_TEST'):
        # the netlist is flat: tb_chip cannot log the debug module's halt
        # request and halted flags there, so the halt timing is asserted on
        # the RTL only (the halts themselves are checked through JTAG above)
        v.pop('halts', None)
    bad = [k for k, x in v.items() if not x['ok']]
    assert not bad, f'judges disagree: {bad}'
