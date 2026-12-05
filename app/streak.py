"""Avviso dopo 3 Stop Loss di fila sullo stesso canale, con il motivo più probabile.

Ogni volta che un'operazione copiata si chiude, il programma tiene il conto per canale:
- uno SL aggiunge 1 (le posizioni dello stesso segnale, una per TP, contano come un segnale solo);
- un TP o un'operazione chiusa in guadagno azzera il conto; il pareggio non cambia niente.
Al 3° SL di fila (e di nuovo al 6°) il programma guarda i dati veri di MetaTrader e cerca il motivo:

  · entrate peggiori di quelle del canale (ritardo, prezzo già scappato) → colpa dell'esecuzione, non del canale
  · SL più stretti del normale movimento del mercato (ATR) o presi «per un soffio» e poi il prezzo va al TP
  · le tue impostazioni stringono lo SL
  · mercato molto più agitato del solito
  · operazioni aperte vicino alle notizie USA (14:30 / 16:00 ora italiana)
  · operazioni contro la tendenza (media a 50 ore)
  · il canale ha insistito più volte nella stessa direzione mentre il mercato andava dall'altra parte
  · il prezzo era arrivato al TP1 e poi è tornato indietro (con il pareggio al TP1 avresti salvato)
  · la storia del canale nel Radar: serie così sono normali per lui oppure non gli erano mai capitate
  · le ultime operazioni vanno molto peggio di prima
  · il canale ha cancellato o modificato messaggi (rilevatore di onestà)

Ogni motivo ha un punteggio in base a quanto è evidente nei dati: si mostrano il principale e al massimo altri due,
più un consiglio. L'avviso arriva nell'app e su Telegram, con i pulsanti per smettere di copiare il canale (le
operazioni già aperte restano gestite) o continuare.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import html
import json
import logging
import statistics
import time
from dataclasses import dataclass

from .config import DATA_DIR

log = logging.getLogger(__name__)
PATH = DATA_DIR / "serie_sl.json"
ALERT_AT = (3, 6)
KEEP = 40                      # risultati ricordati per canale (per vedere se va peggio di prima)


# ============================================================================ conto per canale
class StreakBook:
    """Il conto degli SL di fila per canale, salvato su disco."""

    def __init__(self, path=PATH):
        self.path = path
        self.data = {}
        try:
            self.data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = {}

    def save(self):
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.path)
        except OSError as e:
            log.info("serie SL non salvata: %s", e)

    def ch(self, cid) -> dict:
        return self.data.setdefault(str(cid), {"n": 0, "cases": [], "results": [], "won": [], "lost": []})

    def record(self, cid, key, outcome: str, case: dict | None = None) -> int | None:
        """outcome: «SL», «TP», «win», «loss», «pareggio». Ritorna il numero di SL di fila se va avvisato."""
        c = self.ch(cid)
        k = str(key)
        if outcome in ("TP", "win"):
            if k not in c["won"]:
                c["won"] = (c["won"] + [k])[-60:]
                c["results"] = (c["results"] + [1])[-KEEP:]
            c["n"], c["cases"] = 0, []
            self.save()
            return None
        if outcome not in ("SL", "loss"):
            return None
        if k in c["won"] or k in c["lost"]:         # stesso segnale (altro TP) o segnale già andato a TP1
            return None
        c["lost"] = (c["lost"] + [k])[-60:]
        c["results"] = (c["results"] + [0])[-KEEP:]
        c["n"] += 1
        c["cases"] = (c["cases"] + [dict(case or {}, key=k)])[-6:]
        self.save()
        return c["n"] if c["n"] in ALERT_AT else None

    def cases(self, cid) -> list:
        return list(self.ch(cid)["cases"])

    def results(self, cid) -> list:
        return list(self.ch(cid)["results"])


# ============================================================================ calcoli sui prezzi
def atr(bars: list, n: int = 14) -> list:
    """ATR semplice per ogni candela (None per le prime). bars: (t, o, h, l, c)."""
    out, trs = [], []
    for i, b in enumerate(bars):
        pc = bars[i - 1][4] if i else b[1]
        trs.append(max(b[2] - b[3], abs(b[2] - pc), abs(b[3] - pc)))
        out.append(sum(trs[-n:]) / n if len(trs) >= n else None)
    return out


def ema(values: list, n: int) -> list:
    out, k, e = [], 2 / (n + 1), None
    for v in values:
        e = v if e is None else e + k * (v - e)
        out.append(e)
    return out


def at(bars: list, t: int) -> int | None:
    """Indice dell'ultima candela iniziata prima di t."""
    idx = None
    for i, b in enumerate(bars):
        if b[0] <= t:
            idx = i
        else:
            break
    return idx


