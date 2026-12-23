"""The other side of common buses, for the benches in p/*/t.py. All are generators over a Bench (bench.py)."""
import bench


class Tap:
    """A JTAG TAP: 4-bit IR, IDCODE (1), a 32-bit user register (8), BYPASS otherwise. TDO changes on falling TCK."""
    NEXT = {'reset': ('idle', 'reset'), 'idle': ('idle', 'seldr'), 'seldr': ('capdr', 'selir'), 'capdr': ('shdr', 'ex1dr'),
            'shdr': ('shdr', 'ex1dr'), 'ex1dr': ('padr', 'updr'), 'padr': ('padr', 'ex2dr'), 'ex2dr': ('shdr', 'updr'),
            'updr': ('idle', 'seldr'), 'selir': ('capir', 'reset'), 'capir': ('shir', 'ex1ir'), 'shir': ('shir', 'ex1ir'),
            'ex1ir': ('pair', 'upir'), 'pair': ('pair', 'ex2ir'), 'ex2ir': ('shir', 'upir'), 'upir': ('idle', 'seldr')}

    def __init__(self, b, tck, tms, tdi, tdo, idcode, irlen=4, idcode_ir=1, user=(8,), capture=None, update=None):
        self.b, self.p, self.id, self.irlen = b, (tck, tms, tdi, tdo), idcode, irlen
        self.idcode_ir, self.regs = idcode_ir, {u: [0, 32] for u in user}
        self.capture, self.update = capture, update
        self.st, self.ir, self.sh, self.n = 'reset', idcode_ir, 0, 1

    def run(self):
        b, (tck, tms, tdi, tdo) = self.b, self.p
        while True:
            yield b.edge(tck)
            if b.get(tck):
                m, i, s = b.get(tms), b.get(tdi), self.st
                if s in ('shdr', 'shir'):
                    self.sh = self.sh >> 1 | i << self.n - 1
                elif s == 'capir':
                    self.sh, self.n = 1, self.irlen
                elif s == 'capdr':
                    if self.ir in self.regs:
                        v, self.n = self.regs[self.ir]
                        self.sh = self.capture(self.ir, v) if self.capture else v
                    else:
                        self.sh, self.n = (self.id, 32) if self.ir == self.idcode_ir else (0, 1)
                self.st = self.NEXT[s][m]
                if self.st == 'reset':
                    self.ir = self.idcode_ir
            else:
                if self.st == 'upir':
                    self.ir = self.sh
                elif self.st == 'updr' and self.ir in self.regs:
                    self.regs[self.ir][0] = self.sh
                    if self.update:
                        self.update(self.ir, self.sh)
                b.ui(tdo, self.sh & 1 if self.st in ('shdr', 'shir') else 1)


class SwdTarget:
    """An ADIv5 serial wire debug port with one memory access port; it samples and changes SWDIO on rising SWCLK."""

    def __init__(self, b, clk, dio, dpidr):
        self.b, self.clk, self.dio, self.dpidr = b, clk, dio, dpidr
        self.mem, self.tar, self.csw, self.ctrl, self.select, self.rdbuff = {}, 0, 0, 0, 0, 0
        self.errors = []

    def run(self):
        b, clk, dio = self.b, self.clk, self.dio

        def rise():
            while True:
                yield b.edge(clk)
                if b.get(clk):
                    return b.get(dio)

        def send(v, n):
            for i in range(n):
                b.drive(dio, v >> i & 1)
                yield from rise()

        ones, hist, live = 0, 0, False
        while True:
            x = yield from rise()
            ones = ones + 1 if x else 0
            hist = (hist >> 1 | x << 15) & 0xffff
            if hist == 0xe79e:
                live = False
            if ones >= 50:
                live, idle = True, False
                continue
            if not live:
                continue
            if not x:
                idle = True
                continue
            if not idle:
                continue
            req = 0
            for i in range(7):
                req |= (yield from rise()) << i
            ap, rd, a, par, stop, park = req & 1, req >> 1 & 1, (req >> 2 & 3) << 2, req >> 4 & 1, req >> 5 & 1, req >> 6 & 1
            if bin(req & 15).count('1') % 2 != par or stop or not park:
                self.errors.append(req)
                live = False
                continue
            yield from rise()                       # the turnaround clock
            if rd:
                if ap:
                    v, self.rdbuff = self.rdbuff, self.mem.get(self.tar, 0) if a == 12 else self.csw if a == 0 else self.tar
                    if a == 12:
                        self.tar += 4
                else:
                    v = {0: self.dpidr, 4: self.ctrl | (self.ctrl & 0x50000000) << 1, 8: 0, 12: self.rdbuff}[a]
                yield from send(1 | v << 3 | (bin(v).count('1') & 1) << 35, 36)
                b.release(dio)
                yield from rise()
            else:
                yield from send(1, 3)
                b.release(dio)
                yield from rise()
                v = 0
                for i in range(33):
                    v |= (yield from rise()) << i
                p, v = v >> 32, v & 0xffffffff
                if bin(v).count('1') % 2 != p:
                    self.errors.append(('parity', v))
                elif ap and a == 0:
                    self.csw = v
                elif ap and a == 4:
                    self.tar = v
                elif ap and a == 12:
                    self.mem[self.tar] = v
                    self.tar += 4
                elif a == 4:
                    self.ctrl = v
                elif a == 8:
                    self.select = v


