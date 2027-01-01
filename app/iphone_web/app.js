'use strict';
const $ = id => document.getElementById(id);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; };
const native = m => { try { window.webkit.messageHandlers.app.postMessage(m); } catch (_) { /* aperta fuori dall'app */ } };
const num = (v, d = 2) => Number(v).toLocaleString('it-IT', { minimumFractionDigits: d, maximumFractionDigits: d, useGrouping: 'always' });
const lvl = v => v ? num(v, Number.isInteger(v) ? 0 : 2) : 'nessuno';
const SIGN = { EUR: '€', USD: '$', GBP: '£' };
let ccy = 'EUR';
const cash = v => (v > 0.004 ? '+' : v < -0.004 ? '−' : '') + num(Math.abs(v)) + ' ' + (SIGN[ccy] || ccy);
const tone = v => v > 0.004 ? 'up' : v < -0.004 ? 'dn' : '';

/* ------------------------------------------------------------ grafico */
const LC = window.LightweightCharts;
const SECS = { M1: 60, M5: 300, M15: 900, H1: 3600, H4: 14400, D1: 86400 };
const NAMES = { M1: '1m', M5: '5m', M15: '15m', H1: '1h', H4: '4h', D1: '1g' };
let tf = 'M5', bars = [], loadedAt = 0, loading = false, last = null;
try { tf = SECS[localStorage.tf] ? localStorage.tf : 'M5'; } catch (_) { /* niente memoria */ }
const chart = LC.createChart($('chart'), {
  autoSize: true,
  layout: { background: { color: 'transparent' }, textColor: '#6e6455', fontFamily: 'Inter, sans-serif', fontSize: 11, attributionLogo: true },
  grid: { vertLines: { color: '#ebe3d6' }, horzLines: { color: '#ebe3d6' } },
  rightPriceScale: { borderVisible: false, scaleMargins: { top: 0.08, bottom: 0.08 } },
  timeScale: { borderVisible: false, timeVisible: true, secondsVisible: false, rightOffset: 4 },
  localization: { locale: 'it-IT', priceFormatter: p => num(p) },
  crosshair: { mode: 0 },
});
let extra = [];                       // prezzi del trade: restano visibili anche se lontani dalle candele
const series = chart.addSeries(LC.CandlestickSeries, {
  upColor: '#2e9a5f', downColor: '#c9503d', borderVisible: false, wickUpColor: '#2e9a5f', wickDownColor: '#c9503d', priceLineColor: '#17140f',
  autoscaleInfoProvider: base => {
    const r = base();
    if (!r || !r.priceRange || !extra.length) return r;
    const { minValue: a, maxValue: b } = r.priceRange, room = Math.max((b - a) * 1.5, b * 0.004);
    const near = extra.filter(p => p > a - room && p < b + room);
    return { ...r, priceRange: { minValue: Math.min(a, ...near), maxValue: Math.max(b, ...near) } };
  },
});
let lines = new Map();
function drawLines(live) {
  const want = new Map();
  const put = (key, price, title, color, style) => {
    if (!price) return;
    const k = key + '|' + price;
    want.set(k, { price, title, color, lineStyle: style, lineWidth: key === 'in' ? 2 : 1, axisLabelVisible: true });
  };
  const gold = live.positions.filter(p => p.gold), pend = live.orders.filter(o => o.gold);
  const lots = new Map();
  for (const p of gold) lots.set(p.open, (lots.get(p.open) || 0) + p.lots);
  for (const p of gold) put('in', p.open, `${p.side.toUpperCase()} ${num(lots.get(p.open))}`, '#17140f', 0);
  for (const o of pend) put('ord', o.price, 'In attesa', '#b08a4e', 1);
  const all = gold.concat(pend);
  const buy = gold.length ? gold[0].side === 'buy' : true;
  for (const p of all) put('sl', p.sl, 'SL', '#bd4532', 2);
  const tps = [...new Set(all.map(p => p.tp).filter(Boolean))].sort((a, b) => buy ? a - b : b - a);
  tps.forEach((p, i) => put('tp', p, tps.length > 1 ? `TP ${i + 1}` : 'TP', '#23824e', 2));
  let changed = false;
  for (const [k, l] of lines) if (!want.has(k)) { series.removePriceLine(l); lines.delete(k); changed = true; }
  for (const [k, o] of want) {
    if (lines.has(k)) lines.get(k).applyOptions(o); else { lines.set(k, series.createPriceLine(o)); changed = true; }
  }
  if (changed) {
    extra = [...want.values()].map(o => o.price);
    if (bars.length) series.applyOptions({});       // rifà la scala con le linee nuove
  }
}
async function loadBars(fresh) {
  if (loading) return;
  loading = true;
  const mine = tf;
  try {
    const d = await get('/api/candles?tf=' + mine);
    if (mine !== tf) return;
    if (d.error || !d.bars.length) { if (!bars.length) empty(d.error || 'Candele non disponibili'); return; }
    bars = d.bars.map(b => ({ time: b[0], open: b[1], high: b[2], low: b[3], close: b[4] }));
    series.setData(bars);
    empty('');
    if (fresh) chart.timeScale().setVisibleLogicalRange({ from: bars.length - 70, to: bars.length + 4 });
  } catch (_) { if (!bars.length) empty('Il Mac non risponde'); } finally {
    loading = false; loadedAt = Date.now();
    if (mine !== tf) loadBars(true);
  }
}
const empty = t => { $('empty').textContent = t; $('empty').hidden = !t; };
function tick(q) {
  if (!q) return;
  const b = bars[bars.length - 1];
  if (b) {
    b.close = q.bid; b.high = Math.max(b.high, q.bid); b.low = Math.min(b.low, q.bid);
    series.update({ ...b });
    const p = $('price'); p.textContent = num(q.bid);
    if (last !== null && q.bid !== last) p.className = 'price ' + (q.bid > last ? 'up' : 'dn');
    last = q.bid;
  }
}
for (const k of Object.keys(SECS)) {
  const b = el('button', k === tf ? 'on' : '', NAMES[k]);
  b.onclick = () => {
    if (k === tf) return;
    tf = k; bars = []; try { localStorage.tf = k; } catch (_) { /* niente memoria */ }
    for (const x of $('tfs').children) x.className = x === b ? 'on' : '';
    loadBars(true);
  };
  $('tfs').append(b);
}

