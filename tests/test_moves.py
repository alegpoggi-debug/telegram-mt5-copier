"""Le regole del capo sui trade aperti (3.99): prezzo, frasi di Mo, prime entrate e entrate aggiunte.
python -m tests.test_moves
"""
import asyncio
import os
import time

from tests import test_fixes as F
from tests.test_fixes import CID, PASSED, check

from app import rules as R

A = "Gold buy now 2000 - 1997\n\nSL: 1993\n\nTP: 2003\nTP: 2006\nTP: 2010"
SELL = "Gold sell now 2000 - 2003\n\nSL: 2007\n\nTP: 1997\nTP: 1994\nTP: 1990"
ZONE = "At the bottom of the zone, use proper risk management"
SAYS = {"meaning": "dice che siamo in fondo alla zona", "words": ["bottom of the zone"]}
ADD = {"on": "message", "if": {"says": SAYS}, "do": "add", "tps": [1, 2, 3], "lot": 0.01}
BE1 = {"on": "price", "at": {"tp": 1}, "do": "breakeven"}
BACK1 = {"on": "price", "at": {"back": 0}, "if": {"added": True}, "do": "close", "who": "first"}
BACK2 = {"on": "price", "at": {"back": 0}, "if": {"added": True}, "do": "breakeven", "who": "added"}


def pure():
    m = lambda **d: R.make(d)[0]      # noqa: E731
    for good in (ADD, BE1, BACK1, BACK2, dict(BE1, do="sl", sl={"tp": 1}), dict(BE1, do="sl", sl={"entry": 3}), dict(BE1, do="tp", tp=3), dict(BE1, at={"minutes": 30}, do="close"),
                 dict(BE1, at={"money": -15}, do="close"), dict(BE1, do="part", percent=50, who="tp2"), {"on": "breakeven", "do": "close", "who": "first", "also": True},
                 {"on": "breakeven", "do": "skip", "if": {"untouched": 1}}, {"on": "signal", "do": "tps", "tps": [1], "if": {"channel": "achustle"}},
                 {"on": "signal", "do": "lots", "lot": 0.02, "if": {"channel": "mo"}}, dict(BE1, do="cancel")):
        r = R.make(good)
        check(r[0] and R.make(dict(r[0], id=1))[0] == r[0], f"regola che sta in piedi: {good}", r)
    for bad in (dict(BE1, at={}), dict(BE1, at={"tp": 0}), dict(BE1, at={"tp": 1, "gain": 2}), dict(BE1, at={"boh": 1}), dict(BE1, at={"tp": True}), dict(BE1, do="skip"),
                dict(BE1, who="lei"), dict(BE1, do="part"), dict(BE1, do="sl"), dict(BE1, do="sl", sl={"tp": 1.5}), dict(BE1, do="tp"), dict(ADD, tps=[]), dict(ADD, lot=0.005), dict(ADD, lot=0),
                dict(ADD, **{"if": {}}), dict(BE1, **{"if": {"says": SAYS}}), dict(BE1, **{"if": {"open": 1}}), {"on": "signal", "do": "close"}, {"on": "signal", "do": "skip", "if": {"added": True}},
                dict(BE1, at={"money": 0}), dict(BE1, who=["first"]), dict(BE1, **{"if": {"added": "sì"}})):
        r, why = R.make(bad)
        check(r is None and why, f"regola che non sta in piedi: {bad}", r)
    check("who" not in m(on="take", do="part", percent=50), "«prendete profitto → 50%» resta la regola di sempre")


