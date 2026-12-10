"""Rilevatore di onestà dei canali: chi cancella o modifica i segnali andati male, o dice TP quando era SL.

Dal vivo (canali copiati e canali del Radar), mentre il programma è acceso:
  · un segnale viene CANCELLATO dopo aver preso lo SL (o mentre è in perdita);
  · un segnale viene MODIFICATO (SL, entrata, direzione…) dopo che lo SL originale era già stato preso
    (o mentre era in perdita); le correzioni nei primi 3 minuti sono normali e non contano;
  · il canale scrive «TP preso» ma il prezzo vero di MetaTrader non ci è mai arrivato (peggio ancora se prima
    aveva preso lo SL).
  Ogni caso arriva su Telegram e nel registro dell'app, ed è usato anche dall'avviso «3 SL di fila».

Nel Radar (sugli ultimi giorni del canale):
  · messaggi cancellati (i numeri dei messaggi di un canale sono consecutivi: i buchi sono messaggi tolti),
    e quanti buchi cadono subito dopo uno SL rispetto a dopo un TP;
  · segnali modificati DOPO che l'operazione era finita (soprattutto quelle perse);
  · «TP preso» scritti quando il prezzo non ci era arrivato;
  · segnali IN RITARDO: quando arriva il messaggio il prezzo ha già superato il primo TP (il movimento è già
    successo: chi copia non può più entrare, ma il canale lo conta come vinto).
  Ne esce un voto da 0 a 100 con le prove; se è basso ti arriva un messaggio.
I controlli usano i prezzi al minuto di MetaTrader con un margine per lo spread e le differenze tra broker:
nel dubbio il canale viene considerato onesto.
"""
from __future__ import annotations

import asyncio
import collections
import datetime as dt
import html
import json
import logging
import re
import time

from .config import DATA_DIR

log = logging.getLogger(__name__)
PATH = DATA_DIR / "onesta.json"
GRACE = 180                    # secondi dopo l'invio in cui una modifica è una semplice correzione
CACHE = 300                    # messaggi ricordati per canale (per sapere cosa c'era nei messaggi cancellati)
KIND_TEXT = {"deleted": "segnale cancellato", "edited": "segnale modificato", "fake_tp": "«TP preso» falso"}


# ============================================================================ prezzi
def tolerance(price: float, spread: float = 0.0) -> float:
    """Margine per spread e differenze tra broker: nel dubbio a favore del canale."""
    return max(spread * 1.5, abs(price) * 0.00025)


def touched(bars: list, t0: int, t1: int | None, level: float, side_up: bool, tol: float) -> int | None:
    """Prima candela in cui il prezzo arriva a level (salendo se side_up), con margine. Ritorna il tempo o None."""
    for b in bars:
        if b[0] < t0 or (t1 is not None and b[0] > t1):
            continue
        if (side_up and b[2] >= level - tol) or (not side_up and b[3] <= level + tol):
            return b[0]
    return None


def outcome(bars: list, t0: int, t1: int | None, side: str, sl, tp, tol: float) -> tuple[str, int | None]:
    """Cosa è successo al segnale tra t0 e t1: «sl», «tp» o «aperto» (prima arrivato), con il tempo."""
    buy = side == "buy"
    t_sl = touched(bars, t0, t1, sl, not buy, -tol) if sl else None      # lo SL conta solo se superato davvero
    t_tp = touched(bars, t0, t1, tp, buy, tol) if tp else None
    if t_sl is not None and (t_tp is None or t_sl < t_tp):
        return "sl", t_sl
    if t_tp is not None:
        return "tp", t_tp
    return "aperto", None


def claimed_tp(text: str, tps: list) -> tuple[int, float | None]:
    m = re.search(r"\bTP\s*([1-9])\b", text.upper())
    n = int(m.group(1)) if m else 1
    if not tps:
        return n, None
    return n, tps[min(n, len(tps)) - 1]


