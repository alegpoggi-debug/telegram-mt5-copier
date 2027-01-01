"""Le regole del capo scritte a parole (3.91): «se Mo scrive high risk metti metà lotto», «usa 0,02 lotti».

Claude traduce la frase una volta sola in una regola fatta di pezzi che il programma sa controllare, il programma la riscrive in
italiano e il capo conferma quella. Da lì in poi la rispetta il programma, da solo: niente attese e niente consumo in più sui
segnali. L'unica cosa che resta a Claude è dire se un messaggio di Mo ha quel significato, mentre lo legge come sempre.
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

from .channels import is_hustle, who
from .claude_reader import READER
from .config import DATA_DIR
from .moves import DO, Moves, action, do_text, moment, when_text
from .notifier import money, num
from .settings import CHANNEL_OWN, for_channel, own_sets, SCHEMA, TOGETHER, one_breakeven

log = logging.getLogger(__name__)
FILE = DATA_DIR / "regole_capo.json"
TIMEOUT = 60.0
MOST = 30
DAYS = ["lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"]
# impostazioni che si cambiano a parole. Mai: modalità prova, conto reale, accessi, parole chiave, come legge Claude
SETS = {row[0]: row for group in ("Volume e rischio", "Ingresso", "Gestione automatica", "Gestione del rischio", "Messaggi del canale")
        for row in SCHEMA[group] if row[0] not in (
            "dry_run", "allow_real", "reverse", "no_sl_mode", "default_symbol", "claude_mode", "claude_risk", "claude_risk_pct",
            "claude_risk_about", "claude_timeout", "protect_chatter", "updates_target", "follow_edits")}
SETS.update({row[0]: row for row in (
    ("zone_wait", "Aspetta il prezzo del segnale", "bool", None, ""),
    ("zone_wait_seconds", "Aspetta il prezzo del segnale: secondi al massimo", "int", (0, 7200), ""),
    ("zone_margin_points", "Aspetta il prezzo del segnale: margine (punti)", "int", (0, 100000), ""),
    ("min_sl_distance_pips", "Non entrare se il prezzo è a questi pips dallo SL o meno (0 = spento)", "int", (0, 100000), ""),
    ("notify_open", "Avviso sul bot quando si apre un trade", "bool", None, ""),
    ("notify_close", "Avviso sul bot quando si chiude un trade", "bool", None, ""),
    ("notify_summary", "Riepilogo della sera sul bot", "bool", None, ""))})
ROWS = {**{row[0]: row for group in SCHEMA.values() for row in group}, **SETS}      # tutte, anche quelle che a parole non si toccano
QUIET = ("max_tps", "multi_tp_mode", "tp_index")       # si sistemano da sole quando scegli i TP: Claude usa solo «TP da copiare»
ON = {"signal": "Mo manda un segnale", "take": "Mo dice di prendere profitto", "close": "Mo dice di chiudere tutto",
      "close_worst": "Mo dice di chiudere le entrate peggiori", "breakeven": "Mo dice di mettere a pareggio",
      "move_sl": "Mo sposta lo SL", "move_tp": "Mo sposta il TP", "add_entry": "Mo dice di aggiungere un'entrata", "message": "Mo scrive un messaggio", "price": "", "always": ""}
ON_TRADE = ("added", "levels", "touched", "untouched", "result")    # condizioni che guardano il trade aperto
# impostazioni che vanno insieme: un'eccezione nuova prende il posto di quella vecchia dello stesso gruppo
GROUPS = TOGETHER
KINDS = {"partial": "take", "levels": "move_sl"}
SYSTEM = """You turn what the owner of a program says into settings or standing rules. The program copies the gold signals of the
Telegram channel of "Mo" to the owner's MetaTrader. The owner writes everyday Italian, often with typing mistakes. You only translate:
the program shows him what you understood and asks for a confirmation.

Answer with ONE line of JSON, nothing else:
{"items": [...], "remove": [], "say": ""}

An item is one of these:
1. A setting, valid always: {"set": "key", "value": ...}. Only keys of the SETTINGS list, with a value of the allowed kind.
2. A rule on what to copy: {"on": ..., "if": {...}, "do": ..., "percent": number, "tps": [..]}
 "on" is when the program looks at the rule:
   "signal": a new signal of Mo is about to be opened. do: "skip" (do not open), "lots" (open with "percent" % of the usual lots, 1-200, or with
     exactly "lot" lots for each position), "tps" (copy only the targets in "tps", for example [1, 2])
   "take" (Mo says to take some profits). do: "skip", or "part" with "percent" = how much to close
   "close", "close_worst", "breakeven", "move_sl", "move_tp", "add_entry": Mo asks for that. do: "skip" (do not follow him)
   "always": by itself, without a message, at most once a day, as soon as the conditions are true. do: "close" (everything), "part" (with
     "percent"), "breakeven"
3. A rule that manages the open trade: {"on": ..., "at": {...}, "if": {...}, "do": ..., "who": ...}
 "on":
   "price": by itself, for each trade, once per trade, when the moment in "at" comes (the program looks every second). "at" has ONE key:
     {"tp": 1} the price touches target 1 of the signal; {"back": 0} the price went against the trade and then comes back to the price of the first
     entries (0 = exactly there, 2 = two dollars better); {"gain": 5} / {"loss": 5} the price is 5 dollars in favour of / against the first entries;
     {"near_sl": 2} the price is 2 dollars from the stop; {"minutes": 30} the trade is open for 30 minutes; {"money": 20} / {"money": -15} the open
     positions of the trade together are at +20 / -15 in account currency
   "message": Mo writes something with a certain meaning, whatever it is; "says" is required in "if"
   "take", "close", "close_worst", "breakeven", "move_sl", "move_tp", "add_entry": Mo asks for that. The rule takes the place of what the
     program usually does then; add "also": true when he wants the usual action too
 "do": "close", "part" (with "percent"), "breakeven" (stop at the entry of each position), "sl" with "sl": {"tp": 1} (stop at target 1) or {"entry": 3}
   (stop 3 dollars better than the entry; -3 = 3 dollars worse; the stop only comes closer, never further), "tp" with "tp": 3 (move the target to target
   3), "add" (open more positions now, in the same direction and with the stop of the trade) with "tps": one number for each new position, for example
   three positions [1, 2, 3] or two both at TP1 [1, 1], and "lot": 0.01 for each one; "cancel" (delete the pending orders of the trade)
 "who": "all" (default), "first" (the positions opened with the signal), "added" (those added later), "worst" (all the positions of the worst
   price level: the highest for a buy), "far" (only the ONE position with the farthest target; with "close" it never closes the last one), "tp1".."tp5" (the
   position that has that target)
 "add" works only while the price is better than the first entries, once for each trade.

 "if", for 2 and 3: all of these must be true; leave out the ones he did not mention:
   "says": {"meaning": "short Italian words that complete «il messaggio …», for example «dice che il trade è rischioso»", "words": [2-8 short
     phrases, in the English Mo would use, that mean it]}; not with "always" and "price"
   "side": "buy" | "sell" and "channel": "mo" | "achustle" (not with "always")
   "days": [1-7], 1 = Monday; "from": "HH:MM"; "to": "HH:MM" (without "to": until midnight)
   "today": {"dir": "up"|"down", "value": amount}: gain of the day in account currency, negative for a loss ("se perdo 100 euro oggi" = down, -100)
   "losses": number of trades of today closed at a loss ("dopo 2 stop loss" = 2); "wins": the same for a gain
   "sl_size": {"dir": "more"|"less", "value": dollars of the gold price between entry and stop} (only with "signal")
   "open": number of signals already open (only with "signal")
   Only for the open trade (3, or 2 when Mo asks for something): "added": true|false (are there added entries open), "levels":
   true|false (are the open entries at different price levels), "touched": 1 (it has already
   touched target 1), "untouched": 1 (it has not touched it yet), "result": "gain"|"loss" (how the open positions are now)