def first_hit(bars: list, t0: int, side: str, levels: dict, t1: int | None = None) -> str | None:
    """Quale livello tocca prima il prezzo dopo t0 (es. {"sl": 1.1, "tp": 1.2}). None se nessuno."""
    _ = side
    for b in bars:
        if b[0] < t0 or (t1 is not None and b[0] > t1):
            continue
        hit = [name for name, lv in levels.items() if lv is not None and b[3] <= lv <= b[2]]
        if len(hit) == 1:
            return hit[0]
        if len(hit) > 1:                         # tutti nella stessa candela: per prudenza vince lo SL
            return "sl" if "sl" in hit else hit[0]
    return None


def _ny_news(local_ts: float) -> str | None:
    """Ora vicina alle notizie USA (8:30 e 10:00 di New York = 14:30 e 16:00 in Italia)."""
    try:
        from zoneinfo import ZoneInfo
        ny = dt.datetime.fromtimestamp(local_ts, ZoneInfo("America/New_York"))
    except Exception:       # noqa: BLE001 - senza fusi orari: ora italiana
        ny = dt.datetime.fromtimestamp(local_ts) - dt.timedelta(hours=6)
    if ny.weekday() >= 5:
        return None
    mins = ny.hour * 60 + ny.minute
    for h, m, what in ((8, 30, "14:30"), (10, 0, "16:00")):
        if -10 <= mins - (h * 60 + m) <= 25:
            nfp = ny.weekday() == 4 and ny.day <= 7 and h == 8
            return what + (" (giorno del NFP, i dati sul lavoro USA)" if nfp else "")
    return None


# ============================================================================ i motivi
@dataclass
class Reason:
    key: str
    score: float
    text: str
    who: str            # «esecuzione», «impostazioni», «mercato», «canale», «normale»