class I2cHost:
    """An I2C host at 100 kHz (UM10204, standard mode) that lets a device stretch the clock, up to 35 ms."""

    def __init__(self, b, sda='uio3', scl='uio4', khz=100):
        self.b, self.sda, self.scl, self.q = b, sda, scl, 15000 / khz
        self.log = []                               # (address, 'w' or 'r', bytes, acknowledged)
        self.free = True

    def _up(self):
        b = self.b
        b.od(self.scl, 1)
        yield b.wait(2)
        t0 = b.now
        while not b.get(self.scl):
            yield b.edge(self.scl, t=60000)
            assert b.now - t0 < 60 * 70000, 'SCL held for 70 ms'

    def _bit(self, v):
        b, q = self.b, self.q
        yield b.wait(q / 2)                         # SDA changes in the middle of the low half
        b.od(self.sda, v)
        yield b.wait(3 * q / 2)
        yield from self._up()
        yield b.wait(q)
        v = b.get(self.sda)
        yield b.wait(q)
        b.od(self.scl, 0)
        return v

    def start(self):
        b, q = self.b, self.q
        if not self.free:                           # a repeated START
            yield b.wait(q / 2)
            b.od(self.sda, 1)
            yield b.wait(3 * q / 2)
            yield from self._up()
        yield b.wait(2 * q)
        self.free = False
        b.od(self.sda, 0)
        yield b.wait(2 * q)
        b.od(self.scl, 0)

    def stop(self):
        b, q = self.b, self.q
        yield b.wait(q / 2)
        b.od(self.sda, 0)
        yield b.wait(3 * q / 2)
        yield from self._up()
        yield b.wait(2 * q)
        b.od(self.sda, 1)
        yield b.wait(3 * q)
        self.free = True

    def byte(self, v):
        for i in range(7, -1, -1):
            yield from self._bit(v >> i & 1)
        return not (yield from self._bit(1))

    def write(self, a, data, stop=True):
        yield from self.start()
        ok = [(yield from self.byte(a << 1))]
        for x in data:
            if ok[-1]:
                ok.append((yield from self.byte(x)))
        if stop or not ok[-1]:
            yield from self.stop()
        self.log.append((a, 'w', bytes(data), all(ok)))
        return all(ok)

    def read(self, a, n, stop=True, first=None):
        yield from self.start()
        out = []
        ok = yield from self.byte(a << 1 | 1 if first is None else first)
        for k in range(n if ok else 0):
            v = 0
            for _ in range(8):
                v = v << 1 | (yield from self._bit(1))
            yield from self._bit(int(k == n - 1))   # the last byte is not acknowledged
            out.append(v)
        if stop or not ok:
            yield from self.stop()
        self.log.append((a, 'r', bytes(out), ok))
        return bytes(out)

    def get(self, a, reg, n):
        """Writes the register's number, a repeated START, reads n bytes."""
        yield from self.write(a, [reg], stop=False)
        return (yield from self.read(a, n))


class I2cDevice:
    """An I2C device: select(address byte) -> acknowledge, put(n, byte) -> acknowledge, get(n) -> byte, done()."""

    def __init__(self, b, select, put=lambda n, v: True, get=lambda n: 0xff, done=lambda: None, sda='uio3', scl='uio4'):
        self.b, self.sda, self.scl = b, sda, scl
        self.select, self.put, self.get, self.done = select, put, get, done

    def _step(self):
        """'S', 'P', or ('r', SDA) / ('f', SDA) for an edge of SCL."""
        b = self.b
        while True:
            c, d = b.get(self.scl), b.get(self.sda)
            yield b.edge(self.scl, self.sda)
            c1, d1 = b.get(self.scl), b.get(self.sda)
            if c and c1 and d != d1:
                return ('P' if d1 else 'S', d1)
            if c != c1:
                return ('r' if c1 else 'f', d1)

    def run(self):
        b, ev = self.b, None
        while True:
            while ev is None or ev[0] != 'S':
                ev = yield from self._step()
                if ev[0] == 'P':
                    self.done()
            ev = yield from self._transfer()
            if ev[0] == 'P':
                self.done()

    def _bits(self, n, out=None):
        """n clocks from SCL low; returns (event, value)."""
        v = 0
        for i in range(n):
            if out is not None:
                yield self.b.wait(20)
                self.b.od(self.sda, out >> (n - 1 - i) & 1)
            ev = yield from self._step()
            if ev[0] in 'SP':
                return ev, v
            v = v << 1 | ev[1]
            ev = yield from self._step()
            if ev[0] in 'SP':
                return ev, v
        yield self.b.wait(20)
        self.b.od(self.sda, 1)
        return None, v

    def _transfer(self):
        ev = yield from self._step()                # SCL falls after the START
        if ev[0] in 'SP':
            return ev
        ev, a = yield from self._bits(8)
        if ev:
            return ev
        ok = self.select(a)
        ev, _ = yield from self._bits(1, 0 if ok else 1)
        n = 0
        while ok and not ev:
            if a & 1:
                ev, _ = yield from self._bits(8, self.get(n))
                if not ev:
                    ev, nack = yield from self._bits(1)
                    ok = not nack
            else:
                ev, v = yield from self._bits(8)
                if not ev:
                    ok = self.put(n, v)
                    ev, _ = yield from self._bits(1, 0 if ok else 1)
            n += 1
        while not ev or ev[0] not in 'SP':
            ev = yield from self._step()
        return ev


