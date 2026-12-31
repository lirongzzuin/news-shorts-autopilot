// 시간(초)을 주면 그 순간의 화면을 그린다: window.seek(t). CSS 애니메이션을 쓰지 않아 몇 번을 그려도 같은 그림이 나온다.
const E = window.EP, W = E.width, H = E.height;
// 어느 기종에서도 보이는 자리 (docs/SCREEN.md): 세로로 긴 휴대폰은 옆이, 롱폼을 꽉 채워 보면 위아래가 잘리고, 앱 버튼·제목이 오른쪽과 아래를 덮는다
const SAFE = W > H ? { l: 100, r: 100, t: 108, b: 108 } : { l: 110, r: 110, t: 200, b: 370 };
const $ = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; };
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c])).replace(/\n/g, '<br>');
const cl = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
const outC = x => 1 - Math.pow(1 - cl(x), 3), outE = x => (x = cl(x), x === 1 ? 1 : 1 - Math.pow(2, -10 * x));
const back = x => (x = cl(x), 1 + 2.4 * Math.pow(x - 1, 3) + 1.4 * Math.pow(x - 1, 2));
const inout = x => (x = cl(x), x < .5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2);

document.body.className = `t-${E.theme} ${W > H ? 'long' : 'short'}${E.scenes[0].type === 'thumb' ? ' thumb' : ''}`;
const stage = document.getElementById('stage'); stage.style.width = W + 'px'; stage.style.height = H + 'px';
const bg = $('img'); bg.id = 'bg'; const glow = $('div'); glow.id = 'glow'; const shade = $('div'); shade.id = 'shade';
const head = $('div'); head.id = 'head';
head.innerHTML = `<div id="chip">${esc(E.chip)}</div><div id="title">${E.title_lines.map((l, i) => `<div class="${i ? 'b' : ''}">${esc(l)}</div>`).join('')}</div>`;
const view = $('div'); view.id = 'view'; const cap = $('div'); cap.id = 'cap'; const src = $('div'); src.id = 'src'; const bar = $('div'); bar.id = 'bar'; const chap = $('div'); chap.id = 'chap';
stage.append(...(E.bgs?.length ? [bg] : []), shade, glow, head, view, cap, src, bar, chap);

function enter(el, t, at, kind = 'up', dur = .5) {
  const p = (t - at) / dur, o = cl(p * 2);
  el.style.opacity = o;
  const e = back(p), c = outC(p);
  el.style.transform = kind === 'pop' ? `scale(${.55 + .45 * e})` : kind === 'left' ? `translateX(${-90 * (1 - c)}px)`
    : kind === 'right' ? `translateX(${90 * (1 - c)}px)` : kind === 'none' ? '' : `translateY(${64 * (1 - e)}px)`;
}
// '약 1,234.5억 달러' 처럼 앞뒤 글자가 있는 숫자를 0부터 센다
function counter(txt) {
  const m = String(txt).match(/^(.*?)(\d[\d,]*(?:\.\d+)?)(.*)$/s); if (!m) return () => esc(txt);
  const v = parseFloat(m[2].replace(/,/g, '')), d = (m[2].split('.')[1] || '').length, comma = m[2].includes(',');
  return p => { let n = (v * outE(p)).toFixed(d); if (comma) n = Number(n).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d }); return esc(m[1]) + n + esc(m[3]); };
}
const fit = (el, max, w) => { let s = max; el.style.fontSize = s + 'px'; while (el.scrollWidth > w && s > 30) { s -= 4; el.style.fontSize = s + 'px'; } };
const beats = (n, dur, first = .15) => Array.from({ length: n }, (_, i) => first + i * Math.min(1.7, Math.max(.35, (dur * .72) / n)));
const dirCls = d => d === 'up' ? 'up' : d === 'down' ? 'down' : '';