async def main():
    pure()
    L = await F.Lab().start()
    e, rules = L.eng, L.eng.rules
    mv = rules.moves
    own: dict = {}                             # quello che direbbe Claude: numero della regola → parole

    def read(text, s, ctx, first):
        if "last entries" in text:               # questa la capisce Claude, non il programma
            first = dict(first, kind="add_entry", entry=None)
        return dict(first, own=[i for i, w in own.items() if w in text]), "finto"
    e.claude.read = read
    e.claude.mode = lambda s=None: "on"

    async def fresh(*rs, sig=A, price=2000.0, **kw):
        await L.reset(price, **dict(dict(be_on_tp1=False, follow_breakeven=True, fixed_lot=0.01, tp_pick=[1, 2]), **kw))
        rules.rows, own_ = [dict(R.make(r)[0], id=i, active=True, t=1) for i, r in enumerate(rs, 1)], own
        check(all(rules.rows), "regole")
        own_.clear()
        own_.update({r["id"]: r["if"]["says"]["words"][0] for r in rules.rows if r["if"].get("says")})
        mv.mem.clear(), mv.heard.clear()
        if sig:
            await L.send(sig)
        await L.tick()

    def hit(tp):                               # MetaTrader chiude al TP
        for t in [t for t, p in L.ea.positions.items() if p["tp"] == tp]:
            L.ea.positions.pop(t)
    sls = lambda: [p["sl"] for p in L.pos()]   # noqa: E731
    say = lambda l0: " | ".join(t for _l, t in L.ui.logs[l0:])      # noqa: E731

    # --- la strategia intera, strada brutta: scende, Mo parla, tre in più, torna su
    await fresh(BE1, ADD, BACK1, BACK2)
    check([p["tp"] for p in L.pos()] == [2003, 2006], "due operazioni: TP1 e TP2")
    await L.tick(1995.5)
    check(len(L.pos()) == 2, "scende ma Mo non dice niente: non si aggiunge niente")
    t = await L.send(ZONE)
    check(len(L.pos()) == 5 and [p["tp"] for p in L.pos()[2:]] == [2003, 2006, 2010] and [p["volume"] for p in L.pos()[2:]] == [0.01] * 3 and sls() == [1993] * 5,
          "Mo dice «bottom of the zone»: tre da 0,01 a TP1, TP2 e TP3, stesso SL", (t, L.pos()))
    await L.send(ZONE + " guys")
    check(len(L.pos()) == 5, "lo ripete: una volta sola per trade")
    await L.tick(1998)
    check(len(L.pos()) == 5 and sls() == [1993] * 5, "a metà strada non succede niente")
    old = {p["ticket"] for p in L.pos()[:2]}
    await L.tick(2000.0)
    check(len(L.pos()) == 3 and not old & {p["ticket"] for p in L.pos()}, "torna alle prime entrate: chiuse le prime due", L.pos())
    check(all(abs(p["sl"] - p["price_open"]) < 0.11 for p in L.pos()), "e le tre aggiunte a pareggio", L.pos())
    n = len(L.ui.logs)
    for px in (1999, 2001, 1998, 2002):
        await L.tick(px)
    check(len(L.pos()) == 3 and "Regola tua" not in say(n), "il prezzo va avanti e indietro: non scatta più", say(n))

    # --- strada bella: subito al TP1
    await fresh(BE1, ADD, BACK1, BACK2)
    hit(2003)
    await L.tick(2003.0)
    check(len(L.pos()) == 1 and sls() == [2000], "TP1 subito: l'altra a pareggio", L.pos())
    await L.tick(2001)
    await L.tick(2003.5)
    check(sls() == [2000], "e resta lì")
    # il TP1 preso per un attimo solo, il prezzo è già tornato sotto
    await fresh(BE1)
    await L.tick(2002.8)
    hit(2003)
    await L.tick(2002.5)
    check(sls() == [2000], "TP1 toccato solo per un attimo: pareggio lo stesso", L.pos())
    # Mo lo dice prima
    await fresh(BE1)
    await L.tick(2002)
    await L.send("Set breakeven now")
    check(sls() == [2000, 2000], "Mo dice pareggio prima del TP1: si fa prima")
    # chiusa a mano: non è un TP
    await fresh(BE1)
    await L.tick(2001)
    L.ea.positions.pop(L.pos()[0]["ticket"])
    await L.tick(2001)
    check(sls() == [1993], "una posizione chiusa a mano non è un TP preso")

    # --- vendite: tutto al contrario
    await fresh(BE1, ADD, BACK1, BACK2, sig=SELL)
    own[2] = "top of the zone"
    await L.tick(2004.5)
    await L.send("Top of the zone here, top of the zone")
    check(len(L.pos()) == 5, "SELL: tre in più", L.pos())
    await L.tick(2000)
    check(len(L.pos()) == 3 and all(abs(p["sl"] - p["price_open"]) < 0.11 for p in L.pos()), "SELL: chiude le prime e pareggio alle altre", L.pos())

    # --- quando NON deve scattare
    await fresh(ADD)
    await L.tick(1995.5)
    own.clear()
    await L.send(ZONE)
    check(len(L.pos()) == 2, "Claude dice che il messaggio non ha quel significato: niente")
    e.claude.read = lambda text, s, ctx, first: (first, "ha letto il programma")
    await L.send("Bottom of the zone here")
    check(len(L.pos()) == 2, "Claude non risponde: con le sole parole non si aprono operazioni")
    e.claude.read = read
    await fresh(ADD)
    await L.send(ZONE)
    check(len(L.pos()) == 2, "prezzo uguale alla prima entrata: non è più conveniente, non aggiunge")
    await L.tick(1996)
    await L.send(ZONE + "!")
    check(len(L.pos()) == 5, "più tardi, col prezzo giusto, sì")
    await L.reset(2000.0)
    n = len(L.ui.logs)
    await L.send(ZONE)
    check(not L.pos() and "ERRORE" not in say(n), "nessun trade aperto: niente")
    await fresh(ADD, sig=A + "\n\n" + ZONE)
    check(len(L.pos()) == 2, "la frase dentro il segnale stesso non aggiunge niente")
    await fresh(BACK1, BACK2)
    await L.tick(1996)
    await L.tick(2001)
    check(len(L.pos()) == 2 and sls() == [1993, 1993], "torna su senza entrate aggiunte: le regole con «ci sono entrate aggiunte» non valgono")
    await L.tick(1999.6)
    await L.tick(2000.5)
    check(len(L.pos()) == 2, "né dopo")

    # --- non solo il programma aggiunge: mai doppio
    await fresh(ADD, follow_add_entry=True)
    own[1] = "zone"
    await L.tick(1996)
    await L.send("Placed my last entries here at the bottom of the zone")
    check(len(L.pos()) == 5, "con «aggiungi un'entrata» acceso non ne mette una in più", [p["tp"] for p in L.pos()])
    await fresh({"on": "add_entry", "do": "add", "tps": [1, 1]})
    await L.tick(1996)
    await L.send("Placed my last entries here")
    check([p["tp"] for p in L.pos()] == [2003, 2006, 2003, 2003], "due tutte e due al TP1, anche con l'impostazione spenta", L.pos())

    await fresh(ADD, {"on": "add_entry", "do": "add", "tps": [1, 2, 3], "lot": 0.01})
    await L.tick(1996)
    await L.send("Placed my last entries here at the bottom of the zone")
    await L.send("And again, last entries placed")
    check(len(L.pos()) == 5, "due regole che dicono di aggiungere: tre operazioni, non sei", L.pos())

    # --- lo SL un po' sotto l'entrata al TP1, poi il pareggio di Mo
    for sig, tp, up, back, sl in ((A, 2003, 2003.2, 1999, 1998), (SELL, 1997, 1996.8, 2001, 2002)):
        await fresh({"on": "price", "at": {"tp": 1}, "do": "sl", "sl": {"entry": -2}}, sig=sig)
        hit(tp)
        await L.tick(up)
        check(sls() == [sl], "al TP1 lo SL va a 2 dollari dall'entrata", L.pos())
        await L.tick(back)
        await L.tick(up)
        await L.send("Set breakeven now")
        check(sls() == [2000], "torna un po' indietro e resta aperta; poi Mo dice pareggio", L.pos())

    # --- gli altri momenti e le altre azioni
    async def one(rule, *prices, **kw):
        await fresh(rule, **kw)
        for px in prices:
            await L.tick(px)
        return L.pos()
    check(len(await one({"on": "price", "at": {"gain": 2}, "do": "close", "who": "tp1"}, 2001.9)) == 2 and len(await one({"on": "price", "at": {"gain": 2}, "do": "close", "who": "tp1"}, 2002.1)) == 1,
          "a +2 dollari chiude quella del TP1")
    check(not await one({"on": "price", "at": {"loss": 4}, "do": "close"}, 1995.9), "a 4 dollari contro chiude tutto")
    check(len(await one({"on": "price", "at": {"near_sl": 2}, "do": "part", "percent": 50}, 1995)) == 1, "a 2 dollari dallo SL ne chiude metà (una su due)")
    p = await one({"on": "price", "at": {"tp": 2}, "do": "sl", "sl": {"tp": 1}}, 2006.5)
    check([x["sl"] for x in p] == [2003, 2003], "al TP2 SL al TP1", p)
    p = await one({"on": "price", "at": {"gain": 1}, "do": "sl", "sl": {"entry": -10}}, 2001.5)
    check([x["sl"] for x in p] == [1993, 1993], "lo SL non si allarga mai", p)
    p = await one({"on": "price", "at": {"tp": 1}, "do": "tp", "tp": 3, "who": "tp2"}, 2003.5)
    check([x["tp"] for x in p] == [2003, 2010], "al TP1 il TP2 diventa TP3", p)
    p = await one({"on": "price", "at": {"loss": 4}, "do": "add", "tps": [2]}, 1996, 1998, 1995.5)
    check(len(p) == 3 and p[2]["tp"] == 2006, "aggiunge da sola a 4 dollari contro, una volta", p)
    await fresh({"on": "price", "at": {"minutes": 30}, "if": {"untouched": 1}, "do": "close"})
    await L.tick(2001)
    check(len(L.pos()) == 2, "non sono ancora passati 30 minuti")
    import datetime as dt
    e.db.get(max(map(int, e.db.data["signals"])))["time"] = (dt.datetime.now() - dt.timedelta(minutes=31)).isoformat(timespec="seconds")
    await L.tick(2001)
    check(not L.pos(), "dopo 30 minuti senza TP1 chiude")

    # --- quando Mo ordina qualcosa: al posto suo, oppure in più
    await fresh({"on": "breakeven", "do": "close", "who": "tp1"})
    await L.tick(2002)
    await L.send("Set breakeven now")
    check(len(L.pos()) == 1 and sls() == [1993], "al posto del pareggio chiude quella del TP1", L.pos())
    await fresh({"on": "breakeven", "do": "close", "who": "tp1", "also": True})
    await L.tick(2002)
    await L.send("Set breakeven now")
    check(len(L.pos()) == 1 and sls() == [2000], "«anche»: pareggio e chiude", L.pos())
    no = {"on": "breakeven", "do": "skip", "if": {"untouched": 1}}
    await fresh(no)
    await L.tick(2002)
    t = await L.send("Set breakeven now")
    check(sls() == [1993, 1993] and "tua regola" in t, "non segue il pareggio prima del TP1", t)
    await L.tick(2003.2)
    await L.tick(2002.5)
    await L.send("Set breakeven right now")
    check(sls() == [2000, 2000], "dopo il TP1 sì", L.pos())

    # --- «close half» e «take some profits»: il livello sopra, oppure quella col TP più lontano, mai l'ultima
    TOP = {"on": "take", "if": {"levels": True}, "do": "close", "who": "worst"}
    FAR = {"on": "take", "if": {"levels": False}, "do": "close", "who": "far"}
    tps = lambda: [p["tp"] for p in L.pos()]   # noqa: E731
    for words in (("Close half now", "Close half again", "Close half now please"), ("Take some profits here", "Take some profits here", "Take some more profits")):
        await fresh(TOP, FAR)
        await L.tick(2001)
        t = await L.send(words[0])
        check(tps() == [2003] and sls() == [1993], "un livello, due operazioni: via quella col TP più lontano, niente pareggio", (t, L.pos()))
        await L.send(words[1])
        check(tps() == [2003], "lo ridice: resta quella da 0,01")
        await fresh(TOP, FAR, ADD)
        own.clear()
        own[3] = "bottom of the zone"
        await L.tick(1995.5)
        await L.send(ZONE)
        await L.tick(1999)
        low = L.pos()[2:]
        await L.send(words[0])
        check([p["ticket"] for p in L.pos()] == [p["ticket"] for p in low] and sls() == [1993] * 3, "due livelli: via tutto quello sopra, le tre sotto restano", L.pos())
        await L.send(words[1])
        check(tps() == [2003, 2006], "lo ridice: delle tre via solo quella col TP3", L.pos())
        await L.send(words[2])
        check(tps() == [2003], "ancora: via quella col TP2", L.pos())
        await L.send(words[0] + "!!")
        check(tps() == [2003], "l'ultima non si tocca")
    for text, stop in (("Close half and set breakeven", None), ("Close half and move SL to 1995", 1995)):
        await fresh(TOP, FAR, ADD)
        own.clear()
        own[3] = "bottom of the zone"
        await L.tick(1995.2)
        await L.send(ZONE)
        await L.tick(1999)
        t = await L.send(text)
        check(len(L.pos()) == 3 and all(abs(p["sl"] - (stop or p["price_open"])) < 0.11 for p in L.pos()), f"«{text}»: chiude sopra e sistema lo SL di quelle sotto", (t, L.pos()))
    await L.send("Close all now")
    check(not L.pos(), "«close all»: tutto")
    await fresh(TOP, FAR, fixed_lot=0.04, tp_pick=[1])
    await L.tick(2001)
    await L.send("Close half now")
    check([round(p["volume"], 2) for p in L.pos()] == [0.02], "una sola ma più grande: la divide", L.pos())
    await fresh(TOP, FAR, sig=SELL)
    await L.tick(1999)
    await L.send("Close half now")
    check(tps() == [1997], "SELL: via il TP più lontano", L.pos())

    # --- «fuori da tutti i trade» con due segnali aperti: tutti e due
    from app.engine import ALL_OUT
    B = "Gold buy now 2001 - 1998\n\nSL: 1994\n\nTP: 2004\nTP: 2007"
    for text, left in (("I'm out of all trades", 0), ("Close all now", 0), ("Closing everything now guys", 0), ("Close now", 2)):
        await fresh()
        await L.send(B)
        check(len(L.pos()) == 4, "due segnali aperti", L.pos())
        e.claude.read = lambda t, s, ctx, first: (dict(first, kind="close"), "finto")
        await L.send(text)
        check(len(L.pos()) == left, f"«{text}»: ne restano {left}", L.pos())
        e.claude.read = read
    check(not any(ALL_OUT.search(x) for x in ("I'm out", "Close the last one", "Close now guys", "All good, close it")) and
          all(ALL_OUT.search(x) for x in ("out of all my trades", "closed all", "CLOSE ALL NOW", "Closing every position")), "quali frasi vogliono dire tutto")
    rules.rows = []
    check("TAKING PROFITS" not in rules.prompt(), "senza regole Claude legge come prima")
    rules.rows = [dict(R.make(TOP)[0], id=1, active=True)]
    check("TAKING PROFITS" in rules.prompt(), "con la regola sa che la seconda volta conta")
    rules.rows[0]["active"] = False
    check(rules.prompt() == "", "spenta: come prima")

    # --- due canali
    await fresh({"on": "signal", "do": "tps", "tps": [1], "if": {"channel": "achustle"}}, {"on": "signal", "do": "lots", "lot": 0.03, "if": {"channel": "mo"}})
    check(len(L.pos()) == 2 and [p["volume"] for p in L.pos()] == [0.03, 0.03], "la regola di achustle non tocca Mo, quella di Mo sì", L.pos())
    e.channels[CID] = "achustle VIP"
    await fresh({"on": "signal", "do": "tps", "tps": [1], "if": {"channel": "achustle"}}, {"on": "signal", "do": "lots", "lot": 0.03, "if": {"channel": "mo"}})
    check([(p["tp"], p["volume"]) for p in L.pos()] == [(2003, 0.01)], "e viceversa", L.pos())
    e.channels[CID] = "GTMoFx"

    # --- MetaTrader rifiuta: riprova. Riavvio: non rifà
    await fresh(BE1)
    L.ea.refuse["MODIFY"] = 2
    await L.tick(2003.2)
    check(sls() == [1993, 1993], "rifiutato")
    for m in mv.mem.values():
        m.get("retry", {}).update(t=-1e9)
    await L.tick(2003.1)
    check(sls() == [2000, 2000], "riprovato: messo", L.pos())
    r2 = R.Rules(e)
    rules.save()
    check([r["at"] for r in R.Rules(e).rows] == [{"tp": 1}] and r2 is not None, "salvata, resta dopo il riavvio")
    mv.mem.clear()
    n = len(L.ui.logs)
    await L.tick(2003.4)
    check("Regola tua" not in say(n), "dopo un riavvio non la rifà sullo stesso trade", say(n))

    # --- interruttore, regola nuova con un trade già aperto
    await fresh({"on": "price", "at": {"gain": 2}, "do": "close"})
    rules.switch(1, False)
    await L.tick(2002.5)
    check(len(L.pos()) == 2, "spenta: niente")
    rules.switch(1, True)
    await L.tick(2002.6)
    check(len(L.pos()) == 2, "riaccesa mentre siamo già lì: non chiude di colpo")
    await L.tick(2001)
    await L.tick(2002.2)
    check(not L.pos(), "la prossima volta sì")
    await fresh()
    await L.tick(2002.5)
    check(mv.already(dict(R.make({"on": "price", "at": {"gain": 2}, "do": "close"})[0], id=9)) and not mv.already(dict(R.make(BE1)[0], id=9)), "regola nuova e ci siamo già: lo dice prima del sì")

    # --- in italiano
    rules.rows = [dict(R.make(r)[0], id=i, active=True, t=time.time()) for i, r in enumerate((BE1, ADD, BACK1, BACK2, no), 1)]
    v = [x["text"] for x in rules.view()]
    check(v[0] == "Quando il prezzo tocca il TP1: metto a pareggio tutto (una volta per trade)" and v[1] ==
          "Quando Mo scrive un messaggio che dice che siamo in fondo alla zona: aggiungo 3 operazioni da 0,01 a TP1, TP2, TP3 (una volta per trade)"
          and v[2] == "Quando il prezzo va contro e poi torna al prezzo delle prime entrate e ci sono entrate aggiunte: chiudo le prime entrate (una volta per trade)", "testi", v)
    rules.rows = [dict(R.make({"on": "signal", "do": "tps", "tps": [1], "if": {"channel": "achustle"}})[0], id=1, active=True)]
    check(rules.view()[0]["text"] == "Quando achustle manda un segnale: copio solo TP1", "achustle col suo nome", rules.view())


if __name__ == "__main__":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    asyncio.run(main())
    print(f"TUTTI OK ({len(PASSED)} controlli)", flush=True)
    os._exit(0)
