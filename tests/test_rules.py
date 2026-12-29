"""Le regole del capo scritte a parole (3.91): niente cambia senza il «sì», poi le rispetta il programma.
python -m tests.test_rules
"""
import asyncio
import datetime as dt
import json
import os
import time

from tests import test_fixes as F
from tests.test_buddy import Fake, ME, TOKEN
from tests.test_fixes import PASSED, check

from app import rules as R

A = "Gold buy now 2000 - 1997\n\nSL: 1994\n\nTP: 2003\nTP: 2010"
RISKY = "HIGH RISK trade, be careful\n\n" + A
LOTS = {"on": "signal", "if": {"says": {"meaning": "dice che il trade è rischioso", "words": ["high risk", "risky"]}}, "do": "lots", "percent": 50}


def pure():
    m = lambda **d: R.make(d)      # noqa: E731
    check(m(**LOTS)[0] and m(on="signal", do="skip")[0] and m(on="take", do="part", percent=50)[0], "regole che stanno in piedi")
    for bad in (dict(on="boh", do="skip"), dict(on="signal", do="close"), dict(on="signal", do="lots"), dict(on="signal", do="lots", percent=500),
                dict(on="signal", do="lots", percent=True), dict(on="always", do="close"), dict(on="always", do="close", **{"if": {"days": [5]}}),
                dict(on="signal", do="skip", **{"if": {"news": 1}}), dict(on="signal", do="skip", **{"if": {"from": "25:00"}}),
                dict(on="signal", do="skip", **{"if": {"days": [0]}}), dict(on="signal", do="skip", **{"if": {"today": {"dir": "down", "value": 50}}}),
                dict(on="close", do="skip"), dict(on="signal", do="tps", tps=[]), dict(on="signal", do="skip", **{"if": {"says": {"meaning": "x", "words": []}}}),
                dict(on="always", do="part", percent=100, **{"if": {"from": "22:00"}}), dict(on="signal", do="skip", **{"if": "sempre"})):
        r, why = R.make(bad)
        check(r is None and why, f"regola che non sta in piedi: {bad}", r)
    v = R.value
    check(v("fixed_lot", 0.02) == 0.02 and v("fixed_lot", 0.015) is None and v("fixed_lot", 0) is None and v("fixed_lot", True) is None, "lotto")
    check(v("tp_pick", [3, 1]) == [1, 3] and v("tp_pick", [1, 2, 3, 4, 5]) == [] and v("tp_pick", [6]) is None, "TP da copiare")
    check(v("be_tp_n", "2") == 2 and v("direction_filter", "su") is None and v("follow_close", 1) is None and v("max_open_trades", 2.5) is None, "scelte")
    check(not {"allow_real", "dry_run", "notify_bot_token", "tg_api_hash", "mt5_dir", "claude_mode", "reverse"} & set(R.SETS), "quello che non si tocca a parole")
    t, D = R.Rules.in_time, dt.datetime
    check(t({"days": [5], "from": "18:00"}, D(2027, 1, 1, 18, 0)) and not t({"days": [5], "from": "18:00"}, D(2027, 1, 1, 17, 59))
          and not t({"days": [5], "from": "18:00"}, D(2027, 1, 2, 19)), "venerdì dopo le 18")
    n = {"days": [5], "from": "22:00", "to": "06:00"}
    check([t(n, D(2027, 1, d, h)) for d, h in ((1, 23), (2, 3), (1, 3), (2, 7))] == [True, True, False, False], "a cavallo della mezzanotte")


