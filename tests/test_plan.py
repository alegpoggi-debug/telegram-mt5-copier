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


def once():
    """4.10: «close worst entries» acceso e «take profits» senza attesa, una volta sola e senza toccare altro."""
    import json
    import tempfile
    from pathlib import Path
    from app.settings import DEFAULTS, SettingsStore
    f = Path(tempfile.mkdtemp()) / "s.json"
    old = dict(DEFAULTS, follow_close_worst=False, take_again_min=10, fixed_lot=0.03, overrides_merged=True, be_before_one={"x": 1}, channel_sets={"-1": {"take_again_min": 5, "fixed_lot": 0.02}, "-2": {"follow_move_sl": False}})
    old.pop("asked_410")
    f.write_text(json.dumps(old), encoding="utf-8")
    s = SettingsStore(f)
    new = s.get()
    check(new["follow_close_worst"] is True and new["take_again_min"] == 0 and new["channel_sets"]["-1"]["take_again_min"] == 0, "acceso, anche nella cartella che aveva un valore suo")
    diff = {k for k in old if new[k] != old[k]}
    check(diff == {"follow_close_worst", "take_again_min", "channel_sets"} and new["channel_sets"] == {"-1": {"take_again_min": 0, "fixed_lot": 0.02}, "-2": {"follow_move_sl": False}}, "il resto non si tocca", diff)
    s.update({"follow_close_worst": False, "take_again_min": 7})
    new = SettingsStore(f).get()
    check(new["follow_close_worst"] is False and new["take_again_min"] == 7, "poi vale quello che scegli tu")
    new = SettingsStore(Path(tempfile.mkdtemp()) / "s.json").get()
    check(new["take_again_min"] == 10 and new["asked_410"], "installazione nuova: valori di serie")


async def main():
    once()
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
    check(p.values() == {"tps": "12", "tp1": "be", "add": "add3", "back": "swap", "half": "smart", "worst": "no", "say": "yes", "close": "yes"}, "la cartella di Mo si legge tutta", p.values())
    t = p.tell()
    check("TP3" in t["add"] and "TP1 è già stato preso" in t["add"] and "prezzi diversi" in t["half"] and "pareggio" in t["back"], "e si racconta", t)
    check(not p.changed and p.rest() == ([], 6), "guardare non cambia niente")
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
    check(p.values()["tp1"] == P.MINE and "50%" in p.own_way("tp1") and len(p.rest()[0]) == 2, "una regola sua si vede e resta", (p.values(), p.rest()))
    p.choose("close", "no")
    p.save()
    check(new(None).values()["tp1"] == P.MINE and rules.rows[0]["active"], "cambiando altro non si tocca")
    p = new()
    p.choose("tp1", "hold")
    check(p.save() and new().values()["tp1"] == "hold" and new(None).values()["tp1"] == P.MINE and rules.rows[0]["active"] and not rules.here(rules.rows[0], CID)
          and rules.here(rules.rows[0], CID - 1), "una regola di tutti si spegne per un canale solo", rules.rows)
    check("Non vale per" in next(r["hint"] for r in new(None).rest()[0] if r["id"] == 1), "e si legge", new(None).rest())
    check(p.undo() and new().same("tp1") and rules.here(rules.rows[0], CID) and "not" not in rules.rows[0], "annulla la scelta")
    p = new()
    p.choose("tp1", "hold")
    p.save()
    p = new()
    p.choose("tp1", P.SAME)
    check(p.save() and new().same("tp1") and not e.settings["channel_sets"].get(str(CID)), "come tutti")
    p = new()
    p.choose("half", "smart")
    p.choose("tps", "1")
    p.save()
    check([k for k in P.KEYS if not new().same(k)] == ["tps", "half"] and new(None).values()["tps"] == "all", "solo quello che scegli è suo")
    e.rules.confirm({"sets": {}, "new": []})
    check(not p.undo() and new().values()["half"] == "smart", "intanto è cambiato altro: annulla non tocca niente")
    for k in ("half", "tps"):
        p = new()
        p.choose(k, P.SAME)
        p.save()
    check(all(new().same(k) for k in P.KEYS) and not e.settings["channel_sets"], "tutto come tutti", e.settings["channel_sets"])
    e.settings.set_channel(CID, {"trailing_points": 77})
    p = new()
    check(p.others() == [("trailing_points", p.others()[0][1])] and "77" in p.others()[0][1], "le altre impostazioni sue si vedono", p.others())
    p.drop("trailing_points")
    check(p.changed and p.save() and not e.settings["channel_sets"], "e si tolgono")

    # 4.08: spenta la sua, non torna fuori quella per tutti
    await fresh({"on": "price", "at": {"tp": 1}, "do": "breakeven"}, {"on": "price", "at": {"tp": 1}, "do": "part", "percent": 50, "cid": CID, "cname": "GTMoFx"})
    p = new()
    p.choose("tp1", "hold")
    check(p.save() and new().values()["tp1"] == "hold" and rules.rows[0]["active"], "«Lascio tutto» è davvero niente", rules.rows)
    await fresh(be_on_tp1=True, be_tp_n=1, follow_breakeven=False)
    was = e.settings.get()
    p = new(None)
    p.choose("say", "yes")
    check(p.save() and e.settings.get() != was and p.undo() and e.settings.get() == was, "annulla rimette anche il pareggio di prima")

    # una frase che vale per un canale solo
    got = {}
    e.buddy.on = lambda: True
    rules._ask = lambda text, cid=None, name="": got["d"]
    await fresh({"on": "price", "at": {"tp": 1}, "do": "breakeven"}, {"on": "price", "at": {"tp": 1}, "do": "breakeven", "cid": CID, "cname": "GTMoFx"})
    half = {"on": "price", "at": {"tp": 1}, "do": "part", "percent": 50}
    got["d"] = {"items": [half]}
    x = await rules.plan("al tp1 chiudi metà")
    check(any("ha già una regola sua" in n for n in x["notes"]), "per tutti: avvisa che Mo ha la sua", x)
    got["d"] = {"items": [dict(half, **{"if": {"channel": "mo"}})]}
    x = await rules.plan("per mo al tp1 chiudi metà")
    check(x["data"]["new"][0].get("cid") == CID, "«per Mo» dal bot finisce nella sua cartella, se no non scatterebbe", x["data"])
    got["d"] = {"items": [half, {"set": "fixed_lot", "value": 0.05}], "remove": [1, 2]}
    x = await rules.plan("al tp1 chiudi metà e lotto 0,05", CID, "GTMoFx")
    check(x["data"]["gone"] == [2] and x["data"]["skip"] == [1] and "non vale più" in " ".join(x["lines"]), "quella per tutti non si cancella da un canale", x)
    check(rules.confirm(x["data"]).startswith("✅") and e.settings["fixed_lot"] != 0.05 and e.settings_for(CID)["fixed_lot"] == 0.05
          and [(r["id"], r.get("cid"), r.get("not")) for r in rules.rows] == [(1, None, [str(CID)]), (2, CID, None)], "vale solo lì", rules.rows)
    got["d"] = {"items": [{"set": "max_open_trades", "value": 5}]}
    check("una sola per tutti" in (await rules.plan("massimo 5", CID, "GTMoFx"))["say"], "quelle uniche si cambiano per tutti")
    got["d"] = {"items": [], "say": "boh"}
    check("say" in await rules.plan("ciao", CID, "GTMoFx"), "non capisce: niente da confermare")
    del e.buddy.on, rules._ask
    R2 = R.Rules(e)
    check([r.get("not") for r in R2.rows] == [[str(CID)], None], "riaprendo il programma resta")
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
