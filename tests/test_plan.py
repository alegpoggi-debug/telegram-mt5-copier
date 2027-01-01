"""«Il mio piano» (4.06): leggere e scrivere le scelte senza perdere niente.   python -m tests.test_plan"""
import asyncio
import copy
import itertools

from tests import test_fixes as F
from tests.test_fixes import CID, PASSED, check
from tests.test_moves import A, ZONE

from app import pack
from app import plan as P
from app import rules as R


async def main():
    L = await F.Lab().start()
    e, rules = L.eng, L.eng.rules
    base = e.settings.get()

    async def fresh(*rs, own=None, **kw):
        await L.reset(2000.0)
        e.settings.update(dict(base, mt5_dir=str(L.dir), dry_run=False, zone_wait=False, channel_sets={str(CID): own} if own else {}, **kw))
        rules.rows = [dict(R.make(r)[0], id=i, active=True, t=1, **{k: r[k] for k in ("cid", "cname", "pack") if k in r}) for i, r in enumerate(rs, 1)]
        rules.save()
    new = lambda cid=CID: P.Plan(e, cid, "GTMoFx")      # noqa: E731

    # ogni scelta si rilegge uguale, nella Base e nella cartella, da qualunque punto si parta
    for cid in (None, CID):
        await fresh()
        opts = new(cid).options()
        for step, rows in opts.items():
            for v, _l in rows:
                p = new(cid)
                p.choose(step, v)
                tale = p.tell()
                check(p.values()[step] == v and all(tale.values()) and p.save() and new(cid).values()[step] == v, f"{'cartella' if cid else 'Base'} {step}: {v}", (p.values(), tale))
        for a, b in itertools.product(("be", "hold"), ("yes", "no")):
            p = new(cid)
            p.choose("tp1", a)
            p.choose("say", b)
            v = p.values()
            check((v["tp1"], v["say"]) == (a, b) and p.save() and (new(cid).values()["tp1"], new(cid).values()["say"]) == (a, b), f"pareggio al TP1 {a}, quando lo dice {b}", v)
    check(len(rules.rows) <= 14, "cambiare idea tante volte non riempie l'elenco", len(rules.rows))

    # le impostazioni che ha incollato per Mo si leggono come scelte
    await fresh()
    x = await pack.plan(e, open("tests/mo.txt", encoding="utf-8").read(), CID, "GTMoFx")
    pack.confirm(e, x["data"])
    p = new()
    check(p.values() == {"tps": "12", "tp1": "be", "add": "add3", "back": "swap", "half": "smart", "say": "yes", "close": "yes"}, "la cartella di Mo si legge tutta", p.values())
    t = p.tell()
    check("TP3" in t["add"] and "TP1 è già stato preso" in t["add"] and "due livelli" in t["half"] and "pareggio" in t["back"], "e si racconta", t)
    check(not p.changed and not p.rest(), "guardare non cambia niente")
    before = copy.deepcopy(rules.rows)
    p.choose("half", "pct")
    check(p.changed and rules.rows == before and new().values()["half"] == "smart", "finché non salvi non cambia niente")
    check(p.save() and [r["active"] for r in rules.rows if r["on"] == "take"] == [False, False] and len(rules.rows) == len(before), "salvando le regole si spengono, non si cancellano")
    p = new()
    p.choose("half", "smart")
    check(p.save() and len(rules.rows) == len(before) and all(r["active"] for r in rules.rows), "e si riaccendono le stesse")
    check(new(None).values()["half"] == "pct", "la Base non è cambiata")

    # funziona davvero nel motore
    p = new()
    p.choose("add", "add2")
    p.save()
    own = lambda text: [r["id"] for r in rules.rows if r["do"] == "add" and r.get("active", True)] if "zone" in text else []      # noqa: E731
    e.claude.read, e.claude.mode = lambda text, s, ctx, first: (dict(first, own=own(text)), "finto"), lambda s=None: "on"
    await L.send(A)
    await L.tick(1995.5)
    await L.send(ZONE)
    check(len(L.pos()) == 4, "«ne aggiungo 2»: quattro in tutto", L.pos())
    p = new()
    p.choose("tp1", "hold")
    p.choose("tp1", "be")
    check(not p.flip and not p.born, "ci ripensi: non resta niente da salvare", (p.flip, p.born))

    # cose fatte a modo suo
    await fresh({"on": "price", "at": {"tp": 1}, "do": "part", "percent": 50}, {"on": "signal", "do": "lots", "lot": 0.02}, be_on_tp1=False, follow_breakeven=True)
    p = new(None)
    check(p.values()["tp1"] == P.MINE and "50%" in p.own_way("tp1") and len(p.rest()) == 1, "una regola sua si vede e resta", (p.values(), p.rest()))
    p.choose("close", "no")
    p.save()
    check(new(None).values()["tp1"] == P.MINE and rules.rows[0]["active"], "cambiando altro non si tocca")
    try:
        new().choose("tp1", "hold")
        check(False, "doveva fermarsi")
    except P.Blocked as x:
        check("Base" in str(x) and rules.rows[0]["active"], "dalla cartella non si spegne una regola di tutti")
    await fresh(tp_pick=[2, 4])
    check(new(None).values()["tps"] == P.MINE and "TP2, TP4" in new(None).own_way("tps"), "TP scelti a modo suo")
    p = new(None)
    p.choose("say", "yes")
    e.settings.update({"fixed_lot": 0.07})
    check(not p.save(), "intanto è cambiato qualcosa: non salva sopra")
    p = new(None)
    p.lot(0.03)
    check(p.save() and e.settings["fixed_lot"] == 0.03, "lotto")
    await L.stop() if hasattr(L, "stop") else None


if __name__ == "__main__":
    asyncio.run(main())
    print(f"TUTTI OK ({len(PASSED)} controlli)")
    import os
    os._exit(0)