# ============================================================================ Radar
def radar_check(all_ids: list, msgs: list, parsed: list, signals: list, rates_for, spreads: dict,
                to_server) -> dict:
    """all_ids: [(id, utc)] di TUTTI i messaggi del periodo (anche foto e servizio), in ordine.
    msgs/parsed: i messaggi con testo come li legge il Radar (con "edit_utc"). signals: RSignal simulati.
    rates_for(sym) → candele M1. to_server(utc) → ora del broker."""
    out = {"messages": len(all_ids), "deleted": 0, "del_after_loss": 0, "del_after_win": 0,
           "edited_after_loss": 0, "edited_after_win": 0, "tp_claims": 0, "fake_tp": [], "notes": [],
           "late": 0, "late_checked": 0}
    ids = sorted(all_ids)
    gaps = []
    for (a, ta), (b, tb) in zip(ids, ids[1:]):
        if b - a > 1:
            out["deleted"] += b - a - 1
            gaps.append((to_server(ta), to_server(tb), b - a - 1))
    done = [x for x in signals if x.status in ("vinto", "perso") and x.exit_t]
    for g0, g1, _n in gaps:
        if g1 - g0 > 12 * 3600:
            continue
        if any(x.status == "perso" and g0 - 1800 <= x.exit_t <= g1 for x in done):
            out["del_after_loss"] += 1
        elif any(x.status == "vinto" and g0 - 1800 <= x.exit_t <= g1 for x in done):
            out["del_after_win"] += 1
    edit_t = {m["id"]: to_server(m["edit_utc"]) for m in msgs if m.get("edit_utc")}
    for x in done:
        e = edit_t.get(x.msg_id)
        if e and e > x.exit_t + 60:
            out["edited_after_loss" if x.status == "perso" else "edited_after_win"] += 1
    by_id = {x.msg_id: x for x in signals if x.parent is None}
    for m, (r, _d) in zip(msgs, parsed):
        if r.get("kind") != "tp_hit":
            continue
        sig = by_id.get(m.get("reply_to"))
        if sig is None:
            prev = [x for x in signals if x.parent is None and x.t <= m["t"] and x.t >= m["t"] - 3 * 86400
                    and not x.status.startswith("ignorato")]
            if r.get("symbol"):
                prev = [x for x in prev if x.symbol.upper().startswith(r["symbol"].upper()[:6])]
            sig = prev[-1] if prev else None
        if sig is None or not sig.tps or sig.status in ("senza prezzi", "ordine mai eseguito", "scaduto") \
                or sig.status.startswith("ignorato"):
            continue
        bars = rates_for(sig.symbol)
        if not bars or bars[-1][0] < m["t"] - 120:
            continue
        out["tp_claims"] += 1
        n, tp = claimed_tp(m["text"], sig.tps)
        ref = sig.entry_p or sig.entry or tp
        tol = tolerance(ref, spreads.get(sig.symbol, 0.0))
        t0 = sig.entry_t or sig.t
        res, _t = outcome(bars, t0, m["t"] + 60, sig.side, sig.sl, tp, tol)
        if res != "tp":
            out["fake_tp"].append({"msg_id": m["id"], "t": m["t"], "symbol": sig.symbol, "side": sig.side,
                                   "tp_n": n, "tp": tp, "sl_first": res == "sl", "signal": sig.msg_id})
    # segnali in ritardo: al momento del messaggio il prezzo aveva già superato il primo TP
    from .parser import first_tp
    from .radar import price_at
    times_of: dict = {}
    for x in signals:
        if x.parent is not None or x.otype != "market" or x.status == "senza prezzi":
            continue
        buy = x.side == "buy"
        tp1 = first_tp(buy, x.tps, x.sl, x.entry, x.entry2)
        bars = rates_for(x.symbol) if tp1 is not None else None
        if not bars:
            continue
        if x.symbol not in times_of:
            times_of[x.symbol] = [b[0] for b in bars]
        px, _i = price_at(bars, times_of[x.symbol], x.t + 1)
        if px is None:
            continue
        out["late_checked"] += 1
        if (buy and px >= tp1) or (not buy and px <= tp1):
            out["late"] += 1
    late_pct = 100 * out["late"] / max(1, out["late_checked"])
    out["late_pct"] = round(late_pct, 1)
    # voto
    score = 100
    fakes = out["fake_tp"]
    score -= min(45, sum(20 if f["sl_first"] else 12 for f in fakes))
    score -= min(32, 8 * out["del_after_loss"])
    score -= min(24, 8 * out["edited_after_loss"] + 2 * out["edited_after_win"])
    pct = 100 * out["deleted"] / max(1, out["messages"] + out["deleted"])
    out["deleted_pct"] = round(pct, 1)
    if pct >= 10:
        score -= 10
    if out["late"] >= 3 and late_pct >= 10:
        score -= 25 if late_pct >= 25 else 15
    out["score"] = max(0, int(score))
    out["verdict"] = verdict(out["score"])
    notes = []
    if fakes:
        sl_first = len([f for f in fakes if f["sl_first"]])
        notes.append(f"Ha scritto «TP preso» {len(fakes)} {'volta' if len(fakes) == 1 else 'volte'} quando il prezzo "
                     "non ci era arrivato" + (f" ({sl_first} di queste aveva preso lo SL)" if sl_first else "") + ".")
    if out["del_after_loss"]:
        notes.append(f"{out['del_after_loss']} volte ha cancellato messaggi subito dopo uno SL "
                     f"(dopo i TP: {out['del_after_win']}).")
    if out["edited_after_loss"]:
        notes.append(f"Ha modificato {out['edited_after_loss']} segnali persi DOPO che erano finiti.")
    if pct >= 10:
        notes.append(f"Cancella molti messaggi: {out['deleted']} ({pct:.0f}%).")
    if out["late"] >= 3 and late_pct >= 10:
        notes.append(f"Manda segnali in ritardo: {out['late']} volte su {out['late_checked']} ({late_pct:.0f}%) "
                     "quando è arrivato il messaggio il prezzo aveva già superato il primo TP.")
    if not notes:
        notes.append("Nessun segno di trucchi: non cancella né corregge i segnali andati male e i TP che annuncia "
                     "sono veri.")
    out["notes"] = notes
    return out