// 쇼츠의 그림: 가로 사진을 세로로 확대하면 무엇인지 알 수 없어, 가운데 띠에 밝은 원본을 넣고 위아래는 같은 그림을 흐리게 채운다 (docs/GROWTH.md)
// low = 글자를 띠 아래쪽에 얹는 장면(그림이 주인공), mid = 글자판을 얹는 장면(판이 나올 때만 조금 어두워진다)
const LOW = ['hook', 'stat', 'quote', 'photo', 'outro'];
function band(s, pics, kind) {
  const low = LOW.includes(s.type), x = $('div', `bn ${low ? 'low' : 'mid'} ${kind || 'photo'}`), sets = pics.map(p => { const w = $('div', 'bp', `<img class="bl" src="${p.blur || p.image}"><div class="fr"><img src="${p.image}"></div>`); x.append(w); return w; });
  const dim = $('div', 'dm'); x.append(dim, $('div', 'sc'), $('div', 'hc', esc([...new Set(pics.map(p => p.credit).filter(Boolean))].join('  |  ')))); stage.insertBefore(x, head); x.style.visibility = 'hidden';
  return { x, up(t, dur) {
    const n = sets.length, k = Math.min(n - 1, Math.floor(t / dur * n));
    // 한 그림이 4초 넘게 멈춰 있지 않게: 그림마다 천천히 다가가고, 길면 같은 그림을 당겨 잡은 컷으로 한 번 더 끊는다 (처음 15초에 3분의 1이 나간다. docs/GROWTH.md)
    const seg = dur / n, takes = Math.max(1, Math.ceil(seg / 3.9)), per = seg / takes;
    sets.forEach((w, i) => { w.style.visibility = i === k ? 'inherit' : 'hidden'; const lt = Math.min(Math.max(t - seg * i, 0), seg - .001), j = Math.floor(lt / per), u = lt - j * per, im = w.querySelector('.fr img'), d = (s.id + i) % 2 ? -1 : 1, near = j % 2, face = kind === 'person';
      im.style.transformOrigin = near ? `${face ? 50 : d > 0 ? 34 : 66}% ${face ? 22 : 46}%` : `50% ${face ? 22 : 50}%`;
      im.style.transform = `scale(${(near ? (face ? 1.16 : 1.26) : 1.04) + .024 * Math.min(u, 6)})`; });
    dim.style.opacity = low ? 0 : cl((t - .25) / .5);
  } };
}
const make = {
  hook(s) {
    const r = $('div', 'scene'), b = $('div', 'big hero', esc(s.value)), l = $('div', 'lab', esc(s.label)); l.style.fontSize = '56px'; l.style.color = '#fff'; r.append(b, l);
    let x, B; if (s.image && W < H) { B = band(s, [{ image: s.image, blur: s.blur, credit: s.credit }, ...(s.back2 ? [{ image: s.back2, blur: s.back2blur, credit: s.back2credit }] : [])], s.kind); x = B.x; r.classList.add('onpic', s.kind); } else if (s.image) { x = $('div', 'hk ' + s.kind, `<img src="${s.image}"><div class="hs"></div>${s.credit ? `<div class="hc">${esc(s.credit)}</div>` : ''}`); r.classList.add('onpic', s.kind); stage.insertBefore(x, head); x.style.visibility = 'hidden'; }
    return { r, x, init() { const p = x && s.kind === 'person'; fit(b, x && W < H ? 210 : 300, (p && W > H ? 900 : view.clientWidth) * .95); }, up(t, dur) { if (B) B.up(t, dur); else if (x) x.firstChild.style.transform = `scale(${1.12 - .02 * Math.min(t, 5)})`; const z = x ? .05 : .5; b.style.transform = `scale(${1 + z - z * outE(t / .35) + .012 * Math.min(t, 4)})`; b.style.opacity = x ? 1 : cl(t * 8); if (!x) enter(l, t, .3); } };
  },
  // 말이 숫자에 닿는 순간(s.hit): 숫자가 한 번 눌렸다 돌아오고 설명이 그때 붙는다. 커지지 않으므로 옆이 잘리지 않는다 (docs/MOTION.md)
  stat(s) {
    const r = $('div', 'scene'), l = $('div', 'lab', esc(s.label)), b = $('div', 'big ' + dirCls(s.direction), esc(s.value)), d = $('div', 'sub', esc(s.note || '')); r.append(l, b, d); const c = counter(s.value);
    return { r, init() { fit(b, 240, view.clientWidth); }, up(t) { const h = s.hit; enter(l, t, .05); enter(b, t, .2, 'pop'); b.innerHTML = c((t - .2) / 1.1); enter(d, t, h || .9); const k = h ? Math.sin(Math.PI * cl((t - h) / .42)) : 0; if (k > 0) b.style.transform = `scale(${1 - .075 * k})`; b.style.filter = k > 0 ? `brightness(${1 + .45 * k})` : ''; } };
  },
  flow(s) {
    const r = $('div', 'scene'), f = $('div', 'flow'), els = [];
    if (s.label) r.append($('div', 'lab', esc(s.label)));
    s.items.forEach((x, i) => { if (i) { const a = $('div', 'ar', '▼'); f.append(a); els.push(a); } const c = $('div', 'card', `<div class="n">${i + 1}</div><div><div class="h">${esc(x.head)}</div>${x.text ? `<div class="d">${esc(x.text)}</div>` : ''}</div>`); f.append(c); els.push(c); });
    r.append(f);
    return { r, up(t, dur) { const at = s.at || beats(s.items.length, dur); els.forEach((e, i) => { const k = Math.ceil(i / 2); enter(e, t, at[k] - (i % 2 ? .18 : 0), i % 2 ? 'none' : 'left'); }); } };
  },
  versus(s) {
    const r = $('div', 'scene'), v = $('div', 'vs'); if (s.label) r.append($('div', 'lab', esc(s.label)));
    const cs = s.items.slice(0, 2).map((x, i) => $('div', 'card ' + 'lr'[i], `<div class="h">${esc(x.head)}</div><div class="v">${esc(x.value || '')}</div><div class="d">${esc(x.text || '')}</div>`));
    const w = $('div'); w.style.cssText = 'position:relative;width:100%'; const b = $('div', 'vsb', 'VS'); v.append(...cs); w.append(v, b); r.append(w);
    return { r, init() { cs.forEach(c => { const e = c.querySelector('.v'); e.style.whiteSpace = 'nowrap'; e.style.maxWidth = '100%'; fit(e, 78, c.clientWidth - 56); const h = c.querySelector('.h'); h.style.whiteSpace = 'nowrap'; fit(h, 56, c.clientWidth - (W > H ? 160 : 116)); if (parseInt(h.style.fontSize) < 38) { h.style.whiteSpace = ''; h.style.fontSize = '40px'; h.style.marginTop = '34px'; } }); b.style.top = '46px'; }, up(t) { const a = Math.max(.35, s.at?.[1] ?? 0); enter(cs[0], t, .05, 'left'); enter(cs[1], t, a, 'right'); enter(b, t, a + .25, 'pop'); } };
  },
  bars(s) {
    const r = $('div', 'scene'), box = $('div', 'bars'), mx = Math.max(...s.items.map(x => Math.abs(x.number)));
    if (s.label) r.append($('div', 'lab', esc(s.label)));
    const rows = s.items.map(x => { const e = $('div', 'row' + (x.muted ? ' m' : /^\s*[-−▼]/.test(x.value) ? ' dn' : ''), `<div class="top"><span>${esc(x.head)}</span><b>${esc(x.value)}</b></div><div class="tr"><div class="fl"></div></div>`); box.append(e); return [e, e.querySelector('.fl'), Math.abs(x.number) / mx, counter(x.value), e.querySelector('b')]; }); r.append(box);
    return { r, up(t, dur) { const at = s.at || beats(rows.length, Math.min(dur, 4)); rows.forEach(([e, f, p, c, b], i) => { enter(e, t, at[i]); const q = (t - at[i] - .15) / .9; f.style.width = Math.max(3, 100 * p * outE(q)) + '%'; b.innerHTML = c(q); }); } };
  },
  quote(s) {
    const r = $('div', 'scene'), b = $('div', 'quote'), els = [];
    if (s.image && W > H) { const i = $('img', 'ph'); i.src = s.image; b.append(i); els.push(i); }
    const q = $('div', 'q', esc(s.text)), w = $('div', 'w', esc(s.speaker) + (s.note ? `<br><span style="color:rgba(255,255,255,.65);font-size:30px">${esc(s.note)}</span>` : '')), c = $('div'); c.append(q, w); w.style.marginTop = '22px'; b.append(c); r.append(b);
    if (s.credit && W > H) { const k = $('div', 'sub', esc(s.credit)); k.style.fontSize = '21px'; r.append(k); }
    return { r, up(t) { els.forEach(e => enter(e, t, .05, 'pop')); enter(q, t, .35); enter(w, t, .7); } };
  },
  list(s) {
    const r = $('div', 'scene'), b = $('div', 'list'); if (s.label) r.append($('div', 'lab', esc(s.label)));
    const its = s.items.map((x, i) => { const e = $('div', 'card it', `<i>${i + 1}</i><div>${esc(x.head)}${x.text ? `<div class="sub" style="text-align:left;margin-top:6px">${esc(x.text)}</div>` : ''}</div>`); b.append(e); return e; }); r.append(b);
    return { r, up(t, dur) { const at = s.at || beats(its.length, dur); its.forEach((e, i) => enter(e, t, at[i], 'right')); } };
  },
  timeline(s) {
    const r = $('div', 'scene'), b = $('div', 'tl'), ln = $('div', 'line'); if (s.label) r.append($('div', 'lab', esc(s.label))); b.append(ln);
    const its = s.items.map(x => { const e = $('div', 'it', `<div class="dt">${esc(x.head)}</div><div class="tx">${esc(x.text)}</div>`); b.append(e); return e; }); r.append(b);
    return { r, up(t, dur) { const at = s.at || beats(its.length, dur); its.forEach((e, i) => enter(e, t, at[i], 'left')); ln.style.height = `calc(${100 * inout(t / (at[at.length - 1] + .6))}% - 40px)`; } };
  },
  photo(s) {
    if (W < H) { const r = $('div', 'scene'), tg = $('div', 'ptag', esc(s.label || '')); if (s.label) r.append(tg); return { r, up(t) { enter(tg, t, .15, 'left'); } }; }
    const r = $('div', 'scene'), p = $('div', 'pic', `<img src="${s.image}">${s.label ? `<div class="tag">${esc(s.label)}</div>` : ''}<div class="cr">${esc(s.credit || '')}</div>`); r.append(p); const im = p.querySelector('img'), tg = p.querySelector('.tag');
    return { r, up(t, dur) { enter(p, t, 0, 'pop', .45); im.style.transform = `scale(${1.04 + .1 * t / dur})`; if (tg) enter(tg, t, .4, 'left'); } };
  },
  clip(s) {
    const r = $('div', 'scene'), p = $('div', 'pic clip', `<img><div class="tag">${esc(s.speaker)}</div><div class="cr">${esc(s.credit || '')}</div>`); r.append(p); const im = p.querySelector('img');
    return { r, async up(t) { enter(p, t, 0, 'pop', .3); const n = 1 + Math.min(s.frames - 1, Math.max(0, Math.floor(t * E.fps))); const u = `${s.dir}/${String(n).padStart(5, '0')}.jpg`; if (im.dataset.u !== u) { im.dataset.u = u; im.src = u; await im.decode().catch(() => { }); } } };
  },
  chart(s) {
    const L = W > H, w = L ? 1500 : 900, h = L ? 440 : 500, r = $('div', 'scene'), v = s.points.map(p => p[1]), lo = Math.min(...v), hi = Math.max(...v), pad = (hi - lo) * .12 || 1;
    const X = i => 10 + (w - 20) * i / (v.length - 1), Y = y => h - 46 - (h - 90) * (y - lo + pad) / (hi - lo + 2 * pad);
    const up = v[v.length - 1] >= v[0], col = up ? '#FF5A5A' : '#4D9BFF', c = $('div', 'card chartbox');
    const pts = v.map((y, i) => [X(i), Y(y)]), d = pts.map((p, i) => (i ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1)).join('');
    const grid = [0, .5, 1].map(k => { const y = lo + (hi - lo) * k; return `<line x1="0" x2="${w}" y1="${Y(y)}" y2="${Y(y)}" stroke="rgba(255,255,255,.14)" stroke-width="2" stroke-dasharray="6 10"/>`; }).join('');
    // 눈금 글자는 선·면 위에 어두운 테두리와 함께 그린다 (선이 지나가도 숫자가 읽히게 — 12/27 주간 롱폼이 이 문제로 보류됨)
    const ticks = [0, .5, 1].map(k => { const y = lo + (hi - lo) * k; return `<text x="6" y="${Y(y) - 10}" fill="rgba(255,255,255,.82)" stroke="rgba(8,10,18,.9)" stroke-width="9" stroke-linejoin="round" paint-order="stroke" font-size="27" font-weight="600">${esc(s.fmt ? s.fmt[k * 2] : Math.round(y).toLocaleString())}</text>`; }).join('');
    c.innerHTML = `<div class="ct"><div class="n">${esc(s.label)}</div><div class="p ${up ? 'up' : 'down'}">${esc(s.value)}</div></div><svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" style="width:100%;height:auto;overflow:visible"><defs><linearGradient id="g${s.id}" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="${col}" stop-opacity=".5"/><stop offset="1" stop-color="${col}" stop-opacity="0"/></linearGradient><clipPath id="c${s.id}"><rect x="0" y="-40" height="${h + 80}" width="0"/></clipPath></defs>${grid}<g clip-path="url(#c${s.id})"><path d="${d}L${X(v.length - 1)} ${h - 40}L${X(0)} ${h - 40}Z" fill="url(#g${s.id})"/><path d="${d}" fill="none" stroke="${col}" stroke-width="7" stroke-linejoin="round"/></g>${ticks}<circle r="13" fill="#fff" stroke="${col}" stroke-width="7"/><text x="0" y="${h - 2}" fill="rgba(255,255,255,.7)" font-size="28" font-weight="600">${esc(s.points[0][0])}</text><text x="${w}" y="${h - 2}" text-anchor="end" fill="rgba(255,255,255,.7)" font-size="28" font-weight="600">${esc(s.points[v.length - 1][0])}</text></svg>${s.note ? `<div class="sub" style="font-size:26px;margin-top:8px">${esc(s.note)}</div>` : ''}`;
    r.append(c); const rect = c.querySelector('rect'), dot = c.querySelector('circle'), pr = c.querySelector('.p');
    return { r, up(t, dur) { enter(c, t, 0, 'pop', .4); const p = inout((t - .25) / Math.min(2.2, dur * .6)), x = p * (v.length - 1), i = Math.min(v.length - 2, Math.floor(x)), f = x - i, px = pts[i][0] + (pts[i + 1][0] - pts[i][0]) * f, py = pts[i][1] + (pts[i + 1][1] - pts[i][1]) * f; rect.setAttribute('width', px); dot.setAttribute('cx', px); dot.setAttribute('cy', py); enter(pr, t, .25 + Math.min(2.2, dur * .6) * .8, 'pop'); } };
  },
  // 이번 주 등락판 (숫자는 코드가 채운다)
  board(s) {
    const r = $('div', 'scene'), g = $('div', 'board'), at = i => .3 + i * .22; r.append($('div', 'lab', esc(s.label || '이번 주, 이렇게 움직였어요')));
    const cs = s.rows.map(x => { const e = $('div', 'card bd ' + (x.pct > 0 ? 'u' : x.pct < 0 ? 'd' : ''), `<div><div class="n">${esc(x.name)}</div><div class="c">${esc(x.close)} <span>${esc(x.day)}</span></div></div><div class="p">${x.pct > 0 ? '▲' : x.pct < 0 ? '▼' : ''} <span></span></div>`); g.append(e); return [e, e.querySelector('.p span'), counter(x.change)]; });
    r.append(g, $('div', 'sub', esc(s.note)));
    return { r, up(t) { cs.forEach(([e, p, c], i) => { enter(e, t, at(i), 'pop', .4); p.innerHTML = c((t - at(i)) / .8); }); } };
  },
  calendar(s) {
    const r = $('div', 'scene'), b = $('div', 'cal'); if (s.label) r.append($('div', 'lab', esc(s.label)));
    const its = s.items.map(x => { const m = x.head.match(/^(\S+)\s*\(?([월화수목금토일])\S*\s*(.*)$/) || ['', x.head, '', '']; const e = $('div', 'card day', `<div class="dd">${esc(m[1])}<i>${esc(m[2])}</i></div><div class="tx">${esc(x.text)}</div><div class="tm">${esc(m[3])}</div>`); b.append(e); return e; });
    r.append(b, $('div', 'sub', esc(s.note || '')));
    return { r, up(t, dur) { const at = s.at || beats(its.length, dur); its.forEach((e, i) => enter(e, t, at[i], W > H ? 'up' : 'left')); } };
  },
  // 3D 설명 장면: 미리 그려 둔 프레임을 화면 가득 깔고, 부품 이름표가 물체를 따라다닌다
  model(s) {
    const r = $('div', 'scene'), x = $('div', 'mdl'), im = $('img'), L = W > H; x.append(im, $('div', 'msh'));
    if (s.label) { const l = $('div', 'lab mt', esc(s.label)); x.append(l); }
    const tags = s.parts.labels.map(n => { const e = $('div', 'mtag', `<i></i><b>${esc(n)}</b>`); x.append(e); return e; });
    stage.insertBefore(x, head);
    // 이름표가 서로 겹치지 않게 위·아래를 미리 정한다 (다 나온 뒤의 자리 기준)
    const ref = s.parts.at[Math.min(104, s.parts.at.length - 1)], dir = [], used = [], fs = L ? 34 : 38;
    const box = (i, d) => { const w = [...s.parts.labels[i]].reduce((a, c) => a + (c.charCodeAt(0) > 255 ? fs * .93 : fs * .6), 48), h = fs + 26, x = cl(ref[i][0], .13, .87) * W, y = ref[i][1] * H; return d === 'a' ? [x - w / 2, y - 62 - h, w, h] : d === 'b' ? [x - w / 2, y + 62, w, h] : d === 'l' ? [x - 62 - w, y - h / 2, w, h] : [x + 62, y - h / 2, w, h]; };
    const free = r => r[0] > SAFE.l && r[0] + r[2] < W - SAFE.r && r[1] > H * (L ? .24 : .3) && r[1] + r[3] < H * (L ? .78 : .645) && !used.some(u => r[0] < u[0] + u[2] + 14 && u[0] < r[0] + r[2] + 14 && r[1] < u[1] + u[3] + 10 && u[1] < r[1] + r[3] + 10);
    ref.forEach(p => used.push([p[0] * W - 14, p[1] * H - 14, 28, 28]));
    ref.map((p, i) => i).sort((a, b) => ref[a][1] - ref[b][1]).forEach(i => { const d = (ref[i][0] < .5 ? ['a', 'l', 'b', 'r'] : ['a', 'r', 'b', 'l']).find(d => free(box(i, d))) || 'a'; dir[i] = d; used.push(box(i, d)); });
    const fr = t => { const f = Math.floor(t * 30); return f < s.frames ? f : 60 + (f - 60) % (s.frames - 60); };
    return { r, x, async up(t, dur) {
      const f = fr(Math.max(0, t)), u = `${s.dir}/${String(f + 1).padStart(4, '0')}.jpg`;
      if (im.dataset.u !== u) { im.dataset.u = u; im.src = u; await im.decode().catch(() => { }); }
      const at = beats(tags.length, Math.max(1, dur - 2.2), 2.1);
      tags.forEach((e, i) => { const [px, py] = s.parts.at[f][i], b = e.lastChild; e.style.left = cl(px, .13, .87) * W + 'px'; e.style.top = py * H + 'px'; e.className = 'mtag ' + dir[i]; const p = (t - at[i]) / .45; e.style.opacity = cl(p * 2); b.style.transform = `translate(${{ a: '-50%,-100%', b: '-50%,0', l: '-100%,-50%', r: '0,-50%' }[dir[i]]}) scale(${.6 + .4 * back(p)})`;
        const q = b.getBoundingClientRect(), o = q.left < SAFE.l ? SAFE.l - q.left : q.right > W - SAFE.r ? W - SAFE.r - q.right : 0; if (o && p >= 1) b.style.transform = `translateX(${o}px) ` + b.style.transform; });
    } };
  },
  thumb(s) {
    const r = $('div', 'th ' + (s.image ? s.kind : 'none')), l = $('div', 'tl2', s.lines.map((x, i) => `<div><span class="${i ? 'b' : ''}">${esc(x)}</span></div>`).join('')), k = $('div', 'ttop');
    if (s.image) r.append($('img', 'pic')), r.firstChild.src = s.image;
    if (s.tag) k.append($('div', 'ttag', esc(s.tag)));
    if (s.row) k.append($('div', 'trow ' + (s.row.pct > 0 ? 'u' : 'd'), `<span>${esc(s.row.name)}</span><b>${esc(s.row.change)}</b>`));
    r.append($('div', 'tsh'), k, l); if (s.credit) r.append($('div', 'tcr', esc(s.credit)));
    // 둘째 줄은 유튜브가 오른쪽 아래에 붙이는 재생 시간을 피한다
    return { r, init() { l.querySelectorAll('span').forEach((e, i) => { e.style.display = 'inline-block'; fit(e, 172, i ? 1070 : 1190); }); }, up() { } };
  },
  outro(s) {
    const r = $('div', 'scene outro'), q = $('div', 'q', esc(s.text)), d = $('div', 'dis', esc(s.note)), p = s.promise ? $('div', 'prom', s.promise) : null; r.append(q, ...(p ? [p] : []), d);
    return { r, up(t) { enter(q, t, .05, 'pop'); if (p) enter(p, t, .45, 'up'); enter(d, t, .5); } };
  },
};

const scenes = E.scenes.map((s, i) => { s.id = i; const m = make[s.type](s);
  if (W < H && !m.x) {
    const main = s.type !== 'hook' && s.image ? [{ image: s.image, blur: s.blur, credit: s.credit }] : [], pics = [...main, ...(s.back ? [{ image: s.back, blur: s.backblur, credit: s.backcredit }] : []), ...(s.back2 ? [{ image: s.back2, blur: s.back2blur, credit: s.back2credit }] : [])];
    if (pics.length) { const b = band(s, pics, main.length && s.person ? 'person' : 'photo'), up = m.up; m.x = b.x; m.r.classList.add(LOW.includes(s.type) ? 'onlow' : 'onbk'); m.up = (t, dur) => { b.up(t, dur); return up(t, dur); }; }
  } else if (s.back && !m.x) { // 글자 장면 뒤에 까는 자료사진 (천천히 다가간다)
    const x = m.x = $('div', 'bk', `<img src="${s.back}"><div class="bs"></div><div class="hc">${esc(s.backcredit)}</div>`), up = m.up, d = i % 2 ? -1 : 1; stage.insertBefore(x, head); x.style.visibility = 'hidden'; m.r.classList.add('onbk');
    m.up = (t, dur) => { x.firstChild.style.transform = `scale(${1.08 + .012 * Math.min(t, 9)}) translateX(${d * (1.2 - .25 * Math.min(t, 9))}%)`; return up(t, dur); };
  }
  m.r.style.visibility = 'hidden'; view.append(m.r); return { ...m, s }; });
const TR = .28;
window.ready = (async () => {
  await document.fonts.load('80px BHS', '가'); await document.fonts.load('800 60px Pre', '가'); await document.fonts.ready;
  await Promise.all([...document.images].filter(i => i.src && i.id !== 'bg').map(i => i.decode().catch(() => { i.style.display = 'none'; })));
  scenes.forEach(m => {
    m.init && m.init();
    // 내용이 보여 줄 칸보다 크면 통째로 줄인다 (잘림 방지)
    const need = [...m.r.children].reduce((a, c) => a + c.offsetHeight, 0) + 34 * (m.r.children.length - 1);
    m.k = m.s.type === 'thumb' || need <= 0 ? 1 : Math.min(1, view.clientHeight / need);
    m.over = Math.max(...[...m.r.querySelectorAll('*')].map(c => c.scrollWidth - c.clientWidth > 4 && c.clientWidth ? c.scrollWidth - c.clientWidth : 0), 0);
  });
  const tl = document.querySelectorAll('#title div'); let fs = W > H ? 50 : 104; const box = document.getElementById('title');
  box.style.whiteSpace = 'nowrap'; const maxw = W > H ? 1090 : 840;
  const wide = () => W > H ? box.scrollWidth : Math.max(...[...tl].map(e => { const r = document.createRange(); r.selectNodeContents(e); return r.getBoundingClientRect().width; }));
  box.style.fontSize = fs + 'px'; while (wide() > maxw && fs > 40) { fs -= 2; box.style.fontSize = fs + 'px'; }
  if (E.scenes[0].type !== 'thumb') for (const m of scenes) for (let n = 0; n < 5; n++) { // 다 나온 순간에 재서, 넘치면 들어맞을 때까지 줄인다
    await window.seek(m.s.end - .02); const o = audit().filter(x => x.part === 'scene' && x.why !== '칸에 잘림'); if (!o.length || m.k < .5) break;
    m.k *= Math.min(.97, ...o.map(x => x.k));
  }
  return { scale: scenes.map(m => +m.k.toFixed(2)), over: scenes.map(m => m.over), title: fs };
})();

// 지금 화면에서 안전한 자리를 벗어나거나, 칸에 잘리거나, 자막·제목을 덮는 글자를 찾는다
function audit() {
  const out = [], bx = view.getBoundingClientRect(), long = W > H;
  const texts = root => { const a = [], w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT); for (let n; n = w.nextNode();) if (n.data.trim()) { const e = n.parentElement; if (e.closest('svg,defs,.cr,.hc') || getComputedStyle(e).visibility === 'hidden') continue; let o = 1; for (let p = e; p && p !== stage; p = p.parentElement) o *= +getComputedStyle(p).opacity; if (o < .5) continue; const r = document.createRange(); r.selectNodeContents(n); a.push([n, r.getBoundingClientRect()]); } return a; };
  const add = (n, part, why, k) => out.push({ text: n.data.trim().slice(0, 24), part, why, k });
  const chk = (list, part, top, bot) => list.forEach(([n, q]) => {
    const cx = W / 2, half = Math.max(cx - q.left, q.right - cx), lim = W / 2 - SAFE.l;
    if (half > lim + 2 && (q.left < SAFE.l - 2 || q.right > W - SAFE.r + 2)) add(n, part, '옆이 잘릴 자리', lim / half);
    if (q.top < top - 3 || q.bottom > bot + 3) add(n, part, '위아래가 잘리거나 겹칠 자리', (bot - top) / (Math.max(bx.top + bx.height / 2 - q.top, q.bottom - bx.top - bx.height / 2) * 2));
    for (let p = n.parentElement; p && p !== stage; p = p.parentElement) if (getComputedStyle(p).overflow === 'hidden') { const c = p.getBoundingClientRect(); if (q.left < c.left - 2 || q.right > c.right + 2 || q.top < c.top - 2 || q.bottom > c.bottom + 2) add(n, part, '칸에 잘림', .94); }
  });
  const m = scenes.find(m => m.r.style.visibility === 'visible' && +m.r.style.opacity > .5); if (m) chk(texts(m.r), 'scene', bx.top - 6, bx.bottom + 6);
  chk(texts(head), 'head', SAFE.t, bx.top); chk(texts(chap), 'head', SAFE.t, bx.top); chk(texts(cap), 'cap', bx.bottom, H - SAFE.b + (long ? 6 : 0));
  scenes.forEach(m => { if (m.x && m.x.classList.contains('mdl') && m.x.style.visibility === 'visible') chk(texts(m.x), 'model', SAFE.t, H - SAFE.b); });
  return out;
}
// 모든 장면의 끝과 모든 자막을 훑는다 (검수용)
window.auditAll = async () => {
  const bad = [], put = (t, i, only) => audit().filter(o => !only || o.part === only).forEach(o => bad.push({ at: +t.toFixed(2), shot: i, ...o }));
  for (const [i, m] of scenes.entries()) for (const f of [.8, 1]) { const t = m.s.start + (m.s.end - m.s.start) * f - (f === 1 ? .04 : 0); await window.seek(t); put(t, i); }
  for (const c of E.captions) { const t = Math.min(c.t0 + .17, c.t1 - .01); await window.seek(t); const i = scenes.findIndex(m => t < m.s.end); put(t, i, 'cap'); }
  const seen = new Set(); return bad.filter(b => { const k = b.shot + b.text + b.why; return !seen.has(k) && seen.add(k); });
};