/* ------------------------------------------------------------ pezzi in comune */
const OK = new Set(['B', 'STRONG', 'I', 'EM', 'U', 'S', 'CODE', 'PRE', 'BLOCKQUOTE']);
function safe(html) {                 // solo il testo e pochi stili: niente link, immagini o codice
  const out = document.createDocumentFragment();
  const walk = (from, to) => {
    for (const n of from.childNodes) {
      if (n.nodeType === 3) to.append(n.nodeValue);
      else if (n.nodeType === 1) { const t = OK.has(n.tagName) ? el(n.tagName.toLowerCase()) : null; if (t) to.append(t); walk(n, t || to); }
    }
  };
  walk(new DOMParser().parseFromString(html, 'text/html').body, out);
  return out;
}
const hour = t => new Date(t * 1000).toLocaleTimeString('it-IT', { hour: '2-digit', minute: '2-digit' });
const dayKey = t => new Date(t * 1000).toDateString();
const dayLong = t => dayKey(t) === new Date().toDateString() ? 'Oggi' : new Date(t * 1000).toLocaleDateString('it-IT', { weekday: 'long', day: 'numeric', month: 'long' });
let toastTimer = 0;
function toast(what, to) {            // una riga in alto che poi sparisce
  const t = $('toast'); t.replaceChildren(what); t.hidden = false;
  t.onclick = () => { t.hidden = true; if (to) go(to); };
  clearTimeout(toastTimer); toastTimer = setTimeout(() => { t.hidden = true; }, 6000);
}
const act = (text, cls, fn) => { const b = el('button', 'act ' + cls, text); b.onclick = fn; return b; };
let sheetFor = null;
function openSheet(id, fill) { sheetFor = id; const s = $('sheet'); s.replaceChildren(); fill(s); s.hidden = $('shade').hidden = false; }
function closeSheet() { sheetFor = null; $('sheet').hidden = $('shade').hidden = true; }
$('shade').onclick = closeSheet;

