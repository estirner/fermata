// The other ends of act 1's wires: a low-speed USB host and a computer on the Ethernet.
'use strict';
const PID = { OUT: 0xe1, IN: 0x69, SETUP: 0x2d, DATA0: 0xc3, DATA1: 0x4b, ACK: 0xd2, NAK: 0x5a, STALL: 0x1e };
const PIDNAME = Object.fromEntries(Object.entries(PID).map(([k, v]) => [v, k]));

function crc5(v) { let c = 31; for (let i = 0; i < 11; i++) c = (c ^ v >> i) & 1 ? c >> 1 ^ 0x14 : c >> 1; return c ^ 31; }
function crc16(d) { let c = 0xffff; for (const x of d) { c ^= x; for (let i = 0; i < 8; i++) c = c & 1 ? c >> 1 ^ 0xa001 : c >> 1; } return c ^ 0xffff; }
function token(name, addr, ep) { let v = addr | ep << 7; v |= crc5(v) << 11; return [PID[name], v & 255, v >> 8]; }
function dataPacket(name, d) { const c = crc16(d); return [PID[name], ...d, c & 255, c >> 8]; }

class UsbHost {
  // D+ uio[0], D- uio[1]; 40 clocks a bit. Every packet is reported to onpacket(from, to, dir, bytes, error)
  constructor(b, onpacket) { this.b = b; this.onpacket = onpacket; }
  _line(dp, dm) { this.b.drive('uio0', dp); this.b.drive('uio1', dm); }
  _release() { this.b.release('uio0'); this.b.release('uio1'); }
  *reset() { this._line(0, 0); yield this.b.wait(600000); this._line(0, 1); yield this.b.wait(40); this._release(); yield this.b.wait(800); }
  *send(pkt) {
    const b = this.b, t0 = b.now;
    this._line(0, 1);
    yield b.wait(40);
    let ones = 0, dp = 0;
    const bit = function* (v) { if (!v) dp ^= 1; this._line(dp, 1 - dp); yield b.wait(40); }.bind(this);
    for (const x of [0x80, ...pkt]) for (let i = 0; i < 8; i++) {
      const v = x >> i & 1;
      yield* bit(v);
      ones = v ? ones + 1 : 0;
      if (ones === 6) { yield* bit(0); ones = 0; }
    }
    this._line(0, 0); yield b.wait(80);
    this._line(0, 1); yield b.wait(40);
    this._release();
    this.onpacket(t0, b.now, 'host', pkt, null);
  }
  *receive() {                                    // the device's packet: its bytes, or null
    const b = this.b, limit = b.now + 18 * 40;
    while (!b.get('uio0')) { yield b.edge('uio0', limit - b.now); if (b.now >= limit) return null; }
    const t0 = b.now, bits = [];
    let prev = 0, ones = 0, err = null;
    yield b.wait(20);
    for (let n = 0; n < 130; n++) {
      const p = b.get('uio0'), m = b.get('uio1');
      if (!p && !m) break;
      const v = +(p === prev);
      prev = p;
      if (ones === 6) { if (v) { err = 'the bits stop making sense'; break; } ones = 0; }
      else { bits.push(v); ones = v ? ones + 1 : 0; }
      yield b.wait(40);
    }
    yield b.wait(80);
    const d = [];
    for (let i = 0; i + 8 <= bits.length; i += 8) d.push(bits.slice(i, i + 8).reduce((a, x, k) => a | x << k, 0));
    if (!err && bits.length % 8) err = 'cut off after ' + bits.length + ' bits';
    d.shift();                                    // SYNC
    if (!err && d.length > 1) { const c = crc16(d.slice(1, -2)); if ((c & 255) !== d[d.length - 2] || c >> 8 !== d[d.length - 1]) err = 'wrong CRC'; }
    this.onpacket(t0, b.now, 'chip', d, err);
    return err ? { err, bytes: d } : { name: PIDNAME[d[0]], data: d.slice(1, -2) };
  }
  *in_(addr, ep) {
    for (let fails = 0; fails < 3;) {
      yield* this.send(token('IN', addr, ep));
      const r = yield* this.receive();
      if (r && r.name === 'NAK') return r;
      if (r && !r.err) { yield this.b.wait(80); yield* this.send([PID.ACK]); return r; }
      fails++;
      yield this.b.wait(120);
    }
    return null;
  }
  *inWait(addr) { for (let i = 0; i < 400; i++) { const r = yield* this.in_(addr, 0); if (!r || r.name !== 'NAK') return r; yield this.b.wait(2560); } return null; }
  *control(addr, s) {                             // device-to-host, or no data stage
    for (let i = 0; i < 3; i++) {
      yield* this.send(token('SETUP', addr, 0)); yield this.b.wait(80);
      yield* this.send(dataPacket('DATA0', s));
      const r = yield* this.receive();
      if (r && r.name === 'ACK') break;
      yield this.b.wait(80);
    }
    yield this.b.wait(80);
    const want = s[6] | s[7] << 8;
    let d = [];
    if (s[0] & 0x80) {
      while (d.length < want) {
        const r = yield* this.inWait(addr);
        if (!r || r.name === 'STALL') return null;
        d = d.concat(r.data); yield this.b.wait(80);
        if (r.data.length < 8) break;
      }
      yield* this.send(token('OUT', addr, 0)); yield this.b.wait(80);
      yield* this.send(dataPacket('DATA1', []));
      yield* this.receive();
    } else if (!(yield* this.inWait(addr))) return null;
    yield this.b.wait(80);
    return d;
  }
}

