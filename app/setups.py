"""I setup del capo (3.95): un nome per un insieme di impostazioni di trading e regole a parole, da cambiare in un attimo dal
Mac, dal bot o dal telefono.

- Il setup in uso SONO le impostazioni e le regole di adesso: quello che cambi in Trading o in Regole resta nel setup in uso.
- Mo e achustle possono usare lo stesso setup o uno a testa.
- I trade già aperti finiscono con il setup con cui sono nati (sig["setup"] nel registro dei segnali).
- Mai dentro un setup: conto reale, modalità prova, accessi, canali, rapporto minimo di achustle.
"""
from __future__ import annotations

import copy
import html
import json
import logging
import re
import threading
import time

from .channels import is_hustle
from .config import DATA_DIR
from .rules import SETS, label, shown

log = logging.getLogger(__name__)
FILE = DATA_DIR / "setup_capo.json"
KEYS = tuple(k for k in SETS if k != "hustle_min_rr")
FIRST = "Il mio setup"
MOST = 20
# valori che contano solo se un'altra impostazione è accesa: nelle differenze non servono
NEEDS = {"fixed_lot": ("lot_mode", "fixed"), "risk_percent": ("lot_mode", "risk_percent"), "risk_money": ("lot_mode", "risk_money"),
         "tp_index": ("multi_tp_mode", "index"), "be_tp_n": ("be_on_tp1", True), "be_price": ("follow_breakeven", True),
         "scale_in_count": ("scale_in", True), "scale_in_sl_points": ("scale_in", True), "scale_in_lot_pct": ("scale_in", True),
         "zone_add_lot_pct": ("follow_add_entry", True), "zone_add_tp": ("follow_add_entry", True), "add_entry_max": ("follow_add_entry", True),
         "take_levels": ("follow_partial", True), "take_percent": ("follow_partial", True), "take_tp_first": ("follow_partial", True),
         "take_again_min": ("follow_partial", True), "duplicate_window_min": ("ignore_duplicates", True), "zone_wait_seconds": ("zone_wait", True),
         "trailing_step_points": ("trailing_points", None)}


def plain(name) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", str(name or "").lower()).split())


def matters(k: str, s: dict) -> bool:
    on, want = NEEDS.get(k, (None, None))
    if on is None:
        return True
    return bool(s.get(on)) if want is None else s.get(on) == want


def changes(old: dict, new: dict) -> list[str]:
    """Cosa diventa diverso, una riga per impostazione (HTML semplice)."""
    out = []
    for k in KEYS:
        a, b = old.get(k), new.get(k)
        if a != b and (matters(k, new) or matters(k, old) and k not in NEEDS):
            out.append(f"⚙️ {html.escape(label(k), False)}: {shown(k, a)} → <b>{shown(k, b)}</b>")
    return out


