// node site/try.js: act 1's image in the browser's engine, judged without a browser
const fs = require('fs'), path = require('path');
const { Bench, Debugger } = require('./bench.js'), { UsbHost, EthernetPeer, echoRequest } = require('./peers.js');
const hex = f => fs.readFileSync(path.join(__dirname, '../fw/act1', f), 'utf8').trim().split(/\s+/).map(x => parseInt(x, 16));
require('./fermata.js')({ wasmBinary: fs.readFileSync(path.join(__dirname, 'fermata.wasm')) }).then(M => {
  const b = new Bench(M, { even: hex('imem_even.hex'), odd: hex('imem_odd.hex'), dmem: hex('dmem.hex') });
  b.pulldown('uio0'); b.pulldown('uio1');
  const log = [], u = new UsbHost(b, (a, z, d, p, e) => log.push([a, d, p, e])), e = new EthernetPeer(b), dbg = new Debugger(b);
  const st = {};
  b.spawn((function* () {
    yield* dbg.start();
    for (const h of [0, 1, 2, 3]) yield* dbg.resume(h);
    while (!b.get('uio2')) yield b.edge('uio2');
    b._pull |= 2; b._uio();
    yield* u.reset();
    st.dev = yield* u.control(0, [0x80, 6, 0, 1, 0, 0, 18, 0]);
    yield* u.control(0, [0, 5, 1, 0, 0, 0, 0, 0]);
    yield* u.control(1, [0, 9, 1, 0, 0, 0, 0, 0]);
    st.t = b.now / 60000;
    const off = process.argv[2] === 'off', who = +process.argv[3];
    if (off) for (const h of [0, 1]) { yield* dbg.halt(h); st['msafe' + h] = (yield* dbg.csr(0x7c0)).toString(16); yield* dbg.csr(0x7c0, 0); yield* dbg.resume(h); }
    st.usb = []; st.eth = [];
    const usb = function* () { for (let i = 0; i < 16; i++) { const r = yield* u.in_(1, 1); st.usb.push(r ? r.name === 'NAK' ? 'nak' : r.data[0] : 'lost'); yield b.wait(20000); } };
    const eth = function* () { for (let i = 0; i < 16; i++) { b.spawn(e.send(echoRequest(i))); const r = yield* e.receive(60 * 250); st.eth.push(r ? r.ok ? r.frame[41] : 'damaged ' + r.frame.length + '/' + r.want : 'none'); yield b.wait(9000); } };
    b.spawn(usb()); b.spawn(eth());
    yield b.wait(60000);
    if (who === 0) { while (!b.get('uio0')) yield b.edge('uio0'); yield b.wait(200); while (b.get('uio0') || b.get('uio1')) yield b.edge(['uio0', 'uio1']); yield b.wait(600); }
    else { while (!b.get('uo0')) yield b.edge('uo0'); yield b.wait(1200); }
    const t = b.now; st.halt = {};
    const w = b.spawn((function* () { while (!b.get('halted' + who)) yield b.edge(['halted' + who, 'req' + who]); st.halt.at = (b.now - t) / 60; })());
    yield* dbg.halt(who);
    yield b.wait(60000);
    yield* dbg.resume(who);
  })());
  const t0 = Date.now();
  b.run(60000 * 24);
  console.log(JSON.stringify(st), (Date.now() - t0) + ' ms');
});
