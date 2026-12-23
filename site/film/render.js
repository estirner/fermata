// node site/film/render.js [seconds ...]: site/film.mp4 and site/film.jpg from film.html, frame by frame in headless Chromium.
// With times, only those frames, as /tmp/film_<seconds>.png. Needs chromium and ffmpeg.
const { spawn, execFileSync } = require('child_process'), fs = require('fs'), path = require('path'), os = require('os');
const here = __dirname, root = path.join(here, '../..'), FPS = 30, WORKERS = 5;
const names = { rc_encode: 'Remote control', sdcard_sd: 'SD card', pca9571: 'PCA9571 expander', am230x: 'Humidity sensor', stepper_motor: 'Stepper motor',
  rgb_led_spi: 'LED string', tca6408a: 'TCA6408A expander', swim: 'STM8 debug port', dsi: 'DSI lighting', seven_segment: '7-segment display',
  graycode: 'Rotary encoder', eeprom93xx: 'Microwire EEPROM', enc28j60: 'Ethernet controller', eeprom24xx: 'I2C EEPROM', t55xx: 'RFID writer',
  tlc5620: 'D/A converter', z80: 'Z80 processor bus', hdcp: 'HDCP messages', mrf24j40: '802.15.4 radio', ds1307: 'Real-time clock',
  mlx90614: 'IR thermometer', iec: 'Commodore bus', mdio: 'MDIO for PHYs', ook: 'On-off keying' };
const drawn = JSON.parse(fs.readFileSync(path.join(root, 'flex/draw.json'))), trial = drawn.order.slice(0, drawn.trial);
for (const n of trial) {
  const r = JSON.parse(fs.readFileSync(path.join(root, 'flex/results', n + '.json')));
  if (!(r.speaks.ok && r.pauses.ok && r.wrong.ok)) throw new Error(n + ' does not pass: the film says all 24 do');
}
const data = { scenes: JSON.parse(fs.readFileSync(path.join(here, 'scenes.json'))), linux: JSON.parse(fs.readFileSync(path.join(here, 'linux.json'))), trial: trial.map(n => names[n]) };
fs.writeFileSync(path.join(here, 'data.js'), 'const D = ' + JSON.stringify(data) + ';\n');

const sleep = ms => new Promise(r => setTimeout(r, ms));
async function browser(k) {
  const port = 9600 + (process.pid + k) % 300, dir = fs.mkdtempSync(path.join(os.tmpdir(), 'film-'));
  const c = spawn('chromium', ['--headless=new', '--no-first-run', '--disable-gpu', '--allow-file-access-from-files', `--remote-debugging-port=${port}`, `--user-data-dir=${dir}`, 'about:blank'], { stdio: 'ignore' });
  let page;
  for (let i = 0; !page && i < 80; i++) { try { page = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find(x => x.type === 'page'); } catch (e) {} await sleep(150); }
  const ws = new WebSocket(page.webSocketDebuggerUrl), wait = {};
  await new Promise(r => ws.onopen = r);
  let id = 0;
  ws.onmessage = m => { const d = JSON.parse(m.data); if (wait[d.id]) { wait[d.id](d); delete wait[d.id]; } };
  const send = (method, params = {}) => new Promise(r => { wait[++id] = r; ws.send(JSON.stringify({ id, method, params })); });
  await send('Page.enable');
  await send('Page.navigate', { url: 'file://' + path.join(here, 'film.html') });
  await sleep(700);
  const js = async x => { const r = await send('Runtime.evaluate', { expression: x, awaitPromise: true, returnByValue: true }); if (r.result.exceptionDetails) throw new Error(JSON.stringify(r.result.exceptionDetails).slice(0, 600)); return r.result.result.value; };
  await js('ready.then(() => 1)');
  return { js, png: async t => Buffer.from((await js(`draw(${t}), C.toDataURL('image/png').slice(22)`)), 'base64'), close: () => { ws.close(); c.kill(); setTimeout(() => fs.rmSync(dir, { recursive: true, force: true }), 300); } };
}
(async () => {
  const times = process.argv.slice(2).map(Number);
  if (times.length) {
    const b = await browser(0);
    for (const t of times) fs.writeFileSync(`/tmp/film_${t}.png`, await b.png(t));
    b.close(); return;
  }
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'frames-')), bs = await Promise.all([...Array(WORKERS).keys()].map(browser));
  const n = Math.round(await bs[0].js('LENGTH') * FPS);
  let next = 0;
  await Promise.all(bs.map(async b => { while (next < n) { const i = next++; fs.writeFileSync(path.join(dir, String(i).padStart(5, '0') + '.png'), await b.png(i / FPS)); } }));
  fs.writeFileSync(path.join(dir, 'poster.png'), await bs[0].png(27.2));
  bs.forEach(b => b.close());
  execFileSync('ffmpeg', ['-y', '-loglevel', 'error', '-framerate', FPS, '-i', path.join(dir, '%05d.png'), '-c:v', 'libx264', '-preset', 'slow', '-crf', '20', '-pix_fmt', 'yuv420p', '-threads', '4', '-movflags', '+faststart', path.join(here, '../film.mp4')]);
  execFileSync('ffmpeg', ['-y', '-loglevel', 'error', '-i', path.join(dir, 'poster.png'), '-q:v', '3', path.join(root, 'site/film.jpg')]);
  fs.rmSync(dir, { recursive: true, force: true });
  console.log(n, 'frames,', (fs.statSync(path.join(here, '../film.mp4')).size / 1e6).toFixed(1), 'MB');
})();