How to choose:
- "usa 0,02 lotti", "copia solo i primi 3 TP", "metti il pareggio al TP1" are settings. "solo buy", without a term, is the setting too.
- "fermati", "non aprire più niente" under a condition = on "signal", do "skip".
- He may explain a whole way of trading in one long, spoken message. Split it into items, one for each thing that has to happen (at most 10), and
  leave out what is only a thought, a doubt or a question of his. "Quando il prezzo torna alle prime entrate chiudi quelle e metti a pareggio le
  altre" = two rules on "price" at {"back": 0}: "close" who "first" and "breakeven" who "added", both if "added": true. "2 operazioni al TP1 e al
  TP2" = the setting tp_pick [1, 2]: one position for each target.
- Breakeven at the first of two moments ("al TP1, ma se Mo lo dice prima allora prima") = the setting follow_breakeven true and a "price" rule at
  {"tp": 1} with "breakeven". If he wants it only at a target, always, the settings be_on_tp1 and be_tp_n are enough.
- A sentence of Mo that he quotes ("quando dice: at the bottom of the zone use proper risk management") = "message" with "says"; put in "words" his
  quote and close variants of it. Use "add_entry" instead only when he says in general that Mo asks to add entries.
  Two sentences of Mo with the same consequence ("se scrive A o B aggiungi…") = ONE "message" rule whose meaning covers both.
- If one part cannot be done, or you had to choose between two readings, write the items you are sure of and use "say" for one short sentence about the rest.
- Two different wishes are two items. If he asks to change one of his RULES, put its number in "remove" and write the new one.
- "togli la regola 2", "non serve più quella del venerdì": its number in "remove", no items.
- He gives numbers and you never invent one. If something essential is missing, "items" is empty and "say" is one short
  question to him in Italian; call him "capo". The conversation tells you what you had already asked.
- HIS RULES also lists the settings he had changed with his words. To go back to how it was before ("rimetti come prima", "togli quella del lotto"):
  its number in "remove", no items. For another value write only the new setting.
- When Mo says to take some profits without an amount and there are entries at different prices, the program closes the "take_levels" worst levels (the
  highest for a buy); when only one level is left it closes "take_percent" % of the lots: divided when the lots allow it, otherwise some whole 0.01
  positions, first the one chosen by "take_tp_first". So "chiudi le entrate più alte, e se resta un livello solo dividi per due, se non si può chiudine una"
  = follow_partial true, take_levels 1, take_percent 50; "a caso" needs no setting.
- Those settings are only for messages without an amount. When he describes himself what to close at "close half" / "take some profits", also with an
  amount, write rules on "take" (they are for both messages): "se ci sono due livelli chiudi quello sopra, se il livello è uno solo chiudi quella col TP più
  lontano ma lasciane sempre una" = {"on": "take", "if": {"levels": true}, "do": "close", "who": "worst"} and {"on": "take", "if": {"levels": false}, "do":
  "close", "who": "far"}. They act every time Mo says it. If in the same message Mo also says breakeven the program does that too, no rule is needed.
- "Se Mo dice di chiudere tutto / che è fuori da tutto, chiudi tutto" = the setting follow_close true. "Se Mo dice pareggio mettilo" = follow_breakeven true.
- What cannot be written like this: "items" empty and in "say", in Italian, what you cannot do and the closest thing you can.
  Never replace his wish with a different one in silence.
- One dollar of the gold price is {PTS} points; Mo's "pip" is a tenth of a dollar. Decimal comma in Italian: "0,02" is 0.02.
- A second channel, "achustle" (achustle VIP), may be copied too. Only for it there is the setting hustle_min_rr: the smallest ratio between the
  distance of the TP and the distance of the SL to open its signals. "1:1,4" or "SL 70 e TP 100 sì, SL 80 e TP 100 no" = 1.4; "1:2", "il TP almeno
  il doppio dello SL" = 2; 0 = off. The program computes the ratio of each signal by itself, so this wish is always possible. The settings are for
  both channels; a rule can be for one channel only with "channel" ("da achustle copia solo il TP1" = a "signal" rule).
