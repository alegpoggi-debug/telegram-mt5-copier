"""I setup con un nome (3.95): si cambiano in un attimo, non si perde niente, i trade aperti restano con il loro.
python -m tests.test_setups
"""
import asyncio
import collections
import json
import os
import time

from tests import test_fixes as F
from tests.test_buddy import Fake, ME, TOKEN
from tests.test_fixes import PASSED, check, msg

from app import rules as R
from app import setups as S

VIP = -100777
A = "Gold buy now 2000 - 1997\n\nSL: 1994\n\nTP: 2003\nTP: 2010"
B = "GOLD BUY NOW 2000\nSL 1993\nTP 2010\nTP 2020"


async def main():
    L = await F.Lab().start()
    e, sent = L.eng, []
    a, b, ss = e.assistant, e.buddy, e.setups

    def post(token, method, data, timeout=15):
        if method in ("sendMessage", "editMessageText"):
            sent.append(dict(data))
        return {"ok": True, "result": {"message_id": len(sent)}}
    e.notifier.post, b.make, b.quiet = post, Fake, 0.05
    e.claude.find = lambda: "/finto/claude"
    e.claude.pause_until = time.time() + 1e6

    async def fresh(price=2000.0, **kw):
        ss.rows, ss.main, ss.hustle = [{"id": 1, "name": S.FIRST, "sets": {}, "rules": [], "t": 0}], 1, None
        await L.reset(price, **dict(dict(notify_enabled=True, notify_bot_token=TOKEN, notify_chat_id=str(ME), claude_mode="on", buddy=True,
                                         be_on_tp1=False, follow_breakeven=True, fixed_lot=0.02), **kw))
        e.rules.rows = []
        e.channels.pop(VIP, None)
        a.pending.clear()
        b._exe, b.pause_until, Fake.broken = (None, -1e9), 0.0, False
        sent.clear(), Fake.seen.clear(), b.events.clear()

    async def vip(text):
        L.mid += 1
        await e._handle(msg(L.mid, text), VIP, False)
        await L.refresh()
    lots = lambda: sorted(p["volume"] for p in L.pos())      # noqa: E731
    live = lambda *k: [e.settings[x] for x in k]             # noqa: E731

    # --- cosa può stare in un setup
    for k in ("allow_real", "dry_run", "tg_channels", "notify_bot_token", "mt5_dir", "claude_mode", "hustle_min_rr", "paused"):
        check(k not in S.KEYS, f"mai in un setup: {k}")
    check({"fixed_lot", "tp_pick", "be_on_tp1", "take_percent", "scale_in"} <= set(S.KEYS), "quello che serve c'è")

    # --- creare, cambiare, tornare: non si perde niente
    await fresh()
    r = ss.create("Prudente", {"fixed_lot": 0.01, "tp_pick": [1], "allow_real": True}, [])
    check("allow_real" not in r["sets"] and e.settings["fixed_lot"] == 0.02, "crearlo non cambia niente")
    e.rules.rows = [dict(R.make({"on": "signal", "do": "skip", "if": {"side": "sell"}})[0], id=e.rules.next_id(), active=True)]
    before = e.settings.get()
    d = " ".join(ss.diff(r["id"]))
    check("0,02 → <b>0,01</b>" in d and "tutti → <b>TP1</b>" in d and "Regola che non vale più" in d, "dice cosa cambia", d)
    ss.use(r["id"])
    check(live("fixed_lot", "tp_pick") == [0.01, [1]] and not e.rules.rows, "in uso")
    e.settings.update({"take_percent": 55})               # si cambia dalla pagina Trading: resta in quel setup
    ss.use(1)
    after = e.settings.get()
    check(after == before and len(e.rules.rows) == 1, "tornando al primo è tutto com'era", {k: (before[k], after[k]) for k in before if before[k] != after[k]})
    ss.use(r["id"])
    check(live("take_percent", "fixed_lot") == [55, 0.01], "la modifica è rimasta nel suo setup")
    check(ss.name_problem("prudente") and ss.name_problem(" ") and not ss.name_problem("Altro") and not ss.name_problem("PRUDENTE", r["id"]), "nomi")
    check(ss.remove(r["id"]) and not ss.remove(1) and len(ss.rows) == 1, "quello in uso non si toglie")

    # --- riaperto il programma, anche se si era spento a metà
    await fresh()
    r = ss.create("Due", {"fixed_lot": 0.03})
    ss.save()
    s2 = S.Setups(e)
    check([x["name"] for x in s2.rows] == [S.FIRST, "Due"] and s2.main == 1, "si rileggono dal disco")
    ss.row(1)["sets"] = ss.sets(1)
    ss.save(to=r["id"])
    s2 = S.Setups(e)
    check(s2.main == r["id"] and e.settings["fixed_lot"] == 0.03 and s2.sets(1)["fixed_lot"] == 0.02, "spento a metà di un cambio: lo finisce")
    S.FILE.write_text("{rotto")
    check(len(S.Setups(e).rows) == 1 and list(S.FILE.parent.glob("*.rovinato*")), "file rovinato: messo da parte")
    S.FILE.write_text(json.dumps({"rows": [{"id": 1, "name": "x", "sets": {"allow_real": True, "fixed_lot": 0.01}}, "boh"][:1], "main": 7}))
    check("allow_real" not in S.Setups(e).rows[0]["sets"], "un file toccato a mano non accende il conto reale")

    # --- i trade aperti finiscono con il setup vecchio
    await fresh(follow_partial=True, take_percent=50)
    await L.send(A)
    check(lots() == [0.02, 0.02], "aperto con il primo")
    r = ss.create("Niente profitti", {"follow_partial": False, "follow_breakeven": False, "be_on_tp1": True, "fixed_lot": 0.05})
    t = ss.use(r["id"])
    check("finisce con il setup di prima" in t, "lo dice", t)
    await L.at(2002)
    t = await L.send("Take some profits guys")
    check(lots() == [0.01, 0.01] and "seguo quello" in t, "«prendete profitto» segue il setup del trade", t)
    t = await L.send("Set breakeven now")
    check(all(p["sl"] == 2000 for p in L.pos()), "anche il pareggio", (t, L.pos()))
    check(e.pos_settings(L.pos()[0])["be_on_tp1"] is False, "e la gestione da sola")
    await L.at(2000)
    await L.send("Gold sell now 2000\n\nSL: 2006\n\nTP: 1990")
    check(lots() == [0.01, 0.01, 0.05], "il trade nuovo usa il setup nuovo", lots())
    await L.at(1998)
    t = await L.send("Take some profits now")
    check(lots() == [0.01, 0.01, 0.05], "e per lui «prendete profitto» è spento", t)
    ss.use(1)
    keys = {e.db.key_for(p["ticket"], p["comment"]): p["volume"] for p in L.pos()}
    check(all(bool(e.db.get(k).get("setup")) == (v == 0.05) for k, v in keys.items()), "tornato al primo: ognuno il suo", keys)
    t = await L.send("Close all now")
    check(lots() == [0.01, 0.01], "senza dire quali: l'ultimo segnale, come sempre", t)

    # --- istruzioni per tutti i trade: ognuno con le regole del suo setup
    await fresh(updates_target="all_channel", take_percent=50)
    skip = dict(R.make({"on": "breakeven", "do": "skip", "if": {"from": "00:00", "to": "23:59"}})[0], id=1, active=True)
    e.rules.rows = [skip]
    await L.send(A)
    r = ss.create("Senza regole", {"follow_partial": False, "updates_target": "last_signal"}, [])
    ss.use(r["id"])
    await L.send("Gold buy now 2000 - 1996\n\nSL: 1993\n\nTP: 2005\nTP: 2012")
    ss.use(1)
    e.settings.update({"updates_target": "all_channel"})
    await L.at(2002)
    t = await L.send("Set breakeven now")
    be = sorted((p["sl"] == 2000) for p in L.pos())
    check(be == [False, False, True, True], "la regola vale solo per i trade del suo setup", (t, L.pos()))
    t = await L.send("Close all now")
    check(not L.pos(), "«chiudete tutto» con setup diversi li chiude tutti", t)

    # --- una regola a un'ora già passata non scatta cambiando setup
    await fresh()
    await L.send(A)
    always = dict(R.make({"on": "always", "do": "close", "if": {"from": "00:00"}})[0], id=1, active=True)
    r = ss.create("Notte", {}, [always])
    ss.use(r["id"])
    await e.rules.tick()
    await L.refresh()
    check(len(L.pos()) == 2, "«dalle 00:00 chiudi tutto» non chiude appena cambi setup")

    # --- Mo e achustle con setup diversi
    await fresh()
    e.channels[VIP] = "AC Hustle VIP"
    e.recent_ids[VIP] = collections.deque(maxlen=50)
    r = ss.create("Solo TP1", {"fixed_lot": 0.01, "tp_pick": [1]}, [dict(R.make({"on": "signal", "do": "skip", "if": {"side": "sell"}})[0], id=1, active=True)])
    ss.use(r["id"], "hustle")
    check(e.settings["fixed_lot"] == 0.02 and ss.now() == {"name": S.FIRST, "hustle": "Solo TP1", "two": True}, "uno a testa", ss.now())
    await vip(B)
    check(lots() == [0.01], "achustle con il suo", lots())
    await L.send(A)
    check(lots() == [0.01, 0.02, 0.02], "Mo con il suo", lots())
    await vip("GOLD SELL NOW 2000\nSL 2007\nTP 1980")
    check(len(L.pos()) == 3, "la regola del setup di achustle vale per lui")
    await L.send("Gold sell now 2000\n\nSL: 2005\n\nTP: 1990")
    check(len(L.pos()) == 4, "e non per Mo")
    ss.use(0, "hustle")
    check(ss.hustle is None and ss.of(VIP) == ss.main, "di nuovo lo stesso")

    # --- dal bot
    await fresh()
    p = ss.create("Prudente", {"fixed_lot": 0.01}, [])
    n = ss.create("Giorno di notizie", {"fixed_lot": 0.01, "tp_pick": [1]}, [])
    c = ss.command
    check(c("setup") == ("list",) and c("🎛 Setup") == ("list",) and c("metti prudente") == ("use", p["id"], "mo"), "comandi")
    check(c("Metti Prudente per achustle") == ("use", p["id"], "hustle") and c("usa il setup notizie") == ("use", n["id"], "mo"), "per chi, e nome a metà")
    for t in ("metti a pareggio", "metti in pausa", "usa 0,02 lotti", "chiudi tutto", "attiva il pareggio", "com'è andata oggi", "metti metà lotto"):
        check(c(t) is None, f"non è un setup: {t}", c(t))
    await a.hear("setup")
    check("Setup in uso" in sent[-1]["text"] and "Prudente" in str(sent[-1]["reply_markup"]), "elenco con i pulsanti", sent[-1])
    await a.on_button(f"u:{p['id']}", 1)
    check("0,02 → <b>0,01</b>" in sent[-1]["text"] and e.settings["fixed_lot"] == 0.02, "chiede prima di cambiare", sent[-1]["text"])
    k = next(iter(a.pending))
    await a.on_button(f"n:{k}", 1)
    check(e.settings["fixed_lot"] == 0.02, "annulla: resta com'era")
    await a.hear("metti prudente")
    await a.hear("sì")
    check(e.settings["fixed_lot"] == 0.01 and "Adesso uso" in sent[-1]["text"], "confermato scrivendo «sì»", sent[-1]["text"])
    Fake.say = {"say": "", "setup": {"name": "Giorno di notizie", "for": "mo"}}
    await a.hear("oggi ci sono i dati, mettimi quello per le news")
    check("Giorno di notizie" in sent[-1]["text"] and e.settings["tp_pick"] == [], "detto a modo suo: capisce Claude e chiede conferma", sent[-1]["text"])
    check("setup salvati" in Fake.seen[-1] and str(L.ea.login) not in Fake.seen[-1], "Claude sa i nomi, non il conto")

    # --- modificato a parole senza essere in uso
    base = {"sets": ss.sets(n["id"]), "rules": ss.rules(n["id"])}
    Fake.say = {"items": [{"set": "tp_pick", "value": [2]}, {"on": "signal", "if": {"side": "buy"}, "do": "skip"}]}
    pl = await e.rules.plan("solo tp2 e niente buy", base)
    was, had = e.settings.get(), list(e.rules.rows)
    ss.edit(n["id"], e.rules.change(base, pl["data"]))
    check(ss.sets(n["id"])["tp_pick"] == [2] and len(ss.rules(n["id"])) == 1 and e.settings.get() == was and e.rules.rows == had, "cambia solo quello", ss.row(n["id"]))
    Fake.say = {"items": [{"set": "hustle_min_rr", "value": 2}]}
    check("non fa parte" in (await e.rules.plan("rapporto 1:2", base)).get("say", ""), "il rapporto di achustle non sta nei setup")
    ids = [x["id"] for x in ss.all_rules()]
    check(len(ids) == len(set(ids)), "ogni regola ha il suo numero", ids)

    # --- dal telefono
    ph = e.iphone
    ph.on or setattr(type(ph), "on", True)
    check(ph.live(0, "")["setup"]["name"] == "Prudente", "il telefono vede quello in uso")
    check(ph.post("/api/ask", {"do": "setup", "id": 1, "who": "mo"})["ok"], "lo sceglie")
    await asyncio.sleep(0.3)
    check(S.FIRST in ph.feed.since(0)[-1]["text"] and e.settings["fixed_lot"] == 0.01, "e chiede conferma", ph.feed.since(0)[-1])
    for bad in ({"do": "setup"}, {"do": "setup", "id": "1"}, {"do": "setup", "id": True}):
        check(not ph.post("/api/ask", bad)["ok"], f"richiesta storta: {bad}")
    print(f"TUTTI OK ({len(PASSED)} controlli)", flush=True)
    os._exit(0)


if __name__ == "__main__":
    asyncio.run(main())
