"""«Rivedi i messaggi di prima» (parte del Diario, TEMPORANEA come lui): prende gli ultimi messaggi del canale e li fa
leggere a Claude come se arrivassero adesso, uno alla volta e in ordine. NON esegue niente e non tocca MetaTrader.

Usa un Claude separato da quello che copia i segnali. Le operazioni aperte in quel momento sono ricostruite dai messaggi
(segnale → pareggio → chiuso) e, se MetaTrader è collegato, dal prezzo di allora candela per candela (4.05): TP, SL e ritorno
all'entrata sono quelli veri, anche se il canale scrive «TP2 about to hit». Senza grafico valgono i TP che dice il canale.
"""
from __future__ import annotations

import datetime as dt
import logging
import re
import threading
import time

from .channels import HUSTLE, is_hustle, ratio
from .claude_reader import RECENT, RECENT_HOURS
from .moves import LATE
from .radar import levels
from .settings import for_channel
from .story import Story
from .parser import LEVELS_WAIT, complete_signal, describe, find_duplicate, fingerprint, parse_message

log = logging.getLogger(__name__)
QUIET = ("none", "ignore", "tp_hit")
BEFORE = 30                 # messaggi ancora più vecchi, solo per sapere cosa c'era aperto (li legge il programma)
TRADE_LIFE = 6 * 3600       # un segnale senza più notizie dopo 6 ore si considera finito
PRICED_LIFE = 24 * 3600     # con il prezzo si sa quando finisce davvero
# «TP2 about to hit», «TakeProfit 1 let's get it done», «TP2 COME ONNN»: lo spera, non è preso
_TP_HOPE = re.compile(r"\b(?:about\s+to|let'?s?|lets|come\s+on+|almost|soon|close\s+to|near\w*|next|waiting|wait|going\s+to|gonna|will|ready|quasi|manca\w*)\b", re.I)
_TP_DONE = re.compile(r"(?:\btp|take\s*profits?)\s*(\d)\b[^\n]{0,25}?(?:check|hit|done|smash|✅|✔|preso)", re.I)


# parole e numeri che possono contare: senza nessuno di questi è un saluto o un «booom», e non serve consumare Claude (misurato sui messaggi veri di Mo)
_COUNTS = re.compile(
    r"\d{3,}|\b(?:buy\w*|sell\w*|long|short|sl|stop\w*|tps?\d?|targets?|profit\w*|clos\w*|half|be|break\w*|even|risk\w*|entr\w*|enter\w*|add\w*|"
    r"zone\w*|layer\w*|out|exit\w*|hold\w*|trail\w*|mov\w*|cancel\w*|delet\w*|remov\w*|now+|secur\w*|milk\w*|partial\w*|posi\w*|trades?|lots?|fill\w*|"
    r"plac\w*|limit\w*|pips?|tak\w*|took|cut\w*|gold|xau\w*|signal\w*|again|another|re-?ent\w*|safe\w*|protect\w*|reduc\w*|let|run\w*|keep\w*|scal\w*|"
    r"open\w*|hit|all|wait\w*|manag\w*|chiud\w*|vend\w*|compr\w*|pareggio|aggiung\w*)\b", re.I)


def small_talk(text: str, words=()) -> bool:
    """Solo un commento? words = le parole delle regole del capo: quelle contano sempre."""
    low = text.lower()
    return not _COUNTS.search(text) and not any(w.lower() in low for w in words)


def tps_of(r: dict, s: dict) -> list:
    """I TP del segnale che le impostazioni copiano."""
    t = [x for x in r.get("tps") or [] if isinstance(x, (int, float))]
    pick = s.get("tp_pick") or []
    if pick:
        return [t[n - 1] for n in pick if 0 < n <= len(t)] or t[-1:]
    return t[:s["max_tps"]] if s.get("max_tps") else t


