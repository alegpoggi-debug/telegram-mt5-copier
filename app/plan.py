"""«Il mio piano» (4.06): tutte le scelte su come gestire un trade in una pagina sola, nell'ordine in cui succedono.

Ogni punto ha poche scelte. Dietro ci sono le stesse impostazioni e le stesse regole di sempre (qui non c'è niente che apre o chiude
operazioni): si leggono da lì e si scrivono lì. Una cosa fatta a modo tuo, che non è tra le scelte, resta com'è («A modo tuo»).
Le regole non si cancellano mai: quelle che non servono più si spengono.
"""
from __future__ import annotations

import copy
import json
import time
from types import SimpleNamespace

from . import pack
from . import rules as R
from .channels import is_hustle
from .settings import CHANNEL_OWN, DEFAULTS, TOGETHER, for_channel, one_breakeven, own_sets
from .story import Story

SAME = "come"                                    # un canale che segue «Tutti i canali»
MINE = "mio"                                     # fatto a modo suo: non si tocca
ZONE = {"meaning": "dice che siamo in fondo alla zona o che sta aggiungendo entrate",
        "words": ["bottom of the zone", "last entries", "adding more entries", "adding entries"]}
BE1 = {"on": "price", "at": {"tp": 1}, "do": "breakeven"}
SHUT = {"on": "price", "at": {"back": 0}, "if": {"added": True}, "do": "close", "who": "first"}
EVEN = {"on": "price", "at": {"back": 0}, "if": {"added": True}, "do": "breakeven", "who": "added"}
WORST = {"on": "take", "if": {"levels": True}, "do": "close", "who": "worst"}
FAR = {"on": "take", "if": {"levels": False}, "do": "close", "who": "far"}
TPS = {"all": [], "1": [1], "12": [1, 2], "123": [1, 2, 3]}
ADDS = {"add2": [1, 2], "add3": [1, 2, 3]}
SEEN = {"fixed_lot", "tp_pick", "max_tps", "multi_tp_mode", "be_on_tp1", "be_tp_n", "be_after_points", "follow_breakeven", "follow_add_entry",
        "follow_partial", "take_percent", "take_again_min", "follow_close_worst", "follow_close", "dry_run", "allow_real"}        # impostazioni che si vedono già nei punti

KEYS = {"tps": TOGETHER[1], "tp1": TOGETHER[2], "say": TOGETHER[2], "add": {"follow_add_entry"}, "back": {"close_top_mode"}, "half": {"follow_partial", "take_percent", "take_again_min"},
        "worst": {"follow_close_worst"},
        "close": {"follow_close"}}               # le impostazioni di ogni punto

ON = ("price", "message", "add_entry", "take", "breakeven", "close")


def kind(r: dict) -> str | None:
    """Il punto di cui parla una regola."""
    if r["on"] == "price":
        return "tp1" if r["at"] == {"tp": 1} else "back" if r["at"] == {"back": 0} else None
    if r["do"] == "add":
        return "add"
    return {"take": "half", "breakeven": "say", "close": "close"}.get(r["on"])


class Blocked(Exception):
    """Quella scelta da qui non si può fare: il testo dice perché."""


def key(r: dict) -> str:
    """Di cosa parla una regola, senza il canale e senza il lotto: per riconoscere quelle delle scelte."""
    r = R.make(r)[0] or r
    cond = {k: v for k, v in (r.get("if") or {}).items() if k != "channel"}
    if "says" in cond:
        cond["says"] = "add" if r["do"] == "add" else cond["says"]
    return json.dumps([r["on"], r.get("at"), cond, r["do"], r.get("who") or "all", r.get("tps"), r.get("percent"), r.get("sl"), r.get("tp"), bool(r.get("also"))],
                      sort_keys=True)


class _Try:
    """Il motore visto con le scelte non ancora salvate: serve solo a raccontare cosa succederebbe."""

    def __init__(self, eng, live: dict, rows: list):
        self._eng = eng
        self.settings = SimpleNamespace(get=lambda: live)
        self.rules = copy.copy(eng.rules)
        self.rules.rows = rows

    def __getattr__(self, name):
        return getattr(self._eng, name)