def verdict(score: int) -> str:
    return "Onesto" if score >= 85 else ("Qualche dubbio" if score >= 60 else "Poco affidabile")


def card_text(h: dict, name: str = "") -> str:
    """Testo (HTML Telegram) del voto di onestà."""
    icon = "🟢" if h["score"] >= 85 else ("🟡" if h["score"] >= 60 else "🔴")
    head = f"🕵️ <b>Onestà{' di «' + html.escape(name) + '»' if name else ''}: {h['score']}/100</b> {icon} " \
           f"{html.escape(h['verdict'])}"
    return "\n".join([head] + [f"• {html.escape(n)}" for n in h.get("notes", [])])


async def notify_radar(engine, cid, name, h: dict, path=None):
    """Dopo un'analisi del Radar: se il canale non è onesto ti arriva un messaggio (solo se c'è qualcosa di nuovo)."""
    s = engine.settings.get()
    if not s.get("honesty_watch", True) or h.get("score", 100) >= 60:
        return False
    mine = {int(c["id"]) for c in s.get("tg_channels", []) + s.get("radar_channels", [])} | set(engine.channels)
    if cid not in mine:
        return False                                # canale provato dal cacciatore: lo scarta lui
    path = path or DATA_DIR / "onesta_radar.json"
    try:
        seen = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        seen = {}
    sig = [len(h.get("fake_tp", [])), h.get("del_after_loss", 0), h.get("edited_after_loss", 0)]
    old = seen.get(str(cid))
    if old is not None and all(a <= b for a, b in zip(sig, old)):
        return False                                # niente di nuovo rispetto all'ultimo avviso
    seen[str(cid)] = sig
    try:
        path.write_text(json.dumps(seen), encoding="utf-8")
    except OSError:
        pass
    engine.ui.on_log(f"Onestà di «{name}»: {h['score']}/100 — {h['verdict']}", "warn")
    text = card_text(h, name) + "\n\n<i>Dall'analisi del Radar con i prezzi veri di MetaTrader. Valuta se continuare " \
                                "a fidarti dei risultati che pubblica.</i>"
    return await engine.notifier.send(text)