class Tape:
    """Le operazioni del canale ricostruite dai messaggi."""

    def __init__(self, s: dict, story=None, hustle: bool = False, candles=None):
        """story(trade) → Story: con quella si vede cosa avrebbero fatto anche le regole, posizione per posizione.
        candles(trade) → ([(ora, apertura, massimo, minimo, chiusura)], secondi): il prezzo vero di allora, se c'è."""
        self.candles = candles or (lambda _t: ([], 60))
        self.story, self.hustle = story or (lambda _t: None), hustle
        self.s, self.trades, self.waiting, self.recent = s, [], None, []
        self.late = None                       # l'ultimo trade, se dopo il TP1 si è chiuso da solo a pareggio

    def context(self, now: float, reply: str | None) -> dict:
        self.advance(now)
        self.trades = [t for t in self.trades if now - t["t"] < (PRICED_LIFE if t.get("bars") else TRADE_LIFE)]
        if self.waiting and now - self.waiting["t"] > LEVELS_WAIT:
            self.waiting = None
        ctx = {"trades": [{"side": t["side"], "symbol": t["symbol"], "entry": t["entry"], "sl": t["sl"], "tps": t["tps"],
                           "positions": len(t["st"].pos) if t.get("st") else max(1, len(tps_of(t, self.s)) - t["seen"]), "pending": 0,
                           "age": int((now - t["t"]) / 60), "tp_seen": t["seen"],
                           "took": None if t["took"] is None else int((now - t["took"]) / 60), **self._now(t)}
                          for t in reversed(self.trades[-4:])],
               "recent": [{"ago": int((now - j["t"]) / 60), "text": j["text"], "kind": j["kind"], "done": j["done"]}
                          for j in self.recent if now - j["t"] < RECENT_HOURS * 3600][-RECENT:]}
        if self.waiting:
            ctx["waiting"] = {"text": self.waiting["text"], "ago": int(now - self.waiting["t"])}
        if reply:
            ctx["reply"] = reply
        return ctx

    def describe(self) -> list[str]:
        def num(x):
            return f"{x:g}" if isinstance(x, (int, float)) else "?"

        def rest(t):
            st = t.get("st")
            if not st:
                return f", SL {num(t['sl'])}" + (f", TP{t['seen']} preso" if t["seen"] else "")
            return (f": {'resta' if len(st.pos) == 1 else 'restano'} {st._names(st.pos)}, SL {num(t['sl'])}" + (f", TP{t['seen']} preso" if t["seen"] else "")
                    + (f", prezzo {num(st.price)}" if st.price is not None else ""))
        return [f"{str(t['side']).upper()} da {num(t['entry'])}{rest(t)}" for t in reversed(self.trades[-4:])]

    @staticmethod
    def _now(t: dict) -> dict:
        """Prezzo e posizioni di quel momento, come li vede Claude quando copia davvero."""
        st = t.get("st")
        if not st or st.price is None:
            return {}
        return {"price": st.price, "each": [{"lots": p["volume"], "open": p["price_open"], "tp": p["tp"],
                                             "gain": round(st.sgn * (st.price - p["price_open"]) * p["volume"] * 100, 2)} for p in st.pos]}

    # ---------------------------------------------------------------- il prezzo di allora
    def advance(self, now: float):
        """Porta avanti le operazioni con le candele finite prima di adesso; quello che succede si scrive sulla riga del segnale."""
        for t in list(self.trades):
            while t.get("bars") and t["st"].pos and t["i"] < len(t["bars"]) and t["bars"][t["i"]][0] + t["step"] <= now:
                b = t["bars"][t["i"]]
                t["i"] += 1
                for text in self._candle(t, b):
                    when = dt.datetime.fromtimestamp(b[0] + t["step"])
                    day = when.date() != dt.datetime.fromtimestamp(t["t"]).date()
                    t["log"].append(f"{when:%d/%m %H:%M}" if day else f"{when:%H:%M}")
                    t["log"][-1] += f" · {text}"
            if t.get("bars"):
                self._settle(t)

    def _candle(self, t: dict, b: tuple) -> list[str]:
        """Una candela: prima lo SL (come nel radar), poi i TP, poi il ritorno all'entrata e le regole sul prezzo."""
        st, s, out = t["st"], self.s, []
        g = st.sgn
        hi, lo = (b[2], b[3]) if g > 0 else (b[3], b[2])
        hit = [p for p in st.pos if g * (lo - p["sl"]) <= 0]
        if hit:
            even = all(g * (p["sl"] - p["price_open"]) >= -0.5 for p in hit)
            names = st._names(hit)
            st.pos = [p for p in st.pos if p not in hit]
            t["even"] = even and not st.pos
            out.append(f"il prezzo torna {'al pareggio' if even else 'allo SL'}: si chiude {names}" + (" in perdita." if not even else ".") + (st._left() if st.pos else ""))
        for n in range(st.seen + 1, len(st.tps) + 1):
            if st.pos and g * (hi - st.tps[n - 1]) >= 0:
                st.price = st.tps[n - 1]
                text = st.touch(n)
                t["seen"] = max(t["seen"], n)
                out.append(f"tocca il TP{n}" + (f": {text}" if text else "."))
        arm = 0.15 * abs(st.entry - st.sl0)
        if st.pos and t["dip"] >= arm and g * (hi - st.entry) >= 0:
            st.price, t["dip"] = st.entry, 0.0
            text = st.back()
            if text:
                out.append(f"torna alle prime entrate ({st.entry:g}): {text}")
        t["dip"] = max(t["dip"], g * (st.entry - lo))
        if st.pos and s.get("be_after_points") and "after" not in t["once"] and g * (hi - st.entry) >= s["be_after_points"] * 0.01:
            t["once"].add("after")
            st.price = hi
            out.append(st._even(st.pos))
        for r in st.rules if st.pos else ():
            k, v = next(iter((r.get("at") or {"": 0}).items()))
            far = {"gain": g * (hi - st.entry) >= v, "loss": g * (st.entry - lo) >= v, "near_sl": g * (lo - st.pos[0]["sl"]) <= v if st.pos else False,
                   "minutes": b[0] - t["t"] >= v * 60}.get(k) if r["on"] == "price" else None
            if far and r["id"] not in t["once"] and st.pos:
                t["once"].add(r["id"])
                st.price = b[4]
                out += st._fire([r], better=True)
        st.price = b[4]
        return [x for x in out if x]

    def apply(self, r: dict, text: str, now: float) -> str:
        """Aggiorna le operazioni ricostruite e dice cosa avrebbe fatto il programma con le impostazioni di adesso."""
        did, done = self._apply(r, text, now)
        self.recent = (self.recent + [{"t": now, "text": text, "kind": r["kind"], "done": done}])[-RECENT:]
        return did

    def _begin(self, t: dict):
        """Le posizioni del trade, se il segnale è completo."""
        t.update(st=None, bars=[], i=0, step=60, dip=0.0, once=set())
        t.setdefault("log", [])
        if t["sl"] and t["tps"]:
            bars, t["step"] = self.candles(t)
            first = next((i for i in reversed(range(len(bars))) if bars[i][0] <= t["t"]), None)
            if first is not None and len(bars) > first:
                t["bars"], t["i"] = bars, first + 1
                t["entry"] = t["entry"] or bars[first][4]
        if t["entry"] and t["sl"] and t["tps"] and t["side"] in ("buy", "sell"):
            st = self.story(t)
            if st is not None:
                st.open()
                t["st"] = st if st.pos else None
                if t["bars"] and st.pos:
                    st.price = t["bars"][t["i"] - 1][4]
        if not t["st"]:
            t["bars"] = []

    def _settle(self, t: dict):
        if not t["st"].pos:
            self.trades = [x for x in self.trades if x is not t]
            self.late = t if t.pop("even", False) and t["st"].seen == 1 and len(t["st"].tps) > 1 else None
        else:
            t["sl"] = t["st"].pos[0]["sl"]

    def _again(self, r: dict, now: float):
        """Niente di aperto e Mo aggiunge: come moves.late. None = non è il caso."""
        t, go = self.late, []
        if t is not None:
            go = [x for x in t["st"].rules if x["on"] in ("message", "add_entry") and x["do"] == "add" and (x["id"] in (r.get("own") or []) or x["on"] == r["kind"])]
        if not go:
            return None
        st, self.late = t["st"], None
        g, rest = st.sgn, [b for b in t["bars"][t["i"]:] if b[0] + t["step"] <= now]
        if t.get("said") or st.added or now - t["t"] > LATE or any(
                g * ((b[2] if g > 0 else b[3]) - st.tps[1]) >= 0 or g * ((b[3] if g > 0 else b[2]) - st.sl0) <= 0 for b in rest):
            return "Niente: quel trade era già finito", False
        t["i"] += len(rest)
        st.price = rest[-1][4] if rest else st.price
        text = st.again(go[0])
        if not st.pos:
            return text, False
        t.update(once=set(), dip=0.0)
        self.trades.append(t)
        return "Avrebbe fatto: " + text, True

    def _follow(self, r: dict, last: dict, hit: int, now: float) -> tuple[str, bool | None]:
        """Cosa succede alle posizioni ricostruite. (…, None) = il resto lo dice la strada di sempre."""
        st, k, s = last["st"], r["kind"], self.s
        out = [st.touch(n) for n in range(st.seen + 1, hit + 1) if st.pos]
        mine = [x for x in st.rules if x["on"] == "message" and x["id"] in (r.get("own") or [])]
        if st.pos and mine:
            out += st._fire(mine, better=True)
        done = any(st._true(x) and not x.get("also") for x in mine)
        on = {"partial": "take", "breakeven": "breakeven", "close": "close", "add_entry": "add_entry"}.get(k)
        if st.pos and on and not done:
            ruled = any(x["on"] == on for x in st.rules)
            if k == "partial" and not ruled and not r.get("percent") and last["took"] is not None and now - last["took"] < 60 * s.get("take_again_min", 10):
                out.append(f"Niente: profitto già preso da meno di {s.get('take_again_min', 10)} minuti.")
            else:
                out.append(st.message(on, r.get("percent")))
                last["took"] = now if k == "partial" else last["took"]
            if r.get("also_breakeven") and st.pos:
                out.append(st.message("breakeven"))
            elif r.get("also_new_sl") is not None and st.pos and s.get("follow_move_sl", True):
                out.append(st._stop([(p, r["also_new_sl"]) for p in st.pos]))
        elif st.pos and k == "tp_hit" and s.get("tp_hit_action", "nothing") != "nothing":
            if "partial" in s["tp_hit_action"]:
                out.append(st._take(st.pos, s.get("tp_hit_partial_percent", 50)))
            if s["tp_hit_action"] != "partial" and st.pos:
                out.append(st._even(st.pos))
        elif st.pos and k == "close_worst" and s.get("follow_close_worst") and not done:
            g = st._groups(st.pos)
            out.append(st._close([p for x in g[:max(1, min(int(s.get("take_levels", 1)), len(g) - 1))] for p in x]) if len(g) > 1 else
                       "Niente: le operazioni aperte sono tutte allo stesso prezzo.")
            if r.get("also_breakeven") and st.pos:
                out.append(st.message("breakeven"))
        elif not mine and k not in ("tp_hit", "none", "ignore") and not on:
            return " ".join(x for x in out if x), None        # nuovo SL, nuovo TP, cancella…
        self._settle(last)
        out = [x for x in out if x]
        acted = [x for x in out if not x.startswith(("Niente", "Non ", "Lo SL è già"))]
        if k == "close" and not last["st"].pos and not mine:
            self.trades = []
            return "Avrebbe chiuso tutto", True
        if not acted:
            return " ".join(out) or "Niente", False
        return "Avrebbe fatto: " + " ".join(out), True

    def _enter(self, r, now):
        """Le due scelte che fermano un segnale: solo BUY o SELL, e il rapporto minimo di achustle."""
        s, both = self.s, [x for x in (r.get("entry"), r.get("entry2")) if x]
        if s.get("direction_filter", "both") not in ("both", r.get("side")):
            self.waiting = None
            return f"Niente: copi solo i {s['direction_filter'].upper()}", False
        least = float(s.get("hustle_min_rr") or 0) if self.hustle and not s.get("reverse") else 0
        got = ratio(r["side"], sum(both) / len(both), r["sl"], tps_of(r, s), None, [], 0.1) if least and both else None
        if got is not None and (got[0] <= 0 or got[1] / got[0] < least - 1e-9):
            self.waiting = None
            return f"Niente: il TP è a {got[1]:g} pips e lo SL a {got[0]:g}, il tuo minimo è 1:{least:g}", False
        return self._open(r, now)

    def _open(self, r, now):
        tps = [x for x in r.get("tps") or [] if isinstance(x, (int, float))]
        self.waiting = self.late = None
        self.trades.append({"t": now, "side": r.get("side"), "symbol": r.get("symbol") or "XAUUSD", "entry": r.get("entry"),
                            "entry2": r.get("entry2"),
                            "sl": r.get("sl"), "tps": tps, "seen": 0, "took": None, "st": None})
        self._begin(self.trades[-1])
        mine = ", ".join(f"{x:g}" for x in tps_of(r, self.s)) or "nessuno"
        return f"Avrebbe aperto {str(r.get('side')).upper()} con SL {r['sl']:g} e TP {mine}", True

    def _apply(self, r, text, now) -> tuple[str, bool]:
        s, k = self.s, r["kind"]
        last, out = self.trades[-1] if self.trades else None, []
        m = _TP_DONE.search(text) if not (last and last.get("bars")) else None      # con il prezzo si sa: le parole non servono
        if m and _TP_HOPE.search(m.group(0)):
            m = None
        if last and m:
            last["seen"] = max(last["seen"], min(len(last["tps"]), int(m.group(1))))
        if k in ("breakeven", "close") or r.get("also_breakeven"):
            for t in (last, self.late):
                if t:
                    t["said"] = True
        if not last and k != "signal":
            got = self._again(r, now)
            if got:
                return got
        if k == "signal":
            if r.get("sl") is None:
                self.waiting = {"t": now, "text": text, "r": r}
                return "Avrebbe aspettato SL e TP nel messaggio dopo", False
            if last and s.get("ignore_duplicates", True) and r.get("rep") == "mistake" and find_duplicate(
                    fingerprint(r), [fingerprint(dict(t, kind="signal", order_type="market")) for t in self.trades]) is not None:
                return "Niente: è lo stesso segnale ancora aperto, sembra mandato due volte per errore", False
            if last and r.get("rep") == "fix" and r.get("side") == last["side"] and (
                    r["sl"] == last["sl"] or r.get("entry") == last["entry"]):
                last.update(sl=r["sl"], tps=list(r.get("tps") or last["tps"]))
                self._begin(last)
                return "Avrebbe corretto SL e TP del trade aperto, senza aprirne un altro", True
            return self._enter(r, now)
        if self.waiting and k in ("levels", "move_sl"):
            full, why = complete_signal(self.waiting["r"], r)
            if not why:
                return self._enter(full, now)
        if last and last.get("st"):
            did = self._follow(r, last, int(m.group(1)) if m else 0, now)
            if did[1] is not None:
                return did
            if did[0]:
                self._settle(last)
                out.append(did[0].rstrip("."))
                if last not in self.trades:
                    return "Avrebbe fatto: " + did[0], True
        if k in ("none", "ignore"):
            return "Niente", False
        if last is None:
            return "Niente: in quel momento non c'erano operazioni aperte", False
        acted = bool(out)

        def be():
            if not s.get("follow_breakeven"):
                out.append("pareggio no: nelle impostazioni non hai scelto «Quando lo dice il canale»")
                return False
            last["sl"] = last["entry"] or last["sl"]
            out.append("SL a pareggio")
            return True

        def add():
            if s.get("follow_add_entry"):
                out.append("un'entrata in più, se il prezzo era migliore della prima")
                return True
            out.append("entrata in più no: è spenta")
            return False
        if k == "close":
            if s.get("follow_close", True):
                self.trades = []
                return "Avrebbe chiuso tutto", True
            return "Niente: «chiudete» del canale è spento", False
        if k == "breakeven":
            acted = be()
        elif k in ("move_sl", "levels"):
            lv = r.get("new_sl") if k == "move_sl" else r.get("sl")
            if not s.get("follow_move_sl", True):
                out.append("nuovo SL no: è spento")
            elif lv is not None:
                last["sl"], acted = lv, True
                out.append(f"SL spostato a {lv:g}")
            else:
                out.append("SL spostato")
            if r.get("also_add"):
                acted = add() or acted
        elif k == "move_tp":
            acted = bool(s.get("follow_move_tp", True))
            out.append(f"TP spostato a {r['new_tp']:g}" if acted and r.get("new_tp") else "nuovo TP no: è spento")
        elif k in ("partial", "close_worst"):
            on = s.get("follow_partial" if k == "partial" else "follow_close_worst")
            if not on:
                out.append("chiudere una parte no: è spento" if k == "partial" else "chiudere le peggiori no: è spento")
            elif k == "partial" and not r.get("percent") and last["took"] is not None and now - last["took"] < 60 * s.get("take_again_min", 10):
                out.append(f"niente: profitto già preso da meno di {s.get('take_again_min', 10)} minuti")
            else:
                last["took"], acted = now, True
                out.append((f"chiuso il {r['percent']:g}%" if r.get("percent") else
                            f"chiuso il {s.get('take_percent', 30)}% (o {s.get('take_levels', 1)} livelli, se le entrate erano a "
                            "prezzi diversi)")
                           if k == "partial" else "chiuse le entrate peggiori, se a prezzi diversi")
            if r.get("also_breakeven"):
                acted = be() or acted
            elif r.get("also_new_sl") is not None and s.get("follow_move_sl", True):
                last["sl"], acted = r["also_new_sl"], True
                out.append(f"SL spostato a {r['also_new_sl']:g}")
        elif k == "add_entry":
            acted = add()
        elif k == "cancel":
            out.append("ordini in attesa cancellati" if s.get("follow_cancel", True) else "cancellare no: è spento")
        elif k == "tp_hit":
            act = s.get("tp_hit_action", "nothing")
            if act in ("partial", "partial_be"):
                out.append(f"chiuso il {s.get('tp_hit_partial_percent', 50):g}%")
                last["took"], acted = now, True
            if act in ("breakeven", "partial_be") and s.get("follow_breakeven"):
                acted = be() or acted
            if not out:
                return "Niente", False
        if acted and last.get("st") and k in ("move_sl", "levels", "partial") and last in self.trades:
            for p in last["st"].pos:
                p["sl"] = last["sl"]
        if acted and last.get("st") and k == "move_tp" and r.get("new_tp"):
            for p in last["st"].pos:
                p["tp"] = r["new_tp"]
        text = "; ".join(out)
        return ("Avrebbe fatto: " if acted else "Niente: ") + text, acted