def analyze(cases: list, ctx: dict) -> list[Reason]:
    """cases: le operazioni perse (vedi Watcher._case). ctx: dati in più
    {m15: {simbolo: candele}, h1: {...}, m1: {key: candele}, report: stats del Radar, results: [1/0…],
     settings: impostazioni del canale, honesty: [eventi], now: ora del broker}.
    Funzione pura: tutti i dati arrivano da fuori (così si prova senza MetaTrader)."""
    out: list[Reason] = []
    n = len(cases)
    if not n:
        return out
    m15, h1, m1 = ctx.get("m15") or {}, ctx.get("h1") or {}, ctx.get("m1") or {}
    s = ctx.get("settings") or {}

    # 1) entrate peggiori di quelle del canale
    late, saved = [], 0
    for c in cases:
        e, sl, po = c.get("entry"), c.get("sl_signal") or c.get("sl"), c.get("price_open")
        if not (e and sl and po) or abs(e - sl) <= 0:
            continue
        worse = (po - e) if c["side"] == "buy" else (e - po)
        frac = worse / abs(e - sl)
        if frac >= 0.25:
            late.append(frac)
            bars = m1.get(c["key"]) or []
            tp = (c.get("tps") or [None])[0]
            if bars and tp:
                # con l'entrata del canale: arrivava prima al TP1 o allo SL?
                if first_hit(bars, c.get("signal_t") or c["open_t"], c["side"], {"sl": sl, "tp": tp}) == "tp":
                    saved += 1
    if len(late) >= 2 or (late and saved):
        avg = round(100 * sum(late) / len(late))
        txt = (f"Le entrate sono state peggiori di quelle del canale in {len(late)} operazioni su {n}: in media il "
               f"prezzo era già andato avanti del {avg}% della distanza dallo SL. Così lo SL era molto più vicino.")
        if saved:
            txt += (f" Con il prezzo del canale {saved} {'operazione sarebbe arrivata' if saved == 1 else 'operazioni sarebbero arrivate'} "
                    "al TP1: non è colpa del canale ma del ritardo.")
        out.append(Reason("late", 3 + len(late) + 2 * saved, txt, "esecuzione"))

    # 2) SL stretti rispetto al movimento normale (ATR a 15 minuti)
    ratios = []
    for c in cases:
        bars = m15.get(c["symbol"]) or []
        i = at(bars, c["open_t"])
        if i is None:
            continue
        a = atr(bars)[i]
        sl = c.get("sl")
        if a and sl and c.get("price_open"):
            ratios.append(abs(c["price_open"] - sl) / a)
    tight = [r for r in ratios if r < 1.2]
    if len(tight) >= 2:
        out.append(Reason("tight", 2 + len(tight) + (1.2 - min(tight)) * 2,
                          f"Gli SL erano molto stretti: {len(tight)} su {n} erano più vicini del normale movimento del "
                          f"mercato in 15 minuti (in media {statistics.mean(tight):.1f} volte l'ATR). Basta un piccolo "
                          "scossone per prenderli.", "canale"))

    # 3) SL presi per un soffio: dopo lo SL il prezzo è andato al TP
    hunted = 0
    for c in cases:
        bars = m1.get(c["key"]) or []
        tp = (c.get("tps") or [None])[0]
        if bars and tp and c.get("close_t"):
            if first_hit(bars, c["close_t"] + 60, c["side"], {"tp": tp}, c["close_t"] + 6 * 3600) == "tp":
                hunted += 1
    if hunted >= 2 or (hunted and n <= 3 and any(r.key == "tight" for r in out)):
        out.append(Reason("hunted", 3 + 2 * hunted,
                          f"In {hunted} {'operazione' if hunted == 1 else 'operazioni'} il prezzo ha preso lo SL e poi è "
                          "andato comunque al TP1 entro poche ore: l'idea del canale era giusta, lo SL troppo vicino.",
                          "canale"))

    # 4) le tue impostazioni stringono lo SL
    adj = s.get("sl_adjust_points") or 0
    if adj and adj < 0:
        out.append(Reason("settings_sl", 4,
                          f"Le tue impostazioni avvicinano lo SL di {abs(adj)} punti rispetto a quello del canale "
                          "(«Sposta lo SL»): con SL già stretti questo li fa prendere più spesso.", "impostazioni"))

    # 5) TP1 toccato e poi SL: il pareggio avrebbe salvato
    touched = 0
    for c in cases:
        bars = m1.get(c["key"]) or []
        tp = (c.get("tps") or [None])[0]
        if bars and tp and c.get("close_t"):
            if first_hit(bars, c["open_t"], c["side"], {"tp": tp}, c["close_t"]) == "tp":
                touched += 1
    if touched and not s.get("be_on_tp1"):
        out.append(Reason("be", 2 + 2 * touched,
                          f"In {touched} {'operazione' if touched == 1 else 'operazioni'} il prezzo era arrivato al TP1 "
                          "e poi è tornato fino allo SL. Con «Pareggio al TP1» acceso avresti chiuso a zero.",
                          "impostazioni"))

    # 6) mercato più agitato del solito
    hot = []
    for c in cases:
        bars = m15.get(c["symbol"]) or []
        i = at(bars, c["open_t"])
        if i is None:
            continue
        a = atr(bars)
        past = [x for x in a[:i] if x]
        if len(past) >= 50 and a[i]:
            hot.append(a[i] / statistics.median(past))
    big = [h for h in hot if h >= 1.6]
    if len(big) >= 2:
        out.append(Reason("volatile", 2 + len(big) + (max(big) - 1.6),
                          f"Il mercato era molto più agitato del solito: in {len(big)} operazioni su {n} si muoveva "
                          f"{statistics.mean(big):.1f} volte più dei giorni prima. In questi momenti gli SL saltano "
                          "facilmente a tutti i canali.", "mercato"))

    # 7) notizie USA
    news = [(c, _ny_news(c["open_local"])) for c in cases if c.get("open_local")]
    news += [(c, _ny_news(c["close_local"])) for c in cases if c.get("close_local")]
    hits = {}
    for c, w in news:
        if w:
            hits.setdefault(c["key"], w)
    if hits:
        when = sorted(set(hits.values()))
        out.append(Reason("news", 2 + 1.5 * len(hits),
                          f"{len(hits)} {'operazione è stata aperta o chiusa' if len(hits) == 1 else 'operazioni sono state aperte o chiuse'} "
                          f"proprio durante le notizie USA delle {', '.join(when)}: sono i minuti con i movimenti più "
                          "violenti della giornata.", "mercato"))

    # 8) contro la tendenza (media a 50 ore)
    against = 0
    for c in cases:
        bars = h1.get(c["symbol"]) or []
        i = at(bars, c["open_t"])
        if i is None or i < 55:
            continue
        e = ema([b[4] for b in bars], 50)
        up = bars[i][4] > e[i] and e[i] > e[i - 5]
        down = bars[i][4] < e[i] and e[i] < e[i - 5]
        if (c["side"] == "buy" and down) or (c["side"] == "sell" and up):
            against += 1
    if against >= 2:
        out.append(Reason("trend", 2 + against,
                          f"{against} operazioni su {n} andavano contro la tendenza delle ultime ore (prezzo e media a 50 "
                          "ore in direzione opposta): il canale cercava di anticipare un'inversione che non è arrivata.",
                          "canale"))

    # 9) insistenza nella stessa direzione
    same = {}
    for c in cases:
        same.setdefault((c["symbol"], c["side"]), []).append(c)
    for (sym, side), cs in same.items():
        if len(cs) >= 3:
            span = max(x["open_t"] for x in cs) - min(x["open_t"] for x in cs)
            if span <= 2 * 86400:
                out.append(Reason("insist", 3 + len(cs),
                                  f"Il canale ha insistito {len(cs)} volte con {side.upper()} su {sym} in "
                                  f"{max(1, round(span / 3600))} ore mentre il mercato andava dall'altra parte: è "
                                  "testardaggine, non sfortuna.", "canale"))

    # 10) storia del canale nel Radar
    rep = ctx.get("report") or {}
    worst, wr = rep.get("worst_streak"), rep.get("winrate")
    if worst is not None and rep.get("executed"):
        days = rep.get("days") or "?"
        if worst >= n and (wr or 0) >= 45:
            out.append(Reason("normal", 1.5,
                              f"Per questo canale non è una novità: nel Radar ({days} giorni) ha già avuto serie fino a "
                              f"{worst} SL di fila e alla fine ha chiuso con il {wr:.0f}% di operazioni vinte.", "normale"))
        elif worst < n:
            out.append(Reason("new", 3.5,
                              f"Non gli era mai successo: nel Radar ({days} giorni) al massimo aveva perso {worst} volte di "
                              "fila. Può essere un periodo difficile o un cambio di strategia del canale.", "canale"))

    # 11) le ultime vanno peggio di prima
    res = ctx.get("results") or []
    if len(res) >= 15:
        last, before = res[-10:], res[:-10]
        a, b = 100 * sum(last) / len(last), 100 * sum(before) / len(before)
        if b - a >= 20:
            out.append(Reason("worse", 2 + (b - a) / 15,
                              f"Le ultime 10 operazioni di questo canale ne hanno vinte il {a:.0f}%, prima il {b:.0f}%: "
                              "sta andando chiaramente peggio.", "canale"))

    # 12) onestà
    hon = ctx.get("honesty") or []
    if hon:
        out.append(Reason("honesty", 3 + len(hon),
                          f"In questi giorni il canale ha cancellato o modificato {len(hon)} "
                          f"{'messaggio' if len(hon) == 1 else 'messaggi'} di segnali (vedi rilevatore di onestà): "
                          "non sempre i suoi risultati sono quelli che mostra.", "canale"))
    out.sort(key=lambda r: -r.score)
    return out


