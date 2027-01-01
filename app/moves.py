"""Le regole del capo sui trade aperti (3.99): «se tocca il TP1 metti a pareggio», «quando il prezzo torna alla prima entrata chiudi le
prime e metti a pareggio le altre», «se Mo scrive che siamo in fondo alla zona aggiungi 3 operazioni da 0,01».

rules.py le capisce, le mostra e le salva; qui si controllano i pezzi, si scrivono in italiano, si guarda il prezzo a ogni giro e si
agisce. Una regola sul prezzo scatta una volta sola per trade. Il file non decide niente: fa solo quello che c'è scritto nella regola.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import html
import logging
import time

log = logging.getLogger(__name__)

WHO = {"all": "tutto", "first": "le prime entrate", "added": "le entrate aggiunte", "worst": "le entrate peggiori", "far": "l'operazione col TP più lontano"}
WHO.update({f"tp{i}": f"l'operazione del TP{i}" for i in range(1, 6)})
DO = ("close", "part", "breakeven", "sl", "tp", "add", "cancel")
LATE = 6 * 3600                # dopo tanto un trade chiuso a pareggio è storia vecchia: non ci si rientra
RETRY, EVERY = 24, 5           # MetaTrader non risponde: si riprova per due minuti, come il pareggio automatico


def _n(v, lo, hi) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi


def _g(v) -> str:
    return f"{abs(v):g}".replace(".", ",")


def _usd(v) -> str:
    return "1 dollaro" if abs(v) == 1 else f"{_g(v)} dollari"


# -------------------------------------------------------------------- controllo dei pezzi
def moment(d) -> tuple[dict | None, str]:
    """Il momento di una regola sul prezzo: una cosa sola."""
    if not isinstance(d, dict) or len(d) != 1:
        return None, "non ho capito in che momento farlo"
    k, v = next(iter(d.items()))
    good = {"tp": (1, 10), "back": (-50, 50), "gain": (0.1, 1000), "loss": (0.1, 1000), "near_sl": (0.1, 500), "minutes": (1, 10000),
            "money": (-1e6, 1e6)}.get(k)
    if not good or not _n(v, *good) or k in ("tp", "minutes") and v != int(v) or k == "money" and not v:
        return None, "non ho capito in che momento farlo"
    return {k: int(v) if k in ("tp", "minutes") else round(float(v), 2)}, ""


def action(d: dict) -> tuple[dict | None, str]:
    """Cosa fare sui trade aperti."""
    do = d.get("do")
    if do not in DO:
        return None, "questa cosa non la so fare in quel momento"
    out: dict = {"do": do}
    if do in ("close", "part", "breakeven", "sl", "tp"):
        out["who"] = d.get("who") or "all"
        if not isinstance(out["who"], str) or out["who"] not in WHO:
            return None, "non ho capito su quali operazioni"
    if do == "part":
        if not _n(d.get("percent"), 1, 99):
            return None, "mi manca la percentuale"
        out["percent"] = round(float(d["percent"]), 1)
    if do == "sl":
        x = d.get("sl")
        k, v = next(iter(x.items())) if isinstance(x, dict) and len(x) == 1 else (None, None)
        if not (k == "tp" and _n(v, 1, 10) and v == int(v) or k == "entry" and _n(v, -500, 500)):
            return None, "non ho capito dove mettere lo SL"
        out["sl"] = {k: int(v) if k == "tp" else round(float(v), 2)}
    if do == "tp":
        if not _n(d.get("tp"), 1, 10) or d["tp"] != int(d["tp"]):
            return None, "non ho capito a quale TP"
        out["tp"] = int(d["tp"])
    if do == "add":
        t = d.get("tps")
        if not isinstance(t, list) or not 1 <= len(t) <= 10 or not all(_n(x, 1, 10) and x == int(x) for x in t):
            return None, "dimmi quante operazioni aggiungere e a quali TP"
        out["tps"] = sorted(int(x) for x in t)
        if d.get("lot") is not None:
            if not _n(d["lot"], 0.01, 100) or abs(round(d["lot"], 2) - d["lot"]) > 1e-9:
                return None, "il lotto delle operazioni in più non va bene (il minimo è 0,01)"
            out["lot"] = round(float(d["lot"]), 2)
    return out, ""


# -------------------------------------------------------------------- in italiano
def when_text(at: dict, ccy: str) -> str:
    from .notifier import money
    k, v = next(iter(at.items()))
    if k == "tp":
        return f"il prezzo tocca il TP{v}"
    if k == "back":
        return "il prezzo va contro e poi torna " + ("al prezzo delle prime entrate" if not v else
                                                     f"fino a {_usd(v)} {'oltre le' if v > 0 else 'dalle'} prime entrate")
    if k == "gain":
        return f"il prezzo va a favore di {_usd(v)}"
    if k == "loss":
        return f"il prezzo va contro di {_usd(v)}"
    if k == "near_sl":
        return f"il prezzo arriva a {_usd(v)} dallo SL"
    if k == "minutes":
        return f"il trade è aperto da {v} minuti"
    return f"il trade aperto arriva a {money(v, ccy)}"


def do_text(r: dict) -> str:
    do, who = r["do"], WHO.get(r.get("who", "all"), "tutto")
    if do == "close":
        return "chiudo tutto il trade" if who == "tutto" else f"chiudo {who}" + (" (mai l'ultima)" if r["who"] == "far" else "")
    if do == "part":
        return f"chiudo il {_g(r['percent'])}% " + ("del trade" if who == "tutto" else "del" + who if who.startswith("l'") else "delle " + who[3:])
    if do == "breakeven":
        return f"metto a pareggio {who}"
    if do == "sl":
        k, v = next(iter(r["sl"].items()))
        where = f"al TP{v}" if k == "tp" else "all'entrata" if not v else f"a {_usd(v)} dall'entrata, dalla parte " + (
            "del guadagno" if v > 0 else "della perdita")
        return f"sposto lo SL {where}" + ("" if who == "tutto" else f" ({who})")
    if do == "tp":
        return f"sposto il TP al TP{r['tp']}" + ("" if who == "tutto" else f" ({who})")
    if do == "add":
        n = len(r["tps"])
        return ("aggiungo 1 operazione" if n == 1 else f"aggiungo {n} operazioni") + (f" da {_g(r['lot'])}" if r.get("lot") else " con lo stesso lotto") \
            + " a " + ", ".join(f"TP{x}" for x in r["tps"])
    return "cancello gli ordini in attesa"


# -------------------------------------------------------------------- prezzo e azioni
class Moves:
    def __init__(self, rules):
        self.rules, self.eng = rules, rules.eng
        self.mem: dict = {}                   # (regola, segnale) → {"in": prezzo già oltre, "dip": quanto è andato contro, "retry": …}
        self.heard: dict = {}                 # (regola, messaggio) già fatto

    @staticmethod
    def rk(r: dict) -> str:
        return f"{r['id']}:{int(r.get('t') or 0)}"

    def open(self) -> dict:
        """Segnali con posizioni aperte: numero → posizioni."""
        out: dict = {}
        for p in self.eng.my_positions():
            k = self.eng.db.key_for(p["ticket"], p.get("comment", ""))
            if k is not None and self.eng.db.get(k):
                out.setdefault(k, []).append(p)
        return out

    def facts(self, key, items: list) -> dict:
        """Quello che serve per guardare un trade: prezzo, prima entrata, TP in ordine, SL."""
        sig = self.eng.db.get(key)
        buy = items[0]["side"] == "buy"
        sgn = 1 if buy else -1
        adds = set(sig.get("add_tickets") or [])
        first = [p["price_open"] for p in items if p["ticket"] not in adds]
        if first and sig.get("ref") is None:                  # la peggiore delle prime: tornati lì, nessuna è in perdita
            sig["ref"] = max(first) if buy else min(first)
            self.eng.db.save()
        ref = sig.get("ref") or sig.get("entry") or items[0]["price_open"]
        px = items[0]["price_current"]
        dip = max(0.0, sgn * (ref - px))
        if dip >= float(sig.get("dip") or 0) + 0.5:           # resta scritto: vale anche se riavvii il programma
            sig["dip"] = round(dip, 2)
            self.eng.db.save()
        tps = sorted({float(x) for x in (sig.get("tps") or []) if isinstance(x, (int, float)) and x}, reverse=not buy)
        sl = next((p["sl"] for p in items if p.get("sl") and sgn * (ref - p["sl"]) > 0), None)
        base = sig.get("sl") or sl
        try:
            mins = (time.time() - dt.datetime.fromisoformat(sig["time"]).timestamp()) / 60
        except (KeyError, TypeError, ValueError):
            mins = 0
        return {"sig": sig, "sgn": sgn, "px": px, "ref": ref, "tps": tps, "sl": sl, "mins": mins, "money": sum(p.get("profit") or 0 for p in items),
                "arm": 0.15 * abs(ref - base) if base else ref * 0.0003, "dip": dip}

    @staticmethod
    def inside(at: dict, f: dict) -> bool:
        k, v = next(iter(at.items()))
        go = f["sgn"] * (f["px"] - f["ref"])                  # quanto è a favore
        if k == "tp":
            return len(f["tps"]) >= v and f["sgn"] * (f["px"] - f["tps"][v - 1]) >= 0
        if k in ("back", "gain"):
            return go >= v - 1e-9
        if k == "loss":
            return -go >= v - 1e-9
        if k == "near_sl":
            return bool(f["sl"]) and f["sgn"] * (f["px"] - f["sl"]) <= v + 1e-9
        if k == "minutes":
            return f["mins"] >= v
        return f["money"] >= v if v > 0 else f["money"] <= v

    def already(self, r: dict) -> bool:
        """Regola nuova: per un trade aperto adesso il momento è già arrivato?"""
        if "at" not in r:
            return False
        for key, items in self.open().items():
            f = self.facts(key, items)
            if r.get("cid") is not None and str(f["sig"].get("chat_id")) != str(r["cid"]):
                continue
            if self.inside(r["at"], f) and ("back" not in r["at"] or float(f["sig"].get("dip") or 0) >= f["arm"]):
                return True
        return False

    def seed(self, r: dict, cid=None):
        """Regola riaccesa: per i trade già aperti non parte in quel momento, aspetta che succeda di nuovo. Con cid solo quelli di quel canale."""
        for key in self.open():
            if cid is not None and str((self.eng.db.get(key) or {}).get("chat_id")) != str(cid):
                continue
            self.mem[self.rk(r), key] = {"in": True, "dip": 0.0}

    def _taken(self, key, f: dict, prev: dict, now: set) -> int:
        """Il TP più lontano preso da una posizione appena chiusa da MetaTrader (il prezzo può averlo toccato solo per un attimo)."""
        best = 0
        for t, p in prev.items():
            if t in now or not p.get("tp") or t in self.eng._closed_here or self.eng.db.key_for(t, p.get("comment", "")) != key:
                continue
            gap = abs(p["price_current"] - p["tp"])
            if gap >= abs(p["price_current"] - p["price_open"]) or p.get("sl") and gap >= abs(p["price_current"] - p["sl"]):
                continue                                      # più vicina all'entrata o allo SL: non era il TP
            s = self.eng.pos_settings(p)
            tol = (abs(float(s.get("tp_adjust_points") or 0)) + 1) * (self.eng._point(p["symbol"]) or 0.01)
            best = max(best, sum(1 for x in f["tps"] if f["sgn"] * (p["tp"] - x) >= -tol))
        return best

    # ---------------------------------------------------------------- dopo il TP1 e il pareggio (4.06)
    def _finished(self, prev: dict, now: set):
        """L'ultima posizione di un segnale si è chiusa: da sola, a pareggio? Allora se il canale aggiunge si può rientrare (late)."""
        eng, shut = self.eng, {}
        for t, p in prev.items():
            k = eng.db.key_for(t, p.get("comment", "")) if t not in now else None
            if k is not None:
                shut.setdefault(k, []).append(p)
        if not shut:
            return
        live = self.open()
        for k, ps in shut.items():
            sig = eng.db.get(k)
            if not sig or k in live:
                continue
            p, sgn = ps[-1], 1 if ps[-1]["side"] == "buy" else -1
            sl, px, ours = p.get("sl"), p.get("price_current") or 0, time.time() - eng._closed_here.get(p["ticket"], 0) < 60
            size = abs(p["price_open"] - (sig.get("sl") or p["price_open"]))
            if ours or not sl or sgn * (sl - p["price_open"]) < 0 or sgn * (px - sl) > 0.3 * size:
                continue                                      # chiusa da te, da Mo, in guadagno o in perdita: il trade è finito
            sig["even"] = {"t": time.time(), "side": p["side"], "symbol": p["symbol"], "open": p["price_open"], "lots": p["volume"]}
            eng.db.save()

    def ended(self, r: dict, cid):
        """Mo ha scritto «breakeven» o «chiudete»: da qui in poi, se quel trade si chiude, non ci si rientra."""
        from .rules import KINDS
        eng, sgn = self.eng, 0
        keys = [k for k, x in eng.db.data["signals"].items() if x.get("chat_id") == cid]
        sig = eng.db.get(max(keys, key=int)) if keys else None
        if not sig or sig.get("said_end"):
            return
        sgn = 1 if sig.get("side") == "buy" else -1
        first = sig.get("ref") or sig.get("entry")
        lv = r.get("new_sl") if r.get("new_sl") is not None else r.get("also_new_sl")
        if KINDS.get(r.get("kind"), r.get("kind")) in ("breakeven", "close") or r.get("also_breakeven") or lv is not None and first and sgn * (lv - first) >= 0:
            sig["said_end"] = True
            eng.db.save()

    async def late(self, cid) -> tuple:
        """Niente di aperto e il canale aggiunge entrate: (segnale, "") se ci si può rientrare, (segnale, perché no), (None, "") se non c'è un trade recente.
        Si può solo se il TP1 è stato preso, il resto si è chiuso da solo a pareggio, e il prezzo non è mai arrivato al TP2 o allo SL."""
        eng = self.eng
        keys = [k for k, x in eng.db.data["signals"].items() if x.get("chat_id") == cid]
        key = int(max(keys, key=int)) if keys else None
        sig = eng.db.get(key) if key is not None else None
        try:
            t = dt.datetime.fromisoformat(sig["time"]).timestamp()
        except (KeyError, TypeError, ValueError):
            return None, ""
        if not sig.get("tickets") or time.time() - t > LATE:
            return None, ""
        if sig.get("said_end"):
            return key, "il canale aveva già detto di mettere il pareggio o di chiudere, quel trade è finito"
        tps = sorted({float(x) for x in (sig.get("tps") or []) if isinstance(x, (int, float)) and x}, reverse=sig.get("side") == "sell")
        if not sig.get("even") or not sig.get("sl") or len(tps) < 2 or sig.get("rule_added") or sig.get("zone_added"):
            return key, "quel trade è già finito"
        await eng.radar.clock()
        bars, step = await eng.radar.bars(sig["even"]["symbol"], t)
        bars = [b for b in bars if b[0] + step > t]
        if not bars or time.time() - bars[-1][0] > 5 * step + 120:
            return key, "non riesco a leggere il grafico, e senza non so se il prezzo è già arrivato al TP2"
        sgn = 1 if sig["even"]["side"] == "buy" else -1
        best, worst = (max(b[2] for b in bars), min(b[3] for b in bars)) if sgn > 0 else (min(b[3] for b in bars), max(b[2] for b in bars))
        if sgn * (best - tps[1]) >= 0:
            return key, "il prezzo era già arrivato al TP2, quel trade è finito"
        if sgn * (worst - float(sig["sl"])) <= 0:
            return key, "il prezzo era già arrivato allo Stop Loss, quel trade è finito"
        if int(sig.get("tp_seen") or 0) < 1 and sgn * (best - tps[0]) < 0:
            return key, "il TP1 non è stato preso"
        return key, ""

    async def watch(self, prev: dict):
        """A ogni giro (circa un secondo): quali regole sul prezzo scattano. Prima si guardano tutte, poi si agisce."""
        rows = self.rules.active("price")
        trades = self.open()
        now = {p["ticket"] for p in self.eng.my_positions()}
        for m in [m for m in self.mem if m[1] not in trades]:
            self.mem.pop(m)
        self._finished(prev or {}, now)
        if not rows:
            return
        for key, items in trades.items():
            f = self.facts(key, items)
            hit = self._taken(key, f, prev or {}, now)
            if hit > int(f["sig"].get("tp_seen") or 0):
                f["sig"]["tp_seen"] = hit
                self.eng.db.save()
            go = []
            for r in rows:
                rk, at = self.rk(r), r["at"]
                m = self.mem.setdefault((rk, key), {"in": False, "dip": float(f["sig"].get("dip") or 0)})
                if rk in (f["sig"].get("ruled") or []):
                    again = m.get("retry")
                    if again and time.monotonic() - again["t"] >= EVERY:
                        go.append(r)
                    continue
                was, m["in"] = m["in"], self.inside(at, f)
                m["dip"] = max(m["dip"], f["dip"])
                event = m["in"] and not was or at.get("tp", 99) <= hit
                if "back" in at and event:
                    event, m["dip"] = m["dip"] >= f["arm"], 0.0
                if event and await self.rules._true(r, f["sig"], trade=(key, items)):
                    go.append(r)
            gone: set = set()
            for r in go:
                await self._fire(r, key, gone)

    async def _fire(self, r: dict, key, gone: set):
        eng, rk, sig, what = self.eng, self.rk(r), self.eng.db.get(key), self.rules.text(r)
        m = self.mem[rk, key]
        again = m.pop("retry", None)
        if not again:
            if r["do"] != "add":                              # prima si segna: non può partire due volte
                sig["ruled"] = list(sig.get("ruled") or []) + [rk]
                eng.db.save()
            eng.ui.on_log(f"Regola tua sul segnale #{key}: {what}", "trade")
        try:
            out = await self.do(r, key, gone)
        except Exception as e:      # noqa: BLE001
            log.exception("regola sul trade")
            out = [f"ERRORE {e}"]
        if r["do"] == "add" and any(x.startswith(("APERTO", "ERRORE", "[PROVA")) for x in out):      # ERRORE: potrebbe averla aperta
            sig = eng.db.get(key) or sig
            sig["ruled"] = list(sig.get("ruled") or []) + [rk]
            eng.db.save()
        bad = [x for x in out if x.startswith(("RIFIUTATO", "ERRORE", "NON eseguito")) or "pareggio non messo" in x]
        ok = any(x.startswith(("OK", "APERTO", "[PROVA")) for x in out)
        if again is None or ok:
            for x in out:
                eng.ui.on_log(f"  → {x}", "trade")
        n = (again or {}).get("n", 0) + 1
        if bad and r["do"] != "add" and n <= RETRY:
            m["retry"] = {"t": time.monotonic(), "n": n}
        elif bad and r["do"] != "add":
            eng.ui.on_log(f"⚠ Segnale #{key}: non sono riuscito a seguire la regola «{what}», controllalo tu", "warn")
        if ok or not again or n > RETRY:
            self._say(what, out, [] if ok else bad)

    def _say(self, what: str, out: list, bad):
        from .buddy import _clean
        line = f"📏 {html.escape(what, False)}" + (f"\n⚠️ {html.escape(_clean(str(bad[0])), False)}" if bad else "")
        self.eng.buddy.event(f"È scattata una regola che il capo aveva scritto: «{what}». Risultato: {_clean('; '.join(map(str, out)))}", line, line)

    def _pick(self, who: str, key, gone=()) -> list:
        sig = self.eng.db.get(key) or {}
        adds = set(sig.get("add_tickets") or [])
        items = [p for p in self.open().get(key, []) if p["ticket"] not in gone]
        if who == "first":
            return [p for p in items if p["ticket"] not in adds]
        if who == "added":
            return [p for p in items if p["ticket"] in adds]
        if who == "worst":
            groups = self.eng._level_groups(items)
            return groups[0] if len(groups) > 1 else []
        if who == "far":                                      # senza TP = il più lontano
            return sorted(items, key=lambda p: abs(p["tp"] - p["price_open"]) if p.get("tp") else float("inf"))[-1:]
        if who.startswith("tp"):
            return [p for p in items if self.eng._tp_slot(p, sig) == int(who[2:])]
        return items

    async def do(self, r: dict, key, gone: set, s: dict | None = None) -> list[str]:
        """Fa quello che dice la regola su un trade. Ritorna le righe per il registro."""
        from .engine import level_problem
        eng, sig, do = self.eng, self.eng.db.get(key) or {}, r["do"]
        if do == "cancel":
            mine = [o["ticket"] for o in eng.my_orders() if eng.db.key_for(o["ticket"], o.get("comment", "")) == key]
            return await eng.cancel(mine) if mine else ["nessun ordine in attesa"]
        if do == "add":
            return await eng._add_now(key, s or eng.settings_for(sig.get("chat_id")), legs=(r["tps"], r.get("lot")))
        items = self._pick(r.get("who", "all"), key, gone)
        if not items:
            return [f"segnale #{key}: niente da fare, non ho aperte {WHO[r.get('who', 'all')]}" if r.get("who", "all") != "all" else f"segnale #{key}: niente di aperto"]
        tickets = [p["ticket"] for p in items]
        if do == "close" and r.get("who") == "far" and len(self._pick("all", key, gone)) == 1:
            if eng._cents(items[0]) < 2:
                return [f"segnale #{key}: resta una sola operazione da 0,01, la lascio aperta"]
            return await eng._take_one(key, items, eng.pos_settings(items[0]), 50)      # una sola ma più grande: si divide
        if do == "close":
            out = await eng.close(tickets, 100)
            gone.update(t for t, x in zip(tickets, out) if x.startswith("OK"))
            return out
        if do == "part":
            return await eng._take_one(key, items, eng.pos_settings(items[0]), r["percent"])
        if do == "breakeven":
            return await eng.breakeven(tickets, channel=True)
        f = self.facts(key, items)
        kind, v = ("tp", r["tp"]) if do == "tp" else next(iter(r["sl"].items()))
        if kind == "tp" and len(f["tps"]) < v:
            return [f"segnale #{key}: non ha il TP{v}"]
        out = []
        for p in items:
            lv = f["tps"][v - 1] if kind == "tp" else round(p["price_open"] + f["sgn"] * v, 5)
            if do == "sl" and p.get("sl") and f["sgn"] * (lv - p["sl"]) <= 0:
                out.append(f"#{p['ticket']}: lo SL è già lì o meglio, non lo allargo")
                continue
            why = level_problem("move_sl" if do == "sl" else "move_tp", p, lv)
            out += [f"NON eseguito #{p['ticket']}: {lv:g} non va bene ({why})"] if why else await eng.modify([p["ticket"]], **{do: lv})
        return out

    # ---------------------------------------------------------------- quando scrive Mo
    async def before(self, r: dict, text: str, cid, reply_id, s: dict) -> tuple[dict, list, bool]:
        """Un messaggio di Mo già letto: (lettura, [(regola, trade)] da fare, True se prendono il posto di quello che farebbe il programma)."""
        from .rules import KINDS
        kind, rules = r.get("kind"), self.rules
        main = KINDS.get(kind, kind)
        names = [("message", None)] + ([(main, None)] if main not in (None, "none", "ignore") else []) \
            + [(on, flag) for on, flag in (("breakeven", "also_breakeven"), ("add_entry", "also_add")) if r.get(flag)]
        rows = [(x, flag) for on, flag in names for x in rules.active(on)
                if on == "message" or x["do"] in DO and "who" in x or x["do"] in ("add", "cancel") or x["do"] == "skip" and rules.on_trade(x)]
        if kind == "signal" or not rows:
            return r, [], False
        trades, keys = self.open(), []
        for _k, it in self.eng._targets(cid, reply_id, r.get("symbol"), s, before=r.get("_t"), keys=r.get("_ai_keys")):
            k = self.eng.db.key_for(it["ticket"], it.get("comment", ""))
            if k in trades and k not in keys:
                keys.append(k)
        todo, instead, seen, back = [], False, set(), None
        if not keys and isinstance(r.get("own"), list) and any(x["do"] == "add" for x, _f in rows) \
                and not any(self.eng.db.get(k).get("chat_id") == cid for k in trades):
            back, no = await self.late(cid)                   # niente di aperto: TP1 preso e il resto chiuso a pareggio?
            trades = {**trades, back: []} if back is not None else trades
        for x, flag in rows:
            # aprire operazioni per una frase: solo se il significato l'ha confermato Claude, le parole da sole non bastano
            if x["id"] in seen or x["do"] == "add" and x["if"].get("says") and not isinstance(r.get("own"), list):
                continue
            mine = [k for k in ([max(keys)] if x["do"] == "add" and keys else [back] if x["do"] == "add" and back is not None else keys) if await rules._true(x, r, text, trade=(k, trades[k]))]
            if not mine:
                continue
            seen.add(x["id"])
            todo.append((dict(x, _no=no) if back is not None and no else x, mine))
            if x["do"] == "add":                              # le aggiunge la regola: non anche il programma
                r = dict(r, also_add=False)
                instead = instead or main == "add_entry"
            elif x["on"] != "message" and not x.get("also"):
                if flag:
                    r = dict(r, **{flag: False})
                else:
                    instead = True
        return r, todo, instead

    async def after(self, todo: list, cid, msg_id, s: dict) -> list[str]:
        """Fa le regole trovate da before."""
        eng, out, gone = self.eng, [], set()
        for x, keys in todo:
            rk, what = self.rk(x), self.rules.text(x)
            if (rk, cid, msg_id) in self.heard:               # messaggio corretto dal canale: già fatto
                continue
            self.heard[rk, cid, msg_id] = True
            while len(self.heard) > 1000:
                self.heard.pop(next(iter(self.heard)))
            if x["do"] == "skip":
                out.append(f"NON eseguito: è una tua regola («{what}»)")
                continue
            if out:
                await self.fresh()
            out.append(f"regola tua: {what}")
            if x.get("_no"):
                out.append(f"segnale #{keys[0]}: non aggiungo entrate, {x['_no']}")
                continue
            for key in keys:
                sig = eng.db.get(key) or {}
                last = (sig.get("ruled_at") or {}).get(rk)
                if x["do"] == "add" and (last or sig.get("rule_added")):      # anche se due regole dicono di aggiungere: mai il doppio
                    out.append(f"segnale #{key}: già aggiunte, lo faccio una volta sola per trade")
                    continue
                if x["do"] == "part" and last and time.time() - last < 60 * int(s.get("take_again_min", 10)):
                    out.append(f"segnale #{key}: già fatto da poco, non chiudo un altro pezzo")
                    continue
                got = await self.do(x, key, gone, s)
                if any(y.startswith(("OK", "APERTO", "ERRORE")) for y in got):
                    sig = eng.db.get(key) or sig
                    sig["ruled_at"] = dict(sig.get("ruled_at") or {}, **{rk: time.time()})
                    if x["do"] == "add":
                        sig["rule_added"] = True
                    eng.db.save()
                out += got
        return out

    async def fresh(self):
        """Dopo un ordine MetaTrader ci mette un attimo ad aggiornare le posizioni."""
        if self.eng.bridge is not None:
            await asyncio.sleep(1.2)
            self.eng.state = self.eng.bridge.read_state() or self.eng.state