class Plan:
    def __init__(self, eng, cid=None, name: str = ""):
        self.eng, self.cid, self.name = eng, None if cid is None else int(cid), name
        self.ch = "achustle" if is_hustle(name) else "mo"
        self.live = eng.settings.get()
        self.ver = eng.rules.ver
        self.rows = copy.deepcopy(eng.rules.rows)
        self.s = for_channel(self.live, self.cid) if self.cid is not None else copy.deepcopy(self.live)
        self.mine = copy.deepcopy((self.live.get("channel_sets") or {}).get(str(self.cid)) or {})        # le impostazioni sue, se è un canale
        self.sets: dict = {}
        self.born: list = []                     # regole nuove

    @staticmethod
    def _state(rows) -> dict:
        return {r["id"]: (r.get("active", True), list(r.get("not") or [])) for r in rows}

    @property
    def flip(self) -> dict:
        """Regole che c'erano già e sono cambiate: numero → (accesa, canali dove non vale)."""
        old = self._state(self.eng.rules.rows)
        return {i: v for i, v in self._state(self.rows).items() if i in old and old[i] != v}

    @property
    def changed(self) -> bool:
        return bool(self.sets or self.flip or self.born or self.cid is not None and self._own() != (self.live.get("channel_sets") or {}).get(str(self.cid), {}))

    def same(self, step: str) -> bool:
        """Questo canale qui segue «Tutti i canali»?"""
        return self.cid is not None and not KEYS[step] & set(self._own()) and not any(
            kind(r) == step and (str(r.get("cid")) == str(self.cid) and r.get("active", True) or str(self.cid) in (r.get("not") or [])) for r in self.rows if r["on"] != "set")

    # ---------------------------------------------------------------- quali regole valgono qui
    def _mine(self, r: dict) -> bool:
        return r["on"] != "set" and (r.get("cid") is None or self.cid is not None and str(r["cid"]) == str(self.cid)) \
            and (self.cid is None or r["if"].get("channel", self.ch) == self.ch)

    def _on(self, *on) -> list:
        t = _Try(self.eng, self.live, self.rows).rules
        return [r for r in t.active(*on) if self._mine(r) and t.here(r, self.cid)]

    def _adds(self):
        return [r for r in self._on("message", "add_entry") if r["do"] == "add"]

    def _tp1(self):
        return [r for r in self._on("price") if r["at"] == {"tp": 1}]

    def _back(self):
        return [r for r in self._on("price") if r["at"] == {"back": 0}]

    # ---------------------------------------------------------------- cosa c'è adesso
    def values(self) -> dict:
        s, same = self.s, lambda rs, *want: sorted(map(key, rs)) == sorted(map(key, want))
        tp1, adds, back, take = self._tp1(), self._adds(), self._back(), self._on("take")
        out = {"tps": next((k for k, v in TPS.items() if s["multi_tp_mode"] == "split" and not s["max_tps"] and list(s["tp_pick"] or []) == v), MINE)}
        out["tp1"] = ("be" if same(tp1, BE1) and not s["be_after_points"] else MINE) if tp1 else ("be" if int(s["be_tp_n"]) == 1 else MINE) if s["be_on_tp1"] \
            else MINE if s["be_after_points"] else "hold"
        out["add"] = (next((k for k, v in ADDS.items() if len(adds) == 1 and adds[0]["tps"] == v and not set(adds[0]["if"]) - {"says", "channel"}), MINE) if adds
                      else "one" if s["follow_add_entry"] else "no")
        out["back"] = ("swap" if same(back, SHUT, EVEN) else "shut" if same(back, SHUT) else MINE) if back else MINE if s["close_top_mode"] == "back" else "no"
        out["half"] = ("smart" if same(take, WORST, FAR) else MINE) if take else "pct" if s["follow_partial"] else "no"
        out["worst"] = "yes" if s["follow_close_worst"] else "no"
        out["say"] = MINE if self._on("breakeven") else "yes" if s["follow_breakeven"] else "no"
        out["close"] = MINE if self._on("close") else "yes" if s["follow_close"] else "no"
        return out

    def options(self) -> dict:
        s, adds = self.s, self._adds()
        lot = adds[0].get("lot") if adds else None
        each = f" da {str(lot).replace('.', ',')}" if lot else ""
        return {
            "tps": [("all", "Tutti"), ("1", "Solo TP1"), ("12", "TP1 e TP2"), ("123", "I primi 3")],
            "tp1": [("be", "Le altre a pareggio"), ("hold", "Niente")],
            "add": [("add3", f"Ne apro 3{each}"), ("add2", f"Ne apro 2{each}"), ("one", "1 piccola"), ("no", "Niente")],
            "back": [("swap", "Chiudo le prime + pareggio"), ("shut", "Chiudo le prime"), ("no", "Niente")],
            "half": [("smart", "Chiudo le peggiori"), ("pct", f"Chiudo il {s['take_percent']}%"), ("no", "Niente")],
            "worst": [("yes", "Chiudo le peggiori"), ("no", "Niente")],
            "say": [("yes", "Tutto a pareggio"), ("no", "Niente")],
            "close": [("yes", "Chiudo tutto"), ("no", "Niente")]}

    # ---------------------------------------------------------------- cambiare
    def _set(self, **kw):
        for k, v in kw.items():
            self.s[k] = v
            self.sets[k] = v

    def _swap(self, step: str, new: list):
        """Spegne le regole di prima su questo punto e accende quelle della scelta."""
        for r in [r for r in self._on(*ON) if kind(r) == step]:
            if self.cid is None or r.get("cid") is not None:
                r["active"] = False
                if r in self.born:
                    self.born.remove(r)
                    self.rows.remove(r)
        for d in new:
            d = R.make(d)[0]
            was = next((r for r in self.rows if r["on"] != "set" and (str(r["cid"]) if r.get("cid") is not None else None) == (None if self.cid is None else str(self.cid))
                        and pack.core(r) == pack.core(d)), None)
            if was is not None:
                was["active"] = True
                continue
            d = dict(d, id=max([r["id"] for r in self.rows], default=0) + 1, active=True, t=time.time(), **(
                {"cid": self.cid, "cname": self.name, "pack": True} if self.cid is not None else {}))
            self.rows.append(d)
            self.born.append(d)
        if self.cid is not None:                 # spenta o cambiata la sua, non deve tornare fuori quella per tutti: qui smette di valere, per gli altri resta
            for r in self._on(*ON):
                if r.get("cid") is None and kind(r) == step:
                    r["not"] = sorted({*(r.get("not") or []), str(self.cid)})

    def choose(self, step: str, v: str):
        """Una scelta. Se non si può fare solleva Blocked e non cambia niente."""
        now = self.values()
        if v == SAME:
            if self.cid is not None:
                self._follow(step)
            return
        if v == MINE or v == now.get(step) and (self.cid is None or not self.same(step)):
            return
        keep = copy.deepcopy((self.rows, self.s, self.sets, self.mine)), {r["id"] for r in self.born}
        self._choose(step, v, now)
        if len(self.rows) > R.MOST and self.born:
            (self.rows, self.s, self.sets, self.mine), born = keep
            self.born = [r for r in self.rows if r["id"] in born]
            raise Blocked(f"Hai troppe regole (al massimo {R.MOST}): togline qualcuna qui sotto e riprova.")

    def _follow(self, step: str):
        """Questo punto torna come «Tutti i canali». I due punti del pareggio sono una cosa sola: tornano insieme."""
        steps = {"tp1", "say"} if step in ("tp1", "say") else {step}
        self.mine = {k: v for k, v in self._own().items() if k not in KEYS[step]}
        self.sets = {k: v for k, v in self.sets.items() if k not in KEYS[step]}
        for r in list(self.rows):
            if r["on"] == "set" or kind(r) not in steps:
                continue
            if str(r.get("cid")) == str(self.cid):
                r["active"] = False
                if r in self.born:
                    self.born.remove(r)
                    self.rows.remove(r)
            elif str(self.cid) in (r.get("not") or []):
                r["not"] = [c for c in r["not"] if c != str(self.cid)]
        self._reread()

    def drop(self, k: str):
        """Un'impostazione solo di questo canale torna come per tutti."""
        group = next((g for g in TOGETHER if k in g), {k})
        self.mine = {x: v for x, v in self._own().items() if x not in group}
        self.sets = {x: v for x, v in self.sets.items() if x not in group}
        self._reread()

    def _reread(self):
        self.s = for_channel(dict(self.live, channel_sets=dict(self.live.get("channel_sets") or {}, **{str(self.cid): self._own()})), self.cid)

    def _choose(self, step: str, v: str, now: dict):
        if step == "tps":
            self._set(tp_pick=list(TPS[v]), max_tps=0, multi_tp_mode="split")
        elif step in ("tp1", "say"):
            tp1, say = (v, now["say"]) if step == "tp1" else (now["tp1"], v)
            rules = self._tp1()
            if step == "say":
                self._swap("say", [])
            if tp1 == MINE and rules:            # al TP1 fa una cosa sua: si cambia solo cosa fare quando lo scrive Mo
                self._set(follow_breakeven=say == "yes")
                return
            both = tp1 == "be" and say == "yes"  # da solo e anche quando lo dice: il «da solo» diventa una regola, perché l'impostazione è una sola
            self._swap("tp1", [BE1] if both else [])
            self._set(be_on_tp1=tp1 == "be" and not both, be_tp_n=1, be_after_points=0, follow_breakeven=say == "yes")
        elif step == "add":
            old = self._adds()
            lot = next((r["lot"] for r in old if r.get("lot")), None)
            says = next((r["if"]["says"] for r in old if r["if"].get("says")), ZONE)
            self._swap("add", [dict({"on": "message", "if": {"says": says}, "do": "add", "tps": ADDS[v]}, **({"lot": lot} if lot else {}))] if v in ADDS else [])
            self._set(follow_add_entry=v != "no")
        elif step == "back":
            self._swap("back", {"swap": [SHUT, EVEN], "shut": [SHUT]}.get(v, []))
            if self.s["close_top_mode"] == "back":
                self._set(close_top_mode="off")
        elif step == "half":
            self._swap("half", [WORST, FAR] if v == "smart" else [])
            self._set(follow_partial=v != "no")
        elif step == "worst":
            self._set(follow_close_worst=v == "yes")
        elif step == "close":
            self._swap("close", [])
            self._set(follow_close=v == "yes")

    def take(self, percent=None, again=None):
        """«Take some profits»: quanto chiudere, e dopo quanti minuti rifarlo se lo riscrive (0 = ogni volta)."""
        if percent is not None and percent != self.s["take_percent"]:
            self._set(take_percent=int(percent))
        if again is not None and again != self.s["take_again_min"]:
            self._set(take_again_min=int(again))

    def lot(self, v: float):
        if round(v, 2) != self.s["fixed_lot"]:
            self._set(fixed_lot=round(v, 2), lot_mode="fixed")

    # ---------------------------------------------------------------- cosa succederebbe
    def story(self) -> Story:
        live = self.s if self.cid is None else dict(self.live, channel_sets=dict(self.live.get("channel_sets") or {}, **{str(self.cid): self._own()}))
        return Story(_Try(self.eng, live, self.rows), self.cid, self.name)

    def tell(self) -> dict:
        """Punto → cosa succede, con un trade d'esempio."""
        out = {"back": "Conta solo se a «Adding more entries» ne apro altre."}
        t = self.story()
        out["tps"] = t.open()
        out["tp1"] = t.touch(1) or "Niente."
        t = self.story()
        t.open()
        out["add"] = t.add()[1]
        if t.added:
            out["back"] = t.back() or "Niente, aspetto."
            late = dict(self.story().tell()).get("SE PRENDE IL TP1 E POI TORNA INDIETRO")
            if late:
                out["add"] += "\nAnche se il TP1 è già stato preso e il resto si è chiuso a pareggio. Non se il prezzo era arrivato al TP2, o se aveva già scritto «set breakeven»."
        t = self.story()
        t.open()
        out["half"] = t.message("take") or "Niente."
        t = self.story()
        t.open()
        t.add()
        if t.added:
            out["half"] = f"Se hanno tutte lo stesso prezzo: {out['half']}\nSe hanno prezzi diversi: {t.message('take') or 'Niente.'}"
        t = self.story()
        t.open()
        t.pos += [t._new(t.low, p["tpn"], p["volume"], added=True) for p in list(t.pos)]       # le peggiori ci sono solo con entrate a prezzi diversi
        out["worst"] = f"Con entrate a {t.entry:g} e a {t.low:g}: {t._close(t._groups(t.pos)[0])}" if self.s["follow_close_worst"] else "Niente."
        for k, on in (("say", "breakeven"), ("close", "close")):
            t = self.story()
            t.open()
            out[k] = t.message(on) or "Niente."
        return out

    def rest(self) -> tuple[list[dict], int]:
        """Le regole di questa cartella che non stanno già nei punti, e quante invece ci stanno: ([{"id", "text", "on", "hint"}], n)."""
        vals, rules, out, n = self.values(), self.eng.rules, [], 0
        preset = {key(r) for r in (BE1, SHUT, EVEN, WORST, FAR)}
        names = {str(c): " ".join(str(x).split()) for c, x in (getattr(self.eng, "channels", None) or {}).items()}
        for r in self.rows:
            if (None if r.get("cid") is None else str(r["cid"])) != (None if self.cid is None else str(self.cid)):
                continue
            on, hint = rules.is_on(r), []
            if r["on"] == "set":
                if set(r["sets"]) <= SEEN | {"lot_mode", "tp_index"}:
                    n += on
                    continue
                if on:
                    hint.append(f"Se la spegni torna: {rules.base(r)}")
            else:
                k = kind(r)
                if k and on and vals[k] != MINE:
                    n += 1
                    continue
                if not on and (key(r) in preset or r["do"] == "add" and r["if"].get("says")):
                    continue
                if r.get("cid") is None and on:          # dove c'è una regola di quel canale per lo stesso momento, vince quella
                    off = [x for c, x in names.items() if not rules.here(r, c)]
                    if off:
                        hint.append("Non vale per " + " e ".join(off) + (": ha una scelta sua" if len(off) == 1 else ": hanno una scelta loro"))
            said = r.get("said", "")
            if said:
                hint.insert(0, "Avevi scritto: «" + (said if len(said) <= 90 else said[:90].rsplit(" ", 1)[0] + "…") + "»")
            if r.get("done") == rules._today():
                hint.append("Per oggi è già scattata")
            out.append({"id": r["id"], "on": on, "text": rules.text(r), "hint": " · ".join(hint)})
        return out, n

    def others(self) -> list[tuple[str, str]]:
        """Le altre impostazioni diverse: (chiave, "nome: valore"). Base = diverse da quelle di serie, canale = diverse dalla Base."""
        if self.cid is None:
            hide = SEEN | {k for r in self.rows if r["on"] == "set" and self.eng.rules.is_on(r) for k in r["sets"]}
            return [("", f"{n}: {b}") for n, _a, b in pack.changes(dict(DEFAULTS), dict(self.s, **{k: DEFAULTS[k] for k in hide}))]
        own = self._own()
        out = []
        for k in own:
            if k not in SEEN and k in CHANNEL_OWN:
                out += [(k, f"{n}: {b}") for n, _a, b in pack.changes(self.live, dict(self.live, **{k: own[k]}))]
        return out

    def own_way(self, step: str) -> str:
        """In parole, quello che c'è quando non è tra le scelte."""
        rs = {"tp1": self._tp1, "add": self._adds, "back": self._back}.get(step, lambda: self._on({"half": "take", "say": "breakeven"}.get(step, step)))() if step != "tps" else []
        if rs:
            return " ".join(self.eng.rules.text(r) + "." for r in rs)
        return {"tp1": "Pareggio " + pack._be(self.s) + ".", "back": "Chiudo le entrate più alte quando il prezzo torna lì.",
                "tps": "TP scelti: " + (", ".join(f"TP{x}" for x in self.s["tp_pick"]) or f"i primi {self.s['max_tps']}" if self.s["max_tps"] or self.s["tp_pick"] else
                                        {"first": "solo il primo", "last": "solo l'ultimo"}.get(self.s["multi_tp_mode"], f"solo il n° {self.s['tp_index']}")) + "."}.get(step, "")

    # ---------------------------------------------------------------- salvare
    def _own(self) -> dict:
        return own_sets(self.live, self.mine, self.sets) if self.sets else self.mine

    def save(self) -> bool:
        """False = intanto impostazioni o regole sono cambiate da un'altra parte: non tocca niente."""
        eng, rules = self.eng, self.eng.rules
        now = eng.settings.get()
        if rules.ver != self.ver or any(now.get(k) != self.live.get(k) for k in (*R.SETS, "channel_sets")):
            return False
        flip = self.flip
        self.was = ({k: self.live[k] for k in self.sets} if self.cid is None else copy.deepcopy((self.live.get("channel_sets") or {}).get(str(self.cid)) or {}),
                    {i: v for i, v in self._state(rules.rows).items() if i in flip})
        if self.cid is not None:
            if self._own() != self.was[0]:
                eng.settings.set_channel(self.cid, self._own())
        elif self.sets:
            one_breakeven(self.s, self.sets)
            eng.settings.update({k: self.s[k] for k in self.sets})
            now = eng.settings.get()             # il pareggio sono quattro impostazioni: può essere cambiata anche un'altra
            self.was = ({k: v for k, v in self.live.items() if now.get(k) != v}, self.was[1])
        old = self._state(rules.rows)
        self._put(flip)
        rules.rows += self.born
        for r in rules.rows:                     # sui trade già aperti non parte in quel momento: aspetta che succeda
            if r["on"] == "price" and (r in self.born or r["id"] in flip and r.get("active", True) and not old[r["id"]][0]):
                rules.moves.seed(r)
            elif r["on"] == "price" and r["id"] in flip:
                for c in set(old[r["id"]][1]) - set(r.get("not") or []):
                    rules.moves.seed(r, c)
        rules.save()
        eng.ui.on_log("Piano salvato " + (f"per {self.name}" if self.cid is not None else "per tutti i canali"), "info")
        eng.ui.on_status(eng.status_snapshot())
        self.after = rules.ver, eng.settings.get()
        return True

    def _put(self, state: dict):
        for r in self.eng.rules.rows:
            if r["id"] in state:
                r["active"], off = state[r["id"]]
                r.pop("not", None)
                if off:
                    r["not"] = list(off)

    def undo(self) -> bool:
        """Torna a com'era prima di save(). False = intanto è cambiato altro: non tocca niente."""
        eng, rules, now = self.eng, self.eng.rules, self.eng.settings.get()
        if rules.ver != self.after[0] or any(now.get(k) != self.after[1].get(k) for k in (*R.SETS, "channel_sets")):
            return False
        if self.cid is not None:
            eng.settings.set_channel(self.cid, self.was[0])
        elif self.was[0]:
            eng.settings.update(self.was[0])
        born = {r["id"] for r in self.born}
        rules.rows = [r for r in rules.rows if r["id"] not in born]
        self._put(self.was[1])
        for r in rules.rows:
            if r["on"] == "price" and r["id"] in self.was[1]:
                rules.moves.seed(r)
        rules.save()
        eng.ui.on_log("Piano: annullata l'ultima scelta", "info")
        eng.ui.on_status(eng.status_snapshot())
        return True


