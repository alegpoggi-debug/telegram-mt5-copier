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
from .settings import DEFAULTS, for_channel, one_breakeven, own_sets
from .story import Story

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
        "follow_partial", "follow_close", "dry_run", "allow_real"}        # impostazioni che si vedono già nei punti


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
        self.sets: dict = {}
        self.flip: dict = {}                     # regola che c'era già → accesa o spenta
        self.born: list = []                     # regole nuove

    @property
    def changed(self) -> bool:
        return bool(self.sets or self.flip or self.born)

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
        out["say"] = MINE if self._on("breakeven") else "yes" if s["follow_breakeven"] else "no"
        out["close"] = MINE if self._on("close") else "yes" if s["follow_close"] else "no"
        return out

    def options(self) -> dict:
        s, adds = self.s, self._adds()
        lot = adds[0].get("lot") if adds else None
        each = f" da {str(lot).replace('.', ',')}" if lot else ""
        return {
            "tps": [("all", "Una per ogni TP"), ("1", "Solo TP1"), ("12", "TP1 e TP2"), ("123", "TP1, TP2 e TP3")],
            "tp1": [("be", "Metto le altre a pareggio"), ("hold", "Lascio tutto com'è")],
            "add": [("add3", f"Ne aggiungo 3{each}: TP1, TP2, TP3"), ("add2", f"Ne aggiungo 2{each}: TP1, TP2"),
                    ("one", f"Ne aggiungo 1 più piccola ({s['zone_add_lot_pct']}%)"), ("no", "Non aggiungo niente")],
            "back": [("swap", "Chiudo le prime, pareggio alle nuove"), ("shut", "Chiudo solo le prime"), ("no", "Lascio tutto com'è")],
            "half": [("smart", "Chiudo la più lontana, o le peggiori"), ("pct", f"Chiudo quanto dice, o il {s['take_percent']}%"), ("no", "Non faccio niente")],
            "say": [("yes", "Metto tutto a pareggio"), ("no", "Non faccio niente")],
            "close": [("yes", "Chiudo tutto"), ("no", "Non faccio niente")]}

    # ---------------------------------------------------------------- cambiare
    def _set(self, **kw):
        for k, v in kw.items():
            self.s[k] = v
            self.sets[k] = v

    def _swap(self, old: list, new: list):
        """Spegne le regole di prima e accende quelle della scelta."""
        slots = {self.eng.rules.slot(R.make(r)[0]) for r in new}
        names = (getattr(self.eng, "channels", None) or {}).values()
        alone = sum(("achustle" if is_hustle(n) else "mo") == self.ch for n in names) <= 1
        for r in old:
            if self.cid is not None and r.get("cid") is None and not (r["if"].get("channel") == self.ch and alone):
                if self.eng.rules.slot(r) not in slots:
                    raise Blocked("Qui vale una regola che hai messo per tutti i canali. Cambiala nella cartella Base.")
                continue                         # quella della cartella ne prende il posto, per gli altri canali resta
            r["active"] = False
            self._note(r, False)
        for d in new:
            d = R.make(d)[0]
            was = next((r for r in self.rows if r["on"] != "set" and (str(r["cid"]) if r.get("cid") is not None else None) == (None if self.cid is None else str(self.cid))
                        and pack.core(r) == pack.core(d)), None)
            if was is not None:
                was["active"] = True
                self._note(was, True)
                continue
            d = dict(d, id=max([r["id"] for r in self.rows], default=0) + 1, active=True, t=time.time(), **(
                {"cid": self.cid, "cname": self.name, "pack": True} if self.cid is not None else {}))
            self.rows.append(d)
            self.born.append(d)

    def _note(self, r: dict, on: bool):
        if r in self.born:
            if not on:
                self.born.remove(r)
                self.rows.remove(r)
            return
        was = next(x for x in self.eng.rules.rows if x["id"] == r["id"]).get("active", True)
        self.flip.pop(r["id"], None)
        if was != on:
            self.flip[r["id"]] = on

    def choose(self, step: str, v: str):
        """Una scelta. Se non si può fare solleva Blocked e non cambia niente."""
        now = self.values()
        if v == MINE or v == now.get(step):
            return
        keep = copy.deepcopy((self.rows, self.s, self.sets, self.flip)), list(self.born)
        try:
            self._choose(step, v, now)
        except Blocked:
            (self.rows, self.s, self.sets, self.flip), born = keep
            self.born = [r for r in self.rows if r["id"] in {b["id"] for b in born}]
            raise
        if step != "tps" and len(self.rows) > R.MOST:
            raise Blocked(f"Hai troppe regole (al massimo {R.MOST}): togline qualcuna in «Regole a parole mie».")

    def _choose(self, step: str, v: str, now: dict):
        if step == "tps":
            self._set(tp_pick=list(TPS[v]), max_tps=0, multi_tp_mode="split")
        elif step in ("tp1", "say"):
            tp1, say = (v, now["say"]) if step == "tp1" else (now["tp1"], v)
            rules = self._tp1()
            if step == "say":
                self._swap(self._on("breakeven"), [])
            if tp1 == MINE and rules:            # al TP1 fa una cosa sua: si cambia solo cosa fare quando lo scrive Mo
                self._set(follow_breakeven=say == "yes")
                return
            both = tp1 == "be" and say == "yes"  # da solo e anche quando lo dice: il «da solo» diventa una regola, perché l'impostazione è una sola
            self._swap(rules, [BE1] if both else [])
            self._set(be_on_tp1=tp1 == "be" and not both, be_tp_n=1, be_after_points=0, follow_breakeven=say == "yes")
        elif step == "add":
            old = self._adds()
            lot = next((r["lot"] for r in old if r.get("lot")), None)
            says = next((r["if"]["says"] for r in old if r["if"].get("says")), ZONE)
            self._swap(old, [dict({"on": "message", "if": {"says": says}, "do": "add", "tps": ADDS[v]}, **({"lot": lot} if lot else {}))] if v in ADDS else [])
            self._set(follow_add_entry=v != "no")
        elif step == "back":
            self._swap(self._back(), {"swap": [SHUT, EVEN], "shut": [SHUT]}.get(v, []))
            if self.s["close_top_mode"] == "back":
                self._set(close_top_mode="off")
        elif step == "half":
            self._swap(self._on("take"), [WORST, FAR] if v == "smart" else [])
            self._set(follow_partial=v != "no")
        elif step == "close":
            self._swap(self._on("close"), [])
            self._set(follow_close=v == "yes")

    def lot(self, v: float):
        if round(v, 2) != self.s["fixed_lot"]:
            self._set(fixed_lot=round(v, 2), lot_mode="fixed")

    # ---------------------------------------------------------------- cosa succederebbe
    def story(self) -> Story:
        live = self.s if self.cid is None else dict(self.live, channel_sets=dict(self.live.get("channel_sets") or {}, **{str(self.cid): self._own()}))
        return Story(_Try(self.eng, live, self.rows), self.cid, self.name)

    def tell(self) -> dict:
        """Punto → cosa succede, con un trade d'esempio."""
        out = {"back": "Serve solo se al punto 3 aggiungi entrate."}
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
        out["half"] = t.message("take", 50) or "Niente."
        t = self.story()
        t.open()
        t.add()
        if t.added:
            out["half"] = f"Con un livello solo: {out['half']}\nCon due livelli: {t.message('take', 50) or 'Niente.'}"
        for k, on in (("say", "breakeven"), ("close", "close")):
            t = self.story()
            t.open()
            out[k] = t.message(on) or "Niente."
        return out

    def rest(self) -> list[dict]:
        """Le altre regole che valgono qui: [{"id", "text", "on"}]."""
        inside = {key(r) for r in (BE1, SHUT, EVEN, WORST, FAR)}
        step = {r["id"] for r in self._tp1() + self._adds() + self._back() + self._on("take", "breakeven", "close")}
        return [{"id": r["id"], "on": r.get("active", True), "text": self.eng.rules.text(r)} for r in self.rows if self._mine(r) and r["id"] not in step
                and not (not r.get("active", True) and (key(r) in inside or r["do"] == "add"))]

    def others(self) -> list[str]:
        """Le impostazioni diverse da quelle di serie che non stanno nei punti."""
        return [f"{n}: {b}" for n, _a, b in pack.changes(dict(DEFAULTS), dict(self.s, **{k: DEFAULTS[k] for k in SEEN}))]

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
        return own_sets(self.live, (self.live.get("channel_sets") or {}).get(str(self.cid)) or {}, self.sets)

    def save(self) -> bool:
        """False = intanto impostazioni o regole sono cambiate da un'altra parte: non tocca niente."""
        eng, rules = self.eng, self.eng.rules
        now = eng.settings.get()
        if rules.ver != self.ver or any(now.get(k) != self.live.get(k) for k in (*R.SETS, "channel_sets")):
            return False
        if self.sets:
            if self.cid is not None:
                eng.settings.set_channel(self.cid, self._own())
            else:
                one_breakeven(self.s, self.sets)
                eng.settings.update({k: self.s[k] for k in self.sets})
        for i, on in self.flip.items():
            for r in rules.rows:
                if r["id"] == i:
                    r["active"] = on
        rules.rows += self.born
        for r in rules.rows:                     # sui trade già aperti non parte in quel momento: aspetta che succeda
            if r["on"] == "price" and (r in self.born or self.flip.get(r["id"])):
                rules.moves.seed(r)
        rules.save()
        eng.ui.on_log("Piano salvato " + (f"per {self.name}" if self.cid is not None else "nella cartella Base"), "info")
        eng.ui.on_status(eng.status_snapshot())
        return True


