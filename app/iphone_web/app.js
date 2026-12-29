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

/* ------------------------------------------------------------ chat */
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
const WHO = { claude: 'Claude' };
const items = new Map();
let bottom = true;
const feed = $('feed'), typing = el('div', 'typing', 'Claude sta scrivendo…');
typing.hidden = true; feed.append(typing);
let tall = 0;                         // se cambia l'altezza della chat (tastiera, trade, telefono girato) si resta in fondo
const keep = () => { if (!feed.clientHeight) return; tall = feed.clientHeight; if (bottom) toBottom(); };
feed.onscroll = () => { if (feed.clientHeight !== tall) { keep(); return; } bottom = feed.scrollHeight - feed.scrollTop - feed.clientHeight < 60; $('down').hidden = bottom; };
const toBottom = () => { feed.scrollTop = feed.scrollHeight; };
new ResizeObserver(keep).observe(feed);
if (document.fonts) document.fonts.ready.then(keep);
$('down').onclick = () => { bottom = true; toBottom(); };
const day = t => new Date(t * 1000).toDateString();
function keys(it) {
  const box = el('div', 'keys');
  for (const row of it.buttons) for (const b of row) {
    if (b.data.startsWith('g:') || b.data === 'p:list') continue;     // grafico ed elenco dei trade: qui ci sono già
    const k = el('button', b.data.startsWith('y:') ? 'main' : '', b.text);
    k.onclick = () => press(it, b, box);
    box.append(k);
  }
  return box.children.length ? box : null;
}
async function press(it, b, box) {
  box.querySelectorAll('button').forEach(x => { x.disabled = true; x.style.opacity = .5; });
  native('tap');
  try {
    const r = await post('/api/press', { id: it.id, data: b.data });
    if (!r.ok) toast(r.error || 'Non riuscito');
  } catch (_) { toast('Il Mac non ha risposto: controlla prima di riprovare'); }
}
function show(it) {
  const m = el('div', 'msg ' + it.who), w = el('div', 'who', it.who === 'mo' ? it.name || 'Mo' : WHO[it.who] || '');
  const at = new Date(it.t * 1000).toLocaleTimeString('it-IT', { hour: '2-digit', minute: '2-digit' });
  w.append(el('span', '', (it.edited ? 'modificato · ' : '') + at));
  const body = el('div', 'body'); body.append(safe(it.who === 'claude' ? it.text.replace(/\n*<blockquote[\s\S]*?<\/blockquote>/g, '') : it.text));    // il messaggio di Mo è già lì sopra
  if (it.photo) { const i = el('img'); i.src = '/photo/' + it.id; i.onload = () => bottom && toBottom(); m.append(i); }
  m.append(w, body);
  const k = keys(it); if (k) m.append(k);
  return m;
}
function addFeed(list, first) {
  const stay = bottom || first;
  let asked = null;
  for (const it of list) {
    const node = show(it), old = items.get(it.id);
    if (old) old.node.replaceWith(node);
    else {
      const after = [...items.values()].filter(x => x.it.t <= it.t).sort((a, b) => a.it.t - b.it.t || a.it.seq - b.it.seq).pop();
      after ? after.node.after(node) : feed.prepend(node);
      if (!first && it.who !== 'io') native('msg');
    }
    items.set(it.id, { it, node });
    if (it.buttons.some(r => r.some(b => b.data.startsWith('y:')))) asked = it; 
    if (sheetFor === it.id && !it.buttons.length) closeSheet();
  }
  if (list.length) {
    feed.querySelectorAll('.day').forEach(x => x.remove());
    let d = '';
    for (const { it, node } of [...items.values()].sort((a, b) => a.it.t - b.it.t || a.it.seq - b.it.seq)) {
      if (day(it.t) !== d) {
        d = day(it.t);
        node.before(el('div', 'day', d === new Date().toDateString() ? 'Oggi' : new Date(it.t * 1000).toLocaleDateString('it-IT', { weekday: 'long', day: 'numeric', month: 'long' })));
      }
    }
    feed.append(typing);
    if (stay) toBottom();
  }
  if (asked && !first && waiting > Date.now()) { waiting = 0; confirmSheet(asked); }
}
const toast = t => { if (tab === 'chat') { addNote(t); return; } openSheet('nota', s => s.append(el('p', '', t), act('Ok', 'main', closeSheet))); };
function addNote(t) { const n = el('div', 'day', t); feed.append(n, typing); toBottom(); setTimeout(() => n.remove(), 6000); }

