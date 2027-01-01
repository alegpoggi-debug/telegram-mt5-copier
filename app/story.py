"""«Cosa farebbe» (4.04): un trade d'esempio raccontato con le impostazioni e le regole di adesso.

Serve solo a capire: non manda niente a MetaTrader e non chiede niente a Claude. Le decisioni sono quelle del motore (stessi livelli,
stesse divisioni dei lotti, stesse regole); quello che non si può mostrare con un esempio si elenca in fondo.
"""
from __future__ import annotations

import re

from .channels import is_hustle
from .moves import DO
from .settings import for_channel

# numeri d'esempio: entrata, SL, TP, prezzo più basso a cui il canale aggiunge
EXAMPLE = (4412.0, 4405.0, (4416.0, 4422.0, 4430.0), 4408.0)
STATIC = {"side", "channel", "added", "levels", "touched", "untouched"}      # condizioni che nell'esempio si sanno


def _p(x) -> str:
    return f"{round(x, 2):g}".replace(".", ",") if abs(x) < 1e5 else str(x)


def _l(x) -> str:
    return f"{x:.2f}".replace(".", ",")


def _and(xs: list) -> str:
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " e " + xs[-1]


class Story:
    def __init__(self, eng, cid=None, name: str = "", example=EXAMPLE, trade: dict | None = None):
        """trade = un segnale vero (replay.py) al posto dell'esempio: {"side", "entry", "entry2", "sl", "tps"}."""
        self.eng, self.cid, self.name = eng, cid, name
        live = eng.settings.get()
        self.s = for_channel(live, cid) if cid is not None else live
        entry, sl, tps, low = example
        self.sgn = -1 if self.s["direction_filter"] == "sell" else 1
        flip = lambda x: x if self.sgn > 0 else 2 * entry - x      # noqa: E731
        self.entry, self.sl0, self.tps, self.low = entry, flip(sl), [flip(t) for t in tps], flip(low)
        if trade:
            self.sgn, self.entry, self.sl0, self.tps = 1 if trade["side"] == "buy" else -1, trade["entry"], trade["sl"], list(trade["tps"])
            far = trade.get("entry2")
            self.low = far if far and self.sgn * (self.entry - far) > 0 else round((self.entry + self.sl0) / 2, 2)       # il prezzo vero non si sa
        self.side = "buy" if self.sgn > 0 else "sell"
        self.fixed = self.s["lot_mode"] == "fixed"
        self.lot = min(self.s["fixed_lot"], self.s["max_lot_per_trade"]) if self.fixed else 0.10      # con il rischio in % il lotto non si sa
        ch = "achustle" if is_hustle(name) else "mo"
        self.rules = [r for r in eng.rules.rows if r["on"] != "set" and r.get("active", True) and eng.rules.here(r, cid)
                      and r["if"].get("channel", ch) == ch and r["if"].get("side", self.side) == self.side]
        self.shown: set = set()
        self.pos: list = []
        self.n = self.seen = 0
        self.price = None                        # il prezzo del momento, se si sa (replay.py)
        self.added = False

    # ---------------------------------------------------------------- il trade finto
    def _new(self, price, tpn, lot, added=False) -> dict:
        self.n += 1
        s = self.s
        return {"ticket": self.n, "price_open": price, "tpn": tpn, "volume": lot, "side": self.side, "symbol": "XAUUSD", "added": added,
                "sl": round(self.sl0 - self.sgn * (0 if added else s["sl_adjust_points"]) * 0.01, 2),
                "tp": round(self.tps[tpn - 1] - self.sgn * s["tp_adjust_points"] * 0.01, 2)}

    def open(self) -> str:
        from .engine import chosen_tps
        self.pos, self.seen, self.added = [], 0, False
        every = chosen_tps(dict(self.s, _pick=None), list(self.tps))
        tps = every[:self.s["max_open_trades"]]
        lots = self._split(len(tps))
        self.pos = [self._new(self.entry, self.tps.index(t) + 1, x) for t, x in zip(tps, lots) if x]
        n, equal = len(self.pos), len({p["volume"] for p in self.pos}) == 1
        size = "con il lotto calcolato sul rischio che hai scelto" if not self.fixed else f"da {_l(self.pos[0]['volume'])}" if equal else "con il lotto diviso"
        return (f"Apro {n} operazion{'e' if n == 1 else 'i'} {size}: "
                + ", ".join(f"TP{p['tpn']} ({_p(p['tp'])})" + ("" if equal else f" {_l(p['volume'])}") for p in self.pos)
                + f". SL {_p(self.pos[0]['sl'])}." + (f" Di più no: al massimo {n} posizioni aperte." if n < len(every) else ""))

    def _split(self, n: int) -> list:
        """I lotti di ogni operazione, con la ripartizione scelta (come engine.plan_signal; il broker arrotonda a 0,01)."""
        w = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", self.s["lot_split"] or "")][:n] if self.fixed else []
        if not sum(w):
            return [self.lot] * n
        if len(w) < n:
            w += [max(0.0, 100 - sum(w)) / (n - len(w))] * (n - len(w))
        cap = self.s["max_lot_per_trade"]
        return [max(0.01, int(min(self.s["fixed_lot"] * x / sum(w), cap) * 100 + 1e-6) / 100) if x else 0 for x in w]

    def _tp(self, n: int) -> float:
        return self.tps[min(n, len(self.tps)) - 1]

    def _groups(self, ps) -> list:
        return self.eng._level_groups(ps)

    def _names(self, ps: list) -> str:
        out = []
        for price in dict.fromkeys(p["price_open"] for p in ps):
            mine = sorted((p for p in ps if p["price_open"] == price), key=lambda p: p["tpn"])
            whole = len(mine) == sum(p["price_open"] == price for p in self.pos)
            at = f" aperta a {_p(price)}" if len({p["price_open"] for p in self.pos}) > 1 else ""
            out.append(f"quella al TP{mine[0]['tpn']}{at}" if len(mine) == 1 else f"le {len(mine)} aperte a {_p(price)}" if whole and at else
                       "quelle al " + _and([f"TP{p['tpn']}" for p in mine]) + at.replace("aperta", "aperte"))
        return _and(out)

    def _left(self) -> str:
        return " Non resta niente aperto." if not self.pos else f" Resta {self._names(self.pos)}." if len(self.pos) == 1 else f" Restano {self._names(self.pos)}."

    def _close(self, ps: list) -> str:
        if len(ps) == len(self.pos):
            self.pos = []
            return "Chiudo tutto."
        text = f"Chiudo {self._names(ps)}."
        self.pos = [p for p in self.pos if p not in ps]
        return text + self._left()

    def _take(self, items: list, percent) -> str:
        """Come engine._take_one."""
        eng, s, groups = self.eng, self.s, self._groups(items)
        if len(groups) > 1 and percent is None:
            return self._close([p for g in groups[:max(1, int(s["take_levels"]))] for p in g])
        pct = float(s["take_percent"] if percent is None else percent)
        if pct >= 100:
            return self._close(items)
        if not self.fixed:
            return f"Chiudo circa il {_p(pct)}% dei lotti" + (", partendo dal livello peggiore." if len(groups) > 1 else ".")
        total = sum(eng._cents(p) for p in items)
        if total < 2:
            return "Niente: resta una sola operazione da 0,01 e non si può dividere."
        left, parts = min(total - 1, max(1, int(total * pct / 100 + 0.5))), []
        want = left
        for g in groups:
            have = sum(eng._cents(p) for p in g)
            parts += eng._share(g, min(left, have), s)
            left -= min(left, have)
        whole = [p for p, c in parts if c >= eng._cents(p)]
        if len(whole) == len(parts):
            return self._close(whole)
        text = f"Chiudo {_l(want / 100)} lotti su {_l(total / 100)}" + (", partendo dal livello peggiore." if len(groups) > 1 else ".")
        for p, c in parts:
            p["volume"] = round(p["volume"] - c / 100, 2)
        self.pos = [p for p in self.pos if p["volume"] > 0]
        return text

    def _even(self, ps: list) -> str:
        """Pareggio: all'entrata, solo se avvicina lo SL."""
        off = 0 if self.s["be_price"] == "channel" else self.s["be_offset_points"] * 0.01
        return self._stop([(p, p["price_open"] + self.sgn * off) for p in ps], "a pareggio")

    def _stop(self, todo: list, word: str = "") -> str:
        done = [(p, round(x, 2)) for p, x in todo if self.sgn * (x - p["sl"]) > 0]
        if done and self.price is not None and not any(self.sgn * (self.price - x) > 0 for _p1, x in done):
            return f"Non riesco a spostare lo SL: il prezzo ({_p(self.price)}) non è ancora oltre quel punto."
        done = [(p, x) for p, x in done if self.price is None or self.sgn * (self.price - x) > 0]
        for p, x in done:
            p["sl"] = x
        if not done:
            return ""
        ps, at = [p for p, _x in done], _and([_p(x) for x in dict.fromkeys(x for _p2, x in done)])
        who = "tutto" if len(ps) == len(self.pos) and len(ps) > 1 else self._names(ps)
        return f"Metto {word} {who}: SL a {at}." if word else f"Sposto lo SL a {at}" + (f" per {who}." if len(ps) < len(self.pos) else ".")

    # ---------------------------------------------------------------- le regole
    def _true(self, r: dict) -> bool:
        c = r["if"]
        if set(c) - STATIC - ({"says"} if r["on"] == "message" else set()):
            return False
        if "added" in c and any(p["added"] for p in self.pos) != c["added"] or "levels" in c and (len(self._groups(self.pos)) > 1) != c["levels"]:
            return False
        return not (c.get("touched") and self.seen < c["touched"] or c.get("untouched") and self.seen >= c["untouched"])

    def _pick(self, who: str) -> list:
        ps = self.pos
        if who in ("first", "added"):
            return [p for p in ps if p["added"] == (who == "added")]
        if who == "worst":
            g = self._groups(ps)
            return g[0] if len(g) > 1 else []
        if who == "far":
            return sorted(ps, key=lambda p: abs(p["tp"] - p["price_open"]))[-1:]
        return [p for p in ps if p["tpn"] == int(who[2:])] if who.startswith("tp") else list(ps)

    def _do(self, r: dict, better: bool = False) -> str:
        """Fa una regola sul trade finto, come moves.do."""
        self.shown.add(r["id"])
        do = r["do"]
        if do == "skip":
            return "Non lo faccio: è una tua regola."
        if do == "cancel":
            return "Cancello gli ordini in attesa."
        if do == "add":
            return self._add(r["tps"], r.get("lot") or max((p["volume"] for p in self.pos), default=self.lot)) if better else "Non aggiungo niente: il prezzo non è migliore delle prime entrate."
        ps = self._pick(r.get("who", "all"))
        if not ps:
            return ""
        if do == "close" and r.get("who") == "far" and len(self.pos) == 1:
            return self._take(ps, 50) if self.eng._cents(ps[0]) > 1 else "Niente: resta una sola operazione da 0,01, la lascio aperta."
        if do == "close":
            return self._close(ps)
        if do == "part":
            return self._take(ps, r["percent"])
        if do == "breakeven":
            return self._even(ps)
        if do == "tp":
            for p in ps:
                p["tp"], p["tpn"] = self._tp(r["tp"]), min(r["tp"], len(self.tps))
            return f"Sposto il TP a {_p(ps[0]['tp'])}."
        k, v = next(iter(r["sl"].items()))
        return self._stop([(p, self._tp(v) if k == "tp" else p["price_open"] + self.sgn * v) for p in ps])

    def _add(self, tpns: list, lot: float) -> str:
        if self.added:
            return "Non ne aggiungo altre: una volta sola per trade."
        if self.price is not None:                          # come engine._add_now: solo se conviene davvero
            best, sl = min([p["price_open"] for p in self.pos] or [self.entry], key=lambda x: self.sgn * x), self.pos[0]["sl"] if self.pos else self.sl0
            if self.sgn * (best - self.price) < max(abs(best - self.sl0) * 0.15, 0.1):
                return f"Non aggiungo niente: il prezzo ({_p(self.price)}) non è più conveniente della prima entrata ({_p(best)})."
            if self.sgn * (self.price - sl) < 1:
                return "Non aggiungo niente: il prezzo è attaccato allo SL."
            self.low = self.price
        free = max(0, self.s["max_open_trades"] - len(self.pos))
        new = [self._new(self.low, min(n, len(self.tps)), lot, True) for n in tpns][:free]
        self.pos += new
        self.added = bool(new)
        if not new:
            return f"Non aggiungo niente: ho già {self.s['max_open_trades']} posizioni aperte, il tuo massimo."
        size = f" da {_l(lot)}" if self.fixed or lot != self.lot else ""
        return (f"Apro {'un' if len(new) == 1 else 'altre'}{chr(39) + 'altra' if len(new) == 1 else ' ' + str(len(new))}{size} a {_p(self.low)}: "
                + ", ".join(f"TP{p['tpn']}" for p in new) + ", stesso SL." + (f" Le altre no: al massimo {self.s['max_open_trades']} posizioni." if len(new) < len(tpns) else ""))

    def _fire(self, rows: list, better: bool = False) -> list:
        go = [r for r in rows if self._true(r)]                 # prima si guardano tutte, poi si agisce
        return [t for t in (self._do(r, better) for r in go) if t]

    # ---------------------------------------------------------------- cosa succede nel mercato e nel canale
    def touch(self, n: int) -> str:
        """Il prezzo arriva al TP n."""
        out, hit = [], [p for p in self.pos if p["tpn"] == n]
        if hit:
            self.pos = [p for p in self.pos if p not in hit]
            out.append(("Si chiude in guadagno l'operazione al" if len(hit) == 1 else f"Si chiudono in guadagno le {len(hit)} operazioni al") + f" TP{n}.")
        self.seen = max(self.seen, n)
        if self.pos:
            out += self._fire([r for r in self.rules if r["on"] == "price" and r["at"].get("tp") == n])
            if n == 1 and self.s["close_top_mode"] == "tp1" and len(self._groups(self.pos)) > 1:
                out.append(self._close(self._groups(self.pos)[0]))
            if self.s["be_on_tp1"] and self.s["be_tp_n"] == n and self.pos:
                out.append(self._even(self.pos))
        return " ".join(x for x in out if x)

    def back(self) -> str:
        """Il prezzo torna alle prime entrate dopo essere andato contro."""
        out = self._fire([r for r in self.rules if r["on"] == "price" and r["at"].get("back") == 0])
        if self.s["close_top_mode"] == "back" and len(self._groups(self.pos)) > 1:
            out.append(self._close(self._groups(self.pos)[0]))
        return " ".join(out)

    def message(self, on: str, percent=None) -> str:
        """Il canale scrive: take, breakeven, close, add_entry."""
        rows = [r for r in self.rules if r["on"] == on and not set(r["if"]) - STATIC]
        mine = [r for r in rows if r["do"] in DO and "who" in r or r["do"] in ("add", "cancel") or r["do"] == "skip" and self.eng.rules.on_trade(r)]
        go = [r for r in mine if self._true(r)]
        out = self._fire(mine, better=on == "add_entry")
        if any(not r.get("also") for r in go):
            return " ".join(out)
        for r in rows:                                          # le regole di sempre: «non seguire», «quanto chiudere»
            if r not in mine and self._true(r):
                self.shown.add(r["id"])
                if r["do"] == "skip":
                    return " ".join(out + ["Non lo faccio: è una tua regola."])
                percent = r["percent"]
        return " ".join(x for x in out + [self._usual(on, percent)] if x)

    def _usual(self, on: str, percent) -> str:
        s = self.s
        if on == "take":
            return self._take(self.pos, percent) if s["follow_partial"] else "Niente: hai scelto di non seguirlo."
        if on == "breakeven":
            return (self._even(self.pos) or "Lo SL è già lì.") if s["follow_breakeven"] else \
                "Niente: hai scelto che il pareggio si mette da solo." if s["be_on_tp1"] or s["be_after_points"] else "Niente: hai scelto di non seguirlo."
        if on == "close":
            return self._close(self.pos) if s["follow_close"] else "Niente: hai scelto di non seguirlo."
        if not s["follow_add_entry"]:
            return "Non aggiungo niente: è spento nelle impostazioni."
        return self._add([int(s["zone_add_tp"] or 1)], max(0.01, int(max(p["volume"] for p in self.pos) * max(10, min(100, int(s["zone_add_lot_pct"]))) + 1e-6) / 100))

    def add(self) -> tuple[str, str]:
        """Il prezzo è sceso e il canale aggiunge: (frase, cosa faccio)."""
        rows = [r for r in self.rules if r["on"] == "message" and r["do"] == "add"]
        go = [r for r in rows if self._true(r)]
        if go:
            return go[0]["if"]["says"]["words"][0], " ".join(self._fire(go[:1], better=True))
        return "placed my last entries here", self.message("add_entry")

    def again(self, r: dict) -> str:
        """TP1 preso, il resto chiuso a pareggio, e il canale aggiunge (come moves.late)."""
        self.shown.add(r["id"])
        text = self._add(r["tps"], r.get("lot") or self.lot)
        if self.pos:
            self.seen = 0
        return text

    # ---------------------------------------------------------------- il racconto
    def tell(self) -> list[tuple[str, list[tuple[str, str]]]]:
        """[(titolo, [(quando, cosa faccio)])]"""
        who = "achustle" if is_hustle(self.name) else "Mo" if any(x in self.name.upper().replace(" ", "") for x in ("MOFX", "GOLDTRADERMO")) else self.name or "il canale"
        opened = self.open()
        first = [(f"{who} scrive: {self.side.upper()} oro {_p(self.entry)}, SL {_p(self.sl0)}, TP {' / '.join(map(_p, self.tps))}", opened)]
        for n in (1, 2, 3):
            t = self.touch(n) if self.pos else ""
            if t:
                first.append((f"Il prezzo tocca il TP{n}", t))
        out = [("SE VA SUBITO BENE", first)]

        self.open()
        words, t = self.add()
        two = self.added
        down = [(f"Il prezzo va a {_p(self.low)} e {who} scrive «{words}»", t)]
        if two:
            t = self.back()
            down.append((f"Il prezzo torna alle prime entrate ({_p(self.entry)})", t or "Niente, aspetto."))
            for n in (1, 2, 3):
                t = self.touch(n) if self.pos else ""
                if t:
                    down.append((f"Il prezzo tocca il TP{n}", t))
        out.append(("SE PRIMA VA CONTRO", down))

        more = [r for r in self.rules if r["on"] in ("message", "add_entry") and r["do"] == "add"]
        self.open()
        t = self.touch(1)
        if more and len(self.tps) > 1 and self.pos and all(self.sgn * (p["sl"] - p["price_open"]) >= 0 for p in self.pos):
            late = [("Il prezzo tocca il TP1", t), (f"Torna all'entrata ({_p(self.entry)})", f"Si chiude a pareggio {self._names(self.pos)}.")]
            self.pos = []
            late += [(f"Va a {_p(self.low)} e {who} aggiunge", self.again(more[0])),
                     (f"Ma se {who} aveva già scritto «set breakeven», o il prezzo era arrivato al TP2", "Non aggiungo niente: quel trade è finito.")]
            out.append(("SE PRENDE IL TP1 E POI TORNA INDIETRO", late))

        says = []
        ruled = any(r["on"] == "take" and "who" in r for r in self.rules)
        for lv in ("con un livello solo", "con due livelli") if two else ("",):
            for quote, pct in (("close half» o «take some profits", 50),) if ruled else (("close half", 50), ("take some profits", None)):
                self.open()
                if lv == "con due livelli":
                    self.add()
                says.append((f"«{quote}»" + (f", {lv}" if lv else ""), self.message("take", pct) or "Niente."))
                if ruled:
                    says.append(("Lo scrive di nuovo", self.message("take", pct) or "Niente."))
        self.open()
        says.append(("«set breakeven»", self.message("breakeven") or "Niente."))
        self.open()
        says.append(("«I'm out of all trades»", self.message("close") or "Niente."))
        for r in self.rules:
            if r["on"] == "message" and r["do"] != "add" and not set(r["if"]) - STATIC - {"says"}:
                self.open()
                t = " ".join(self._fire([r]))
                if t:
                    says.append((f"«{r['if']['says']['words'][0]}»", t))
        out.append((f"SE {who.upper()} SCRIVE", says))

        s, more = self.s, []
        if s["be_after_points"]:
            more.append(f"Dopo {_p(s['be_after_points'] / 100)} dollari di guadagno metto a pareggio.")
        if s["trailing_points"]:
            more.append(f"Lo SL segue il prezzo a {_p(s['trailing_points'] / 100)} dollari di distanza.")
        if s["scale_in"]:
            more.append(f"Dopo l'entrata metto anche {s['scale_in_count']} ordini in attesa più vicini allo SL.")
        if s["tp_hit_action"] != "nothing":
            more.append("Quando il canale scrive che un TP è stato preso: " + {"breakeven": "SL a pareggio", "partial": "chiudo una parte", "partial_be": "chiudo una parte e SL a pareggio"}
                        [s["tp_hit_action"]] + ".")
        if s["hustle_min_rr"] and is_hustle(self.name):
            more.append(f"Non entro se il rapporto tra SL e TP è sotto 1:{_p(s['hustle_min_rr'])}.")
        if s["direction_filter"] != "both":
            more.append(f"Copio solo i {self.side.upper()}.")
        more += [self.eng.rules.text(r) + "." for r in self.rules if r["id"] not in self.shown]
        if more:
            out.append(("VALE ANCHE QUESTO", [("", x) for x in more]))
        return out