/* ------------------------------------------------------------ quello che arriva: ognuno al suo posto, una volta sola */
const items = new Map();              // id → { it, node }
const sorted = kind => [...items.values()].filter(x => kind(x.it.who)).sort((a, b) => a.it.t - b.it.t || a.it.seq - b.it.seq);
const isChat = who => who === 'io' || who === 'claude';
function take(list, first) {
  let chat = false, news = null;
  for (const it of list) {
    const old = items.get(it.id);
    items.set(it.id, { it, node: null });
    if (it.who === 'act') question(it);
    else if (it.who === 'news') { news = it; if (!first && !old) native('msg'); }
    else if (isChat(it.who)) { chat = true; if (!first && !old && it.who === 'claude' && tab === 'chat') native('msg'); if (!first && tab !== 'chat' && it.who === 'claude') mark('chat', true); }
  }
  if (news || first) drawNews();
  if (news && !first && tab !== 'trade') { mark('trade', true); toast(safe(news.text.split('\n')[0]), 'trade'); }
  if (chat || first) drawChat();
}
async function press(it, b) {
  native('tap');
  try {
    const r = await post('/api/press', { id: it.id, data: b.data });
    if (!r.ok) toast(r.error || 'Non riuscito');
  } catch (_) { toast('Il Mac non ha risposto: controlla prima di riprovare'); }
}
function keys(it) {
  const box = el('div', 'keys');
  for (const row of it.buttons) for (const b of row) {
    if (/^(g:|p:list|b:\d|c:\d)/.test(b.data)) continue;         // grafico, elenco dei trade, chiudi e pareggio: ci sono già nella pagina Trade
    const k = el('button', b.data.startsWith('y:') ? 'main' : '', b.text);
    k.onclick = () => { box.querySelectorAll('button').forEach(x => { x.disabled = true; x.style.opacity = .5; }); press(it, b); };
    box.append(k);
  }
  return box.children.length ? box : null;
}