class SpiDevice:
    """An SPI device: answer(list of bytes so far) gives the next byte to send; frames keeps (sent to it, answered)."""

    def __init__(self, b, answer=lambda got: 0xff, mode=0, msb=True, sck='uio5', cs='uio6', mosi='uo3', miso='ui7', bits=8,
                 cs_active=0, done=lambda got: None):
        self.b, self.answer, self.mode, self.msb, self.bits, self.act = b, answer, mode, msb, bits, cs_active
        self.done = done
        self.sck, self.cs, self.mosi, self.miso = sck, cs, mosi, miso
        self.frames, self.fmax = [], 0

    def run(self):
        b, sck, cs = self.b, self.sck, self.cs
        cpol, cpha, n = self.mode >> 1, self.mode & 1, self.bits
        order = range(n - 1, -1, -1) if self.msb else range(n)
        while True:
            while b.get(cs) != self.act:
                yield b.edge(cs)
            got, sent, last = [], [], None
            selected = True
            while selected:
                out, v = self.answer(got), 0
                for i, k in enumerate(order):
                    if not cpha:
                        b.ui(self.miso, out >> k & 1)
                    for level in ((1 - cpol, cpol)):
                        while b.get(sck) != level and b.get(cs) == self.act:
                            yield b.edge(sck, cs)
                        if b.get(cs) != self.act:
                            selected = False
                            break
                        lead = level != cpol
                        if lead and cpha:
                            b.ui(self.miso, out >> k & 1)
                        if lead != bool(cpha):
                            v |= b.get(self.mosi) << k
                            if last:
                                self.fmax = max(self.fmax, 60e6 / (b.now - last))
                            last = b.now
                    if not selected:
                        break
                else:
                    got.append(v)
                    sent.append(out)
                    continue
                if i:
                    got.append(('partial', i, v))
            self.frames.append((got, sent))
            self.done(got)


class OneWireDevice:
    """A 1-Wire device at standard speed. script(self) is a generator that takes and gives bytes after each reset."""

    def __init__(self, b, script, line='uio3'):
        self.b, self.script, self.line = b, script, line
        self.resets = 0

    class Reset(Exception):
        pass

    def _fall(self):
        while not self.b.get(self.line):
            yield self.b.edge(self.line)
        while self.b.get(self.line):
            yield self.b.edge(self.line)

    def bit(self, out=1):
        """One slot; out = 0 holds the line low for 30 us."""
        b = self.b
        yield from self._fall()
        t0 = b.now
        if not out:
            b.od(self.line, 0)
        yield b.at(t0 + 30 * 60)                    # where a device samples: 15 to 60 us
        if not out:
            b.od(self.line, 1)
            yield b.wait(3)
        v = b.get(self.line)
        while not b.get(self.line):
            yield b.edge(self.line, t=t0 + 480 * 60 - b.now)
            if b.now >= t0 + 479 * 60:
                raise self.Reset
        return v

    def take(self):
        v = 0
        for i in range(8):
            v |= (yield from self.bit()) << i
        return v

    def give(self, v):
        for i in range(8):
            yield from self.bit(v >> i & 1)

    def run(self):
        b = self.b
        pending = False
        while True:
            if not pending:
                yield from self._fall()
                t0 = b.now
                while not b.get(self.line):
                    yield b.edge(self.line)
                if b.now - t0 < 479 * 60:
                    continue
            while not b.get(self.line):
                yield b.edge(self.line)
            self.resets += 1
            yield b.wait(30 * 60)
            b.od(self.line, 0)                      # presence
            yield b.wait(120 * 60)
            b.od(self.line, 1)
            yield b.wait(10)
            pending = False
            try:
                yield from self.script(self)
            except self.Reset:
                pending = True


