"""Act 2's image (fw/act2) on the whole chip: an i2c-tiny-usb adapter whose
bus carries an LM75 played by hart 2 on the chip's own SDA and SCL. The host
model issues exactly the control transfers Linux's i2c-tiny-usb driver does
(drivers/i2c/busses/i2c-tiny-usb.c: CMD_GET_FUNC, CMD_SET_DELAY, CMD_I2C_IO
with BEGIN and END, CMD_GET_STATUS after every message), for an SMBus word
read of the temperature (pointer write, repeated START, two-byte read), a
configuration write and read back, and a missing address (status NAK).
Then a breakpoint on the sensor's register read: SCL is held low (the
master waits), the debugger changes the temperature, and the read returns
the new value.
"""
import os

import cocotb
from cocotb.triggers import RisingEdge, Timer

from test_hid import attached
from test_usb_dut import start
from usb_host import setup_packet as sp

IN, OUT = 0xc1, 0x41
CMD_ECHO, CMD_GET_FUNC, CMD_SET_DELAY, CMD_GET_STATUS, CMD_I2C_IO = 0, 1, 2, 3, 4
BEGIN, END = 1, 2


async def xfer(host, msgs):
    """i2c-tiny-usb's usb_xfer: msgs = [(addr, read_len or bytes to write)]; returns (data of reads, error)."""
    out = []
    for i, (addr, m) in enumerate(msgs):
        cmd = CMD_I2C_IO | (BEGIN if i == 0 else 0) | (END if i == len(msgs) - 1 else 0)
        if isinstance(m, int):
            st, d = await host.control(1, sp(IN, cmd, 1, addr, m))           # flags I2C_M_RD = 1
            if st or len(d) != m:
                return out, f'read: status {st}, {len(d)} bytes'
            out.append(d)
        else:
            mark = len(host.log)
            st, _ = await host.control(1, sp(OUT, cmd, 0, addr, len(m)), bytes(m))
            if st:
                for t, d_, p in host.log[mark:mark + 14]:
                    host.tb._log.info(f'  bus {t:.0f} {d_} {p.hex() if isinstance(p, bytes) else p}')
                return out, f'write: status {st}'
        st, s = await host.control(1, sp(IN, CMD_GET_STATUS, 0, 0, 1))
        if st or len(s) != 1:
            return out, f'status: {st}'
        if s[0] == 2:
            return out, 'ENXIO'
    return out, None


async def bring_up(dut):
    host = await start(dut, own_clock=True)
    dut.eth_rx.value = 0
    from dm_driver import DebugModule
    dm = DebugModule(dut)
    await dm.start()
    for h in range(4):
        if await dm.halted(h):
            await dm.resume(h)
    assert await attached(dut)
    await host.bus_reset(10.0)
    st, d = await host.control(0, sp(0x80, 6, 0x0100, 0, 18))
    assert st == 0 and d[8:12] == bytes([0x40, 0x1c, 0x34, 0x05]), d.hex()      # 1c40:0534
    assert (await host.control(0, sp(0x00, 5, 1)))[0] == 0
    assert (await host.control(1, sp(0x00, 9, 1)))[0] == 0
    return host, dm


@cocotb.test()
async def act2(dut):
    log = dut._log
    host, dm = await bring_up(dut)

    st, f = await host.control(1, sp(IN, CMD_GET_FUNC, 0, 0, 4))
    assert st == 0 and int.from_bytes(f, 'little') == 0x0eff0009, (st, f.hex())
    assert (await host.control(1, sp(OUT, CMD_SET_DELAY, 10, 0)))[0] == 0
    st, e = await host.control(1, sp(IN, CMD_ECHO, 0x1234, 0, 2))
    assert st == 0 and e == b'\x34\x12'

    # i2c_smbus_read_word_swapped(0x48, 0): write the pointer, repeated START, read two bytes
    d, err = await xfer(host, [(0x48, b'\x00'), (0x48, 2)])
    if err:
        for h in range(4):
            if not await dm.halted(h):
                await dm.halt(h)
            dcsr, dpc = await dm.csr_read(0x7b0), await dm.csr_read(0x7b1)
            log.info(f'hart {h}: dcsr cause {dcsr >> 6 & 7}, dpc {dpc:#x}, sda {int(dut.sda.value)} scl {int(dut.scl.value)}')
        nm = __import__('subprocess').run(['llvm-nm', os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), 'fw', 'act2', 'fw.elf')], capture_output=True, text=True).stdout
        sym = {l.split()[-1]: int(l.split()[0], 16) for l in nm.splitlines() if len(l.split()) == 3}
        await dm.select(0)
        for v in ('ep0', 'out_n', 'out_len', 'out_tok', 'out_toggle', 'su_bm', 'su_req', 'tiny_req', 'armed_ep'):
            if v in sym:
                log.info(f'  {v} @ {sym[v]:#x} = {await dm.mem_read(sym[v]):#x}')
    assert err is None and d[0] == b'\x19\x80', (err, d)
    log.info(f'LM75 temperature register: {d[0].hex()} = {d[0][0] + (d[0][1] >> 7) * 0.5} degrees')

    # the configuration register: write 0x02, read it back
    d, err = await xfer(host, [(0x48, b'\x01\x02')])
    assert err is None, err
    d, err = await xfer(host, [(0x48, b'\x01'), (0x48, 1)])
    assert err is None and d[0] == b'\x02', (err, d)

    # nobody at 0x50: the address is not acknowledged
    d, err = await xfer(host, [(0x50, 1)])
    assert err == 'ENXIO', (err, d)
    log.info('i2c-tiny-usb: GET_FUNC, SET_DELAY, ECHO, word read, byte write and read back, and ENXIO all pass')

    # A breakpoint in the sensor between address and data: SCL held low, the
    # temperature edited, the read returns the edit
    nm = __import__('subprocess').run(['llvm-nm', os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), 'fw', 'act2', 'fw.elf')], capture_output=True, text=True).stdout
    sym = {l.split()[-1]: int(l.split()[0], 16) for l in nm.splitlines() if len(l.split()) == 3}
    await dm.halt(2)
    await dm.csr_write(0x7a2, sym['lm75_register'])
    await dm.csr_write(0x7a1, 2 << 28 | 1 << 27 | 1 << 12 | 1 << 6 | 1 << 2)
    await dm.resume(2)
    task = cocotb.start_soon(xfer(host, [(0x48, b'\x00'), (0x48, 2)]))
    for _ in range(400):
        await Timer(20, unit='us')
        if await dm.halted(2):
            break
    assert await dm.halted(2), 'the breakpoint did not fire'
    await Timer(200, unit='us')
    held = int(dut.scl.value) == 0
    log.info(f'sensor halted at lm75_register; SCL {"held low" if held else "high"}')
    assert held, 'SCL is not stretched while the sensor is halted'
    await dm.load([(sym['lm75_temp'], (0x2a00).to_bytes(4, 'little'))])      # 42.0 degrees
    await dm.csr_write(0x7a1, 0)
    await dm.resume(2)
    d, err = await task
    assert err is None and d[0] == b'\x2a\x00', (err, d)
    log.info('the read after the breakpoint returns the edited 42.0 degrees')
