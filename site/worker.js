// Runs the chip and the two computers it talks to, and tells the page what happened.
'use strict';
importScripts('fermata.js', 'bench.js', 'peers.js');
const WHO = [{ line: ['uio0', 'uio1'] }, { line: ['uo0'] }];
let M, image, b, usb, eth, dbg, run = 0, st, ring;

function say(kind, data) { postMessage({ kind, now: b ? b.now : 0, ...data }); }

function start(safepoints) {
  run++;
  if (b) M._sim_free(b.s);
  b = new Bench(M, image);
  b.pulldown('uio0'); b.pulldown('uio1');
  ring = []; packets = []; told = 0;
  st = { safepoints, wanted: [false, false], state: ['running', 'running'], resumes: [0, 0], reports: 0, pings: 0, answers: 0, asked: [null, null] };
  usb = new UsbHost(b, (from, to, dir, bytes, err) => packets.push({ row: 0, from, to, dir, name: PIDNAME[bytes[0]] || '?', n: bytes.length, err,
    count: bytes.length === 11 ? bytes[1] | bytes[2] << 8 | bytes[3] << 16 : null }));
  eth = new EthernetPeer(b);
  dbg = new Debugger(b);
  b.spawn(boot());
}
let packets = [], told = 0;

function* boot() {
  yield* dbg.start();
  for (const h of [0, 1, 2, 3]) yield* dbg.resume(h);
  if (!st.safepoints) for (const h of [0, 1]) {   // MSAFE.BOUND = 0: a halt takes effect at once
    yield* dbg.halt(h); yield* dbg.csr(0x7c0, 0); yield* dbg.resume(h);
  }
  say('step', { text: 'The chip runs. The USB device asks to be noticed.' });
  while (!b.get('uio2')) yield b.edge('uio2');
  b._pull |= 2; b._uio();                         // the pull-up on D-
  say('step', { text: 'The computer resets the USB device and reads its descriptor (10 ms of the chip\'s time).' });
  yield* usb.reset();
  const d = yield* usb.control(0, [0x80, 6, 0, 1, 0, 0, 18, 0]);
  yield* usb.control(0, [0, 5, 1, 0, 0, 0, 0, 0]);
  yield* usb.control(1, [0, 9, 1, 0, 0, 0, 0, 0]);
  const hex = (lo, hi) => (hi << 8 | lo).toString(16).padStart(4, '0');
  say('ready', { text: 'The USB device is configured: ' + hex(d[8], d[9]) + ':' + hex(d[10], d[11]) + '.' });
  b.spawn(polls()); b.spawn(pings()); b.spawn(debug());
}

function* polls() {                               // a report every millisecond
  for (let t = b.now, last = -1; ; t += 60000) {
    yield b.at(t);
    const r = yield* usb.in_(1, 1);
    if (r && r.data && r.name !== 'NAK') {
      const n = r.data[0] | r.data[1] << 8 | r.data[2] << 16;
      if (n !== last) st.reports++;
      last = n;
      st.resumes[0] = 0;
    } else if (st.state[0] === 'running') st.resumes[0]++;   // asked in vain since it runs again
  }
}

function* pings() {                               // and a ping
  for (let t = b.now + 27000, seq = 1; ; t += 60000, seq++) {
    yield b.at(t);
    const f = echoRequest(seq & 0xffff), t0 = b.now;
    st.pings++;
    yield* eth.send(f);
    packets.push({ row: 1, from: t0, to: b.now, dir: 'host', name: 'ping', seq });
    const r = yield* eth.receive(24000);
    if (r) {
      packets.push({ row: 1, from: r.from, to: r.to, dir: 'chip', name: 'reply', seq, err: r.ok ? null : 'broke off after ' + r.frame.length + ' of ' + r.want + ' bytes' });
      if (r.ok) { st.answers++; st.resumes[1] = 0; }
    } else if (st.state[1] === 'running') st.resumes[1]++;
  }
}

function* midPacket(h) {                          // the worst moment: the chip is sending, and a packet is half out
  if (h === 0) for (;;) {
    while (!(b._oe & 1) && !b.get('uio0') || b._oe & 1) yield b.edge(['uio0', 'uio1'], 200);
    yield b.wait(1500);
    if (!(b._oe & 1)) return;
  }
  for (;;) {
    while (!b.get('uo0')) yield b.edge('uo0');
    yield b.wait(1300);
    const t = b.now;
    yield b.edge('uo0', 12);
    if (b.now < t + 12) return;                   // still edges: a frame, not a link pulse
  }
}