def example(eng, text: str, mine: dict, s: dict, cid=None, name: str = ""):
    """«Prova un messaggio» (4.09): il trade d'esempio a cui si riferisce il messaggio. Senza, «chiudete metà» non vorrebbe dire niente.
    (le operazioni finte, cosa vede Claude, come dirlo) oppure (None, contesto, "") se il messaggio è già un segnale da solo."""
    from types import SimpleNamespace
    ctx = {"style": HUSTLE} if is_hustle(name) else {}
    if mine["kind"] == "signal" or mine["kind"] != "levels" and len(set(re.findall(r"\d{4}(?:[.,]\d+)?", text))) >= 3:
        return None, ctx, ""
    now, side = time.time(), "sell" if re.search(r"(?i)\b(?:sells?|selling|short)\b", text) else "buy"
    g = 1 if side == "buy" else -1
    entry = 4412.0                                      # vicino ai prezzi scritti nel messaggio, se ce ne sono
    if mine.get("new_sl"):
        entry = mine["new_sl"] - g
    elif mine.get("new_tp"):
        entry = mine["new_tp"] - g * (7, 13, 21)[min(mine.get("tp_n") or 3, 3) - 1]
    elif mine.get("entry"):
        entry = mine["entry"] + g * 4
    low, sl, tps = entry - g * 4, entry - g * 7, [entry + g * x for x in (4, 10, 18)]
    shim = SimpleNamespace(settings=SimpleNamespace(get=lambda: s), rules=eng.rules, _level_groups=eng._level_groups, _cents=eng._cents, _share=eng._share)

    def story(t):
        st = Story(shim, None, name, trade=t)
        st.rules = [r for r in Story(eng, cid, name, trade=t).rules]
        return st
    tape = Tape(s, story, is_hustle(name))
    tps_text = "\n".join(f"TP: {x:g}" for x in tps)
    sig = {"kind": "signal", "side": side, "symbol": mine.get("symbol") or "XAUUSD", "entry": entry, "entry2": low, "sl": sl, "tps": tps}
    if mine["kind"] == "levels":                        # solo SL e TP: c'è un «buy now» che li aspetta
        up = [x for x in mine.get("tps") or [] if x]
        side = ("buy" if up[0] > mine["sl"] else "sell") if up and mine.get("sl") else side
        sig = parse_message(f"GOLD {side.upper()} NOW", s, ["XAUUSD"])
        tape.waiting = {"t": now - 20, "text": f"GOLD {side.upper()} NOW", "r": sig}
        return tape, dict(tape.context(now, None), **ctx), f"un «gold {side} now» mandato 20 secondi fa, senza SL e TP"
    tape._open(sig, now - 720)
    tape.recent = [{"t": now - 720, "text": f"Gold {side} now {entry:g} - {low:g}\nSL: {sl:g}\n{tps_text}", "kind": "signal", "done": True}]
    t, where = tape.trades[-1], "in guadagno, TP1 non ancora preso"
    st, px = t["st"], entry + g * 3
    hit = _TP_DONE.search(text)
    worse = mine["kind"] == "close_worst" or re.search(r"(?i)\b(?:worst|highest|lowest|layers?|peggior\w*)\b", text)
    if st is not None:
        if worse and st.pos:                            # per chiudere le peggiori servono entrate a prezzi diversi
            st.pos += [st._new(low, p["tpn"], p["volume"], added=True) for p in list(st.pos)]
            where = f"con entrate anche a {low:g}, in guadagno"
        if hit and not _TP_HOPE.search(hit.group(0)) and 1 <= int(hit.group(1)) < 3:
            n = int(hit.group(1))
            keep, seen = [dict(p) for p in st.pos], st.seen
            for i in range(1, n + 1):
                st.touch(i)
            if st.pos:
                t["seen"], px, where, t["sl"] = n, tps[n - 1], f"TP{n} appena preso", st.pos[0]["sl"]
            else:
                st.pos, st.seen = keep, seen
        elif mine["kind"] == "add_entry" or re.search(r"(?i)\b(?:zone|add(?:ed|ing)?|entry|entries|fill\w*|bottom|top|aggiung\w*)\b", text) and not worse:
            px, where = low + g * 0.5, "prezzo sceso nella parte bassa della zona" if g > 0 else "prezzo salito nella parte alta della zona"
        st.price = px
    ctx = dict(tape.context(now, None), price=px, **ctx)
    return tape, ctx, f"un {side.upper()} aperto a {entry:g} da 12 minuti, SL {t['sl']:g}, TP {', '.join(f'{x:g}' for x in tps)}; prezzo {px:g}, {where}"