function crc32(d) { let c = -1; for (const x of d) { c ^= x; for (let i = 0; i < 8; i++) c = c & 1 ? c >>> 1 ^ 0xedb88320 : c >>> 1; } return ~c >>> 0; }
function sum16(d) { let s = 0; for (let i = 0; i < d.length; i += 2) s += d[i] << 8 | (d[i + 1] || 0); while (s >> 16) s = (s & 0xffff) + (s >> 16); return ~s & 0xffff; }
const CHIP_MAC = [2, 0, 0, 0, 0, 1], PC_MAC = [2, 0, 0, 0, 0, 0xfe], CHIP_IP = [10, 77, 0, 2], PC_IP = [10, 77, 0, 1];
function echoRequest(seq) {
  const text = [...'Fermata, ping ' + String(seq).padStart(5, '0')].map(c => c.charCodeAt(0));
  const icmp = [8, 0, 0, 0, 0x70, 0x65, seq >> 8 & 255, seq & 255, ...text];
  let c = sum16(icmp); icmp[2] = c >> 8; icmp[3] = c & 255;
  const n = 20 + icmp.length, ip = [0x45, 0, n >> 8, n & 255, 0x12, 0x34, 0x40, 0, 64, 1, 0, 0, ...PC_IP, ...CHIP_IP];
  c = sum16(ip); ip[10] = c >> 8; ip[11] = c & 255;
  const f = [...CHIP_MAC, ...PC_MAC, 8, 0, ...ip, ...icmp];
  while (f.length < 60) f.push(0);
  return f;
}

class EthernetPeer {
  // To the chip on ui[3], from it on uo[0]; Manchester, 3 clocks a half bit
  constructor(b) { this.b = b; }
  *send(frame) {
    const b = this.b, c = crc32(frame), d = [...Array(7).fill(0x55), 0xd5, ...frame, c & 255, c >>> 8 & 255, c >>> 16 & 255, c >>> 24];
    let t = b.now;
    for (const x of d) for (let i = 0; i < 8; i++) {
      const v = x >> i & 1;
      b.ui('ui3', 1 - v); yield b.at(t += 3);
      b.ui('ui3', v); yield b.at(t += 3);
    }
    yield b.at(t += 18);
    b.ui('ui3', 0);
  }
  *receive(limit) {                               // a frame from the chip whose FCS is right, or null
    const b = this.b, end = b.now + limit;
    while (b.now < end) {
      while (!b.get('uo0')) { yield b.edge('uo0', end - b.now); if (b.now >= end) return null; }
      const t0 = b.now;                           // the middle of the preamble's first 1
      let last = t0, bits = [], k = 0, lvl = 1;
      for (;;) {                                  // the level a quarter bit after each bit's middle
        yield b.edge('uo0', 24);
        const t = b.now;
        while (t0 + 6 * k + 1.5 < t && t0 + 6 * k + 1.5 < last + 20) { bits.push(lvl); k++; }
        if (b.get('uo0') === lvl) break;
        lvl = b.get('uo0'); last = t;
      }
      if (bits.length < 30) continue;             // a link pulse
      let i = 8;
      while (i < bits.length && !(bits[i] && bits[i - 1])) i++;
      bits = bits.slice(i + 1);
      const d = [];
      for (let j = 0; j + 8 <= bits.length; j += 8) d.push(bits.slice(j, j + 8).reduce((a, x, n) => a | x << n, 0));
      const n = Math.max(60, d[12] === 8 && d[13] === 0 ? 14 + (d[16] << 8 | d[17]) : 0) + 4;   // with its FCS
      const f = d.slice(0, n), c = crc32(f.slice(0, n - 4)) >>> 0;
      const ok = f.length === n && c === ((f[n - 4] | f[n - 3] << 8 | f[n - 2] << 16 | f[n - 1] << 24) >>> 0);
      return { from: t0, to: last, frame: f, want: n, ok };
    }
    return null;
  }
}
if (typeof module !== 'undefined') module.exports = { UsbHost, EthernetPeer, echoRequest, PID, PIDNAME, token };
