// 화면 렌더러: 설치된 Chrome 을 화면 없이 띄워 프레임을 찍고 ffmpeg 로 바로 넘긴다 (npm 패키지 없음, 중간 파일 없음).
//   node render.mjs <작업폴더> <out.mp4> <ffmpeg> [workers]     전체 렌더
//   node render.mjs <작업폴더> --shots <폴더> 1.0,5.2,...        검수용 정지 화면
import { spawn } from 'node:child_process';
import { mkdtempSync, rmSync, writeFileSync, readFileSync, mkdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const [work, out, a3, a4] = process.argv.slice(2);
const here = dirname(fileURLToPath(import.meta.url));
const ep = JSON.parse(readFileSync(join(work, 'render.json'), 'utf8'));
const page = join(work, 'page.html');
const base = pathToFileURL(here + '/').href;
writeFileSync(page, `<!doctype html><meta charset="utf-8"><link rel="stylesheet" href="${base}style.css"><div id="stage"></div><script>window.EP=${JSON.stringify(ep).replace(/</g, '\\u003c')}</script><script src="${base}player.js"></script>`);

const prof = mkdtempSync(join(tmpdir(), 'aimoney-chrome-'));
const chrome = spawn(process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  ['--headless=new', '--remote-debugging-port=0', `--user-data-dir=${prof}`, '--allow-file-access-from-files', '--hide-scrollbars', '--mute-audio',
    '--no-first-run', '--no-default-browser-check', '--disable-extensions', '--disable-background-networking', '--force-color-profile=srgb', '--disable-renderer-backgrounding', '--disable-backgrounding-occluded-windows', 'about:blank'],
  { stdio: ['ignore', 'ignore', 'pipe'] });
const clean = () => { try { chrome.kill('SIGKILL'); } catch { } try { rmSync(prof, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }); } catch { } };
const die = e => { console.error('RENDER_ERROR', e?.stack || e); clean(); process.exit(1); };
process.on('unhandledRejection', die); process.on('uncaughtException', die);
process.on('SIGTERM', () => die('SIGTERM')); process.on('SIGINT', () => die('SIGINT'));

const wsUrl = await new Promise((ok, no) => { let b = ''; const to = setTimeout(() => no('Chrome 시작 시간 초과'), 40000); chrome.stderr.on('data', d => { b += d; const m = b.match(/ws:\/\/\S+/); if (m) { clearTimeout(to); ok(m[0]); } }); chrome.on('exit', c => no('Chrome 종료 ' + c)); });
const ws = new WebSocket(wsUrl); await new Promise((ok, no) => { ws.onopen = ok; ws.onerror = no; });
let id = 0; const wait = new Map();
ws.onmessage = m => { const d = JSON.parse(m.data); if (d.id && wait.has(d.id)) { const [ok, no, to] = wait.get(d.id); clearTimeout(to); wait.delete(d.id); d.error ? no(new Error(JSON.stringify(d.error))) : ok(d.result); } };
const send = (method, params = {}, sessionId) => new Promise((ok, no) => { const i = ++id; wait.set(i, [ok, no, setTimeout(() => no(new Error('시간 초과 ' + method)), 60000)]); ws.send(JSON.stringify({ id: i, method, params, sessionId })); });
const evalJs = async (s, expression) => { const r = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true }, s); if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text); return r.result.value; };

async function open() {
  const { targetId } = await send('Target.createTarget', { url: 'about:blank', width: ep.width, height: ep.height, newWindow: true });
  const { sessionId } = await send('Target.attachToTarget', { targetId, flatten: true });
  await send('Page.enable', {}, sessionId);
  await send('Emulation.setDeviceMetricsOverride', { width: ep.width, height: ep.height, deviceScaleFactor: 1, mobile: false }, sessionId);
  await send('Page.navigate', { url: pathToFileURL(page).href }, sessionId);
  for (let i = 0; i < 200; i++) { if (await evalJs(sessionId, 'location.href!=="about:blank"&&typeof window.seek==="function"').catch(() => false)) break; await new Promise(r => setTimeout(r, 50)); }
  const info = await evalJs(sessionId, 'window.ready');
  return { s: sessionId, info };
}
const shot = async (s, t, q = 93) => { await evalJs(s, `window.seek(${t})`); const r = await send('Page.captureScreenshot', { format: 'jpeg', quality: q, optimizeForSpeed: true }, s); return Buffer.from(r.data, 'base64'); };

if (out === '--shots') {
  mkdirSync(a3, { recursive: true }); const p = await open(); const bad = ep.scenes[0].type === 'thumb' ? [] : await evalJs(p.s, 'window.auditAll()'); console.log(JSON.stringify({ ...p.info, bad }));
  for (const [i, t] of a4.split(',').map(Number).entries()) writeFileSync(join(a3, `s${String(i).padStart(2, '0')}.jpg`), await shot(p.s, t));
  clean(); process.exit(0);
}
const N = Number(a4 || 3), total = Math.round(ep.duration * ep.fps), t0 = Date.now();
const ff = spawn(a3, ['-y', '-loglevel', 'error', '-f', 'image2pipe', '-c:v', 'mjpeg', '-framerate', String(ep.fps), '-i', '-', '-an', '-vf', 'scale=in_range=full:out_range=tv:out_color_matrix=bt709,format=yuv420p',
  '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '17', '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709', out], { stdio: ['pipe', 'inherit', 'inherit'] });
ff.stdin.on('error', die); const done = new Promise((ok, no) => ff.on('exit', c => c ? no('ffmpeg ' + c) : ok()));
const pages = await Promise.all(Array.from({ length: N }, open)); console.log(JSON.stringify(pages[0].info));
const buf = new Map(); let next = 0, take = 0, writing = false;
async function flush() { if (writing) return; writing = true; while (buf.has(next)) { const b = buf.get(next); buf.delete(next++); if (!ff.stdin.write(b)) await new Promise(r => ff.stdin.once('drain', r)); } writing = false; }
await Promise.all(pages.map(async p => { while (take < total) { const f = take++; const b = await shot(p.s, f / ep.fps); buf.set(f, b); await flush(); while (buf.size > 40 && !buf.has(next) === false) await new Promise(r => setTimeout(r, 5)); if (f % 300 === 0) console.log(`${f}/${total} ${((Date.now() - t0) / 1000).toFixed(0)}s`); } }));
while (next < total) { await flush(); await new Promise(r => setTimeout(r, 10)); }
ff.stdin.end(); await done; clean(); console.log(`DONE ${total} frames ${((Date.now() - t0) / 1000).toFixed(1)}s`); process.exit(0);