- Fixed lots of 0.01 cannot be halved: still write the rule he asked for, the program explains it."""


def _clock(x) -> str | None:
    m = re.fullmatch(r"\s*(\d{1,2})[:.](\d{2})\s*", str(x or ""))
    return f"{int(m.group(1)):02d}:{m.group(2)}" if m and int(m.group(1)) < 24 and int(m.group(2)) < 60 else None


def _n(v, lo, hi) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi


def _g(v) -> str:
    return f"{v:g}".replace(".", ",")


def make(d) -> tuple[dict | None, str]:
    """La regola di Claude controllata pezzo per pezzo. (None, cosa non va)."""
    if not isinstance(d, dict) or d.get("on") not in ON:
        return None, "non ho capito quando vale la regola"
    on, do, c = d["on"], d.get("do"), d.get("if") or {}
    who = d.get("who")
    if not isinstance(c, dict):
        return None, "non ho capito la condizione"
    can = {"signal": ("skip", "lots", "tps"), "always": ("close", "part", "breakeven"), "price": DO, "message": DO}.get(on, ("skip", *DO))
    if do not in can:
        return None, "questa cosa non la so fare in quel momento"
    out: dict = {}
    known = {"says", "side", "channel", "days", "from", "to", "today", "losses", "wins", "sl_size", "open", *ON_TRADE}
    c = {k: v for k, v in c.items() if v not in (None, "", [], {})}
    if set(c) - known:
        return None, "questa condizione non la so controllare"
    if "says" in c:
        s = c["says"]
        words = [" ".join(str(w).lower().split())[:40] for w in s.get("words") or []] if isinstance(s, dict) and isinstance(s.get("words"), list) else []
        words = [w for w in dict.fromkeys(words) if len(w) >= 3][:8]
        mean = " ".join(str(s.get("meaning") or "").split())[:100] if isinstance(s, dict) else ""
        if on in ("always", "price") or not words or not mean:
            return None, "non ho capito cosa deve dire il messaggio di Mo"
        out["says"] = {"meaning": mean, "words": words}
    if "side" in c:
        if c["side"] not in ("buy", "sell") or on == "always":
            return None, "buy o sell lo posso guardare solo sui segnali e sui trade aperti"
        out["side"] = c["side"]
    if "channel" in c:
        if c["channel"] not in ("mo", "achustle") or on == "always":
            return None, "non ho capito di quale canale"
        out["channel"] = c["channel"]
    if set(c) & set(ON_TRADE) and on in ("signal", "always"):
        return None, "quella condizione la posso guardare solo su un trade aperto"
    for k in ("added", "levels"):
        if k in c:
            if not isinstance(c[k], bool):
                return None, "non ho capito la condizione sulle entrate"
            out[k] = c[k]
    for k in ("touched", "untouched"):
        if k in c:
            if not _n(c[k], 1, 10) or c[k] != int(c[k]):
                return None, "non ho capito quale TP"
            out[k] = int(c[k])
    if "result" in c:
        if c["result"] not in ("gain", "loss"):
            return None, "non ho capito se in guadagno o in perdita"
        out["result"] = c["result"]
    if "days" in c:
        ds = c["days"]
        if not isinstance(ds, list) or not all(isinstance(x, int) and not isinstance(x, bool) and 1 <= x <= 7 for x in ds):
            return None, "non ho capito i giorni"
        out["days"] = sorted(set(ds))
    for k in ("from", "to"):
        if k in c:
            out[k] = _clock(c[k])
            if out[k] is None:
                return None, "non ho capito l'ora"
    if "from" in out and out["from"] == out.get("to"):
        return None, "l'ora di inizio e quella di fine sono uguali"
    if "today" in c:
        t = c["today"]
        if not isinstance(t, dict) or t.get("dir") not in ("up", "down") or not _n(t.get("value"), -1e7, 1e7):
            return None, "mi manca la cifra del guadagno o della perdita"
        v = round(float(t["value"]), 2)
        if v == 0 or (v > 0) != (t["dir"] == "up"):        # «se oggi scende a +50»: la mattina sarebbe subito vero
            return None, "dimmi un guadagno da raggiungere (per esempio +100) o una perdita (per esempio -50)"
        out["today"] = {"dir": t["dir"], "value": v}
    for k, top in (("losses", 50), ("wins", 50), ("open", 50)):
        if k in c:
            if not _n(c[k], 1, top) or c[k] != int(c[k]) or k == "open" and on != "signal":
                return None, "non ho capito dopo quanti trade"
            out[k] = int(c[k])
    if "sl_size" in c:
        z = c["sl_size"]
        if on != "signal" or not isinstance(z, dict) or z.get("dir") not in ("more", "less") or not _n(z.get("value"), 0.1, 500):
            return None, "non ho capito quanto deve essere largo lo SL"
        out["sl_size"] = {"dir": z["dir"], "value": round(float(z["value"]), 2)}
    if on == "always" and not set(out) & {"from", "today", "losses", "wins"}:
        return None, "mi manca quando farlo: a un'ora, o a un certo guadagno"
    if on != "signal" and not out and do == "skip":
        return None, "quella è un'impostazione: dimmi «non seguire…» e la spengo"
    if on == "message" and "says" not in out:
        return None, "mi manca cosa deve scrivere Mo"
    r = {"on": on, "if": out, "do": do}
    if on == "price":
        r["at"], why = moment(d.get("at"))
        if why:
            return None, why
    # «quando Mo dice di prendere profitto chiudi il 50%» è la regola di sempre; con un «chi» o una condizione sul trade agisce la regola
    if on not in ("signal", "always") and do != "skip" and not (on == "take" and do == "part" and who in (None, "all") and not set(out) & set(ON_TRADE)):
        a, why = action(d)
        if a is None:
            return None, why
        return dict(r, **a, **({"also": True} if d.get("also") is True and on not in ("price", "message") and do != "add" else {})), ""
    if do == "lots" and d.get("lot") is not None:
        if not _n(d["lot"], 0.01, 100) or abs(round(d["lot"], 2) - d["lot"]) > 1e-9:
            return None, "il lotto non va bene (il minimo è 0,01)"
        r["lot"] = round(float(d["lot"]), 2)
    elif do in ("lots", "part"):
        if not _n(d.get("percent"), 1, 200 if do == "lots" else 99):
            return None, "mi manca la percentuale"
        r["percent"] = round(float(d["percent"]), 1)
    if do == "tps":
        t = d.get("tps")
        if not isinstance(t, list) or not t or not all(isinstance(x, int) and not isinstance(x, bool) and 1 <= x <= 10 for x in t):
            return None, "non ho capito quali TP"
        r["tps"] = sorted(set(t))
    return r, ""


def value(key: str, v):
    """Il valore di un'impostazione controllato con le regole della finestra Impostazioni. None se non va."""
    _k, _label, kind, opts, _help = SETS[key]
    if kind == "bool":
        return v if isinstance(v, bool) else None
    if kind in ("int", "float"):
        if not _n(v, opts[0], opts[1]):
            return None
        if kind == "int":
            return int(v) if v == int(v) else None
        return round(float(v), opts[2]) if abs(round(float(v), opts[2]) - v) < 1e-9 else None
    if kind == "choice":
        return next((o for o, _t in opts if o == v or str(o) == str(v)), None) if not isinstance(v, bool) else None
    if kind == "tp_pick":
        if not isinstance(v, list) or not all(isinstance(x, int) and not isinstance(x, bool) and 1 <= x <= 5 for x in v):
            return None
        return [] if len(set(v)) == 5 else sorted(set(v))
    return v.strip() if key == "lot_split" and isinstance(v, str) and re.fullmatch(r"[\d\s,.]{0,60}", v) else None


def shown(key: str, v) -> str:
    kind, opts = ROWS[key][2], ROWS[key][3]
    if kind == "bool":
        return "sì" if v else "no"
    if key == "hustle_min_rr":
        return f"1:{_g(v)}" if v else "spento"
    if kind == "choice":
        return next((t for o, t in opts if o == v), str(v))
    if kind == "tp_pick":
        return ", ".join(f"TP{x}" for x in v) if v else "tutti"
    return _g(v) if isinstance(v, (int, float)) else str(v) or "uguale per tutti"


def label(key: str) -> str:
    return "TP da copiare" if key == "tp_pick" else ROWS[key][1]


def allowed(kind: str, opts) -> str:
    """I valori possibili di un'impostazione, per Claude."""
    return {"bool": "true/false", "tp_pick": "list of 1-5, [] = all", "str": "text"}.get(kind) or (
        " | ".join(f"{json.dumps(o)} ({t})" for o, t in opts) if kind == "choice" else f"{opts[0]:g} to {opts[1]:g}")


