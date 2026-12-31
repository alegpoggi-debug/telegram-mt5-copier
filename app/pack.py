"""Impostazioni pronte da incollare (4.02): un testo con impostazioni e regole, per la cartella Base o per quella di un canale.

Lo prepara Claude in una chat. È fatto degli stessi pezzi delle regole a parole ({"items": [...]}): il programma li controlla uno per
uno, fa vedere cosa cambia e lo applica solo dopo il sì. Se un pezzo non va bene non cambia niente. Conto reale e modalità prova da
qui non si toccano mai.
"""
from __future__ import annotations

import html
import json
import re
import time

from . import rules as R
from .settings import CHANNEL_OWN, TOGETHER, for_channel, one_breakeven, own_sets

MOST = 40
CORE = ("on", "if", "do", "at", "who", "sl", "tp", "tps", "lot", "percent", "also")
LOTS = {"fixed_lot": "fixed", "risk_percent": "risk_percent", "risk_money": "risk_money"}


def find(text: str) -> dict | None:
    """Il testo delle impostazioni, anche in mezzo ad altre parole o con le virgolette cambiate dalla chat."""
    text = (text or "")[:200000].replace("\u00a0", " ")
    dec = json.JSONDecoder(strict=False)
    for t in (text, re.sub("[\u201c\u201d\u201e]", '"', text)):
        for m in list(re.finditer(r"\{", t))[:300]:
            try:
                d = dec.raw_decode(t, m.start())[0]
            except (ValueError, RecursionError):
                continue
            if isinstance(d, dict) and isinstance(d.get("items"), list):
                return d
    return None


def _be(s: dict) -> str:
    return f"da solo al TP{s['be_tp_n']}" if s["be_on_tp1"] else f"da solo dopo {s['be_after_points']} punti" if s["be_after_points"] \
        else "quando lo dice il canale" if s["follow_breakeven"] else "mai"


def changes(a: dict, b: dict) -> list[tuple[str, str, str]]:
    """Cosa cambia da a a b, in italiano: [(nome, prima, dopo)]. Il pareggio sono quattro impostazioni ma è una riga sola."""
    out = [("Pareggio", _be(a), _be(b))] if _be(a) != _be(b) else []
    for k in R.ROWS:
        if a.get(k) == b.get(k) or k in R.QUIET or k in TOGETHER[2] or k in LOTS and b["lot_mode"] != LOTS[k]:
            continue
        out.append((R.label(k), R.shown(k, a.get(k)), R.shown(k, b.get(k))))
    return out


def core(r: dict) -> str:
    return json.dumps({k: r[k] for k in CORE if r.get(k) not in (None, {}, False)}, sort_keys=True)


async def plan(eng, text: str, cid=None, name: str = "") -> dict:
    """Cosa cambierebbe: {"say"} se non si può, altrimenti {"lines", "notes", "data"} da confermare."""
    d = find(text)
    if d is None:
        return {"say": "Negli appunti non ci sono impostazioni da incollare. Copia tutto il testo dalla chat e riprova."}
    if not d["items"] or len(d["items"]) > MOST:
        return {"say": "Il testo è vuoto." if not d["items"] else f"Sono troppe cose insieme (al massimo {MOST})."}
    sets, new, notes = {}, [], []
    for it in d["items"]:
        if isinstance(it, dict) and "set" in it:
            k = it["set"] if isinstance(it["set"], str) else ""
            v = R.value(k, it.get("value")) if k in R.SETS else None
            if v is None:
                return {"say": (f"Il valore di «{R.label(k)}» non va bene." if k in R.SETS else f"«{str(it['set'])[:40]}» da qui non si può cambiare.")
                        + " Non ho cambiato niente."}
            if cid is not None and k not in CHANNEL_OWN:
                notes.append(f"«{html.escape(R.label(k), False)}» vale per tutti i canali: non la cambio da qui, si cambia nella cartella Base.")
                continue
            sets[k] = v
            continue
        r, why = R.make(it)
        if r is None:
            return {"say": f"Una regola non va bene: {why}. Non ho cambiato niente."}
        if cid is not None:
            if r["on"] == "always":
                return {"say": "C'è una regola che riguarda tutto il conto: va incollata nella cartella Base. Non ho cambiato niente."}
            r["if"].pop("channel", None)                      # vale già solo per questo canale
            r.update(cid=cid, cname=name)
        if core(r) not in map(core, new):
            new.append(dict(r, pack=True))
    live = eng.settings.get()
    now = for_channel(live, cid) if cid is not None else live
    if "tp_pick" in sets:
        sets.update(max_tps=0, multi_tp_mode="split")
    lot = [k for k in LOTS if k in sets]
    if len(lot) == 1 and "lot_mode" not in sets:
        sets["lot_mode"] = LOTS[lot[0]]
    after = dict(now, **sets)
    one_breakeven(after, sets)
    # le regole incollate prendono il posto di quelle incollate prima nella stessa cartella; quelle scritte a parole restano
    old = [r for r in eng.rules.rows if new and r.get("pack") and r.get("cid") == cid]
    same = {core(r) for r in (old if cid is not None else eng.rules.rows) if r["on"] != "set" and r.get("cid") == cid and r.get("active", True)}
    gone = [r for r in old if not r.get("active", True) or core(r) not in set(map(core, new))]
    fresh = [r for r in new if core(r) not in same]
    if len(eng.rules.rows) - len(gone) + len(fresh) > R.MOST:
        return {"say": f"Le regole sono troppe (al massimo {R.MOST}): togline qualcuna. Non ho cambiato niente."}
    mine = (live["channel_sets"].get(str(cid)) or {}) if cid is not None else {}
    own = own_sets(live, mine, {k: after[k] for k in after if after[k] != now.get(k) or k in sets}, keep=set(sets)) if cid is not None else None
    diff = {k: v for k, v in after.items() if v != now.get(k)}
    if not diff and not fresh and not gone and (own is None or own == mine):
        return {"say": "È già tutto così, non c'è niente da cambiare."}
    e = lambda x: html.escape(str(x), False)      # noqa: E731
    lines = [f"⚙️ {e(n)}: {e(a)} → <b>{e(b)}</b>" for n, a, b in changes(now, after)]
    if sets and not lines:
        lines.append("⚙️ Le impostazioni hanno già questi valori" + (": restano fissate per questo canale" if cid is not None else ""))
    lines += [f"❌ Tolgo: {e(eng.rules.text(r))}" for r in gone] + [f"📏 <b>{e(eng.rules.text(r))}</b>" for r in fresh]
    if len(new) > len(fresh):
        lines.append(f"📏 Regole che ci sono già: {len(new) - len(fresh)}")
    if cid is not None and any(eng.rules.slot(x) == eng.rules.slot(r) for r in new for x in eng.rules.active(r["on"]) if x.get("cid") is None):
        notes.append("Hai regole per tutti i canali che parlano delle stesse cose: per questo canale valgono quelle che incolli adesso.")
    notes += await eng.rules._notes(fresh, after)
    if isinstance(d.get("say"), str) and d["say"].strip():
        notes.append(e(" ".join(d["say"].split())[:400]))
    return {"lines": lines, "notes": list(dict.fromkeys(notes)),
            "data": {"cid": cid, "was": live, "sets": diff, "own": own, "new": fresh, "gone": [r["id"] for r in gone], "name": name}}