function* debug() {
  for (;;) {
    for (const h of [0, 1]) {
      if (st.wanted[h] && st.state[h] === 'running') {
        st.state[h] = 'asked';
        const t = Math.random() * 60;
        let asked = false;                        // a program that answers nothing has no packet to interrupt
        const seek = b.spawn((function* () { yield* midPacket(h); asked = true; })()), end = b.now + 150000;
        while (!asked && b.now < end) yield b.wait(60);
        if (!asked) { b.tasks.splice(b.tasks.indexOf(seek), 1); seek.done = true; }
        yield b.wait(1 + t);
        const mark = b.now;
        const see = b.spawn((function* () {
          while (!b.get('req' + h)) yield b.edge('req' + h);
          const req = b.now;
          while (!b.get('halted' + h)) yield b.edge('halted' + h);
          const at = b.now;
          st.state[h] = 'paused';
          say('paused', { h, req, at, safepoints: st.safepoints, mid: asked });
          yield b.at(at + 60 * 45);
          say('closeup', { h, req, at, safepoints: st.safepoints, mid: asked, edges: cut(req - 60 * 60, at + 60 * 45), packets: packets.slice(-60) });
        })());
        yield* dbg.halt(h);
        while (!see.done) yield b.wait(600);
      } else if (!st.wanted[h] && st.state[h] === 'paused') {
        yield* dbg.resume(h);
        st.state[h] = 'running'; st.resumes[h] = 0;
        say('resumed', { h });
      }
    }
    yield b.wait(600);
  }
}

function take() {                                 // the pads' changes since the last slice, kept for the close-up
  const n = Number(M._sim_log_len(b.s)), t = M._sim_log_t(b.s) >>> 3, v = M._sim_log_v(b.s) >>> 2;
  const T = new BigUint64Array(M.HEAPU8.buffer);
  for (let i = 0; i < n; i++) ring.push([Number(T[t + i]), M.HEAPU32[v + i] >>> 0]);
  M._sim_log_clear(b.s);
  const old = b.now - 60 * 6000;
  let k = 0;
  while (k < ring.length && ring[k][0] < old) k++;
  if (k > 4000) ring.splice(0, k);
}
function cut(from, to) {
  take();
  const keep = 0xff0003ff | 1 << 19;              // the two wires, the Ethernet input, requests and halts
  const out = [];
  let prev = null;
  for (const [t, v] of ring) {
    const x = (v & keep) >>> 0;
    if (t < from) { prev = [from, x]; continue; }
    if (t > to) break;
    if (prev && !out.length) out.push(prev);
    if (!out.length || out[out.length - 1][1] !== x) out.push([t, x]);
  }
  return out;
}

let paused = false, spent = 0, simmed = 0;
function loop(id) {
  if (id !== run) return;
  if (!paused) {
    const w = performance.now(), n = b.now;
    try { while (performance.now() - w < 24) b.run(b.now + 3000); }
    catch (e) { say('error', { text: String(e && e.message || e) }); return; }
    take();
    spent = 0.9 * spent + performance.now() - w; simmed = 0.9 * simmed + b.now - n;
    postMessage({ kind: 'slice', now: b.now, packets: packets.slice(told), st: { ...st }, speed: simmed / spent * 1000 });
    packets = packets.slice(-60);
    told = packets.length;
  }
  setTimeout(loop, paused ? 100 : 6, id);
}

onmessage = e => {
  const m = e.data;
  if (m.do === 'start') { start(m.safepoints); loop(run); }
  else if (m.do === 'pause') st.wanted[m.h] = true;
  else if (m.do === 'resume') st.wanted[m.h] = false;
  else if (m.do === 'sleep') paused = m.on;
};
Promise.all([Fermata({ locateFile: f => f }), fetch('act1.json').then(r => r.json())])
  .then(([m, i]) => { M = m; image = i; postMessage({ kind: 'loaded' }); })
  .catch(e => postMessage({ kind: 'error', text: String(e) }));