class Rules:
    def __init__(self, engine):
        self.eng = engine
        self.ver = 1                       # cresce a ogni modifica: la pagina sa quando ridisegnarsi
        self.turns: collections.deque = collections.deque(maxlen=6)
        self.moves = Moves(self)               # le regole sui trade aperti
        self._ends: tuple = (None, 0.0, (0, 0))
        try:
            self.rows = [r for r in json.loads(FILE.read_text(encoding="utf-8")) if isinstance(r, dict) and self._whole(r)]
        except FileNotFoundError:
            self.rows = []
        except (OSError, ValueError, TypeError):
            self.rows = []
            try:                           # file rovinato: si mette da parte, non si cancella
                FILE.replace(FILE.with_name(FILE.stem + ".rovinato.json"))
            except OSError:
                pass

        old = self.eng.settings["hustle_min_rr"]
        if old and not any("hustle_min_rr" in r.get("sets", {}) for r in self.rows):     # messo nella 3.94 dalla pagina Trading: adesso sta qui
            self._add({"hustle_min_rr": old}, {"hustle_min_rr": 0}, "")
            self.save()

    @staticmethod
    def _whole(r) -> bool:
        if r.get("on") == "set":
            a, b = r.get("sets"), r.get("was")
            return isinstance(r.get("id"), int) and isinstance(a, dict) and isinstance(b, dict) and bool(a) and set(a) == set(b) and all(
                k in SETS and value(k, a[k]) == a[k] and value(k, b[k]) == b[k] for k in a)
        return isinstance(r.get("id"), int) and make(r)[0] is not None

    # ---------------------------------------------------------------- impostazioni cambiate a parole: si accendono e si spengono
    # riga = {"on": "set", "sets": valori con l'eccezione, "was": valori di base}. È accesa se valgono davvero adesso quei valori:
    # se poi cambi la stessa cosa a mano nella pagina Trading, vale quella e l'eccezione risulta spenta.
    def is_on(self, r: dict) -> bool:
        if r["on"] == "set":
            return all(self.eng.settings[k] == v for k, v in r["sets"].items())
        return r.get("active", True)

    def _next(self) -> int:
        return max([x["id"] for x in self.rows], default=0) + 1

    def _add(self, sets: dict, was: dict, said: str):
        """Mette nell'elenco i cambiamenti, un'eccezione per gruppo. Va chiamata prima di cambiare le impostazioni."""
        left = dict(sets)
        while left:
            k = next(iter(left))
            g = next((g for g in GROUPS if k in g), {k})
            new = {x: left.pop(x) for x in list(left) if x in g}
            base = {x: was[x] for x in new}
            for r in [r for r in self.rows if r["on"] == "set" and set(r["sets"]) & g]:
                if self.is_on(r):                      # «usa 0,03» e poi «usa 0,05»: la base resta quella di prima di tutte e due
                    new, base = dict(r["sets"], **new), dict(base, **r["was"])
                self.rows.remove(r)
            if new != base:
                self.rows.append({"id": self._next(), "on": "set", "sets": new, "was": base, "said": said, "t": time.time()})

    def _back(self, r: dict):
        """Spegne un'eccezione: tornano i valori di base."""
        if r["on"] == "set" and self.is_on(r):
            self.eng.settings.update(r["was"])

    def base(self, r: dict) -> str:
        one = next(iter(r["was"])) if len(set(r["was"]) - set(QUIET)) == 1 and not set(r["was"]) & GROUPS[2] else None
        return self._words(r["was"]) if one is None else ", ".join(shown(k, v) for k, v in r["was"].items() if k not in QUIET)

    def _words(self, sets: dict) -> str:
        """I valori di un'eccezione in italiano. Il pareggio sono quattro impostazioni: si dice in una frase sola."""
        if not set(sets) & GROUPS[2]:
            return ", ".join(f"{label(k)}: {shown(k, v)}" for k, v in sets.items() if k not in QUIET)
        s = dict(self.eng.settings.get(), **sets)
        if set(sets) == {"be_tp_n"}:
            return f"Pareggio da solo: al TP{s['be_tp_n']}"
        return f"Pareggio da solo al TP{s['be_tp_n']}" if s["be_on_tp1"] else f"Pareggio da solo dopo {s['be_after_points']} punti" if s["be_after_points"] \
            else "Pareggio quando lo dice il canale" if s["follow_breakeven"] else "Nessun pareggio"

    def save(self):
        self.ver += 1
        try:
            tmp = FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.rows, ensure_ascii=False), encoding="utf-8")
            tmp.replace(FILE)
        except OSError as e:
            log.warning("regole non salvate: %s", e)

    def active(self, *on) -> list[dict]:
        return [r for r in list(self.rows) if r.get("active", True) and r["on"] in on]

    @staticmethod
    def slot(r: dict) -> str:
        """Di cosa parla una regola: due con lo stesso valore si danno il cambio, non si sommano."""
        return json.dumps([r["on"], r.get("at"), r["do"] if r["on"] in ("signal", "message") else ""], sort_keys=True)

    def here(self, r: dict, cid) -> bool:
        """Vale per questo canale? Quelle della sua cartella solo lì, e lì prendono il posto di quelle per tutti che parlano della stessa cosa."""
        if r.get("cid") is not None:
            return str(r["cid"]) == str(cid)
        if cid is not None and str(cid) in (r.get("not") or []):        # per tutti, tranne questo canale: l'ha scelto nel piano
            return False
        return cid is None or not any(x.get("cid") is not None and str(x["cid"]) == str(cid) and self.slot(x) == self.slot(r)
                                      for x in self.active(r["on"]))

    def _name(self, r: dict) -> str:
        return " ".join(str((getattr(self.eng, "channels", None) or {}).get(r["cid"]) or r.get("cname") or "questo canale").split())

    # ---------------------------------------------------------------- in italiano (le scrive il programma)
    def text(self, r: dict) -> str:
        if r["on"] == "set":
            return self._words(r["sets"])
        c, ccy = r["if"], ((self.eng.state or {}).get("account") or {}).get("currency", "EUR")
        when = []
        if r["on"] == "price":
            when.append(when_text(r["at"], ccy) + (f" su un {c['side'].upper()}" if c.get("side") else ""))
        elif r["on"] == "message":
            when.append(f"{self._name(r) if r.get('cid') is not None else 'Mo' if c.get('channel') != 'achustle' else 'achustle'} scrive un messaggio che {c['says']['meaning']}")
        elif r["on"] != "always":
            both = any(is_hustle(n) for n in (getattr(self.eng, "channels", None) or {}).values())      # senza un canale scelto valgono per tutti e due
            name = {"mo": "Mo ", "achustle": "achustle "}.get(c.get("channel"), "Mo o achustle " if both else "Mo ")
            name = self._name(r) + " " if r.get("cid") is not None else name
            head = ON[r["on"]].replace("Mo ", name, 1) + (f" {c['side'].upper()}" if c.get("side") else "")
            when.append(head + (f" e il messaggio {c['says']['meaning']}" if c.get("says") else ""))
        if r.get("cid") is not None and r["on"] == "price":
            when.append(f"il trade è di {self._name(r)}")
        elif c.get("channel") and r["on"] == "price":
            when.append("il trade è di " + ("achustle" if c["channel"] == "achustle" else "Mo"))
        if "added" in c:
            when.append("ci sono entrate aggiunte" if c["added"] else "non ci sono entrate aggiunte")
        if "levels" in c:
            when.append("le entrate sono " + ("a livelli diversi" if c["levels"] else "tutte allo stesso livello"))
        if c.get("touched"):
            when.append(f"il TP{c['touched']} è già stato toccato")
        if c.get("untouched"):
            when.append(f"il TP{c['untouched']} non è ancora stato toccato")
        if c.get("result"):
            when.append("il trade è in " + ("guadagno" if c["result"] == "gain" else "perdita"))
        if c.get("days"):
            d = c["days"]
            when.append("è " + ("un giorno dal lunedì al venerdì" if d == [1, 2, 3, 4, 5] else " o ".join(DAYS[x - 1] for x in d)))
        if c.get("from") and c.get("to"):
            when.append(f"sono tra le {c['from']} e le {c['to']}" + (" del giorno dopo" if c["to"] < c["from"] else ""))
        elif c.get("from"):
            when.append(f"sono passate le {c['from']}")
        elif c.get("to"):
            when.append(f"non sono ancora le {c['to']}")
        if c.get("today"):
            v = c["today"]["value"]
            when.append(f"oggi sono arrivato a {money(v, ccy)}")
        for k, one, many in (("losses", "1 trade in perdita", "trade in perdita"), ("wins", "1 trade in guadagno", "trade in guadagno")):
            if c.get(k):
                when.append("oggi ho già chiuso " + (one if c[k] == 1 else f"almeno {c[k]} {many}"))
        if c.get("open"):
            when.append("c'è già un trade aperto" if c["open"] == 1 else f"ci sono già {c['open']} trade aperti")
        if c.get("sl_size"):
            when.append(f"lo SL è {'più' if c['sl_size']['dir'] == 'more' else 'meno'} largo di {_g(c['sl_size']['value'])} dollari")
        what = do_text(r) if r["on"] not in ("signal", "always") and (r["do"] in ("add", "cancel") or "who" in r) else {"skip": "non lo apro" if r["on"] == "signal" else "non lo faccio", "close": "chiudo tutto", "breakeven": "metto tutto a pareggio",
                "part": f"chiudo il {_g(r.get('percent', 0))}%", "lots": f"apro con {_g(r['lot'])} lotti a posizione" if r.get("lot") else f"apro con il {_g(r.get('percent', 0))}% del lotto solito",
                "tps": "copio solo " + ", ".join(f"TP{x}" for x in r.get("tps", []))}[r["do"]]
        if not when:
            return what[:1].upper() + what[1:]
        return ("Quando " if r["on"] != "always" else "Se ") + " e ".join(when).replace(" e è ", " ed è ") + f": {what}" + (
            " (una volta al giorno)" if r["on"] == "always" else " (una volta per trade)" if r["on"] == "price" or r["do"] == "add" else
            " (oltre a quello che faccio di solito)" if r.get("also") else "")

    # ---------------------------------------------------------------- è vera adesso?
    def _today(self) -> str:
        acc = (self.eng.state or {}).get("account") or {}
        return f"{dt.date.today().isoformat()}|{acc.get('login') or ''}"

    @staticmethod
    def in_time(c: dict, now: dt.datetime) -> bool:
        a, b, t = c.get("from"), c.get("to"), now.strftime("%H:%M")
        day = now
        if a and b and b < a:                          # «dalle 22 alle 6»: dopo mezzanotte è ancora la sera di ieri
            if not (t >= a or t < b):
                return False
            if t < b:
                day = now - dt.timedelta(days=1)
        elif a and t < a or b and t >= b:
            return False
        return not c.get("days") or day.isoweekday() in c["days"]

    async def _closed_today(self, old: float = 3) -> tuple[int, int]:
        """Trade (segnali interi) chiusi oggi: (in perdita, in guadagno). Con la commissione, vicino a zero non conta."""
        key, at, got = self._ends
        if key == self._today() and time.monotonic() - at < old:
            return got
        a = self.eng.assistant
        closed, _entries, now = await asyncio.wait_for(a._trades(days=2), 8)
        off = now - time.time() if now else 0
        off = round(off / 1800) * 1800
        start = dt.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        still = {self.eng.db.key_for(p["ticket"], p.get("comment", "")) for p in self.eng.my_positions()}
        tot: dict = {}
        for c in closed:
            k = self.eng.db.key_for(c["pos"], "") or f"p{c['pos']}"
            if k not in still:
                g = tot.setdefault(k, [0.0, 0.0])
                g[0], g[1] = g[0] + c["profit"], max(g[1], c["time"] - off)
        mine = [p for p, t in tot.values() if t >= start]
        got = (sum(p < -0.5 for p in mine), sum(p > 0.5 for p in mine))
        self._ends = (self._today(), time.monotonic(), got)
        return got

    @staticmethod
    def on_trade(r: dict) -> bool:
        """Ha una condizione che si può guardare solo sul trade aperto."""
        return bool(set(r.get("if") or {}) & set(ON_TRADE))

    async def _true(self, r: dict, sig: dict | None = None, text: str = "", entry: float | None = None, trade: tuple | None = None,
                    channel: str | None = None, cid=None) -> bool:
        """trade = (numero del segnale, posizioni aperte): per le regole sui trade aperti."""
        c = r["if"]
        if trade is not None:
            mine, items = self.eng.db.get(trade[0]) or {}, trade[1]
            channel, cid = mine.get("channel"), mine.get("chat_id")
            adds = set(mine.get("add_tickets") or [])
            if "added" in c and any(p["ticket"] in adds for p in items) != c["added"]:
                return False
            if "levels" in c and (len(self.eng._level_groups(items)) > 1) != c["levels"]:
                return False
            seen = int(mine.get("tp_seen") or 0)
            if c.get("touched") and seen < c["touched"] or c.get("untouched") and seen >= c["untouched"]:
                return False
            if c.get("result") and (sum(p.get("profit") or 0 for p in items) > 0) != (c["result"] == "gain"):
                return False
            if c.get("side") and c["side"] != (items[0]["side"] if items else mine.get("side")):
                return False
        if not self.here(r, cid):
            return False
        if c.get("channel") and is_hustle(channel or "") != (c["channel"] == "achustle"):
            return False
        if not self.in_time(c, dt.datetime.now()):
            return False
        if trade is None and c.get("side") and c["side"] != (sig or {}).get("side"):
            return False
        if c.get("says") and not self._says(r, sig or {}, text):
            return False
        if c.get("today") and not self._reached(r):
            return False
        if c.get("open"):
            keys = {self.eng.db.key_for(p["ticket"], p.get("comment", "")) or p["ticket"] for p in self.eng.my_positions()}
            if len(keys) < c["open"]:
                return False
        if c.get("sl_size"):
            sl = (sig or {}).get("sl")
            if sl is None or not entry:
                return False
            size = abs(entry - sl)
            if not (size > c["sl_size"]["value"] if c["sl_size"]["dir"] == "more" else size < c["sl_size"]["value"]):
                return False
        if c.get("losses") or c.get("wins"):
            bad, good = await self._closed_today(30 if r["on"] == "always" else 3)
            if bad < c.get("losses", 0) or good < c.get("wins", 0):
                return False
        return True

    @staticmethod
    def _says(r: dict, sig: dict, text: str) -> bool:
        """Lo dice Claude mentre legge il messaggio («own»); se ha letto il programma, valgono le parole."""
        own = sig.get("own")
        if isinstance(own, list):
            return r["id"] in own
        low = " ".join((text or "").lower().split())
        return any(re.search(rf"(?<!\w){re.escape(w)}(?!\w)", low) for w in r["if"]["says"]["words"])

    def _reached(self, r: dict) -> bool:
        """«Oggi sono arrivato a…»: una volta raggiunto vale fino a mezzanotte, anche se poi il conto torna indietro."""
        if r.get("hit") == self._today():
            return True
        v, t = self.eng.status_snapshot()["today_pl"], r["if"]["today"]
        if v is None or not (v >= t["value"] if t["dir"] == "up" else v <= t["value"]):
            return False
        r["hit"] = self._today()
        self.save()
        return True

    # ---------------------------------------------------------------- quando arriva qualcosa da Mo
    def prompt(self) -> str:
        """Quello che Claude deve guardare in più mentre legge i messaggi ("" se non serve)."""
        rows = [f"\n{r['id']}: il messaggio {r['if']['says']['meaning']} (for example: {', '.join(r['if']['says']['words'])})"
                for r in self.active(*ON) if r["if"].get("says")]
        # «ogni volta che dice close half»: senza dirglielo, la seconda volta la prenderebbe per un doppione
        take = [r for r in self.active("take") if "who" in r]
        only = {who(self._name(r)) for r in take} if all(r.get("cid") is not None for r in take) else set()
        again = "" if not take else (
            "\n\nTHE OWNER'S CHOICE ABOUT TAKING PROFITS" + ("" if len(only) != 1 else " (only for the messages of Mo's channel)" if only == {"Mo"} else
                                                        " (only for the messages of the second channel, achustle)") + ": he counts every message that tells followers to take profits or close a part as a new order, also "
            "when it only repeats one just done, with the same words or not. Answer \"close_part\" again, not \"none\"; the program knows how much is "
            "left and never closes too much. Comments, results, hype about targets already hit, members and \"later\" are still \"none\".")
        return again if not rows else again + (
            "\n\nQUESTIONS OF THE OWNER. They never change your reading above. Add to your JSON the key \"own\": the list of the numbers that are "
            "true for this message (by its meaning, read together with what he has just written about the same trade), [] if none:" + "".join(rows))

    async def on_signal(self, r: dict, s: dict, key, ordered: bool) -> tuple[dict, list[str], str | None]:
        """Un segnale nuovo: (impostazioni, righe per il registro, motivo per non aprirlo)."""
        rules = self.active("signal")
        if not rules:
            return s, [], None
        sig = self.eng.db.get(key) or {}
        text = str(sig.get("text") or "")
        entry = None
        if any(x["if"].get("sl_size") for x in rules):
            both = [x for x in (r.get("entry"), r.get("entry2")) if x]
            entry = sum(both) / len(both) if both else await self.eng._price_now()
        mine = [x for x in rules if await self._true(x, r, text, entry, channel=sig.get("channel"), cid=sig.get("chat_id"))]
        skip = next((x for x in mine if x["do"] == "skip"), None)
        if skip:
            return s, [], f"è una tua regola («{self.text(skip)}»)"
        told = []
        exact = min((x for x in mine if x["do"] == "lots" and x.get("lot")), key=lambda x: x["lot"], default=None)
        lots = None if exact else min((x for x in mine if x["do"] == "lots"), key=lambda x: x["percent"], default=None)
        if exact and not ordered:
            s = dict(s, lot_mode="fixed", fixed_lot=exact["lot"], lot_split="")
            told.append(f"regola tua: {_g(exact['lot'])} lotti a posizione")
        if lots and not ordered:                       # «il prossimo con metà lotto» detto adesso vince sulla regola
            f = lots["percent"] / 100
            small = s["lot_mode"] == "fixed" and s["fixed_lot"] * f < 0.01 - 1e-9
            s = dict(s, fixed_lot=max(0.01, int(s["fixed_lot"] * f * 100 + 1e-6) / 100), risk_percent=s["risk_percent"] * f,
                     risk_money=s["risk_money"] * f, claude_risk_pct=s["claude_risk_pct"] * f)
            told.append(f"regola tua: lotto al {_g(lots['percent'])}%" + (" (più piccolo di 0,01 non si può)" if small else ""))
        tps = next((x for x in mine if x["do"] == "tps"), None)
        if tps:
            sig["rule_tps"] = tps["tps"]               # resta scritto nel trade: vale anche dopo, finché è aperto
            self.eng.db.save()
            from .risk import with_plan
            s = with_plan(s, sig)
            told.append("regola tua: solo " + ", ".join(f"TP{x}" for x in tps["tps"]))
        return s, told, None

    async def on_order(self, r: dict, text: str, channel: str | None = None, cid=None) -> tuple[dict, str | None]:
        """Mo chiede qualcosa sui trade aperti: (lettura, motivo per non farlo)."""
        sig = r
        if r.get("side") not in ("buy", "sell") and cid is not None:      # «close all» non dice se è un BUY o un SELL: lo dice il trade aperto
            keys = self.eng._channel_signals(cid)
            sig = dict(r, side=(self.eng.db.get(max(keys)) or {}).get("side") if keys else None)
        if r.get("also_breakeven"):                    # «prendete profitto e mettete a pareggio»: sono due richieste
            for x in self.active("breakeven"):
                if x["do"] == "skip" and not self.on_trade(x) and await self._true(x, sig, text, channel=channel, cid=cid):
                    r = dict(r, also_breakeven=False)
        for x in self.active(KINDS.get(r["kind"], r["kind"])):
            if "who" not in x and x["do"] in ("skip", "part") and not self.on_trade(x) and await self._true(x, sig, text, channel=channel, cid=cid):
                if x["do"] == "skip":
                    return r, f"è una tua regola («{self.text(x)}»)"
                if x["do"] == "part":
                    r = dict(r, percent=x["percent"])
        return r, None

    # ---------------------------------------------------------------- da sola, una volta al giorno
    async def tick(self):
        if not self.rows or not self.eng.mt5_connected() or not ((self.eng.state or {}).get("account") or {}).get("login"):
            return
        rows = self.active("always")
        for r in self.active(*[x for x in ON if x != "always"]):       # «se oggi arrivo a +100»: si segna quando succede
            if r["if"].get("today"):
                self._reached(r)
        for r in rows:
            if r.get("done") == self._today() or not await self._true(r):
                continue
            if r not in self.rows or not r.get("active", True):        # tolta mentre controllavo
                continue
            r["done"] = self._today()                  # prima si segna: non può partire due volte
            self.save()
            await self._run(r)

    async def _run(self, r: dict):
        eng, what = self.eng, self.text(r)
        tickets = [p["ticket"] for p in eng.my_positions()]
        if not tickets and not (r["do"] == "close" and eng.my_orders()):
            eng.ui.on_log(f"Regola tua: {what} → non c'era niente di aperto", "info")
            return
        res = await eng.button("breakeven", tickets) if r["do"] == "breakeven" else \
            await eng.button("close", None if r["do"] == "close" else tickets, r.get("percent", 100))
        eng.ui.on_log(f"Regola tua: {what}", "trade")
        for x in res:
            eng.ui.on_log(f"  → {x}", "trade")
        from .buddy import _clean
        ok = any(str(x).startswith(("OK", "[PROVA")) for x in res)
        bad = next((str(x) for x in res if not str(x).startswith(("OK", "[PROVA"))), "")
        line = f"📏 {html.escape(what)}" + (f"\n⚠️ {html.escape(_clean(bad))}" if bad and not ok else "")
        eng.buddy.event(f"È scattata una regola che il capo aveva scritto: «{what}». Risultato: {_clean('; '.join(map(str, res)))}", line, line)

    # ---------------------------------------------------------------- «voglio che…»
    def _points(self) -> int:
        sym = self.eng.resolve_symbol("XAUUSD") if self.eng.mt5_connected() else None
        pt = self.eng._point(sym) if sym else 0
        return round(1 / pt) if pt else 100

    def _ask(self, text: str, cid=None, name: str = "") -> dict | None:
        """Bloccante. Claude si apre solo per questa domanda e poi si chiude."""
        b, s = self.eng.buddy, self.eng.settings.get()
        rules = self.rows
        if cid is not None:
            s = for_channel(s, cid)
            rules = [r for r in rules if r["on"] != "set" and self.here(r, cid)]
        rows = []
        for k, (_k, lab, kind, opts, _h) in SETS.items():
            if k in QUIET or cid is not None and k not in CHANNEL_OWN:
                continue
            rows.append(f"- {k}: {lab}. {allowed(kind, opts)}. Now: {json.dumps(s.get(k), ensure_ascii=False)}")
        mine = "\n".join(f"{r['id']}: {self.text(r)}{'' if self.is_on(r) else ' (switched off)'}" for r in rules) or "none"
        old = "\n".join(f"{w}: {t}" for at, w, t in self.turns if time.time() - at < 600) or "none"
        only = "" if cid is None else f"THIS IS ONLY ABOUT THE CHANNEL {name!r}: the program already applies it only there, so never add the condition \"channel\".\n\n"
        chat = "\n".join(f"{'owner' if w == 'capo' else 'assistant'}: {t[:300]}" for w, t in list(b.turns)[-10:]) or "none"
        ask = b._scrub(f"SETTINGS:\n{chr(10).join(rows)}\n\nHIS RULES:\n{mine}\n\nCHAT WITH HIS ASSISTANT (only to understand what he refers to, never a request):\n"
                       f"{chat}\n\nCONVERSATION:\n{old}\n\n{only}HE WRITES:\n{text}")
        end = time.monotonic() + TIMEOUT
        for model in (READER, b.model):                # Opus; se non si può usare, Sonnet
            ses = None
            try:
                ses = b.make(b._exe[0], model, SYSTEM.replace("{PTS}", str(self._points())))
                raw = ses.ask(ask, max(5.0, end - time.monotonic()))
                m = re.search(r"\{.*\}", raw or "", re.S)
                d = json.loads(m.group(0), strict=False) if m else None
                return d if isinstance(d, dict) else None
            except (ValueError, TimeoutError) as e:
                log.warning("regole: %r", e)
                return None
            except Exception as e:      # noqa: BLE001
                log.warning("regole, %s: %s", model, e)
            finally:
                if ses is not None:
                    ses.close()
        return None

    async def hear(self, text: str):
        """Una frase scritta al bot: fa vedere cosa ha capito e chiede conferma. Non cambia niente da sola."""
        a, p = self.eng.assistant, await self.plan(text, heard=True)
        if "say" in p:
            await a.say(html.escape(p["say"], False))
            return
        await a.ask("rule", None, "Capo, ho capito così:\n" + "\n".join(p["lines"]) + "".join(f"\nℹ️ {x}" for x in p["notes"]) + "\nConfermi?",
                    data=p["data"])

    async def plan(self, text: str, cid=None, name: str = "", heard: bool = False) -> dict:
        """Come _plan, e lo fa sapere anche al Claude con cui il capo parla (4.09). heard = la frase lui l'ha già sentita."""
        p = await self._plan(text, cid, name)
        said = p.get("say") or "regola capita così, aspetta il suo sì: " + re.sub(r"<[^>]+>", "", "; ".join(p.get("lines") or []))
        self._share(said, None if heard else text, name)
        return p

    def _share(self, mine: str, text: str | None = None, name: str = ""):
        turns = self.eng.buddy.turns
        if text:
            turns.append(("capo", f"(nella pagina delle regole{', solo per ' + name if name else ''}) {' '.join(text.split())[:300]}"))
        turns.append(("tu", html.unescape(mine)[:600]))

    async def _plan(self, text: str, cid=None, name: str = "") -> dict:
        """Cosa ha capito di una frase: {"say"} se deve chiedere o spiegare qualcosa, altrimenti {"lines", "notes", "data"} da confermare.
        Con cid vale solo per quel canale (4.07)."""
        b = self.eng.buddy
        text = " ".join(text.split())[:4000]          # anche una strategia intera, raccontata a voce
        if not b.on():
            return {"say": "Capo, per capire le regole a parole mi serve Claude, e adesso non è collegato. Riprova tra poco."}
        d = await asyncio.to_thread(self._ask, text, cid, name)
        if d is None:
            return {"say": "Capo, Claude non mi ha risposto: riscrivimela tra un attimo. Non ho cambiato niente."}
        self.turns.append((time.time(), "owner", text))
        sets, new, lines, why = {}, [], [], ""
        items = d.get("items") if isinstance(d.get("items"), list) else []
        for it in items[:10]:
            if isinstance(it, dict) and "set" in it:
                k = it["set"]
                v = value(k, it.get("value")) if k in SETS else None
                if v is None:
                    why = f"quel valore per «{label(k)}» non va bene" if k in SETS else "questa impostazione da qui non la posso toccare"
                    break
                if cid is not None and k not in CHANNEL_OWN:
                    say = f"«{label(k)}» è una sola per tutti i canali: riscrivilo scegliendo «Tutti i canali»."
                    self.turns.append((time.time(), "you", say))
                    return {"say": say}
                sets[k] = v
            else:
                r, why = make(it)
                if r is None:
                    break
                new.append(self._folder(dict(r, said=text[:200]), cid, name))
        gone = [r for r in self.rows if r["id"] in (d.get("remove") if isinstance(d.get("remove"), list) else [])]
        skip = []                                      # quelle per tutti non si tolgono da un canale: lì smettono di valere, per gli altri restano
        if cid is not None:
            skip = [r for r in gone if r.get("cid") is None and r["on"] != "set"]
            gone = [r for r in gone if str(r.get("cid")) == str(cid)]
        if not why and len(self.rows) - len(gone) + len(new) > MOST:
            why = f"hai già {MOST} regole: togline una prima"
        if why:
            say = f"Capo, {why}. Me la ridici con un esempio?"
            self.turns.append((time.time(), "you", say))
            return {"say": say}
        live = self.eng.settings.get()
        now = dict(live) if cid is None else for_channel(live, cid)       # come sarebbero tolte quelle che vuole togliere
        for r in gone:
            if r["on"] == "set" and self.is_on(r):
                now.update(r["was"])
        if "tp_pick" in sets:                          # i TP si scelgono in un posto solo: le altre scelte non devono tagliarli
            sets = dict(sets, max_tps=0, multi_tp_mode="split")
        lot = [k for k in ("fixed_lot", "risk_percent", "risk_money") if k in sets]
        if len(lot) == 1 and "lot_mode" not in sets:   # «usa 0,02 lotti» mentre il lotto era in percentuale
            sets = dict(sets, lot_mode="fixed" if lot[0] == "fixed_lot" else lot[0])
        after = dict(now, **sets)
        one_breakeven(after, sets)                     # un pareggio solo per volta: se ne accende uno, l'altro si spegne
        diff = {k: v for k, v in after.items() if v != now.get(k)}
        if not diff and not new and not gone and not skip:
            say = d.get("say") if isinstance(d.get("say"), str) and d["say"].strip() else ""
            say = b.polite(say or ("è già così, non devo cambiare niente." if sets else "non ho capito bene: me lo ridici con un esempio?"), 700)
            self.turns.append((time.time(), "you", say))
            return {"say": say}
        lines += [f"❌ Tolgo: {html.escape(self.text(r), False)}" + (f" (torna {html.escape(self.base(r), False)})" if r["on"] == "set" and self.is_on(r) else "")
                  for r in gone]
        lines += [f"❌ Per {html.escape(name, False)} non vale più: {html.escape(self.text(r), False)}" for r in skip]
        lines += [f"⚙️ {html.escape(label(k), False)}: {shown(k, now.get(k))} → <b>{shown(k, v)}</b>" for k, v in diff.items()]
        lines += [f"📏 <b>{html.escape(self.text(r), False)}</b>" for r in new]
        self.turns.append((time.time(), "you", "asked to confirm: " + re.sub(r"<[^>]+>", "", "; ".join(lines))))
        notes = await self._notes(new, after)
        for c, own in live["channel_sets"].items() if cid is None else ():             # quel canale ha la sua: questa non lo tocca
            ch, mine = (getattr(self.eng, "channels", None) or {}).get(int(c)), [k for k in diff if k in own and k not in QUIET]
            if ch and mine:
                notes.append(f"{html.escape(ch, False)} ha la sua cartella: lì «{html.escape(label(mine[0]), False)}» resta {shown(mine[0], own[mine[0]])}.")
        for r in new if cid is None else ():                       # lo stesso per le regole: in quel canale vince la sua
            for c, ch in (getattr(self.eng, "channels", None) or {}).items():
                if r.get("cid") is None and r["if"].get("channel", "mo" if not is_hustle(ch) else "achustle") == ("achustle" if is_hustle(ch) else "mo") \
                        and any(str(x.get("cid")) == str(c) and self.slot(x) == self.slot(r) for x in self.active(r["on"])):
                    notes.append(f"{html.escape(ch, False)} ha già una regola sua per lo stesso momento: lì resta valida quella.")
        if isinstance(d.get("say"), str) and d["say"].strip():       # quello che non può fare, o un dubbio: non resta nascosto
            notes.append(html.escape(b.polite(d["say"].strip(), 400), False))
        if cid is not None:
            mine = (live.get("channel_sets") or {}).get(str(cid)) or {}
            return {"lines": lines, "notes": list(dict.fromkeys(notes)), "data": {
                "cid": cid, "name": name, "sets": diff, "own": own_sets(live, mine, diff) if diff else mine, "live": live, "said": text[:200], "new": new,
                "gone": [r["id"] for r in gone], "skip": [r["id"] for r in skip]}}
        return {"lines": lines, "notes": list(dict.fromkeys(notes)),
                "data": {"sets": diff, "was": {k: live.get(k) for k in diff}, "said": text[:200], "new": new, "gone": [r["id"] for r in gone]}}

    def _folder(self, r: dict, cid, name: str) -> dict:
        """Di chi è una regola nuova. «Per Mo…» scritto al bot va nella sua cartella, se lì ce n'è già una per lo stesso momento: se no non scatterebbe."""
        if cid is None and r["if"].get("channel"):
            mine = [(c, n) for c, n in (getattr(self.eng, "channels", None) or {}).items() if is_hustle(n) == (r["if"]["channel"] == "achustle")]
            if len(mine) == 1 and any(str(x.get("cid")) == str(mine[0][0]) and self.slot(x) == self.slot(r) for x in self.active(r["on"])):
                cid, name = mine[0]
        if cid is None:
            return r
        return dict(r, cid=int(cid), cname=name, **{"if": {k: v for k, v in r["if"].items() if k != "channel"}})

    async def _notes(self, new: list[dict], s: dict) -> list[str]:
        out = []
        if s["lot_mode"] == "fixed" and s["fixed_lot"] > s["max_lot_per_trade"]:
            out.append(f"Il tuo lotto massimo per posizione è {num(s['max_lot_per_trade'])}: sopra non vado finché non alzi anche quello.")
        for r in new:
            if r["do"] == "lots" and "percent" in r and s["lot_mode"] == "fixed" and s["fixed_lot"] * r["percent"] / 100 < 0.01 - 1e-9:
                out.append("Il lotto più piccolo è 0,01: con il tuo lotto di adesso questa regola non può ridurre niente. "
                           "Per rischiare meno puoi dirmi «copia solo il TP1».")
            if r["do"] == "lots" and r.get("lot", 0) > s["max_lot_per_trade"]:
                out.append(f"Il tuo lotto massimo per posizione è {num(s['max_lot_per_trade'])}: sopra non vado finché non alzi anche quello.")
            if r["on"] == "price" and self.eng.mt5_connected() and self.moves.already(dict(r, id=0)):
                out.append("⚠️ Su un trade aperto ci siamo già adesso: se confermi parte subito.")
            if r["on"] == "always":
                try:
                    if await self._true(r):
                        out.append("⚠️ Ci siamo già adesso: se confermi parte subito.")
                except Exception as e:      # noqa: BLE001
                    log.info("regola: %s", e)
        more = sum(len(r["tps"]) for r in new if r["do"] == "add")
        if more and more + (len(s["tp_pick"]) or 2) > s["max_open_trades"]:
            out.append(f"Puoi avere al massimo {s['max_open_trades']} posizioni aperte insieme: con quelle aggiunte non bastano, alza quel numero.")
        return out

    def confirm(self, data: dict) -> str:
        """Il capo ha detto sì. Ritorna cosa scrivergli."""
        eng = self.eng
        sets = data.get("sets") or {}
        if data.get("cid") is not None:
            return self._confirm_here(data)
        if any(eng.settings[k] != v for k, v in (data.get("was") or {}).items()):
            return "⚠️ Nel frattempo le impostazioni sono cambiate: ridimmelo, così non rovino niente."
        gone = [r for r in self.rows if r["id"] in (data.get("gone") or [])]
        for r in gone:
            self._back(r)
        self.rows = [r for r in self.rows if r not in gone]
        if sets:
            self._add(sets, {k: eng.settings[k] for k in sets}, data.get("said", ""))
            eng.settings.update(sets)
            for k, v in sets.items():
                eng.ui.on_log(f"Impostazione cambiata a parole: {label(k)} → {shown(k, v)}", "info")
        if sets or gone:
            eng.ui.on_status(eng.status_snapshot())
        for r in data.get("new") or []:
            self.rows.append(dict(r, id=self._next(), active=True, t=time.time()))
            eng.ui.on_log(f"Regola nuova: {self.text(r)}", "info")
        self.save()
        self.turns.clear()
        self._share("ha detto sì: la regola vale da adesso")
        n = len(data.get("new") or [])
        return "✅ Fatto capo, " + ("vale da subito." if sets or n else "tolta.") + (
            "\n<i>La accendi e la spegni in Impostazioni → Il mio piano.</i>" if sets or n else "")

    def _confirm_here(self, data: dict) -> str:
        """Il sì a una frase che vale per un canale solo."""
        eng, cid, now = self.eng, data["cid"], self.eng.settings.get()
        if any(now[k] != data["live"].get(k) for k in (*SETS, "channel_sets")):
            return "⚠️ Nel frattempo le impostazioni sono cambiate: ridimmelo, così non rovino niente."
        if data["sets"]:
            eng.settings.set_channel(cid, data["own"])
        self.rows = [r for r in self.rows if r["id"] not in data["gone"]]
        for r in self.rows:
            if r["id"] in data["skip"]:
                r["not"] = sorted({*(r.get("not") or []), str(cid)})
        for r in data["new"]:
            self.rows.append(dict(r, id=self._next(), active=True, t=time.time()))
            eng.ui.on_log(f"Regola nuova: {self.text(r)}", "info")
        self.save()
        self.turns.clear()
        self._share(f"ha detto sì: la regola vale da adesso, solo per {data.get('name') or 'quel canale'}")
        eng.ui.on_status(eng.status_snapshot())
        return "✅ Fatto capo, vale da subito."

    def switch(self, i: int, on: bool) -> bool:
        r = next((x for x in self.rows if x["id"] == i), None)
        if r is None:
            return False
        if r["on"] == "set":
            if on and not self.is_on(r):
                now = self.eng.settings.get()
                after = dict(now, **r["sets"])
                one_breakeven(after, dict(r["sets"]))  # se intanto hai scelto un altro pareggio, ne resta comunque uno
                keys = set(r["sets"]) | {k for k, v in after.items() if v != now.get(k)}
                r["sets"], r["was"] = {k: after[k] for k in keys}, {k: now[k] for k in keys}
                self.eng.settings.update(r["sets"])
            elif not on:
                self._back(r)
            self.eng.ui.on_status(self.eng.status_snapshot())
        else:
            r["active"] = bool(on)
            if on and r["on"] == "price":              # riaccesa: sui trade già aperti non parte in quel momento
                self.moves.seed(r)
        if on and r["on"] == "always":                 # riaccesa: non chiude i trade in quel momento, riparte da domani
            r["done"] = self._today()
        self.eng.ui.on_log(f"Regola {'accesa' if on else 'spenta'}: {self.text(r)}", "info")
        self.save()
        return True

    def remove(self, i: int) -> bool:
        r = next((x for x in self.rows if x["id"] == i), None)
        if r is None:
            return False
        self._back(r)
        self.rows = [x for x in self.rows if x["id"] != i]
        self.eng.ui.on_log(f"Regola tolta: {self.text(r)}", "info")
        self.save()
        return True

    # ---------------------------------------------------------------- per la pagina delle Impostazioni
    def view(self) -> list[dict]:
        return [{"id": r["id"], "text": self.text(r), "said": r.get("said", ""), "on": self.is_on(r), "base": self.base(r) if r["on"] == "set" and self.is_on(r) else "",
                 "today": r.get("done") == self._today()} for r in list(self.rows)]
