// node site/film/capture.js: the film's scenes, from the chip's own Verilog. Writes scenes.json: every packet with its
// times, and the pads around the pause. The Ethernet program is halted in the middle of a frame, at once (scene 0) and
// at its safepoint (scene 1); then the USB program in the middle of a packet, at its safepoint (scene 2).
const fs = require('fs'), path = require('path'), site = path.join(__dirname, '..');
const { Bench, Debugger } = require('../bench.js'), { UsbHost, EthernetPeer, echoRequest, PIDNAME } = require('../peers.js');
const image = JSON.parse(fs.readFileSync(path.join(site, 'act1.json')));
const HOLD = 2.6, AFTER = 3.6, US = 60, MS = 60000;

function scene(M, who, safe) {
  const b = new Bench(M, image);
  b.pulldown('uio0'); b.pulldown('uio1');
  let packets = [], u, e, dbg = new Debugger(b), mark = {}, done = false;
  u = new UsbHost(b, (from, to, dir, bytes, err) => packets.push({ row: 0, from, to, dir, name: PIDNAME[bytes[0]] || '?', n: bytes.length, err,
    count: bytes.length === 11 ? bytes[1] | bytes[2] << 8 | bytes[3] << 16 : null }));
  e = new EthernetPeer(b);
  b.spawn((function* () {
    yield* dbg.start();
    for (const h of [0, 1, 2, 3]) yield* dbg.resume(h);
    if (!safe) { yield* dbg.halt(who); yield* dbg.csr(0x7c0, 0); yield* dbg.resume(who); }
    while (!b.get('uio2')) yield b.edge('uio2');
    b._pull |= 2; b._uio();
    yield* u.reset();
    yield* u.control(0, [0x80, 6, 0, 1, 0, 0, 18, 0]);
    yield* u.control(0, [0, 5, 1, 0, 0, 0, 0, 0]);
    yield* u.control(1, [0, 9, 1, 0, 0, 0, 0, 0]);
    b.spawn((function* () { for (let t = b.now; ; t += MS) { yield b.at(t); yield* u.in_(1, 1); } })());
    b.spawn((function* () {
      for (let t = b.now + 27000, seq = 1; ; t += MS, seq++) {
        yield b.at(t);
        const t0 = b.now;
        yield* e.send(echoRequest(seq));
        packets.push({ row: 1, from: t0, to: b.now, dir: 'host', name: 'ping', seq });
        const r = yield* e.receive(24000);
        if (r) packets.push({ row: 1, from: r.from, to: r.to, dir: 'chip', name: 'reply', seq, err: r.ok ? null : 'broke off after ' + r.frame.length + ' of ' + r.want + ' bytes' });
      }
    })());
    yield b.wait(7 * MS + 30000);
    for (;;) {                                               // the chip is sending: half of its packet is out
      if (who === 1) {
        while (!b.get('uo0')) yield b.edge('uo0');
        yield b.wait(1300);
        const t = b.now;
        yield b.edge('uo0', 12);
        if (b.now < t + 12) break;                           // still edges: a frame, not a link pulse
        continue;
      }
      while (!(b._oe & 1) && !b.get('uio0') || b._oe & 1) yield b.edge(['uio0', 'uio1'], 200);
      yield b.wait(1700);
      if (!(b._oe & 1)) break;
    }
    const w = b.spawn((function* () {
      while (!b.get('req' + who)) yield b.edge('req' + who);
      mark.req = b.now;
      while (!b.get('halted' + who)) yield b.edge('halted' + who);
      mark.halted = b.now;
    })());
    yield* dbg.halt(who);
    yield b.at(mark.halted + HOLD * MS);
    yield* dbg.resume(who);
    mark.resumed = b.now;
    yield b.wait(AFTER * MS);
    done = true;
  })());
  while (!done) b.run(b.now + 30000);
  const n = Number(M._sim_log_len(b.s)), t = M._sim_log_t(b.s) >>> 3, v = M._sim_log_v(b.s) >>> 2, T = new BigUint64Array(M.HEAPU8.buffer), edges = [];
  let prev = null;
  for (let i = 0; i < n; i++) {
    const c = Number(T[t + i]), x = (M.HEAPU32[v + i] >>> (who ? 0 : 8)) & 3;
    if (c < mark.req - 260 * US || c > mark.req + 260 * US) continue;
    if (x !== prev) edges.push([c - mark.req, x]);
    prev = x;
  }
  const from = mark.req - 7 * MS, z = c => Math.round(c - mark.req);
  return { who, safe, halted: z(mark.halted), resumed: z(mark.resumed), edges,
    packets: packets.filter(p => p.to > from).map(p => ({ ...p, from: z(p.from), to: z(p.to) })) };
}
require('../fermata.js')({ wasmBinary: fs.readFileSync(path.join(site, 'fermata.wasm')) }).then(M => {
  const out = [scene(M, 1, false), scene(M, 1, true), scene(M, 0, true)];
  fs.writeFileSync(path.join(__dirname, 'scenes.json'), JSON.stringify(out));
  for (const s of out) {
    console.log('hart', s.who, 'safe', s.safe, 'halt after', s.halted / 60, 'us; resumed at', s.resumed / 60000, 'ms;', s.edges.length, 'edges');
    console.log(s.packets.filter(p => p.row === 0).map(p => p.name + (p.count ?? '') + (p.err ? '!' : '') + '@' + (p.from / 60000).toFixed(2)).join(' '));
    console.log(s.packets.filter(p => p.row === 1).map(p => p.name + p.seq + (p.err ? '!' : '') + '@' + (p.from / 60000).toFixed(2)).join(' '));
  }
});