/* ------------------------------------------------------------ trade e conferme */
let live = null, sheetFor = null, waiting = 0;
function openSheet(id, fill) { sheetFor = id; const s = $('sheet'); s.replaceChildren(); fill(s); s.hidden = $('shade').hidden = false; }
function closeSheet() { sheetFor = null; $('sheet').hidden = $('shade').hidden = true; }
$('shade').onclick = closeSheet;
const act = (text, cls, fn) => { const b = el('button', 'act ' + cls, text); b.onclick = fn; return b; };
async function ask(what, ticket = null, more = {}) {     // fa solo la domanda: si esegue dopo il «sì»
  closeSheet(); waiting = Date.now() + 8000;
  try { const r = await post('/api/ask', { do: what, ticket, ...more }); if (!r.ok) toast('Non riuscito'); } catch (_) { toast('Il Mac non risponde'); }
}
function confirmSheet(it) {
  openSheet(it.id, s => {
    const p = el('p'); p.style.color = 'inherit'; p.append(safe(it.text.replace(/\n<i>[\s\S]*$/, '').replace(/^❓\s*/, '').replace(/\s*Confermi\?\s*$/, '')));
    s.append(el('h2', '', 'Confermi?'), p);
    for (const row of it.buttons) for (const b of row) s.append(act(b.text, b.data.startsWith('y:') ? 'main' : '', () => { closeSheet(); press(it, b, items.get(it.id).node); }));
  });
}
function answerSheet(it) {
  openSheet(it.id, s => {
    const p = el('p'); p.style.color = 'inherit'; p.style.whiteSpace = 'pre-wrap'; p.append(safe(it.text));
    s.append(p, act('Ok', 'main', closeSheet));
  });
}
function tradeSheet() {
  openSheet('trade', s => {
    const ps = live.positions;
    s.append(el('h2', '', ps.length ? 'I tuoi trade' : live.orders.length ? 'Ordini in attesa' : 'Nessun trade aperto'));
    s.append(el('p', '', 'Prima di fare qualcosa ti chiedo sempre conferma.'));
    for (const p of ps) {
      const r = el('div', 'leg'), t = el('div');
      t.append(el('b', '', `${p.side.toUpperCase()} ${num(p.lots)}`), el('span', '', p.gold ? '' : ' ' + p.symbol), el('div', 'small', `da ${lvl(p.open)} · SL ${lvl(p.sl)} · TP ${lvl(p.tp)}`));
      const b = el('button', 'mini', 'Chiudi'); b.onclick = () => ask('c', p.ticket);
      r.append(t, el('b', tone(p.profit), cash(p.profit)), b); s.append(r);
    }
    if (ps.length) s.append(act('Metti tutto a pareggio', '', () => ask('b')));
    if (ps.length && ps.every(p => p.lots >= 0.02)) s.append(act('Chiudi metà', '', () => ask('h')));     // sotto 0,02 il broker non divide
    if (ps.length || live.orders.length) s.append(act('Chiudi tutto', 'bad', () => ask('c')));
    s.append(act(live.paused ? 'Riprendi a copiare' : 'Metti in pausa la copia', '', () => ask(live.paused ? 'resume' : 'pause')));
  });
}
/* setup: si sceglie qui, si crea e si modifica sul Mac */
$('setup').onclick = async () => {
  let d;
  try { d = await get('/api/setups'); } catch (_) { toast('Il Mac non risponde'); return; }
  const list = (s, who) => {
    if (who === 'hustle') s.append(pick('Lo stesso di Mo', '', !d.hustle, 0, who));
    for (const r of d.rows) s.append(pick(r.name, r.about, who === 'mo' ? r.mo : r.hustle, r.id, who));
  };
  const pick = (name, about, on, id, who) => {
    const b = el('button', 'pick' + (on ? ' on' : ''));
    b.append(el('b', '', name + (on ? ' ✓' : '')), el('span', 'small', about));
    b.onclick = () => { if (on) { closeSheet(); return; } ask('setup', null, { id, who }); };
    return b;
  };
  openSheet('setup', s => {
    s.append(el('h2', '', 'Setup'), el('p', '', d.rows.length > 1 ? 'Prima di cambiare ti faccio vedere cosa diventa diverso.' : 'Ne hai uno solo. Gli altri si creano sul Mac: Impostazioni → Setup.'));
    if (d.two) s.append(el('div', 'part', 'Per Mo'));
    list(s, 'mo');
    if (d.two) { s.append(el('div', 'part', 'Per achustle')); list(s, 'hustle'); }
  });
};
const roomy = matchMedia('(min-width: 700px) and (min-height: 700px)');      // iPad: i trade si vedono tutti, senza aprirli
let shape = '';
function drawLegs(ps) {
  const key = 'legs' + ps.map(p => [p.ticket, p.lots, p.sl, p.tp, p.open]).join('|');
  if (shape !== key) {
    shape = key;
    const box = el('div', 'legs');
    for (const p of ps) {
      const r = el('div', 'leg'), t = el('div'), pl = el('b', 'pl'), b = el('button', 'mini', 'Chiudi');
      t.append(el('b', '', `${p.side.toUpperCase()} ${num(p.lots)}`), el('span', 'small', `  da ${lvl(p.open)} · SL ${lvl(p.sl)} · TP ${lvl(p.tp)}`));
      pl.id = 'pl' + p.ticket; b.onclick = () => ask('c', p.ticket);
      r.append(t, pl, b); box.append(r);
    }
    const all = el('div', 'all'), put = (text, fn, cls = '') => { const b = el('button', 'mini ' + cls, text); b.onclick = fn; all.append(b); };
    put('A pareggio', () => ask('b'));
    if (ps.every(p => p.lots >= 0.02)) put('Chiudi metà', () => ask('h'));
    put('Chiudi tutto', () => ask('c'), 'bad'); put('Altro', tradeSheet);
    box.append(all); $('trades').replaceChildren(box);
  }
  for (const p of ps) { const x = $('pl' + p.ticket); x.textContent = cash(p.profit); x.className = 'pl ' + tone(p.profit); }
}
function drawTrades() {
  const ps = live.positions, b = el('button', 'trade'), w = el('div', 'what');
  if (!live.mt5) { shape = ''; $('trades').replaceChildren(); return; }
  if (ps.length && roomy.matches) { drawLegs(ps); return; }
  const key = ['riga', live.paused, live.orders.length, ...ps.map(p => [p.ticket, p.lots, p.side])].join('|');
  if (ps.length && shape === key) {          // cambia solo la cifra: il pulsante resta lo stesso, il tocco non si perde
    const sum = ps.reduce((a, p) => a + p.profit, 0), x = $('trades').querySelector('.pl');
    x.textContent = cash(sum); x.className = 'pl ' + tone(sum); return;
  }
  if (shape === key) return;
  shape = key;
  if (ps.length) {
    const lots = ps.reduce((a, p) => a + p.lots, 0), sum = ps.reduce((a, p) => a + p.profit, 0);
    const sides = [...new Set(ps.map(p => p.side.toUpperCase()))].join(' + ');
    w.append(el('b', '', `${sides} ${num(lots)}`), el('div', 'small', ps.length === 1 ? '1 posizione aperta' : `${ps.length} posizioni aperte`));
    b.append(w, el('span', 'pl ' + tone(sum), cash(sum)));
  } else {
    w.append(el('span', 'small', live.orders.length ? `${live.orders.length === 1 ? '1 ordine' : live.orders.length + ' ordini'} in attesa` : live.paused ? 'Copia in pausa' : 'Nessun trade aperto, aspetto Mo'));
    b.append(w);
  }
  b.append(el('span', 'go', '›')); b.onclick = tradeSheet;
  $('trades').replaceChildren(b);
}