class Replay:
    def __init__(self, engine):
        self.engine = engine
        self.running = False
        self.done, self.total, self.left, self.error = 0, 0, 0, ""      # left = quanti ne deve ancora leggere Claude
        self._stop = threading.Event()
        self.blind = 0
        self.make = None                       # sostituibile nelle prove
        self.claude = None

    def start(self, n: int) -> str:
        """Parte in sottofondo. Ritorna "" oppure perché non può."""
        eng = self.engine
        if self.running:
            return "Sto già rivedendo i messaggi."
        if not eng.channels or eng.tg is None or not eng.tg_authorized:
            return "Prima collega Telegram e scegli il canale (Impostazioni → Telegram)."
        self.running, self.done, self.total, self.left, self.error = True, 0, int(n), int(n), ""
        self._stop.clear()
        threading.Thread(target=self._run, args=(int(n),), daemon=True).start()
        return ""

    def stop(self):
        self._stop.set()

    def close(self):
        """L'app si chiude: anche il Claude della prova."""
        self._stop.set()
        if self.claude is not None:
            self.claude.close()

    async def _fetch(self, n: int) -> list[dict]:
        """Gli ultimi n + BEFORE messaggi con testo, dal più vecchio."""
        out = []
        for cid in list(self.engine.channels):
            got = 0
            async for m in self.engine.tg.iter_messages(cid, limit=(n + BEFORE) * 5):
                text = (getattr(m, "message", None) or "").strip()
                d = getattr(m, "date", None)
                if text and d is not None:
                    out.append({"cid": cid, "id": m.id, "t": d.timestamp(), "text": text,
                                "reply": getattr(m, "reply_to_msg_id", None)})
                    got += 1
                    if got >= n + BEFORE:
                        break
        out.sort(key=lambda x: (x["t"], x["id"]))
        return out[-(n + BEFORE):]

    def _run(self, n: int):
        from .claude_reader import MODEL, ClaudeReader
        eng, claude = self.engine, None
        try:
            msgs = eng.call(self._fetch(n), timeout=90)
            if not msgs:
                self.error = "Nel canale non ho trovato messaggi con testo."
                return
            old, new = msgs[:-n], msgs[-n:]
            self.total = len(new)
            s = dict(eng.settings.get(), claude_mode="on", claude_timeout=40)
            symbols = eng.broker_symbols()
            tapes = {}

            self.blind = 0                                    # segnali senza grafico
            chart = eng.mt5_connected()
            if chart:
                try:
                    eng.call(eng.radar.clock(), timeout=20)
                except Exception:      # noqa: BLE001 - vale l'ora che usano quasi tutti i broker
                    log.info("ora del broker non letta")

            def candles(t):
                bars = []
                if chart and not self._stop.is_set():
                    try:
                        bars, step = eng.call(eng.radar.bars(t["symbol"], t["t"]), timeout=45)
                    except Exception as e:      # noqa: BLE001 - senza candele valgono le parole del canale
                        log.info("rivedi, candele: %s", e)
                if not bars:
                    self.blind += 1
                    return [], 60
                return bars, step

            def tape_of(cid):
                if cid not in tapes:                          # le impostazioni della cartella del canale e le regole accese adesso
                    tapes[cid] = Tape(for_channel(s, cid), lambda t: Story(eng, cid, eng.channels.get(cid) or "", trade=t),
                                      is_hustle(eng.channels.get(cid)), candles)
                return tapes[cid]
            words = [w for x in eng.rules.active("message") for w in ((x["if"].get("says") or {}).get("words") or [])]
            waits = [m for m in new if not small_talk(m["text"], words)]
            self.left = len(waits)
            waits = {(m["cid"], m["id"]) for m in waits}
            texts = {(m["cid"], m["id"]): m["text"] for m in msgs}
            for m in old:                                     # solo per sapere cosa c'era aperto
                tape = tape_of(m["cid"])
                tape.context(m["t"], None)
                tape.apply(parse_message(m["text"], s, symbols), m["text"], m["t"])
            claude = self.make() if self.make else ClaudeReader(model=MODEL)      # centinaia di messaggi: con Opus finirebbe i limiti del piano
            claude.find, claude.rules = eng.claude.find, eng.claude.rules
            if not self.make:
                claude.make = eng.claude.make
            self.claude = claude
            eng.diary.past_clear()
            missed = 0
            for m in new:
                if self._stop.is_set():
                    break
                tape = tape_of(m["cid"])
                if (m["cid"], m["id"]) not in waits:
                    eng.diary.past_add(t=m["t"], text=m["text"], kind="none", read="Solo un commento: non l'ho mandato a Claude", why="", did=[], trades=[])
                    self.done += 1
                    continue
                ctx = tape.context(m["t"], texts.get((m["cid"], m["reply"])))
                if is_hustle(eng.channels.get(m["cid"])):
                    ctx["style"] = HUSTLE
                trades = tape.describe()
                r, note = claude.read(m["text"], tape.s, ctx, parse_message(m["text"], tape.s, symbols))
                if note.endswith("ha letto il programma") and not note.startswith("risposta"):
                    missed += 1                               # non ha risposto: non si spaccia la lettura del programma
                    if missed >= 2 or claude.pause_until > time.time():
                        self.error = note.split(": ha letto")[0] + ". Mi sono fermato."
                        break
                    tape.apply(r, m["text"], m["t"])
                    eng.diary.past_add(t=m["t"], text=m["text"], kind="none", read="Claude non ha risposto a questo messaggio",
                                       why="", did=[], trades=trades)
                else:
                    missed = 0
                    was = tape.trades[-1] if tape.trades else None
                    did = [tape.apply(r, m["text"], m["t"])]
                    if tape.trades and tape.trades[-1] is not was and tape.trades[-1]["t"] == m["t"]:
                        tape.trades[-1]["log"] = did          # quello che fa il prezzo dopo si aggiunge a questa riga
                    eng.diary.past_add(t=m["t"], text=m["text"], m=r.get("m"), kind=r["kind"], read=describe(r), why=note, did=did,
                                       trades=trades, sig=levels(dict(tape.trades[-1], order_type=r.get("order_type")))
                                       if tape.trades and tape.trades[-1]["t"] == m["t"] else None)
                self.done += 1
                self.left -= 1
                if self.done % 25 == 0:
                    eng.diary.past_save()                     # se chiudi l'app a metà, quelli già letti restano
            for tape in tapes.values():                       # come sono finite le ultime
                tape.advance(time.time())
        except Exception as e:      # noqa: BLE001 - una prova non deve mai disturbare la copia
            log.exception("rivedi messaggi")
            self.error = f"Non ci sono riuscito ({type(e).__name__}: {e})"[:200]
        finally:
            if claude is not None:
                claude.close()
            self.claude = None
            eng.diary.past_save()
            self.running = False
