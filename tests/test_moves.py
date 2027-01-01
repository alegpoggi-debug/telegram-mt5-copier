"""Le regole del capo sui trade aperti (3.99): prezzo, frasi di Mo, prime entrate e entrate aggiunte.
python -m tests.test_moves
"""
import asyncio
import json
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
    # --- TP1 preso, l'altra chiusa a pareggio, poi scende e Mo aggiunge (4.06)
    e.radar.bars, e.radar.clock = lambda *_a: later((tape, 60)), lambda: later(None)
    tape: list = []

    async def later(x):
        return x

    async def even(*extra, sig=A, top=2003.2, low=1996.0, before=None, hand=False):
        """Fino a quando non resta niente aperto."""
        g = 1 if sig is A else -1
        q = lambda x: x if g > 0 else 4000 - x      # noqa: E731
        await fresh(BE1, ADD, BACK1, BACK2, *extra, sig=sig)
        own[2] = "of the zone"
        hit(q(2003))
        await L.tick(q(2003.0))
        if before:
            await L.send(before)
        await L.tick(q(2000.05))
        if hand:
            await e.close([p["ticket"] for p in L.pos()], 100)
        L.ea.positions.clear()
        await L.tick(q(2000.0))
        await L.tick(q(1996.5))
        now = time.time()
        tape[:] = [(now - 60 * i, q(1999), max(q(top), q(low)), min(q(top), q(low)), q(1997)) for i in (1, 0)]
        n = len(L.ui.logs)
        await L.send(ZONE if g > 0 else "At the top of the zone, use proper risk management")
        return say(n)
    said = await even()
    check([p["tp"] for p in L.pos()] == [2003, 2006, 2010] and sls() == [1993] * 3, "TP1 preso, il resto a pareggio, poi Mo aggiunge: tre nuove", (said, L.pos()))
    await L.send(ZONE + " again")
    check(len(L.pos()) == 3, "una volta sola")
    hit(2003)
    await L.tick(2003.0)
    check(len(L.pos()) == 2 and all(abs(p["sl"] - p["price_open"]) < 0.11 for p in L.pos()), "e al TP1 le altre due vanno a pareggio di nuovo", L.pos())
    said = await even(sig=SELL)
    check([p["tp"] for p in L.pos()] == [1997, 1994, 1990] and sls() == [2007] * 3, "SELL: lo stesso", (said, L.pos()))
    for name, kw, why in (("il prezzo era arrivato al TP2", {"top": 2006.1}, "TP2"), ("il prezzo era arrivato allo SL", {"low": 1992.9}, "Stop Loss"),
                          ("Mo aveva detto breakeven", {"before": "Set breakeven now"}, "già detto"), ("l'hai chiusa tu", {"hand": True}, "già finito")):
        said = await even(**kw)
        check(not L.pos() and why in said, f"niente entrate: {name}", said)
    said = await even()
    L.ea.positions.clear()
    await L.tick(1996)
    own[2] = "of the zone"
    await L.send(ZONE + " one more")
    check(not L.pos(), "già rientrato una volta: basta")
    await fresh(BE1, ADD)
    await L.tick(1994)
    L.ea.positions.clear()
    await L.tick(1992.9)
    await L.send(ZONE)
    check(not L.pos(), "preso lo SL: non si rientra")
    await even()
    tape.clear()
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

    # --- impostazioni pronte incollate nella cartella di un canale (pack.py)
    from app import pack
    CODE = open(os.path.join(os.path.dirname(__file__), "mo.txt"), encoding="utf-8").read()
    await fresh(sig=None, fixed_lot=0.03, tp_pick=[], follow_breakeven=False, be_on_tp1=True)
    rules.rows = [dict(R.make(x)[0], id=i, active=True, t=1) for i, x in enumerate((dict(TOP, do="part", percent=50, who="all"), dict(TOP, do="part", percent=50, who="all")), 1)]
    rules.rows[1]["if"] = {"levels": False}
    p = await pack.plan(e, "Ecco!\n```json\n" + CODE.replace('"set"', "\u201cset\u201d") + "\n```\nIncollalo {così}.", CID, "Mo Gold")
    check("data" in p and any("0,03 → <b>0,01" in x for x in p["lines"]) and any("quando lo dice il canale" in x for x in p["lines"])
          and any("GTMoFx" in x for x in p["lines"]) and any("stesse cose" in x for x in p["notes"]), "fa vedere cosa cambia", p)
    check(not e.settings["channel_sets"] and len(rules.rows) == 2, "prima del sì non cambia niente")
    check(pack.confirm(e, p["data"]) and e.settings["fixed_lot"] == 0.03 and e.settings_for(CID)["fixed_lot"] == 0.01 and e.settings_for(CID)["tp_pick"] == [1, 2]
          and e.settings_for(CID)["follow_breakeven"] and not e.settings_for(CID)["be_on_tp1"] and e.settings_for(-77)["be_on_tp1"], "vale solo per quel canale")
    check(all(rules._whole(r) for r in rules.rows) and json.loads(R.FILE.read_text(encoding="utf-8")) == rules.rows, "le regole si rileggono al riavvio")
    check("say" in await pack.plan(e, CODE, CID, "Mo Gold") and not pack.confirm(e, dict(p["data"], was=dict(p["data"]["was"], fixed_lot=9))), "due volte: è già così")
    own.clear()
    own.update({r["id"]: "bottom of the zone" for r in rules.rows if r["if"].get("says")})
    mv.mem.clear(), mv.heard.clear()
    await L.send(A)
    await L.tick()
    check([(q["tp"], round(q["volume"], 2)) for q in L.pos()] == [(2003, 0.01), (2006, 0.01)], "apre con le impostazioni della cartella", L.pos())
    await L.tick(1995.5)
    await L.send(ZONE)
    await L.tick(1999)
    check(len(L.pos()) == 5, "aggiunge le tre", L.pos())
    t = await L.send("Close half now")
    check(len(L.pos()) == 3 and all(q["price_open"] < 1996 for q in L.pos()), "chiude il livello sopra, e la regola per tutti non chiude altro", (t, L.pos()))
    await L.send("Set breakeven")
    check(all(abs(q["sl"] - q["price_open"]) < 0.11 or q["sl"] > 1993 for q in L.pos()), "pareggio quando lo dice", L.pos())
    await L.send("I'm out of all trades")
    check(not L.pos(), "fuori da tutto")
    await L.send(A.replace("2000 - 1997", "1999 - 1996"))
    hit(2003)
    await L.tick(2003.1)
    await L.tick(2003.1)
    check([q["sl"] >= 1999 - 0.01 for q in L.pos()] == [True], "un livello solo, TP1: l'altra a pareggio da sola", L.pos())

    e.settings.update({"ignore_duplicates": False})      # qui lo stesso segnale arriva tante volte apposta

    async def start(sig, down, words):              # due livelli: segnale, prezzo contro, Mo aggiunge
        L.ea.positions.clear()
        await L.tick()
        mv.mem.clear(), mv.heard.clear()
        await L.tick(2000)
        await L.send(sig)
        await L.tick()
        await L.tick(down)
        return await L.send(words)
    for sig, sgn in ((A, 1), (SELL, -1)):
        px = lambda x: 2000 + sgn * x      # noqa: E731, B023
        flat = lambda: all(abs(q["sl"] - q["price_open"]) < 0.11 for q in L.pos())      # noqa: E731
        t = await start(sig, px(-4.5), ZONE)
        check(len(L.pos()) == 5, "due livelli", (t, L.pos()))
        await L.tick(px(-1))
        check(len(L.pos()) == 5 and not flat(), "a metà strada ancora niente")
        await L.tick(px(0))
        check(len(L.pos()) == 3 and flat(), "prezzo delle prime entrate: via le prime e pareggio alle altre, senza Mo", L.pos())
        await L.send(f"Close half now {sgn}")
        check(sorted(abs(q["tp"] - 2000) for q in L.pos()) == [3, 6], "poi close half: via quella col TP3", L.pos())
        await L.tick(px(3))
        check(flat(), "al TP1 il pareggio c'è già e resta lì", L.pos())
        # close half mentre è ancora sotto, poi torna su: il pareggio arriva lo stesso
        await start(sig, px(-4.5), ZONE)
        await L.tick(px(-1.5))
        await L.send(f"Close half guys {sgn}")
        check(len(L.pos()) == 3 and not flat(), "close half: via il livello sopra, niente pareggio finché non è ora", L.pos())
        await L.tick(px(0))
        check(len(L.pos()) == 3 and flat(), "tornato alle prime entrate: pareggio", L.pos())
        # Mo aggiunge con altre parole
        own.clear()
        t = await start(sig, px(-4.5), "placed my last entries here")
        check(len(L.pos()) == 3, "«aggiungi un'entrata» che la regola non riconosce: ne mette una il programma", (t, L.pos()))
        await L.tick(px(0))
        check(len(L.pos()) == 1 and flat(), "e lo schema vale anche per lei", L.pos())
        own.update({r["id"]: "last entries" for r in rules.rows if r["if"].get("says")})
        t = await start(sig, px(-4.5), "placed my last entries here")
        check(len(L.pos()) == 5, "la regola la riconosce: tre, non tre più una", (t, L.pos()))
        await L.send("placed my last entries here again")
        check(len(L.pos()) == 5, "lo ridice: non ne aggiunge altre", L.pos())
        # Mo dice pareggio prima
        await start(sig, px(1.5), "Set breakeven now")
        check(len(L.pos()) == 2 and flat(), "Mo dice pareggio prima del TP1: si fa prima", L.pos())
        own.clear()
        own.update({r["id"]: "bottom of the zone" for r in rules.rows if r["if"].get("says")})
    check(rules.here(rules.rows[0], -77) and not rules.here(rules.rows[0], CID) and not any(rules.here(r, -77) for r in rules.rows if r.get("cid")), "ogni regola al suo canale")
    one = '{"items":[{"set":"max_open_trades","value":9},{"set":"fixed_lot","value":0.02}]}'
    p = await pack.plan(e, one, CID, "Mo Gold")
    check("max_open_trades" not in p["data"]["sets"] and any("Base" in x for x in p["notes"]) and not p["data"]["gone"], "quello che vale per tutti da qui non si tocca", p)
    for bad in ("ciao", "", '{"items":[]}', '{"items":[{"set":"allow_real","value":true}]}', '{"items":[{"set":"dry_run","value":false}]}', '{"items":[{"set":"fixed_lot","value":"tanto"}]}',
                '{"items":[{"set":"fixed_lot","value":0.05},{"on":"price","do":"close"}]}', '{"items":[{"on":"always","if":{"from":"22:00"},"do":"close"}]}', '{"items":[3]}',
                '{"items":[{"set":["x"],"value":1}]}', "{" * 5000, pack.guide(e, CID, "Mo Gold")):
        p = await pack.plan(e, bad, CID, "Mo Gold")
        check("say" in p and e.settings_for(CID)["fixed_lot"] == 0.01, f"testo che non va: {bad[:60]}", p)
    p = await pack.plan(e, '{"items":[{"on":"price","at":{"tp":1},"do":"breakeven"}]}', CID, "Mo Gold")
    pack.confirm(e, p["data"])
    check([r["do"] for r in rules.rows if r.get("cid")] == ["breakeven"] and len(rules.rows) == 3, "un testo nuovo prende il posto delle regole incollate prima, non delle altre", rules.rows)
    p = await pack.plan(e, CODE, None)
    pack.confirm(e, p["data"])
    check(e.settings["fixed_lot"] == 0.01 and e.settings["follow_breakeven"] and sum(1 for r in rules.rows if r.get("pack") and r.get("cid") is None) == 6, "nella Base vale per tutti")
    g = pack.guide(e, CID, "Mo Gold")
    check("max_open_trades" not in g and "allow_real" not in g and "fixed_lot" in g and "capo" not in g.split("SETTINGS:")[0].split("IN THIS CHAT")[1], "il testo per Claude")
    e.settings.set_channel(CID, {})
    check(e.settings["channel_sets"] == {}, "torna come la Base")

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