class OneWireHost:
    """A 1-Wire host at standard speed (Maxim application note 126's times). reset() tries until a device answers."""

    def __init__(self, b, line='uio3'):
        self.b, self.line, self.missed = b, line, 0

    def reset(self):
        b = self.b
        while True:
            b.od(self.line, 0)
            yield b.wait(490 * 60)
            b.od(self.line, 1)
            yield b.wait(70 * 60)
            there = not b.get(self.line)
            yield b.wait(420 * 60)
            if there:
                return
            self.missed += 1

    def bit(self, v=1):
        b = self.b
        b.od(self.line, 0)
        yield b.wait((6 if v else 60) * 60)
        b.od(self.line, 1)
        yield b.wait((8 if v else 2) * 60)
        r = b.get(self.line)
        yield b.wait((56 if v else 8) * 60)
        return r

    def byte(self, v=0xff):
        r = 0
        for i in range(8):
            r |= (yield from self.bit(v >> i & 1)) << i
        return r

    def write(self, *data):
        for v in data:
            yield from self.byte(v)

    def read(self, n):
        out = []
        for _ in range(n):
            out.append((yield from self.byte()))
        return bytes(out)

    def search(self):
        """The ROM of the only device on the line (or the lowest branch of several)."""
        yield from self.write(0xf0)
        rom = 0
        for i in range(64):
            v = yield from self.bit()
            c = yield from self.bit()
            assert not (v and c), 'nobody answers the search'
            yield from self.bit(v)
            rom |= v << i
        return rom.to_bytes(8, 'little')


def crc8_ow(d):
    c = 0
    for x in d:
        c ^= x
        for _ in range(8):
            c = c >> 1 ^ (0x8c if c & 1 else 0)
    return c


def crc16_ow(d):
    """As 1-Wire memories send it: inverted, low byte first."""
    c = 0
    for x in d:
        c ^= x
        for _ in range(8):
            c = c >> 1 ^ (0xa001 if c & 1 else 0)
    return (c ^ 0xffff).to_bytes(2, 'little')


def uart_send(b, pin, data, bit, parity=None, level=1):
    """Bytes on an input pin at `bit` clocks a bit, 8 data bits, parity None, 'even' or 'odd'; level: the line's rest."""
    t = b.now + 1
    for x in data:
        p = [] if parity is None else [bin(x).count('1') & 1 ^ (parity == 'odd')]
        for v in [0] + [x >> i & 1 for i in range(8)] + p + [1]:
            yield b.at(t)
            b.ui(pin, v ^ (not level))
            t += bit
    yield b.at(t)


class UartIn:
    """Listens to a UART line: bytes with their start times."""

    def __init__(self, b, pin='uo0', bit=None, parity=None):
        self.b, self.pin, self.bit, self.got, self.n = b, pin, bit, [], 9 if parity is None else 10
        self.parity = parity

    def run(self):
        b = self.b
        while not b.get(self.pin):                  # before the firmware has set the line to rest
            yield b.edge(self.pin)
        while True:
            while b.get(self.pin):
                yield b.edge(self.pin)
            t0, v = b.now, 0
            for i in range(self.n):
                yield b.at(t0 + (i + 1.5) * self.bit)
                v |= b.get(self.pin) << i
            assert v >> self.n - 1, 'a framing error'
            assert self.parity is None or bin(v & 0x1ff).count('1') & 1 == (self.parity == 'odd'), 'a parity error'
            self.got.append((t0, v & 0xff))
            yield b.at(t0 + (self.n + 0.6) * self.bit)


class IrReceiver:
    """An infrared receiver module: its output falls 8 carrier periods into a burst and rises 8 after its end; `off` keeps carrier periods
    that are wrong by more than 5 percent (a module's filter is a few kHz wide)."""

    def __init__(self, b, led='uo0', out='ui3', khz=38):
        self.b, self.led, self.out, self.period = b, led, out, 1000 * bench.MHZ / khz
        self.bursts, self.off = 0, []
        b.ui(out, 1)

    def run(self):
        b, p = self.b, self.period
        while True:
            while not b.get(self.led):
                yield b.edge(self.led)
            n, t = 0, b.now
            self.bursts += 1
            while True:                                 # one carrier period after another
                while b.get(self.led):
                    yield b.edge(self.led)
                end = t + 1.5 * p
                while not b.get(self.led) and b.now < end:
                    yield b.edge(self.led, t=end - b.now)
                if not b.get(self.led):
                    break
                if abs(b.now - t - p) > 0.05 * p:
                    self.off.append((t, b.now - t))
                t = b.now
                n += 1
                if n == 8:
                    b.ui(self.out, 0)
            yield b.wait(7.5 * p)
            b.ui(self.out, 1)