def advice(reasons: list[Reason]) -> str:
    if not reasons:
        return ("Non trovo un motivo chiaro nei dati: può essere semplice sfortuna. Se vuoi stare tranquillo metti in "
                "pausa il canale per un giorno.")
    top = reasons[0]
    if top.who == "esecuzione":
        return ("👉 Il canale non è il problema: entri in ritardo. Prova «Aspetta il prezzo del canale» (ordini limite) "
                "o una distanza massima dall'entrata più piccola.")
    if top.who == "impostazioni":
        return "👉 Cambia l'impostazione indicata sopra (⚙ accanto al canale): il canale da solo andrebbe meglio."
    if top.who == "mercato":
        return ("👉 È il mercato, non il canale: conviene fermarsi finché le acque si calmano (ad esempio evitando gli "
                "orari delle notizie) e poi ripartire.")
    if top.who == "normale":
        return "👉 Rientra nella normalità di questo canale: di solito si riprende. Puoi continuare a copiarlo."
    return "👉 Il problema sembra il canale: ti consiglio di smettere di copiarlo per un po' e osservarlo solo nel Radar."


def message(name: str, n: int, reasons: list[Reason]) -> str:
    lines = [f"🛑 <b>{n} Stop Loss di fila su «{html.escape(name)}»</b>", "",
             "Ho controllato le operazioni perse con i dati di MetaTrader. Il motivo più probabile:"]
    if reasons:
        lines.append(f"• <b>{html.escape(reasons[0].text)}</b>")
        others = reasons[1:3]
        if others:
            lines += ["", "Pesano anche:"] + [f"• {html.escape(r.text)}" for r in others]
    lines += ["", advice(reasons)]
    return "\n".join(lines)