async def main():
    pure()
    L = await F.Lab().start()
    e, sent = L.eng, []
    a, b, rules = e.assistant, e.buddy, e.rules

    def post(token, method, data, timeout=15):
        if method in ("sendMessage", "editMessageText"):
            sent.append(dict(data))
        return {"ok": True, "result": {"message_id": len(sent)}}
    e.notifier.post, b.make, b.quiet = post, Fake, 0.05
    e.claude.find = lambda: "/finto/claude"
    e.claude.pause_until = time.time() + 1e6

    async def fresh(price=2000.0, **kw):
        await L.reset(price, **dict(dict(notify_enabled=True, notify_bot_token=TOKEN, notify_chat_id=str(ME), claude_mode="on", buddy=True,
                                         be_on_tp1=False, follow_breakeven=True, fixed_lot=0.02), **kw))
        await asyncio.sleep(0.2)
        a.pending.clear()
        rules.rows, rules._ends = [], (None, 0.0, (0, 0))
        rules.turns.clear()
        rules.save()
        b._exe, b.pause_until, Fake.broken = (None, -1e9), 0.0, False
        sent.clear(), Fake.seen.clear(), b.events.clear()

    async def say(text, answer, via=False):
        n = len(sent)
        Fake.say = answer
        await rules.hear(text)
        return " | ".join(x["text"] for x in sent[n:])

    async def yes(what="y"):
        k = next(k for k in a.pending)
        await a.on_button(f"{what}:{k}", 1)
        return sent[-1]["text"]

    def add(*rs):
        for r in rs:
            rules.rows.append(dict(R.make(r)[0], id=len(rules.rows) + 1, active=True))
        rules.save()

    lots = lambda: sorted(p["volume"] for p in L.pos())      # noqa: E731

    # --- eccezioni alle impostazioni: si accendono e si spengono, sotto resta sempre la base
    await fresh()
    get = lambda *k: [e.settings[x] for x in k]              # noqa: E731
    base = e.settings.get()

    async def word(*sets, **kw):
        await say("…", dict({"items": [{"set": k, "value": v} for k, v in sets]}, **kw))
        return await yes()
    await word(("fixed_lot", 0.03), ("tp_pick", [1, 2]))
    v = rules.view()
    check([x["text"] for x in v] == ["Lotto fisso: 0,03", "TP da copiare: TP1, TP2"] and all(x["on"] for x in v) and v[0]["base"] == "0,02", "due cose, due interruttori", v)
    rules.switch(v[0]["id"], False)
    check(get("fixed_lot", "tp_pick") == [0.02, [1, 2]] and [x["on"] for x in rules.view()] == [False, True], "spenta: torna la base, l'altra resta")
    rules.switch(v[0]["id"], True)
    await word(("fixed_lot", 0.05))
    v = rules.view()
    check(len(v) == 2 and get("fixed_lot") == [0.05] and v[1]["base"] == "0,02", "una nuova sullo stesso lotto prende il posto della vecchia, la base resta 0,02", v)
    check([(r["id"], r["sets"]) for r in R.Rules(e).rows] == [(r["id"], r["sets"]) for r in rules.rows], "restano dopo il riavvio")
    e.settings.update({"fixed_lot": 0.04})
    check(not rules.view()[1]["on"], "cambiato a mano in Trading: vale quello, l'eccezione è spenta")
    rules.switch(v[1]["id"], False)
    check(get("fixed_lot") == [0.04], "e spegnerla non lo tocca")
    rules.switch(v[1]["id"], True)
    rules.remove(v[1]["id"])
    check(get("fixed_lot") == [0.04], "tolta: torna quello scritto a mano")
    e.settings.update({"fixed_lot": 0.02})
    await word(("be_on_tp1", True))
    await word(("be_after_points", 300))
    i = rules.view()[-1]["id"]
    check(len(rules.rows) == 2 and get("be_on_tp1", "be_after_points", "follow_breakeven") == [False, 300, False], "pareggio: uno solo alla volta", rules.rows)
    rules.switch(i, False)
    check(get("be_on_tp1", "be_after_points", "follow_breakeven") == [False, 0, True], "spento: torna quello di Mo")
    rules.switch(i, True)
    t = await say("rimetti come prima", {"items": [], "remove": [i]})
    check("Tolgo" in t and "torna" in t, "togliere a parole: dice cosa torna", t)
    await yes()
    rules.remove(rules.rows[0]["id"])
    now = e.settings.get()
    check(now == base and not rules.rows, "tolte tutte: le impostazioni sono identiche a prima", {k: (base[k], now[k]) for k in base if base[k] != now[k]})
    await word(("fixed_lot", 0.03))
    await word(("fixed_lot", 0.02))
    check(not rules.rows and get("fixed_lot") == [0.02], "riportata alla base a parole: non serve più nell'elenco")
    await word(("fixed_lot", 0.03))
    await word(("fixed_lot", 0.06), remove=[rules.rows[0]["id"]])
    check([r["was"] for r in rules.rows] == [{"fixed_lot": 0.02}] and get("fixed_lot") == [0.06], "tolta e riscritta nella stessa frase", rules.rows)

    # --- il rapporto di achustle messo dalla pagina Trading nella 3.94 non si perde
    await fresh(hustle_min_rr=1.4)
    r2 = R.Rules(e)
    check([x["text"] for x in r2.view()] == ["Solo achustle VIP: rapporto minimo tra TP e SL: 1:1,4"] and r2.view()[0]["on"], "ora è un'eccezione accesa", r2.view())
    r2.switch(r2.rows[0]["id"], False)
    check(get("hustle_min_rr") == [0] and len(R.Rules(e).rows) == 1, "si spegne e resta nell'elenco")

    # --- impostazioni a parole
    await fresh()
    L.ea.equity = 12345.67
    await L.refresh()
    t = await say("usa 0,03 lotti", {"items": [{"set": "fixed_lot", "value": 0.03}]})
    check("Lotto fisso: 0,02 → <b>0,03</b>" in t and e.settings["fixed_lot"] == 0.02, "fa vedere cosa cambia, e intanto non cambia", t)
    seen = Fake.seen[-1]
    check(str(L.ea.login) not in seen and "Demo-Server" not in seen and TOKEN not in seen and "12345" not in seen and "12.345" not in seen, "a Claude niente conto né codici")
    check("annullato" in (await yes("n")).lower() and e.settings["fixed_lot"] == 0.02, "no: resta com'era")
    await say("usa 0,03 lotti", {"items": [{"set": "fixed_lot", "value": 0.03}]})
    check("Fatto" in await yes() and e.settings["fixed_lot"] == 0.03, "sì: cambiata")
    e.settings.update({"max_tps": 2, "lot_mode": "risk_percent"})
    t = await say("solo tp1 e tp3 con 0,02", {"items": [{"set": "tp_pick", "value": [1, 3]}, {"set": "fixed_lot", "value": 0.02}]})
    await yes()
    check(e.settings["tp_pick"] == [1, 3] and e.settings["max_tps"] == 0 and e.settings["lot_mode"] == "fixed" and "TP1, TP3" in t, "TP e lotto: niente scelte vecchie che tagliano", t)
    t = await say("pareggio da solo al tp1", {"items": [{"set": "be_on_tp1", "value": True}]})
    check("sì" in t and "→ <b>no</b>" in t, "un pareggio solo: dice anche quale si spegne", t)
    await yes()
    check(e.settings["be_on_tp1"] and not e.settings["follow_breakeven"], "e si spegne davvero")
    await say("lotto 0,05", {"items": [{"set": "fixed_lot", "value": 0.05}]})
    e.settings.update({"fixed_lot": 0.04})
    check("cambiate" in await yes() and e.settings["fixed_lot"] == 0.04, "impostazione cambiata nel frattempo: non la rovina")
    for bad in ({"set": "allow_real", "value": True}, {"set": "dry_run", "value": False}, {"set": "notify_bot_token", "value": "x"},
                {"set": "fixed_lot", "value": 9999}, {"set": "boh", "value": 1}):
        n = dict(e.settings.get())
        await say("…", {"items": [bad]})
        check(not a.pending and e.settings.get() == n, f"non si può: {bad}")
    had = len(rules.rows)
    for junk in ("boh", {"items": "x"}, {"items": [3]}, {"items": [], "say": "Capo, a quanto?"}, {"items": [{"set": "fixed_lot", "value": 0.04}]}, {"remove": [99]}):
        t = await say("…", junk)
        check(t.lower().startswith("capo") and not a.pending and len(rules.rows) == had, f"risposta strana: chiede, non cambia ({junk})", t)
    Fake.broken = True
    check("Non ho cambiato niente" in await say("x", {}), "Claude giù: lo dice")
    Fake.broken = False

    # --- regola: si salva solo dopo il sì, sopravvive al riavvio
    await fresh()
    t = await say("se mo scrive high risk metti meta lotto", {"items": [LOTS]})
    check("50% del lotto" in t and not rules.rows, "regola: prima chiede", t)
    await yes()
    check(len(rules.rows) == 1 and rules.rows[0]["said"].startswith("se mo") and len(R.Rules(e).rows) == 1, "dopo il sì è salvata, anche se il programma riparte")
    await L.send(RISKY)
    check(lots() == [0.01, 0.01], "«high risk»: metà lotto", lots())
    check(any("regola tua: lotto al 50%" in x for _l, x in L.ui.logs), "ed è scritto nell'attività")
    await fresh()
    add(LOTS)
    await L.send(A)
    check(lots() == [0.02, 0.02], "senza «high risk»: lotto normale", lots())
    check('"own"' in rules.prompt() and "1:" in rules.prompt(), "a Claude si chiede il significato")
    r = {"own": [1], "side": "buy"}
    check(rules._says(rules.rows[0], r, "careful team") and not rules._says(rules.rows[0], {"own": []}, "no high risk today"),
          "il significato lo dice Claude, non la parola")
    rules.switch(1, False)
    check(rules.prompt() == "", "regola spenta: a Claude non si chiede niente")
    await L.reset(2000.0, fixed_lot=0.02)
    await L.send(RISKY)
    check(lots() == [0.02, 0.02], "regola spenta: non vale", lots())

    # --- non aprire
    now = dt.datetime.now()
    await fresh()
    add({"on": "signal", "if": {"days": [now.isoweekday()], "from": "00:00"}, "do": "skip"})
    await L.send(A)
    check(not L.pos() and any("è una tua regola" in x for _l, x in L.ui.logs), "giorno e ora: non apre e dice perché")
    await fresh()
    add({"on": "signal", "if": {"days": [now.isoweekday() % 7 + 1], "from": "00:00"}, "do": "skip"}, {"on": "signal", "if": {"side": "sell"}, "do": "skip"})
    await L.send(A)
    check(len(L.pos()) == 2, "altro giorno, altra direzione: apre")
    await fresh()
    add({"on": "signal", "if": {"open": 1}, "do": "skip"})
    await L.send(A)
    n = len(L.pos())
    await L.send(A.replace("1994", "1993").replace("2010", "2012"))
    check(n == 2 and len(L.pos()) == 2, "con un trade aperto non ne apre altri", (n, len(L.pos())))
    await fresh()
    add({"on": "signal", "if": {"sl_size": {"dir": "more", "value": 4}}, "do": "tps", "tps": [1]})
    await L.send(A)
    check([p["tp"] for p in L.pos()] == [2003], "SL largo: solo il TP1", L.pos())
    key = e.db.key_for(L.pos()[0]["ticket"])
    from app.risk import with_plan
    check(with_plan(e.settings.get(), e.db.get(key))["_pick"] == [1], "e resta scritto nel trade")

    # --- trade chiusi oggi
    closed = []

    async def trades(start=None, days=None):
        return closed, [], int(time.time()) + 7200
    real, a._trades = a._trades, trades
    t0 = time.time() + 7200
    await fresh()
    add({"on": "signal", "if": {"losses": 2}, "do": "skip"})
    closed[:] = [{"pos": 1, "profit": -12.0, "time": t0}, {"pos": 2, "profit": -9.0, "time": t0 - 86400 * 2}, {"pos": 3, "profit": -0.1, "time": t0}]
    await L.send(A)
    check(len(L.pos()) == 2, "una perdita sola oggi (ieri non conta, a zero non conta): apre")
    await fresh()
    add({"on": "signal", "if": {"losses": 2}, "do": "skip"})
    closed.append({"pos": 4, "profit": -5.0, "time": t0})
    await L.send(A)
    check(not L.pos(), "due perdite: si ferma")
    a._trades = real

    async def broken(*x, **k):
        raise RuntimeError("storico non disponibile")
    a._trades = broken
    await fresh()
    add({"on": "signal", "if": {"losses": 2}, "do": "skip"})
    await L.send(A)
    check(not L.pos() and any("non sono riuscito a controllare" in x for _l, x in L.ui.logs), "se non può controllare non apre, e lo dice")
    a._trades = real

    # --- oggi a +100: si segna e vale fino a sera
    await fresh()
    e.day = {"date": dt.date.today().isoformat(), "start_equity": L.ea.equity, "login": str(L.ea.login)}
    add({"on": "signal", "if": {"today": {"dir": "up", "value": 100}}, "do": "skip"})
    base = L.ea.equity
    L.ea.equity = base + 120
    await L.refresh()
    await rules.tick()
    L.ea.equity = base + 20
    await L.refresh()
    await L.send(A)
    check(not L.pos(), "arrivato a +100 si ferma, anche se poi scende")
    L.ea.equity = base
    await L.refresh()

    # --- cosa chiede Mo
    await fresh()
    await L.send(A)
    add({"on": "close", "if": {"from": "00:00"}, "do": "skip"})
    await L.send("Close all now")
    check(len(L.pos()) == 2, "«chiudi tutto» di Mo: la mia regola dice di no")
    rules.remove(1)
    await L.send("CLOSE ALL NOW!")
    check(not L.pos(), "tolta la regola, lo segue di nuovo")
    await fresh(fixed_lot=0.04)
    await L.send(A)
    add({"on": "breakeven", "if": {"from": "00:00"}, "do": "skip"}, {"on": "take", "if": {}, "do": "part", "percent": 50})
    await L.at(2002)
    await L.send("Take some profits and set breakeven")
    check(sum(lots()) == 0.04 and all(p["sl"] == 1994 for p in L.pos()), "prende metà e lascia lo SL: due regole insieme", L.pos())

    # --- da sola, una volta al giorno
    await fresh()
    await L.send(A)
    add({"on": "always", "if": {"from": "00:00"}, "do": "close"})
    n0 = sum(x["action"] == "CLOSE" for x in L.ea.received)
    await asyncio.gather(rules.tick(), rules.tick())
    await L.refresh()
    check(not L.pos() and sum(x["action"] == "CLOSE" for x in L.ea.received) - n0 == 2, "chiude tutto all'ora scelta, una volta sola")
    await L.reset(2000.0)
    await L.send(A)
    await rules.tick()
    check(len(L.pos()) == 2, "per oggi è già scattata: i trade nuovi restano")
    rules.rows[0]["done"] = None
    rules.switch(1, False)
    rules.switch(1, True)
    await rules.tick()
    check(len(L.pos()) == 2, "spenta e riaccesa: non chiude niente a sorpresa")
    await fresh()
    await L.send(A)
    t = await say("alle 00:00 chiudi tutto", {"items": [{"on": "always", "if": {"from": "00:00"}, "do": "close"}]})
    check("parte subito" in t, "se è già l'ora lo avvisa prima del sì", t)
    t = await say("mezzo lotto", {"items": [dict(LOTS, percent=10)]})
    check("0,01" in t and "TP1" in t, "lotto che non si può ridurre: lo dice", t)

    # --- dalla chat, e file rovinato
    await fresh()
    ask0 = Fake.ask
    Fake.ask = lambda self, text, timeout: json.dumps(
        {"items": [{"set": "fixed_lot", "value": 0.03}]} if "HE WRITES:" in text else {"rule": "da ora usa 0,03 lotti"})
    await a.handle({"message": {"chat": {"id": ME}, "text": "da ora in poi usa 0,03 lotti", "date": int(time.time())}}, e.settings.get())
    Fake.ask = ask0
    check(any("→ <b>0,03</b>" in x["text"] for x in sent) and a.pending, "si può chiedere anche in chat", sent)
    await a.handle({"message": {"chat": {"id": ME}, "text": "sì", "date": int(time.time())}}, e.settings.get())
    check(e.settings["fixed_lot"] == 0.03, "e «sì» basta scriverlo")
    R.FILE.write_text("{rotto")
    check(R.Rules(e).rows == [] and R.FILE.with_name(R.FILE.stem + ".rovinato.json").exists(), "file rovinato: messo da parte")
    b.close()
    print(f"\nTutti i test delle regole superati ({len(PASSED)}).")


if __name__ == "__main__":
    asyncio.run(main())
    os._exit(0)