class Setups:
    def __init__(self, engine):
        self.eng = engine
        self.lock = threading.RLock()
        self.rows: list[dict] = []
        self.main, self.hustle = 1, None
        todo = None
        try:
            d = json.loads(FILE.read_text(encoding="utf-8"))
            for r in d["rows"]:
                if isinstance(r.get("id"), int) and r.get("name") and isinstance(r.get("sets"), dict):
                    r["sets"] = {k: v for k, v in r["sets"].items() if k in KEYS}
                    r["rules"] = [x for x in r.get("rules") or [] if isinstance(x, dict) and engine.rules._whole(x)]
                    self.rows.append(r)
            ids = {r["id"] for r in self.rows}
            self.main = d.get("main") if d.get("main") in ids else (self.rows[0]["id"] if self.rows else 1)
            self.hustle = d.get("hustle") if d.get("hustle") in ids else None
            todo = d.get("to") if d.get("to") in ids else None
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            self.rows = []
            try:                                       # file rovinato: si mette da parte, non si cancella
                FILE.replace(FILE.with_name(FILE.stem + ".rovinato.json"))
            except OSError:
                pass
        if not self.rows:
            self.rows, self.main = [{"id": 1, "name": FIRST, "sets": {}, "rules": [], "t": time.time()}], 1
        if todo:                                       # il Mac si è spento a metà di un cambio: si finisce adesso
            self._load(self.row(todo))

    def save(self, to=None):
        try:
            FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp = FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps({"rows": self.rows, "main": self.main, "hustle": self.hustle, "to": to}, ensure_ascii=False), encoding="utf-8")
            tmp.replace(FILE)
        except OSError as e:
            log.warning("setup non salvati: %s", e)

    # ---------------------------------------------------------------- cosa c'è dentro
    def row(self, i) -> dict | None:
        return next((r for r in self.rows if r["id"] == i), None)

    def sets(self, i) -> dict:
        """Le impostazioni di un setup: per quello in uso sono quelle vere di adesso. Una nata dopo vale come adesso."""
        now = self.eng.settings.get()
        r = self.row(i)
        return {k: copy.deepcopy(now[k] if r is None or i == self.main else r["sets"].get(k, now[k])) for k in KEYS}

    def rules(self, i) -> list[dict]:
        r = self.row(i)
        return self.eng.rules.rows if r is None or i == self.main else r["rules"]

    def _hustle(self, cid) -> bool:
        name = self.eng.channels.get(cid) or next((c.get("name") for c in self.eng.settings["tg_channels"] if c.get("id") == cid), "")
        return is_hustle(name)

    def of(self, cid) -> int:
        """Il setup che vale adesso per un canale."""
        return self.hustle if self.hustle and self._hustle(cid) else self.main

    def overlay(self, s: dict, cid) -> dict:
        i = self.of(cid)
        return s if i == self.main else dict(s, **self.sets(i))

    def rules_for(self, cid) -> list[dict]:
        return self.rules(self.of(cid))

    def all_rules(self) -> list[dict]:
        """Tutte le regole di tutti i setup e dei trade ancora aperti con un setup vecchio (i numeri non si ripetono)."""
        out = {r["id"]: r for x in self.rows if x["id"] != self.main for r in x["rules"]}
        for sig in list(self.eng.db.data["signals"].values()):
            for r in (sig.get("setup") or {}).get("rules") or []:
                out.setdefault(r["id"], r)
        out.update({r["id"]: r for r in self.eng.rules.rows})
        return list(out.values())

    def asked(self) -> list[dict]:
        """Le regole di cui Claude deve occuparsi leggendo: setup di Mo, di achustle e dei trade ancora aperti."""
        out = {r["id"]: r for r in self.eng.rules.rows}
        if self.hustle and self.hustle != self.main:
            out.update({r["id"]: r for r in self.rules(self.hustle)})
        for k in self._open_keys():
            for r in ((self.eng.db.get(k) or {}).get("setup") or {}).get("rules") or []:
                out.setdefault(r["id"], r)
        return list(out.values())

    # ---------------------------------------------------------------- trade aperti
    def _open_keys(self) -> set:
        e = self.eng
        live = [e.db.key_for(x["ticket"], x.get("comment", "")) for x in e.my_positions() + e.my_orders()]
        return {k for k in live + list(e._gates) if k is not None}

    def _freeze(self, before: dict):
        """Il setup è cambiato: i trade aperti restano con quello di prima. before = {canale: numero del setup che valeva}."""
        done = False
        for k in self._open_keys():
            sig = self.eng.db.get(k)
            if not sig:
                continue
            cid = sig.get("chat_id")
            had, now = before.get(cid), self.of(cid)
            mine = sig.get("setup")
            if mine and mine.get("id") == now:
                sig.pop("setup")
                done = True
            elif not mine and had is not None and had != now:
                sig["setup"] = {"id": had, "name": self.row(had)["name"], "sets": self.sets(had), "rules": copy.deepcopy(self.rules(had))}
                done = True
        if done:
            self.eng.db.save()

    def split(self, targets: list) -> list[tuple]:
        """Un messaggio su trade nati con setup diversi: [(setup o None, {segnali})]. [] = valgono tutti le regole di adesso."""
        by: dict = {}
        for _k, it in targets:
            k = self.eng.db.key_for(it["ticket"], it.get("comment", ""))
            old = (self.eng.db.get(k) or {}).get("setup") if k is not None else None
            by.setdefault(old["id"] if old else None, (old, set()))[1].add(k)
        return list(by.values()) if any(x is not None for x in by) else []

    # ---------------------------------------------------------------- cambiare
    def _load(self, r: dict):
        """Le impostazioni e le regole di un setup diventano quelle di adesso."""
        eng = self.eng
        sets, rules = self.sets(r["id"]), copy.deepcopy(r["rules"])
        for x in rules:                                # «alle 22 chiudi tutto» scelto alle 23: riparte da domani, non adesso
            if x["on"] == "always":
                x["done"] = eng.rules._today()
        eng.settings.update(sets)
        eng.rules.rows = rules
        eng.rules.save()
        self.main = r["id"]
        self.save()

    def use(self, i: int, who: str = "mo") -> str:
        """Cambia setup subito. Ritorna una frase da mostrare."""
        eng = self.eng
        with self.lock:
            r = self.row(i) if i else None
            if r is None and not (who == "hustle" and not i):
                return "⚠️ Quel setup non c'è più."
            before = {(eng.db.get(k) or {}).get("chat_id"): None for k in self._open_keys()}
            before = {c: self.of(c) for c in before}
            if who == "hustle":
                self.hustle = i or None
                self.save()
                self._freeze(before)
                name = r["name"] if r else "lo stesso di Mo"
                eng.ui.on_log(f"Setup di achustle: {name}", "info")
                said = f"✅ Per achustle adesso uso <b>{html.escape(name, False)}</b>."
            else:
                if i == self.main:
                    return f"👌 «{html.escape(r['name'], False)}» è già in uso."
                old = self.row(self.main)
                old["sets"], old["rules"] = self.sets(self.main), copy.deepcopy(eng.rules.rows)
                self.save(to=i)                        # prima si mette al sicuro quello che si lascia
                self._load(r)
                self._freeze(before)
                eng.ui.on_log(f"Setup in uso: {r['name']}", "info")
                both = self.hustle is None and any(is_hustle(n) for n in eng.channels.values())
                said = f"✅ Adesso uso <b>{html.escape(r['name'], False)}</b>{' per Mo e per achustle' if both else ''}."
        eng.ui.on_status(eng.status_snapshot())
        n = sum(1 for k in self._open_keys() if (eng.db.get(k) or {}).get("setup"))
        return said + ("" if not n else "\n<i>Il trade già aperto finisce con il setup di prima.</i>" if n == 1 else
                       f"\n<i>I {n} trade già aperti finiscono con il setup di prima.</i>")

    def diff(self, i: int, who: str = "mo") -> list[str]:
        """Cosa cambia passando a un setup."""
        now = (self.hustle or self.main) if who == "hustle" else self.main
        i = i or self.main
        out = changes(self.sets(now), self.sets(i))
        t = self.eng.rules.text
        a, b = {t(r) for r in self.rules(now) if r.get("active", True)}, {t(r) for r in self.rules(i) if r.get("active", True)}
        return out + [f"❌ Regola che non vale più: {html.escape(x, False)}" for x in sorted(a - b)] + [
            f"📏 Regola in più: {html.escape(x, False)}" for x in sorted(b - a)]

    # ---------------------------------------------------------------- crearli e modificarli (solo dal Mac)
    def name_problem(self, name: str, i=None) -> str:
        if not plain(name):
            return "Scrivi un nome."
        if len(name.strip()) > 40:
            return "Il nome è troppo lungo."
        if any(plain(r["name"]) == plain(name) and r["id"] != i for r in self.rows):
            return "C'è già un setup con questo nome."
        return "" if i or len(self.rows) < MOST else f"Hai già {MOST} setup: togline uno prima."

    def fresh(self, rules: list[dict]) -> list[dict]:
        """Regole copiate, con numeri nuovi."""
        n = max([r["id"] for r in self.all_rules()], default=0)
        out = []
        for j, r in enumerate(copy.deepcopy(rules), 1):
            r.pop("hit", None)
            r.pop("done", None)
            out.append(dict(r, id=n + j))
        return out

    def create(self, name: str, sets: dict | None = None, rules: list | None = None) -> dict:
        with self.lock:
            r = {"id": max(x["id"] for x in self.rows) + 1, "name": " ".join(name.split())[:40], "t": time.time(),
                 "sets": dict(self.sets(self.main), **{k: v for k, v in (sets or {}).items() if k in KEYS}),
                 "rules": self.fresh(self.eng.rules.rows if rules is None else rules)}
            self.rows.append(r)
            self.save()
            return r

    def rename(self, i: int, name: str):
        with self.lock:
            self.row(i)["name"] = " ".join(name.split())[:40]
            self.save()

    def edit(self, i: int, base: dict):
        """Un setup che non è in uso per Mo, cambiato a parole."""
        with self.lock:
            r = self.row(i)
            r["sets"], r["rules"] = {k: v for k, v in base["sets"].items() if k in KEYS}, base["rules"]
            self.save()

    def remove(self, i: int) -> str:
        with self.lock:
            if i in (self.main, self.hustle):
                return "È in uso: prima passa a un altro setup."
            self.rows = [r for r in self.rows if r["id"] != i]
            self.save()
            return ""

    # ---------------------------------------------------------------- da mostrare
    def summary(self, s: dict, rules: list) -> str:
        """Un setup in una riga."""
        from .rules import _g
        lot = {"fixed": f"lotto {_g(s['fixed_lot'])}", "risk_percent": f"rischio {_g(s['risk_percent'])}% a trade",
               "risk_money": f"rischio {_g(s['risk_money'])} a trade"}[s["lot_mode"]]
        tp = {"first": "solo il TP1", "last": "solo l'ultimo TP", "index": f"solo il TP{s['tp_index']}"}.get(s["multi_tp_mode"]) or (
            ", ".join(f"TP{x}" for x in s["tp_pick"]) if s["tp_pick"] else f"primi {s['max_tps']} TP" if s["max_tps"] else "tutti i TP")
        be = f"pareggio da solo al TP{s['be_tp_n']}" if s["be_on_tp1"] else "pareggio dopo un po' di punti" if s["be_after_points"] else \
            "pareggio quando lo dice il canale" if s["follow_breakeven"] else "niente pareggio"
        take = f"profitto: {s['take_levels']} livell{'o' if s['take_levels'] == 1 else 'i'} o {s['take_percent']}%" if s["follow_partial"] else "«prendete profitto» non seguito"
        n = sum(1 for r in rules if r.get("active", True))
        return " · ".join([lot, tp, be, take] + ([f"{n} regol{'a' if n == 1 else 'e'}"] if n else []))

    def view(self) -> list[dict]:
        with self.lock:
            return [{"id": r["id"], "name": r["name"], "mo": r["id"] == self.main, "hustle": r["id"] == self.hustle,
                     "about": self.summary(self.sets(r["id"]), self.rules(r["id"]))} for r in self.rows]

    def now(self) -> dict:
        h = self.row(self.hustle) if self.hustle else None
        return {"name": self.row(self.main)["name"], "hustle": h["name"] if h else None,
                "two": any(is_hustle(n) for n in self.eng.channels.values())}

    # ---------------------------------------------------------------- dal bot e dal telefono
    def find(self, name) -> dict | None:
        """Il setup con quel nome: uguale, oppure l'unico che ci somiglia («prudente» per «Prudente 2 TP»)."""
        want = plain(name)
        if not want:
            return None
        same = [r for r in self.rows if plain(r["name"]) == want]
        near = [r for r in self.rows if set(want.split()) <= set(plain(r["name"]).split())]
        return same[0] if same else near[0] if len(near) == 1 else None

    def command(self, text: str) -> tuple | None:
        """«setup» → ("list",); «metti Prudente (per achustle)» → ("use", numero, chi). None = non parla di setup."""
        t = plain(text)
        if t in ("setup", "i setup", "i miei setup", "lista setup", "cambia setup", "che setup ho", "quale setup uso"):
            return ("list",)
        m = re.fullmatch(r"(?:metti|mettimi|usa|passa a|passa al|attiva|cambia in|torna a|torna al)\s+(?:(?:il|lo|al)\s+)?(setup\s+)?(.+?)(\s+(?:per|a|su)\s+(?:ac\s*)?(?:ac)?hustle(?:\s+vip)?)?", t)
        if not m:
            return None
        same = [r for r in self.rows if plain(r["name"]) == m.group(2)]
        r = same[0] if same else self.find(m.group(2)) if m.group(1) else None
        return ("use", r["id"], "hustle" if m.group(3) else "mo") if r else ("list",) if m.group(1) else None

    async def show(self):
        """L'elenco sul bot, con un pulsante per nome."""
        d = self.now()
        head = f"🎛 <b>Setup in uso</b>: {html.escape(d['name'], False)}" + (
            f"\nPer achustle: {html.escape(d['hustle'], False) if d['hustle'] else 'lo stesso'}" if d["two"] else "")
        rows = [f"\n<b>{html.escape(r['name'], False)}</b>{' ✅' if r['mo'] else ''}\n{html.escape(r['about'], False)}" for r in self.view()]
        keys = [[{"text": r["name"], "callback_data": f"u:{r['id']}"}] for r in self.rows if r["id"] != self.main]
        await self.eng.assistant.say(head + "\n" + "\n".join(rows) + (
            "\n\nQuale metto?" if keys else "\n\nPer crearne altri: sul Mac, Impostazioni → Setup."), {"inline_keyboard": keys} if keys else None)

    async def ask(self, i: int, who: str = "mo"):
        """Fa vedere cosa cambia e chiede conferma."""
        a = self.eng.assistant
        r = self.row(i) if i else None
        if r is None and not (who == "hustle" and not i):
            await a.say("Quel setup non c'è più.")
            return
        if who == "mo" and i == self.main or who == "hustle" and (i or None) == self.hustle:
            await a.say(f"👌 {'«' + html.escape(r['name'], False) + '» è' if r else 'È'} già in uso.")
            return
        d = self.diff(i, who)
        name = f"<b>{html.escape(r['name'], False)}</b>" if r else "lo stesso setup di Mo"
        both = who == "mo" and self.hustle is None and self.now()["two"]
        await a.ask("setup", None, f"Metto {name}{' per achustle' if who == 'hustle' else ' per Mo e achustle' if both else ''}?\n"
                    + ("\n".join(d[:12]) + (f"\n…e altre {len(d) - 12} cose" if len(d) > 12 else "") if d else "Non cambia niente: sono uguali."),
                    data={"id": i, "who": who})