/* ------------------------------------------------------------ pagine */
let tab = 'chat';
function go(t) {
  tab = t; document.body.dataset.tab = t;
  for (const b of $('tabs').children) b.className = b.dataset.tab === t ? 'on' : '';
  for (const p of ['chat', 'mo']) $(p).hidden = p !== t;
  if (t === 'chat') { if (bottom) toBottom(); } else loadMo();
}
for (const b of $('tabs').children) b.onclick = () => { if (tab !== b.dataset.tab) { document.activeElement.blur(); go(b.dataset.tab); } };

/* ------------------------------------------------------------ i messaggi di Mo e cosa ha fatto Claude */
let moDay = '', moAll = false, moSeen = null, moAt = 0, ends = {}, moKey = '';
const dayName = d => {
  const t = new Date(d + 'T12:00'), ago = Math.round((new Date().setHours(12, 0, 0, 0) - t) / 864e5);
  return ago === 0 ? 'Oggi' : ago === 1 ? 'Ieri' : t.toLocaleDateString('it-IT', { weekday: 'short', day: 'numeric', month: 'short' });
};
async function loadMo() {
  moSeen = live ? live.read : null; moAt = Date.now();
  let d;
  try { d = await get(`/api/mo?day=${moDay}&all=${moAll ? 1 : 0}`); } catch (_) { return; }
  drawMo(d);
  try { ends = await get('/api/results'); } catch (_) { return; }
  drawMo(d);
}
function drawMo(d) {
  const key = JSON.stringify([d, ends, moAll]);
  if (key === moKey) return;
  moKey = key;
  const days = $('days'), at = days.scrollLeft;
  days.replaceChildren(...d.days.map(x => { const b = el('button', x === d.day ? 'on' : '', dayName(x)); b.onclick = () => { moDay = x === d.days[0] ? '' : x; loadMo(); }; return b; }));
  days.scrollLeft = at;
  for (const b of $('only').children) b.className = (b.dataset.all === '1') === moAll ? 'on' : '';
  document.querySelector('#mo h1').textContent = d.items.some(e => e.chan !== 'Mo') ? 'Messaggi dei canali' : 'Messaggi di Mo';
  $('cards').replaceChildren(...d.items.map(moCard));
  if (!d.items.length) $('cards').append(el('div', 'nothing', !d.day ? 'Ancora nessun messaggio. Quando Mo scrive, lo trovi qui con quello che ho fatto.' : moAll ? 'Nessun messaggio.' : 'Nessun ordine in questo giorno. Tocca «Tutti» per vedere anche i commenti.'));
}
for (const b of $('only').children) b.onclick = () => { moAll = b.dataset.all === '1'; loadMo(); };
function moCard(e) {
  const c = el('div', 'card'), top = el('div', 'top'), end = ends[e.key];
  top.append(el('b', '', e.chan), el('i', '', new Date(e.t * 1000).toLocaleTimeString('it-IT', { hour: '2-digit', minute: '2-digit' }) + (e.edited ? ' · modificato' : '')), el('span', 'tag ' + e.state, e.word));
  const dl = el('dl'), dd = (name, ...what) => { const x = el('dd'); x.append(...what); dl.append(el('dt', '', name), x); };
  dd(e.who === 'Claude' ? 'Claude ha capito' : 'Il programma ha capito', e.read + (e.why ? ` (${e.why})` : ''));
  if (e.did.length) { const ul = el('ul'); for (const x of e.did) ul.append(el('li', '', x)); dd('Cosa ho fatto', ul); }
  if (end && e.state === 'ok') {
    const v = parseFloat(end), rest = end.replace(/^\S+\s*/, '').replace(/[()]/g, '');
    const b = el('b', tone(v), cash(v)); dd('Com\'è andato quel trade', b, ' ' + rest);
  }
  c.append(top, el('div', 'said', e.text), dl);
  return c;
}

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
let seq = 0, boot = '', fails = 0;
async function loop() {
  if (document.hidden) { setTimeout(loop, 500); return; }
  try {
    const d = await get(`/api/live?since=${seq}&boot=${boot}`);
    const first = d.boot !== boot;
    if (first) { items.forEach(x => x.node.remove()); items.clear(); }
    if (first) native('ready');
    boot = d.boot; fails = 0; live = d;
    seq = d.feed.reduce((a, x) => Math.max(a, x.seq), first ? 0 : seq);
    ccy = (d.account || {}).ccy || ccy;
    addFeed(d.feed, first);
    typing.hidden = !d.typing; if (d.typing && bottom) toBottom();
    head(d); drawTrades(); drawLines(d);
    if (sheetFor === 'trade' && !d.positions.length && !d.orders.length) closeSheet();
    const step = SECS[tf] * 1000, turned = Math.floor(Date.now() / step) !== Math.floor(loadedAt / step);
    if (d.mt5 && (!bars.length ? Date.now() - loadedAt > 4000 : turned || Date.now() - loadedAt > 60000)) loadBars(!bars.length);
    tick(d.quote);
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
  $('equity').textContent = a ? `${num(a.equity)} ${SIGN[ccy] || ccy}` : '';
  const w = !d.mt5 ? 'MetaTrader sul Mac non è collegato: niente prezzi e niente ordini.' : !d.telegram ? 'Telegram sul Mac non è collegato: i messaggi di Mo non arrivano.'
    : d.paused ? 'La copia dei segnali è in pausa.' : d.dry ? 'Modalità prova: gli ordini non vanno in MetaTrader.' : '';
  $('warn').textContent = w; $('warn').hidden = !w;
  const s = $('setup'), name = d.setup ? d.setup.name + (d.setup.hustle ? ' · ' + d.setup.hustle : '') + ' ▾' : '';
  if (s.textContent !== name) s.textContent = name; s.hidden = !name;
  $('move').textContent = d.quote ? `spread ${num(d.quote.ask - d.quote.bid)}` : '';
}
$('write').onsubmit = async e => {
  e.preventDefault();
  const t = $('text').value.trim();
  if (!t) return;
  $('text').value = ''; bottom = true; waiting = Date.now() + 45000;
  try { const r = await post('/api/say', { text: t }); if (!r.ok) throw new Error(); } catch (_) { $('text').value = t; toast('Non inviato: il Mac non risponde'); }
};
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
go('chat'); fit(); loop(); loadBars(true);