def plain(text: str) -> str:
    import re
    return html.unescape(re.sub(r"<[^>]+>", "", text))


# ============================================================================ nel programma
class Watcher:
    """Collegato alle chiusure del Notifier: tiene il conto e manda l'avviso."""

    def __init__(self, engine, path=PATH):
        self.engine = engine
        self.book = StreakBook(path)
        self.tasks: set = set()

    def _case(self, p: dict, sig: dict, deals: list, close_px, offset: float) -> dict:
        ds = sorted([d for d in deals if d["pos"] == p["ticket"]], key=lambda d: d["time"])
        ins = [d for d in ds if d["entry"] == 0]
        outs = [d for d in ds if d["entry"] in (1, 2, 3)]
        open_t = ins[0]["time"] if ins else int(p.get("time") or 0) or int(time.time() + offset)
        close_t = outs[-1]["time"] if outs else int(time.time() + offset)
        sig_t = None
        try:
            sig_t = int(dt.datetime.fromisoformat(sig.get("time", "")).timestamp() + offset)
        except (TypeError, ValueError):
            pass
        return {"symbol": p["symbol"], "side": "buy" if str(p.get("side", "")).startswith("buy") else "sell",
                "entry": sig.get("entry"), "sl_signal": sig.get("sl"), "tps": [t for t in (sig.get("tps") or []) if t],
                "price_open": p.get("price_open"), "sl": p.get("sl"), "close_px": close_px,
                "open_t": open_t, "close_t": close_t, "signal_t": sig_t,
                "open_local": open_t - offset, "close_local": close_t - offset}

    async def on_closed(self, p: dict, why: str, profit: float, key, sig: dict, deals: list, close_px, offset=0.0):
        s = self.engine.settings.get()
        if not key or not sig or not s.get("streak_alert", True):
            return
        cid = sig.get("chat_id")
        if cid is None:
            return
        outcome = why if why in ("TP", "SL", "pareggio") else ("win" if profit > 0.005 else
                                                                 ("loss" if profit < -0.005 else "pareggio"))
        if outcome == "SL" and profit > 0.005:          # SL spostato in guadagno: non è una perdita
            outcome = "win"
        n = self.book.record(cid, key, outcome, self._case(p, sig, deals, close_px, offset)
                             if outcome in ("SL", "loss") else None)
        if n:
            t = asyncio.ensure_future(self.alert(int(cid), sig.get("channel") or str(cid), n))
            self.tasks.add(t)
            t.add_done_callback(self.tasks.discard)

    async def gather(self, cid: int, cases: list) -> dict:
        """Prende dal ponte le candele che servono all'analisi (se MetaTrader non risponde, analisi parziale)."""
        eng = self.engine
        ctx = {"m15": {}, "h1": {}, "m1": {}, "settings": eng.settings_for(cid), "results": self.book.results(cid)}
        try:
            from . import radar as R
            rep = R.load_report(cid)
            if rep is not None:
                ctx["report"] = dict(rep.stats, days=rep.days)
        except Exception as e:      # noqa: BLE001
            log.info("serie SL, Radar: %s", e)
        hon = getattr(eng, "honesty", None)
        if hon is not None:
            try:
                ctx["honesty"] = hon.recent(cid, days=7)
            except Exception:       # noqa: BLE001
                pass
        if eng.bridge is None or not eng.mt5_connected():
            return ctx
        from .chart import fetch, parse_rates

        async def rates(sym, tf, a, b):
            try:
                text, err, _now = await fetch(eng.bridge, {"action": "RATES", "symbol": sym, "tf": tf,
                                                         "from": int(a), "to": int(b)})
                return parse_rates(text or "") if not err else []
            except Exception as e:      # noqa: BLE001
                log.info("serie SL, candele %s %s: %s", sym, tf, e)
                return []

        t0 = min(c["open_t"] for c in cases)
        t1 = max(c["close_t"] for c in cases)
        for sym in sorted({c["symbol"] for c in cases}):
            ctx["m15"][sym] = await rates(sym, "M15", t0 - 6 * 86400, t1)
            ctx["h1"][sym] = await rates(sym, "H1", t0 - 8 * 86400, t1)
        for c in cases:
            a = min(c["open_t"], c.get("signal_t") or c["open_t"]) - 120
            ctx["m1"][c["key"]] = await rates(c["symbol"], "M1", a, c["close_t"] + 6 * 3600)
        return ctx

    async def alert(self, cid: int, name: str, n: int):
        cases = self.book.cases(cid)[-n:]
        try:
            ctx = await self.gather(cid, cases)
            reasons = analyze(cases, ctx)
        except Exception as e:      # noqa: BLE001 - l'avviso arriva comunque
            log.warning("serie SL, analisi: %s", e)
            reasons = []
        text = message(name, n, reasons)
        eng = self.engine
        eng.ui.on_log(plain(text), "error")
        alert = getattr(eng.ui, "on_alert", None)
        if alert is not None:
            alert({"kind": "streak", "cid": cid, "name": name, "title": f"{n} Stop Loss di fila", "text": plain(text)})
        await eng.notifier.send(text, buttons=[[{"text": "⏸ Smetti di copiarlo", "callback_data": f"q:p:{cid}"},
                                                {"text": "👌 Continua", "callback_data": f"q:ok:{cid}"}]])


# ============================================================================ pausa di un canale
def pause_channel(engine, cid, why: str = "") -> None:
    pc = dict(engine.settings.get().get("paused_channels") or {})
    pc[str(cid)] = {"since": dt.datetime.now().isoformat(timespec="seconds"), "why": why}
    engine.settings.update({"paused_channels": pc})


def resume_channel(engine, cid) -> bool:
    pc = dict(engine.settings.get().get("paused_channels") or {})
    was = pc.pop(str(cid), None) is not None
    engine.settings.update({"paused_channels": pc})
    return was