def confirm(eng, data: dict) -> bool:
    """Dopo il sì. False = intanto qualcosa è cambiato, non ha toccato niente."""
    cid, live = data["cid"], eng.settings.get()
    if any(live[k] != data["was"].get(k) for k in (*R.SETS, "channel_sets")):
        return False
    if cid is not None:
        eng.settings.set_channel(cid, data["own"])
    elif data["sets"]:
        eng.settings.update(data["sets"])
    rules = eng.rules
    rules.rows = [r for r in rules.rows if r["id"] not in data["gone"]]
    for r in data["new"]:
        rules.rows.append(dict(r, id=rules._next(), active=True, t=time.time()))
    rules.save()
    eng.ui.on_log("Impostazioni incollate " + (f"per {data['name']}" if cid is not None else "nella cartella Base"), "info")
    eng.ui.on_status(eng.status_snapshot())
    return True


def guide(eng, cid=None, name: str = "") -> str:
    """Il testo da dare a Claude in una chat, perché risponda con impostazioni da incollare. Niente dati del conto."""
    live = eng.settings.get()
    s = for_channel(live, cid) if cid is not None else live
    rows = []
    for k, (_k, _l, kind, opts, _h) in R.SETS.items():
        if k in R.QUIET or cid is not None and k not in CHANNEL_OWN:
            continue
        rows.append(f"- {k}: {R.label(k)}. {R.allowed(kind, opts)}. Now: {json.dumps(s.get(k), ensure_ascii=False)}")
    mine = [f"- {eng.rules.text(r)}" for r in eng.rules.rows if r["on"] != "set" and eng.rules.is_on(r) and eng.rules.here(r, cid)]
    where = f"only for the channel «{name}»" if cid is not None else "for all the channels"
    return (
        "Ti spiego come voglio le impostazioni del mio programma che copia i segnali. Tu preparami il testo da incollare nel programma.\n"
        "(Le istruzioni qui sotto sono per te, Claude. Quello che voglio te lo scrivo in fondo.)\n\n"
        + R.SYSTEM.replace("{PTS}", str(eng.rules._points())).replace(', "remove": []', "").replace('call him "capo"', "speak plainly")
        + f"\n\nIN THIS CHAT:\n- The text is {where}.\n- Up to {MOST} items, settings and rules together. No \"remove\": the rules you write replace the ones "
        "pasted before in the same place, so always write the complete list of the rules, also the ones that stay.\n"
        + ('- No rules on "always" and no "channel": they are not for a single channel.\n' if cid is not None else "")
        + "- First explain to him in simple Italian, in a few lines, what will happen. If something is missing ask before writing. Then write the JSON in "
        "one code block, so he can copy it with one click and press «Incolla impostazioni».\n\n"
        "SETTINGS:\n" + "\n".join(rows) + "\n\nHIS RULES NOW:\n" + ("\n".join(mine) or "none") + "\n\nQUELLO CHE VOGLIO:\n")