# ============================================================================ dal vivo
class HonestyWatch:
    """Controlla i canali mentre il programma è acceso. Collegato agli eventi di Telegram del motore."""

    def __init__(self, engine, path=PATH):
        self.engine = engine
        self.path = path
        self.cache: dict[int, collections.OrderedDict] = {}
        self.tasks: set = set()
        try:
            self.events = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.events = []
        self.bars_for = None            # sostituibile nei test: async (simbolo, utc_da) → (candele, offset)

    # ---------------------------------------------------------------- canali osservati
    def watched(self, cid) -> bool:
        if cid in self.engine.channels:
            return True
        s = self.engine.settings.get()
        return any(c.get("id") == cid for c in s.get("radar_channels", []))

    def name(self, cid) -> str:
        s = self.engine.settings.get()
        return self.engine.channels.get(cid) or next((c.get("name") for c in s.get("radar_channels", [])
                                                      if c.get("id") == cid), None) or str(cid)

    def _parse(self, cid, text):
        from .parser import parse_message
        try:
            return parse_message(text, self.engine.settings_for(cid), self.engine.broker_symbols())
        except Exception:       # noqa: BLE001
            return {"kind": "none"}

    def _remember(self, cid, msg_id, utc, text, r):
        c = self.cache.setdefault(cid, collections.OrderedDict())
        c[msg_id] = {"utc": utc, "text": text[:1500], "r": r}
        while len(c) > CACHE:
            c.popitem(last=False)

    def _spawn(self, coro):
        t = asyncio.ensure_future(coro)
        self.tasks.add(t)
        t.add_done_callback(self.tasks.discard)

    # ---------------------------------------------------------------- eventi di Telegram
    def on_new(self, m, cid):
        if not self.engine.settings.get().get("honesty_watch", True) or not self.watched(cid):
            return
        text = (getattr(m, "message", "") or "").strip()
        if not text:
            return
        utc = _utc(m)
        r = self._parse(cid, text)
        self._remember(cid, m.id, utc, text, r)
        if r.get("kind") == "tp_hit":
            self._spawn(self.check_tp(cid, m.id, utc, text, r, getattr(m, "reply_to_msg_id", None)))

    def on_edit(self, m, cid):
        if not self.engine.settings.get().get("honesty_watch", True) or not self.watched(cid):
            return
        text = (getattr(m, "message", "") or "").strip()
        old = self._original(cid, m.id)
        new_r = self._parse(cid, text) if text else {"kind": "none"}
        if old is None or old["r"].get("kind") != "signal":
            if old is None and text:
                self._remember(cid, m.id, _utc(m), text, new_r)
            return
        if time.time() - old["utc"] < GRACE or not _changed(old["r"], new_r):
            return
        self._spawn(self.check_signal(cid, m.id, old, "edited", text))
        self._remember(cid, m.id, old["utc"], text, new_r)

    def on_deleted(self, cid, ids):
        if not self.engine.settings.get().get("honesty_watch", True) or not self.watched(cid):
            return
        for i in ids:
            old = self._original(cid, i)
            if old is not None and old["r"].get("kind") == "signal":
                self._spawn(self.check_signal(cid, i, old, "deleted", ""))

    def _original(self, cid, msg_id) -> dict | None:
        c = self.cache.get(cid) or {}
        if msg_id in c:
            return c[msg_id]
        _k, sig = self.engine.db.by_message(cid, msg_id)
        if sig and sig.get("text"):
            try:
                utc = dt.datetime.fromisoformat(sig["time"]).timestamp()
            except (KeyError, ValueError):
                utc = time.time() - 3600
            return {"utc": utc, "text": sig["text"], "r": self._parse(cid, sig["text"])}
        return None

    # ---------------------------------------------------------------- controlli sui prezzi
    async def _bars(self, raw_symbol, utc_from):
        if self.bars_for is not None:
            return await self.bars_for(raw_symbol, utc_from)
        eng = self.engine
        sym = eng.resolve_symbol(raw_symbol) if raw_symbol else None
        if not sym or eng.bridge is None or not eng.mt5_connected():
            return [], 0, 0.0
        from .chart import fetch, parse_rates
        text, err, now = await fetch(eng.bridge, {"action": "RATES", "symbol": sym, "tf": "M1",
                                                 "from": int(utc_from) - 15 * 3600, "to": 0})
        if err or not now:
            return [], 0, 0.0
        offset = round((now - time.time()) / 900) * 900
        q = await eng._quote(sym)
        spread = max(0.0, q[1] - q[0]) if q else 0.0
        return parse_rates(text or ""), offset, spread

    async def check_signal(self, cid, msg_id, old, kind, new_text):
        """Segnale cancellato o modificato: com'era andato fino a quel momento?"""
        r = old["r"]
        bars, off, spread = await self._bars(r.get("symbol"), old["utc"])
        if not bars:
            return
        t0, now = int(old["utc"] + off), int(time.time() + off)
        entry = r.get("entry") or bars[-1][4]
        tp = (r.get("tps") or [None])[0]
        tol = tolerance(entry, spread)
        res, _t = outcome(bars, t0, now, r["side"], r.get("sl"), tp, tol)
        last = bars[-1][4]
        losing = (last < entry - tol) if r["side"] == "buy" else (last > entry + tol)
        if res == "sl":
            how = "dopo che aveva preso lo Stop Loss"
        elif res == "aperto" and losing:
            how = "mentre era in perdita"
        else:
            return                                  # andato a TP o in guadagno: niente di sospetto
        await self.report(cid, kind, how, old["text"], new_text, r, strong=res == "sl")

    async def check_tp(self, cid, msg_id, utc, text, r, reply_to):
        """«TP preso»: il prezzo vero ci è arrivato davvero?"""
        c = self.cache.get(cid) or {}
        sig = c.get(reply_to) if reply_to else None
        if sig is None and reply_to:
            sig = self._original(cid, reply_to)
        if sig is None:
            cands = [v for k, v in c.items() if v["r"].get("kind") == "signal" and v["utc"] <= utc
                     and v["utc"] >= utc - 3 * 86400]
            if r.get("symbol"):
                cands = [v for v in cands if (v["r"].get("symbol") or "").upper()[:6] == r["symbol"].upper()[:6]]
            sig = cands[-1] if cands else None
        if sig is None or sig["r"].get("kind") != "signal" or not sig["r"].get("tps"):
            return
        sr = sig["r"]
        bars, off, spread = await self._bars(sr.get("symbol"), sig["utc"])
        if not bars:
            return
        n, tp = claimed_tp(text, sr["tps"])
        tol = tolerance(sr.get("entry") or tp, spread)
        res, _t = outcome(bars, int(sig["utc"] + off), int(utc + off) + 60, sr["side"], sr.get("sl"), tp, tol)
        if res == "tp":
            return
        how = "ma il prezzo aveva preso lo Stop Loss" if res == "sl" else "ma il prezzo non ci è mai arrivato"
        await self.report(cid, "fake_tp", how, sig["text"], text, sr, strong=res == "sl", tp_n=n)

    # ---------------------------------------------------------------- registro e avviso
    async def report(self, cid, kind, how, old_text, new_text, r, strong=False, tp_n=None):
        name = self.name(cid)
        ev = {"cid": cid, "channel": name, "kind": kind, "how": how, "t": time.time(), "strong": strong,
              "symbol": r.get("symbol"), "side": r.get("side"), "text": old_text[:500], "new": new_text[:500]}
        self.events = (self.events + [ev])[-500:]
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.events, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            pass
        from .notifier import quote
        what = f"{(r.get('side') or '').upper()} {r.get('symbol') or ''}".strip()
        nm = html.escape(name)
        if kind == "deleted":
            head = f"🕵️ <b>«{nm}» ha cancellato un segnale</b> ({html.escape(what)}) {html.escape(how)}."
        elif kind == "edited":
            head = f"🕵️ <b>«{nm}» ha modificato un segnale</b> ({html.escape(what)}) {html.escape(how)}."
        else:
            head = f"🕵️ <b>«{nm}» ha scritto «TP{tp_n or ''} preso»</b> ({html.escape(what)}) {html.escape(how)}."
        lines = [head, "", "<i>Il segnale com'era:</i>", quote(old_text, 6)]
        if kind == "edited" and new_text:
            lines += ["<i>Com'è adesso:</i>", quote(new_text, 6)]
        elif kind == "fake_tp":
            lines += ["<i>Il messaggio:</i>", quote(new_text, 3)]
        n = len(self.recent(cid, 30))
        lines.append(f"Controllato con i prezzi veri di MetaTrader. Casi così per questo canale negli ultimi 30 "
                     f"giorni: {n}.")
        eng = self.engine
        eng.ui.on_log(f"Onestà: «{name}» — {KIND_TEXT[kind]} {how}", "warn")
        await eng.notifier.send("\n".join(lines))

    def recent(self, cid, days: int = 7) -> list:
        lim = time.time() - days * 86400
        return [e for e in self.events if e.get("cid") == cid and e.get("t", 0) >= lim]


def _utc(m) -> float:
    d = getattr(m, "date", None)
    try:
        return d.timestamp() if d else time.time()
    except (AttributeError, ValueError, OSError):
        return time.time()


def _changed(a: dict, b: dict) -> bool:
    """La modifica cambia la sostanza del segnale (non solo emoji o testo)?"""
    if b.get("kind") != "signal":
        return True                                 # non è più un segnale: l'hanno svuotato
    for k in ("side", "entry", "sl"):
        if a.get(k) != b.get(k):
            return True
    return list(a.get("tps") or [])[:1] != list(b.get("tps") or [])[:1]