/* ------------------------------------------------------------ pagina Trade */
let live = null, waiting = 0, shape = '';
async function ask(what, ticket = null) {     // fa solo la domanda: si esegue dopo il «sì»
  waiting = Date.now() + 10000; native('tap');
  try { const r = await post('/api/ask', { do: what, ticket }); if (!r.ok) toast('Non riuscito'); } catch (_) { toast('Il Mac non risponde'); }
}
const mine = new Set();                       // le domande aperte da questo telefono
function question(it) {
  const yes = it.buttons.some(r => r.some(b => b.data.startsWith('y:')));
  if (yes && waiting > Date.now()) {
    waiting = 0; mine.add(it.id);
    openSheet(it.id, s => {
      const p = el('p'); p.append(safe(it.text.replace(/\n<i>[\s\S]*$/, '').replace(/^❓\s*/, '').replace(/\s*Confermi\?\s*$/, '')));
      s.append(el('h2', '', 'Confermi?'), p);
      for (const row of it.buttons) for (const b of row) s.append(act(b.text, b.data.startsWith('y:') ? 'main' : '', () => { closeSheet(); waiting = Date.now() + 30000; press(it, b); }));
    });
    return;
  }
  if (sheetFor === it.id && !it.buttons.length) closeSheet();
  if (!yes && (mine.has(it.id) || waiting > Date.now())) {      // com'è andata: se è tutto a posto basta «Fatto»
    const [title, ...rest] = it.text.split('\n').filter(x => x.trim()), bad = rest.filter(x => !x.trim().startsWith('✅'));
    toast(safe([title, ...bad].join('\n').replace(/ #\d+/g, '')));
  }
}
function put(box, ...rows) { box.append(...rows); return box; }
function bar(ps) {                            // dove sta il prezzo tra lo SL e l'ultimo TP
  const p = ps[0], buy = p.side === 'buy', tps = [...new Set(ps.map(x => x.tp).filter(Boolean))].sort((a, b) => buy ? a - b : b - a);
  const sl = ps.map(x => x.sl).find(Boolean), far = tps[tps.length - 1], now = p.now;
  if (!sl || !far || !now || sl === far) return null;
  const at = v => Math.max(0, Math.min(100, (v - sl) / (far - sl) * 100)), b = el('div', 'bar'), line = el('div', 'line');
  const fill = el('i'), a = at(p.open), z = at(now); fill.style.left = Math.min(a, z) + '%'; fill.style.width = Math.abs(z - a) + '%'; fill.className = z >= a ? 'g' : 'r';
  const dot = (v, cls) => { const d = el('u', cls); d.style.left = at(v) + '%'; return d; };
  line.append(fill, dot(p.open, 'in'), ...tps.map(t => dot(t, 'tp')), dot(now, 'now'));
  return put(b, line, put(el('div', 'ends small'), el('span', '', 'SL ' + lvl(sl)), el('span', '', `entrata ${lvl(p.open)}`), el('span', '', (tps.length > 1 ? `TP${tps.length} ` : 'TP ') + lvl(far))));
}
function drawNow() {
  const ps = live.positions, os = live.orders, sum = ps.reduce((a, p) => a + p.profit, 0);
  const key = JSON.stringify([live.mt5, live.paused, ps.map(p => [p.ticket, p.lots, p.sl, p.tp]), os.map(o => [o.ticket, o.price])]);
  if (key !== shape) {                        // la scheda si rifà solo se cambia qualcosa: mentre tocchi un pulsante non si sposta
    shape = key;
    const c = el('div', 'card');
    if (ps.length) {
      const sides = [...new Set(ps.map(p => p.side.toUpperCase()))].join(' + ');
      const lots = num(ps.reduce((a, p) => a + p.lots, 0));
      const pl = el('div', 'sum'); pl.id = 'sum';
      c.append(put(el('div', 'top'), put(el('div'), el('b', 'side', sides), el('div', 'small', `${lots} lotti · ${ps.length === 1 ? '1 posizione' : ps.length + ' posizioni'}`)), pl));
      const slot = el('div'); slot.id = 'bar'; c.append(slot);
      for (const p of ps) {
        const v = el('b', 'pl'); v.id = 'pl' + p.ticket;
        const b = el('button', 'mini', 'Chiudi'); b.onclick = () => ask('c', p.ticket);
        c.append(put(el('div', 'leg'), put(el('div'), el('span', '', `${num(p.lots)} a ${lvl(p.open)}`), el('div', 'small', `SL ${lvl(p.sl)} · TP ${lvl(p.tp)}${p.gold ? '' : ' · ' + p.symbol}`)), v, b));
      }
      const all = el('div', 'all'), add = (text, what, cls = '') => { const b = el('button', 'mini ' + cls, text); b.onclick = () => ask(what); all.append(b); };
      add('Pareggio', 'b');
      if (ps.every(p => p.lots >= 0.02)) add('Chiudi metà', 'h');       // sotto 0,02 il broker non divide
      add('Chiudi tutto', 'c', 'bad'); c.append(all);
    } else if (!os.length) {
      c.append(el('b', '', live.mt5 ? 'Nessun trade aperto' : 'MetaTrader non è collegato'), el('div', 'small', !live.mt5 ? 'Aprilo sul Mac.' : live.paused ? 'La copia è in pausa.' : 'Aspetto il prossimo segnale.'));
    }
    for (const o of os) c.append(put(el('div', 'leg'), put(el('div'), el('span', '', `Ordine in attesa · ${num(o.lots)} a ${lvl(o.price)}`), el('div', 'small', `SL ${lvl(o.sl)} · TP ${lvl(o.tp)}`))));
    if (!ps.length && os.length) { const b = el('button', 'mini bad', 'Annulla gli ordini'); b.onclick = () => ask('c'); c.append(put(el('div', 'all'), b)); }
    $('now').replaceChildren(c);
    const w = $('pause'); w.textContent = live.paused ? 'Riprendi a copiare' : 'Metti in pausa la copia'; w.onclick = () => ask(live.paused ? 'resume' : 'pause');
  }
  if (!ps.length) return;
  $('sum').textContent = cash(sum); $('sum').className = 'sum ' + tone(sum);
  for (const p of ps) { const x = $('pl' + p.ticket); x.textContent = cash(p.profit); x.className = 'pl ' + tone(p.profit); }
  const one = ps.filter(p => p.side === ps[0].side && p.symbol === ps[0].symbol), b = one.length === ps.length ? bar(ps) : null;
  $('bar').replaceChildren(...(b ? [b] : []));
}
function drawNews() {
  const box = $('news'), rows = sorted(w => w === 'news').reverse().slice(0, 40);
  let d = dayKey(Date.now() / 1000);
  box.replaceChildren();
  for (const { it } of rows) {
    if (dayKey(it.t) !== d) { d = dayKey(it.t); box.append(el('div', 'day', dayLong(it.t))); }
    const [title, ...rest] = it.text.split('\n').filter(x => x.trim()), w = el('div', 'what');
    w.append(put(el('div'), safe(title || '')));
    if (rest.length) w.append(put(el('div', 'small'), safe(rest.join('\n'))));
    const k = keys(it); if (k) w.append(k);
    box.append(put(el('div', 'new'), el('time', '', hour(it.t)), w));
  }
  if (!rows.length) box.append(el('div', 'nothing', 'Quando apro, chiudo o sposto qualcosa lo trovi qui.'));
}

/* ------------------------------------------------------------ pagina Claude: solo la chat */
const feed = $('feed'), typing = el('div', 'typing', 'Claude sta scrivendo…');
typing.hidden = true;
let bottom = true, tall = 0;                  // se cambia l'altezza (tastiera, telefono girato) si resta in fondo
const toBottom = () => { feed.scrollTop = feed.scrollHeight; };
const keep = () => { if (!feed.clientHeight) return; tall = feed.clientHeight; if (bottom) toBottom(); };
feed.onscroll = () => { if (feed.clientHeight !== tall) { keep(); return; } bottom = feed.scrollHeight - feed.scrollTop - feed.clientHeight < 60; };
new ResizeObserver(keep).observe(feed);
if (document.fonts) document.fonts.ready.then(keep);
function bubble(it) {
  const m = el('div', 'msg ' + it.who), b = el('div', 'body');
  if (it.photo) { const i = el('img'); i.src = '/photo/' + it.id; i.onload = () => bottom && toBottom(); m.append(i); }
  b.append(safe(it.text)); m.append(b);
  const k = keys(it); if (k) m.append(k);
  m.append(el('time', '', hour(it.t)));
  return m;
}
function drawChat() {
  let d = '';
  const out = [];
  for (const x of sorted(isChat)) {
    if (dayKey(x.it.t) !== d) { d = dayKey(x.it.t); out.push(el('div', 'day', dayLong(x.it.t))); }
    x.node = x.node || bubble(x.it);          // cambia solo quello che è cambiato
    out.push(x.node);
  }
  if (!out.length) out.push(el('div', 'nothing', 'Chiedimi del trade, del grafico o di Mo. Oppure dimmi cosa fare.'));
  feed.replaceChildren(...out, typing);
  if (bottom) toBottom();
}
$('write').onsubmit = async e => {
  e.preventDefault();
  const t = $('text').value.trim();
  if (!t) return;
  $('text').value = ''; bottom = true;
  try { const r = await post('/api/say', { text: t }); if (!r.ok) throw new Error(); } catch (_) { $('text').value = t; toast('Non inviato: il Mac non risponde'); }
};

/* ------------------------------------------------------------ pagina Mo: ogni messaggio e cosa ne ho fatto */
let moDay = '', moAll = false, moSeen = null, moAt = 0, ends = {}, moKey = '', moLast = null;
const dayName = d => {
  const t = new Date(d + 'T12:00'), ago = Math.round((new Date().setHours(12, 0, 0, 0) - t) / 864e5);
  return ago === 0 ? 'Oggi' : ago === 1 ? 'Ieri' : t.toLocaleDateString('it-IT', { weekday: 'short', day: 'numeric', month: 'short' });
};
async function loadMo() {
  moSeen = live ? live.read : null; moAt = Date.now();
  const want = moDay + moAll;
  let d;
  try { d = await get(`/api/mo?day=${moDay}&all=${moAll ? 1 : 0}`); } catch (_) { return; }
  if (want !== moDay + moAll) return;         // intanto hai toccato un altro giorno
  drawMo(moLast = d);
  try { ends = await get('/api/results'); } catch (_) { return; }
  if (moLast === d) drawMo(d);
}
function drawMo(d) {
  const key = JSON.stringify([d, ends, moAll]);
  if (key === moKey) return;
  moKey = key;
  const days = $('days'), at = days.scrollLeft;
  days.replaceChildren(...d.days.map(x => { const b = el('button', x === d.day ? 'on' : '', dayName(x)); b.onclick = () => { moDay = x === d.days[0] ? '' : x; loadMo(); }; return b; }));
  days.scrollLeft = at;
  for (const b of $('only').children) b.className = (b.dataset.all === '1') === moAll ? 'on' : '';
  const many = new Set(d.items.map(e => e.chan)).size > 1 || d.items.some(e => e.chan !== 'Mo');
  document.querySelector('#mo h1').textContent = many ? 'Canali' : 'Mo';
  $('cards').replaceChildren(...d.items.map(e => moCard(e, many)));
  if (!d.items.length) $('cards').append(el('div', 'nothing', !d.day ? 'Quando Mo scrive, lo trovi qui con quello che ho fatto.' : moAll ? 'Nessun messaggio.' : 'Nessun ordine in questo giorno.'));
}
for (const b of $('only').children) b.onclick = () => { moAll = b.dataset.all === '1'; loadMo(); };
const open = new Set();
function moCard(e, many) {
  const c = el('div', 'card'), end = e.state === 'ok' ? ends[e.key] : null;
  c.append(put(el('div', 'top'), el('time', '', hour(e.t) + (many ? ' · ' + e.chan : '') + (e.edited ? ' · modificato' : '')), el('span', 'tag ' + e.state, e.word)));
  c.append(el('div', 'said', e.text));
  for (const x of e.word === 'Commento' ? [] : e.did) c.append(el('div', 'did ' + e.state, x));
  if (end) { const v = parseFloat(end); c.append(put(el('div', 'did'), 'Quel trade: ', el('b', tone(v), cash(v)), ' ' + end.replace(/^\S+\s*/, '').replace(/[()]/g, ''))); }
  const why = el('div', 'why small', `${e.who === 'Claude' ? 'Claude' : 'Il programma'} ha capito: ${e.read}${e.why ? ` (${e.why})` : ''}`);
  why.hidden = !open.has(e.id);
  c.append(why);
  c.onclick = () => { if (String(getSelection())) return; why.hidden = !why.hidden; why.hidden ? open.delete(e.id) : open.add(e.id); };
  return c;
}

/* ------------------------------------------------------------ pagine */
let tab = 'trade';
const mark = (t, on) => { document.querySelector(`#tabs [data-tab=${t}]`).classList.toggle('dotted', on); };
function go(t) {
  tab = t; document.body.dataset.tab = t;
  for (const b of $('tabs').children) b.classList.toggle('on', b.dataset.tab === t);
  for (const p of ['trade', 'mo', 'chat']) $(p).hidden = p !== t;
  mark(t, false);
  if (t === 'chat') { bottom = true; toBottom(); } else if (t === 'mo') loadMo();
}
for (const b of $('tabs').children) b.onclick = () => { if (tab !== b.dataset.tab) { document.activeElement.blur(); go(b.dataset.tab); } };

/* ------------------------------------------------------------ dati dal Mac */
async function call(path, opt = {}) {
  const c = new AbortController(), t = setTimeout(() => c.abort(), 20000);
  try {
    const r = await fetch(path, { ...opt, signal: c.signal, credentials: 'same-origin' });
    if (r.status === 401) { native('denied'); throw new Error('401'); }
    return await r.json();
  } finally { clearTimeout(t); }
}
const get = p => call(p);
const post = (p, d) => call(p, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-App': '1' }, body: JSON.stringify(d) });
let seq = 0, boot = '', web = '', fails = 0, used = Date.now(), lastRead = null;
for (const e of ['pointerdown', 'keydown', 'visibilitychange']) document.addEventListener(e, () => { if (!document.hidden) used = Date.now(); }, true);
async function loop() {
  if (document.hidden) { setTimeout(loop, 500); return; }
  try {
    const d = await get(`/api/live?since=${seq}&boot=${boot}&me=${Date.now() - used < 120000 ? 1 : 0}`);
    if (web && d.web !== web && !$('text').value) { location.reload(); return; }      // il programma si è aggiornato: pagine nuove
    web = d.web;
    const first = d.boot !== boot;
    if (first) { items.clear(); native('ready'); }
    boot = d.boot; fails = 0; live = d;
    seq = d.feed.reduce((a, x) => Math.max(a, x.seq), first ? 0 : seq);
    ccy = (d.account || {}).ccy || ccy;
    if (d.feed.length || first) take(d.feed, first);
    if (typing.hidden === d.typing) { typing.hidden = !d.typing; if (d.typing && bottom) toBottom(); }
    head(d); drawNow(); drawLines(d);
    const step = SECS[tf] * 1000, turned = Math.floor(Date.now() / step) !== Math.floor(loadedAt / step);
    if (d.mt5 && (!bars.length ? Date.now() - loadedAt > 4000 : turned || Date.now() - loadedAt > 60000)) loadBars(!bars.length);
    tick(d.quote);
    if (lastRead !== null && d.read !== lastRead && tab !== 'mo') mark('mo', true);
    lastRead = d.read;
    if (tab === 'mo' && (d.read !== moSeen || Date.now() - moAt > 25000)) loadMo();
  } catch (_) {
    fails += 1; status('no', 'Il Mac non risponde');
    if (fails === 4) native('offline');
  }
  setTimeout(loop, fails ? 2000 : 1000);
}
const status = (cls, text) => { $('dot').className = 'dot ' + cls; $('where').textContent = text; };
function head(d) {
  const a = d.account;
  status(d.mt5 && d.telegram ? 'ok' : 'no', a ? `Oro · conto ${a.real ? 'reale' : 'demo'}` : 'Oro');
  const t = $('today'); t.textContent = a && a.today !== null ? cash(a.today) : '—'; t.className = 'today ' + (a ? tone(a.today) : '');
  const w = !d.mt5 ? 'MetaTrader sul Mac non è collegato: niente prezzi e niente ordini.' : !d.telegram ? 'Telegram sul Mac non è collegato: i messaggi di Mo non arrivano.'
    : d.paused ? 'La copia dei segnali è in pausa.' : d.dry ? 'Modalità prova: gli ordini non vanno in MetaTrader.' : '';
  $('warn').textContent = w; $('warn').hidden = !w;
}
/* la tastiera di iOS copre la pagina: l'altezza vera la dice visualViewport */
const vv = window.visualViewport;
function fit() {
  const h = vv ? vv.height : innerHeight;
  document.documentElement.style.setProperty('--h', h + 'px');
  document.body.classList.toggle('keyboard', /^(INPUT|TEXTAREA)$/.test(document.activeElement.tagName) && innerHeight - h > 120);
  if (vv && vv.offsetTop) scrollTo(0, 0);
  if (bottom) toBottom();
}
if (vv) { vv.onresize = fit; vv.onscroll = fit; }
onresize = fit; $('text').onfocus = $('text').onblur = () => setTimeout(fit, 60);
go('trade'); drawNews(); drawChat(); fit(); loop(); loadBars(true);