window.seek = async t => {
  let i = scenes.findIndex(m => t < m.s.end); if (i < 0) i = scenes.length - 1;
  for (let k = 0; k < scenes.length; k++) {
    const m = scenes[k], on = k === i, leaving = k === i - 1 && t - m.s.end < TR;
    m.r.style.visibility = on || leaving ? 'visible' : 'hidden'; if (m.x) m.x.style.visibility = m.r.style.visibility; if (!on && !leaving) continue;
    const lt = t - m.s.start; let tf = `scale(${m.k})`, o = 1;
    if (leaving) { const p = (t - m.s.end) / TR; o = 1 - cl(p * 1.6); tf += ` translateX(${-140 * outC(p)}px)`; }
    m.r.style.opacity = o; m.r.style.transform = tf; if (m.x) m.x.style.opacity = leaving ? o : m.s.id === 0 ? 1 : cl(lt / .35);
    await m.up(lt, m.s.end - m.s.start);
  }
  const s = scenes[i].s, c = E.captions.find(c => t >= c.t0 && t < c.t1);
  if (c) { cap.className = c.speech ? 'speech' : ''; const p = back((t - c.t0) / .16); cap.innerHTML = `<span class="ln">${c.html}</span>`; cap.firstChild.style.transform = `scale(${(.92 + .08 * p) * Math.min(1, cap.clientWidth / cap.firstChild.offsetWidth)})`; } else cap.innerHTML = '';
  { let c = ''; for (let k = 0; k <= i; k++) if (scenes[k].s.chapter) c = scenes[k].s.chapter; chap.textContent = W > H ? c : ''; }
  src.innerHTML = s.source ? '자료: ' + esc(s.source) : '';
  bar.style.width = 100 * t / E.duration + '%';
  glow.style.left = W / 2 - 650 + Math.sin(t * .5) * 220 + 'px'; glow.style.top = H * .42 - 650 + Math.cos(t * .37) * 160 + 'px';
  const B = E.bgs && E.bgs.length ? E.bgs[Math.floor(i / 3) % E.bgs.length] : null;
  if (B) {
    const n = B.frames, f = Math.floor(t * E.fps) % n; const u = `${B.dir}/${String(f + 1).padStart(4, '0')}.jpg`;
    if (bg.dataset.u !== u) { bg.dataset.u = u; bg.src = u; await bg.decode().catch(() => { }); }
    bg.style.opacity = i === 0 ? 1 : .8; bg.style.transform = `scale(${1.06 + .02 * Math.sin(t * .3)})`;
  }
  return true;
};
