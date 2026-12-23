// The bench of flex/bench.py in JavaScript: the chip (WebAssembly made from its RTL), peers written as
// generators, and a debugger on the chip's own JTAG pins. One clock is 1/60 microsecond.
'use strict';
const BIT = {};
for (let i = 0; i < 8; i++) { BIT['uo' + i] = i; BIT['uio' + i] = 8 + i; BIT['ui' + i] = 16 + i; }
for (let i = 0; i < 4; i++) { BIT['req' + i] = 24 + i; BIT['halted' + i] = 28 + i; }

class Bench {
  constructor(M, image) {
    this.M = M;
    this.s = M._sim_new();
    ['even', 'odd', 'dmem'].forEach((k, which) => image[k].forEach((v, w) => M._sim_mem(this.s, which, w, v)));
    this.now = Number(M._sim_cycle(this.s));
    this.pads = M._sim_pads(this.s) >>> 0;
    this._ui = 0; this._oe = 0; this._val = 0; this._pull = 0xff;
    this.tasks = [];
    this.onpads = null;                           // called with (clock, pads) after every change of a watched pad
    this.watch = 0;                               // pads the page itself draws
  }
  edge(pins, t) {
    let m = 0;
    for (const p of [].concat(pins)) m |= 1 << BIT[p];
    return [t === undefined ? null : this.now + Math.round(t), m, false];
  }
  wait(clocks) { return [this.now + Math.max(1, Math.round(clocks)), 0, false]; }
  at(t) { return [Math.max(this.now + 1, Math.round(t)), 0, false]; }
  get(pin) { return this.pads >>> BIT[pin] & 1; }
  ui(pin, v) { const k = +pin.slice(2); this._ui = this._ui & ~(1 << k) | (v & 1) << k; this.M._sim_ui(this.s, this._ui); }
  _uio() { this.M._sim_uio(this.s, this._oe, this._val, this._pull); }
  drive(pin, v) { const k = +pin.slice(3); this._oe |= 1 << k; this._val = this._val & ~(1 << k) | (v & 1) << k; this._uio(); }
  release(pin) { this._oe &= ~(1 << +pin.slice(3)); this._uio(); }
  pulldown(pin) { this._pull &= ~(1 << +pin.slice(3)); this._uio(); }
  spawn(gen) { const t = { g: gen, until: this.now, mask: 0, jtag: false, done: false }; this.tasks.push(t); return t; }
  _resume(t) {
    const r = t.g.next();
    if (r.done) { t.done = true; this.tasks.splice(this.tasks.indexOf(t), 1); return; }
    [t.until, t.mask, t.jtag] = r.value;
  }
  run(until) {
    while (this.now < until) {
      const ripe = this.tasks.filter(t => t.until !== null && t.until <= this.now);
      for (const t of ripe) if (!t.done) this._resume(t);
      if (ripe.length) continue;
      let stop = until, mask = this.watch, jt = false;
      for (const t of this.tasks) { if (t.until !== null && t.until < stop) stop = t.until; mask |= t.mask; jt = jt || t.jtag; }
      const before = this.pads;
      this.now = Number(this.M._sim_run(this.s, BigInt(stop), mask, jt ? 1 : 0));
      this.pads = this.M._sim_pads(this.s) >>> 0;
      const ch = (before ^ this.pads) >>> 0, done = jt && !this.M._sim_jtag_busy(this.s);
      if (this.onpads && ch & this.watch) this.onpads(this.now, this.pads, ch);
      for (const t of this.tasks.slice()) if (!t.done && (t.mask & ch || t.jtag && done)) this._resume(t);
    }
  }
}

// The RISC-V debug module over JTAG (debug specification 0.13.2)
class Debugger {
  constructor(b) { this.b = b; this.buf = b.M._malloc(4096); }
  *_run(bits) {
    const b = this.b, q = [];
    for (const [tms, tdi, sample] of bits) {
      const v = tms << 1 | tdi;
      q.push(v); if (sample) q.push(0x80);
      q.push(4 | v, v);
    }
    b.M.HEAPU8.set(q, this.buf);
    b.M._sim_jtag(b.s, this.buf, q.length);
    while (b.M._sim_jtag_busy(b.s)) yield [null, 0, true];
    const n = b.M._sim_jtag_take(b.s, this.buf, 4096);
    let v = 0n;
    for (let i = 0; i < n; i++) v |= BigInt(b.M.HEAPU8[this.buf + i]) << BigInt(i);
    return v;
  }
  *_scan(value, n, ir) {
    value = BigInt(value);
    const q = Array(ir ? 2 : 1).fill([1, 0, 0]).concat([[0, 0, 0], [0, 0, 0]]);
    for (let i = 0; i < n; i++) q.push([+(i === n - 1), Number(value >> BigInt(i) & 1n), 1]);
    q.push([1, 0, 0]);
    for (let i = 0; i < 6; i++) q.push([0, 0, 0]);
    return yield* this._run(q);
  }
  *start() {
    yield* this._run(Array(6).fill([1, 0, 0]).concat([[0, 0, 0]]));
    yield* this._scan(0x10, 5, true); yield* this._scan(1 << 16, 32);
    yield* this._scan(0x11, 5, true); yield* this.write(0x10, 1);
  }
  *write(a, v) { yield* this._scan(BigInt(a) << 34n | BigInt(v >>> 0) << 2n | 2n, 41); }
  *read(a) {
    yield* this._scan(BigInt(a) << 34n | 1n, 41);
    return Number((yield* this._scan(0n, 41)) >> 2n & 0xffffffffn);
  }
  *halt(h, limit = 80 * 60000) {
    yield* this.write(0x10, 1 | h << 16 | 1 << 31);
    const t0 = this.b.now;
    while (!((yield* this.read(0x11)) >>> 9 & 1)) if (this.b.now - t0 > limit) throw new Error('hart ' + h + ' did not halt');
    yield* this.write(0x10, 1 | h << 16);
  }
  *resume(h) {
    yield* this.write(0x10, 1 | h << 16 | 1 << 30);
    for (let i = 0; i < 50 && !((yield* this.read(0x11)) >>> 17 & 1); i++);
    yield* this.write(0x10, 1 | h << 16);
  }
  *_command(c) {
    yield* this.write(0x17, c);
    const cs = yield* this.read(0x16);
    if (cs >>> 8 & 7) { yield* this.write(0x16, 7 << 8); throw new Error('abstract command failed'); }
  }
  *reg(n, v) {
    const c = 2 << 20 | 1 << 17 | 0x1000 | n;
    if (v === undefined) { yield* this._command(c); return yield* this.read(0x04); }
    yield* this.write(0x04, v); yield* this._command(c | 1 << 16);
  }
  *csr(n, v) {                                    // through the program buffer and s0, which it puts back
    const s0 = yield* this.reg(8);
    if (v !== undefined) yield* this.reg(8, v);
    yield* this.write(0x20, (v === undefined ? n << 20 | 2 << 12 | 8 << 7 : n << 20 | 8 << 15 | 1 << 12) | 0x73);
    yield* this.write(0x21, 0x00100073);
    yield* this._command(2 << 20 | 1 << 18 | 0x1008);
    const r = yield* this.reg(8);
    yield* this.reg(8, s0);
    return r;
  }
}
if (typeof module !== 'undefined') module.exports = { Bench, Debugger, BIT };
