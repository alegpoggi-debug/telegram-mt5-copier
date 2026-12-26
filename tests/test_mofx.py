"""Prove del lettore e del motore sui messaggi veri di un canale dell'oro che scrive «Gold buy now» e poi il segnale
completo, «Set breakeven», «Close worst entries», «At TP1 …», «Breakeven hit, out of all trades».

Eseguire con:  python -m tests.test_mofx
"""
import asyncio
import time

from app.parser import describe, parse_message
from app.settings import DEFAULTS
from tests.test_offline import FakeEA, UI, msg
from tests import test_offline as off

PASSED = []


def check(cond, name, detail=""):
    if not cond:
        raise AssertionError(f"FALLITO: {name} {detail}")
    PASSED.append(name)


S = dict(DEFAULTS)


def rd(text):
    return parse_message(text, S, ["XAUUSD"])


def kind(text):
    r = rd(text)
    k = r["kind"]
    if k in ("none", "ignore"):
        return k
    if r.get("worst"):
        k += "+worst"
    if r.get("also_breakeven"):
        k += "+be"
    if r.get("at_tp"):
        k += f"@tp{r['at_tp']}"
    return k


# (messaggio, lettura attesa)
CASES = [
    # segnali
    ("Gold buy now", "signal"),
    ("Gold sell nowww", "signal"),
    ("Gold re-entry buy now at lower price", "signal"),
    ("Gold buy now 4419.4 - 4416\n\nSL: 4413\n\nTP: 4422\nTP: 4424\nTP: 4426\nTP: open", "signal"),
    # pareggio
    ("Set breakeven", "breakeven"),
    ("SET BREAKEVENNNN NOW ZERO RISK!!", "breakeven"),
    ("TP2 CHECKK, SET BREAKEVEN NOW TEAM VIP!!", "breakeven"),
    ("I'll set breakeven now", "breakeven"),
    ("I‘ve set breakeven now!!", "breakeven"),
    ("Set breakeven no more risk", "breakeven"),
    ("Breakeven set, zero risk! 🚀🤑", "breakeven"),
    # pareggio PRESO: informazione, oppure fuori da tutto
    ("Breakeven hit", "ignore"),
    ("One entry hit breakeven, rest are back in the gameee 🙏🏽🚀", "ignore"),
    ("Come on, don‘t hit breakeven now🫣", "ignore"),
    ("Breakeven about to hit on last entries", "ignore"),
    ("Breakeven hit, out of all trades for now!", "close"),
    ("Last couple entries hit breakeven now, I‘m out of all trades now!", "close"),
    # nuovo SL
    ("Adjust SL to 4315.5", "move_sl"),
    ("Adjust SL to 4320 for now dont want to get wicked out !", "move_sl"),
    ("Moving SL to 4030.3", "move_sl"),
    ("Move SL to 5096 as we havent placed much entries went down to quick", "move_sl"),
    # chiudere tutto
    ("Closed all now!", "close"),
    ("CLOSING ALL NOWWW", "close"),
    ("I‘m closing everything now!", "close"),
    ("I'll close all entries now", "close"),
    ("Closing the last 2 entries here at 200+ pips now!! 💰", "close"),
    ("OUT OF ALL ENTRIES NOW!!!", "close"),
    # parziali
    ("Take some profitssss🤑🤑🤑💦", "partial"),
    ("Milk some profits now", "partial"),
    ("Closed another half profits!🙏🏽🤑", "partial"),
    ("TakeProfit 2 donee!! 🤑🤑🤑\n\nSet breakeven and milk some profits!💰", "partial+be"),
    ("I‘m taking some profits & breakeven set now for no risk!💪🏽🤑", "partial+be"),
    # entrate peggiori
    ("Close worst entries now at TP1 and reduce risk", "close_worst"),
    ("Close your top entries and only hold bottom entries now 💰💪🏽", "close_worst"),
    ("Close worst entris now", "close_worst"),
    ("I‘ll close worst entries now and set breakeven on my bottom entries for zero risk!! 🤑🤑🙏🏽", "close_worst+be"),
    # istruzioni al TP
    ("At TP1 we close worst entries ok", "ignore"),
    ("Once TP1 hit, set Breakeven immediately ok", "ignore"),
    ("Once we hit TP2 you can set breakeven ok🙏🏽🤑", "ignore"),
    ("At TP3 I‘ll close half profits again 🤑🤑🚀", "ignore"),
    ("At TP2 I‘ll be closing more ok", "ignore"),
    ("I‘ll close my worst entries at Tp1 ok", "ignore"),
    ("SET BREAKEVEN FOR ZERO RISK AS SOON AS WE HIT TP2 !!!", "ignore"),
    # chiudere a un prezzo
    ("Guys I will not adjust any SL here, if it hits 4972, I'll close everything.", "ignore"),
    ("If it hits 3782 I‘ll cut loss and close ok", "ignore"),
    # NON istruzioni
    ("TP1 hitttt!🚀🤑", "tp_hit"),
    ("Closed all. Epic @gtmofx", "ignore"),
    ("Closed all, thank you, Mo! 💪💪💪", "ignore"),
    ("📬PM me „bluess or closed all profits“", "ignore"),
    ("Who is still in or closed all profits already ?", "ignore"),
    ("If you have closed all entries, I'll give another entry shortly, stay active", "ignore"),
    ("Will close it if it passes 99", "ignore"),
    ("Max 5 more minutes and. I will delete this link!", "none"),
    ("Filled the zone and now above all entries, be ready to reduce risk!🙏🏽🙏🏽🤑", "ignore"),
    ("I‘ll get readyy to milk profits shortly!", "ignore"),
    ("Did you took some profits and set breakeven?", "ignore"),
    ("Closed most Profits at TP3, now Holding only 2 runners with breakeven!", "breakeven"),
    ("Hey Mo, I closed at TP2 with profits. Happy with the profits so far. Thanks", "none"),
    ("15% Profit, all Trades closed, Weekend 😊😎👍👍👍😍😍", "none"),
    ("From almost hitting SL to tp3  just unbelievable 🔥🔥🔥🔥", "none"),
    ("MORE TAKEPROFITS MORE PROFITSSSS🫣🫣🤑🤑", "none"),
]


def parser_tests():
    for text, want in CASES:
        got = kind(text)
        check(got == want, f"lettura «{text[:50]}»", f"→ {got} (attesa {want}): {describe(rd(text))}")
    # errori di battitura nei livelli
    r = rd("Gold buy now 4419.4 - 4416\nSL: 4413\nTP: 4122\nTP: 4124\nTP: 4126\nTP: open")
    check(r["tps"] == [4422, 4424, 4426] and "battitura" in r["info"], "TP 4122 → 4422", r)
    r = rd("Gold sell now 4115-4119\nSL: 4124\nTP: 4412\nTP: 4410\nTP: 4408\nTP: 4406\nTP: 4404")
    check((r["entry"], r["entry2"], r["sl"]) == (4415, 4419, 4424) and r["tps"][0] == 4412,
          "entrata e SL corretti quando i TP sono di più", r)
    r = rd("Gold buy now 2350 SL 2340 TP 2360 TP 2370")
    check(not r["info"], "segnale giusto: nessuna correzione", r)
    r = rd("BTCUSD buy 65000 SL 61000 TP 70000")
    check(r["entry"] == 65000 and "corretto" not in r["info"], "SL lontano ma dalla parte giusta: non lo «corregge»", r)
    r = rd("If it hits 4972 I'll close everything")
    check(r["kind"] == "ignore" and "4972" in r["info"], "«se tocca 4972 chiudo»: letto, ma non è un ordine adesso", r)
    r = rd("At TP1 we close worst entries ok")
    check("TP1" in r["info"], "«al TP1…»: letto come istruzione per dopo", r)


async def engine_tests():
    from app import engine as engine_mod
    common = off.TMP / "Common_mofx/Files"
    ea = FakeEA(common)
    ea.write_state()
    ui = UI()
    eng = engine_mod.Engine(ui)
    eng.loop = asyncio.get_running_loop()
    eng.lock = asyncio.Lock()
    eng.settings.update({"mt5_dir": str(common), "dry_run": False})
    eng.setup_bridge()
    cid = -555
    eng.channels = {cid: "Oro"}
    task = asyncio.create_task(ea.run())
    mid = [100]

    async def refresh():
        await asyncio.sleep(0.12)
        eng.state = eng.bridge.read_state()
        eng._track_day()

    async def send(text, reply=None):
        mid[0] += 1
        n0 = len(ea.received)
        await eng._handle(msg(mid[0], text, reply), cid, False)
        await refresh()
        return [c for c in ea.received[n0:] if c["action"] != "QUOTE"]

    async def reset(**kw):
        ea.positions.clear()
        ea.orders.clear()
        base = {k: v for k, v in DEFAULTS.items() if not k.startswith("tg_")}
        base.update(be_on_tp1=False, follow_breakeven=True)       # un pareggio solo: quello del canale
        base.update({"mt5_dir": str(common), "dry_run": False, "ignore_duplicates": False, "days": list(range(7)),
                     "max_open_trades": 20, "max_trades_per_symbol": 20, "zone_wait": False})
        base.update(kw)
        eng._seen.clear()
        eng.waiting.clear()
        eng.settings.update(base)
        eng._prev_positions = {}
        await refresh()

    async def at(price):
        ea.price["XAUUSD.m"] = price
        await refresh()

    def pos():
        return sorted(eng.my_positions(), key=lambda p: (p["tp"] or 9e9, p["ticket"]))

    FULL = "Gold buy now 2000 - 1997\n\nSL: 1994\n\nTP: 2003\nTP: 2005\nTP: 2007\nTP: open"

    # «Gold buy now» senza livelli: come sempre aspetta il segnale completo, poi apre
    await reset(tp_pick=[1, 2])
    await at(2000.0)
    sent = await send("Gold buy now")
    check(not sent and not pos() and cid in eng.waiting, "«Gold buy now»: non apre niente, aspetta SL e TP")
    await send(FULL)
    p = pos()
    check(len(p) == 2 and [x["tp"] for x in p] == [2003, 2005] and all(x["sl"] == 1994 for x in p),
          "segnale completo: apre TP1 e TP2 con SL e TP del canale", p)

    # messaggi che il lettore riconosce ma che NON fanno niente alle tue posizioni
    for text in ("Close worst entries now", "Close your top entries and only hold bottom entries now",
                 "At TP1 we close worst entries ok", "Once we hit TP2 you can set breakeven ok",
                 "If it hits 1996 I'll close everything", "Breakeven hit", "Closed all. Epic @gtmofx",
                 "📬PM me „bluess or closed all profits“"):
        sent = await send(text)
        check(not sent and len(pos()) == 2 and all(x["sl"] == 1994 for x in pos()),
              f"«{text[:40]}»: nessuna modifica e nessuna chiusura", sent)

    # «Adjust SL to …»: il nuovo SL del canale
    await at(2001.0)
    await send("Adjust SL to 1996")
    check(all(x["sl"] == 1996 for x in pos()), "«Adjust SL to 1996»: nuovo SL", pos())
    # «Set breakeven»: il pareggio del canale, come sempre
    await at(2002.0)
    await send("SET BREAKEVENNNN NOW ZERO RISK!!")
    check(all(abs(x["sl"] - 2000) < 1e-6 for x in pos()), "«SET BREAKEVENNNN»: SL a pareggio", pos())
    # «Close worst entries and set breakeven»: solo il pareggio
    await reset(tp_pick=[1, 2])
    await at(2000.0)
    await send(FULL)
    await at(2002.0)
    await send("Close worst entries and set breakeven now")
    check(len(pos()) == 2 and all(abs(x["sl"] - 2000) < 1e-6 for x in pos()),
          "«close worst entries and set breakeven»: nessuna chiusura, solo pareggio", pos())
    # «Breakeven hit, out of all trades»: il canale è fuori da tutto
    await send("Breakeven hit, out of all trades for now!")
    check(not pos(), "«…out of all trades»: chiude", pos())
    # «Closed all now!»
    await reset(tp_pick=[1, 2])
    await at(2000.0)
    await send(FULL)
    await send("CLOSING ALL NOWWW")
    check(not pos(), "«CLOSING ALL NOWWW»: chiude", pos())
    # «prendete profitto» senza dire quanto: solo in guadagno; 0,02 → 0,01; 0,03 → 0,01; 0,10 → 0,03; 0,01 niente
    for lot, closed in ((0.01, 0), (0.02, 0.01), (0.03, 0.01), (0.04, 0.01), (0.07, 0.02), (0.1, 0.03)):
        await reset(tp_pick=[1, 2], fixed_lot=lot, max_total_lots=5)
        await at(2000.0)
        await send(FULL)
        await send("Keep taking profitsss")
        check([x["volume"] for x in pos()] == [lot, lot], f"{lot}: non in guadagno, non chiude niente", pos())
        await at(2001.0)
        await send("Keep taking profitsss")
        check([round(x["volume"], 2) for x in pos()] == [round(lot - closed, 2)] * 2, f"{lot} in guadagno: chiude {closed}", pos())
    # ripetuto subito: non chiude un altro pezzo; dopo 10 minuti sì
    await reset(tp_pick=[1, 2], fixed_lot=0.1, max_total_lots=5)
    await at(2000.0)
    await send(FULL)
    await at(2001.0)
    await send("Keep taking profitsss")
    sent = await send("Take some profits now")
    check(not sent and [round(x["volume"], 2) for x in pos()] == [0.07, 0.07], "«take profits» ripetuto: niente", sent)
    sig = eng.db.get(eng.db.key_for(pos()[0]["ticket"], pos()[0]["comment"]))
    sig["profit_taken"] -= 700
    await send("Milk some profits now")
    check([round(x["volume"], 2) for x in pos()] == [0.05, 0.05], "dopo 10 minuti: di nuovo", pos())
    # il canale dice quanto: quello
    await reset(tp_pick=[1, 2], fixed_lot=0.1, max_total_lots=5)
    await at(2000.0)
    await send(FULL)
    await at(2001.0)
    await send("Close half now")
    check([round(x["volume"], 2) for x in pos()] == [0.05, 0.05], "«close half»: metà", pos())
    # interruttore spento: niente
    await reset(tp_pick=[1, 2], fixed_lot=0.1, follow_partial=False)
    await at(2000.0)
    await send(FULL)
    await at(2001.0)
    sent = await send("Milk some profits now")
    check(not sent, "«Segui prendete profitto» spento: niente", sent)
    # due ordini nello stesso messaggio: ognuno segue il suo interruttore
    two = "Set breakeven now and take some more profits"

    async def both(text=two, **kw):
        await reset(tp_pick=[1, 2], fixed_lot=0.1, **kw)
        await at(2000.0)
        await send(FULL)
        await at(2002.0)
        await send(text)
        return [(round(x["volume"], 2), x["sl"]) for x in pos()]
    x = await both()
    check(x == [(0.07, 2000), (0.07, 2000)], "accesi tutti e due: profitto e pareggio", x)
    x = await both(follow_partial=False)
    check(x == [(0.1, 2000), (0.1, 2000)], "solo pareggio: non chiude, ma mette il pareggio", x)
    x = await both(follow_breakeven=False)
    check(x == [(0.07, 1994), (0.07, 1994)], "solo profitto: chiude una parte, SL fermo", x)
    x = await both(follow_partial=False, be_on_tp1=True, be_tp_n=2, follow_breakeven=False)
    check(x == [(0.1, 1994), (0.1, 1994)], "spenti tutti e due: niente", x)
    x = await both("Close half and move SL to 1998", follow_partial=False)
    check(x == [(0.1, 1998), (0.1, 1998)], "solo nuovo SL: non chiude, ma sposta lo SL", x)
    x = await both("Close half and move SL to 1998", follow_move_sl=False)
    check(x == [(0.05, 1994), (0.05, 1994)], "solo profitto: metà chiusa, SL fermo", x)
    await reset(tp_pick=[1, 2], fixed_lot=0.02)
    await at(2000.0)
    await send(FULL)
    await at(2002.0)
    v0 = sum(x["volume"] for x in pos())
    await send("Milk some profits now")
    check(len(pos()) == 2 and sum(x["volume"] for x in pos()) < v0, "«Milk some profits now»: parziale", pos())
    # niente «entra subito» al «buy now»
    check("instant_entry" not in DEFAULTS, "niente «entra subito»")

    # ------------------------------------------------- gestione del rischio (3.68)
    def fill(t):                                  # il prezzo arriva all'ordine in attesa: diventa una posizione
        o = ea.orders.pop(t)
        o["otype"] = "MARKET"
        ea.positions[t] = o

    # di base spenta: nessun ordine in più
    await reset(tp_pick=[1, 2])
    await at(2000.0)
    await send(FULL)
    check(len(pos()) == 2 and not ea.orders, "di base nessuna entrata in più")
    # «Close worst entries» con «Esegui chiudete le entrate peggiori» acceso ma un'entrata sola: niente
    await reset(tp_pick=[1, 2], follow_close_worst=True)
    await at(2000.0)
    await send(FULL)
    sent = await send("Close worst entries now")
    check(not sent and len(pos()) == 2, "entrate tutte allo stesso livello: «close worst entries» non chiude niente")

    # entrate in più: 2, l'ultima a 300 punti (3 $) dallo SL, stesso lotto
    await reset(tp_pick=[1, 2], scale_in=True, scale_in_count=2, scale_in_sl_points=300, scale_in_lot_pct=100,
                follow_close_worst=True)
    await at(2000.0)
    await send(FULL)                                   # entrata 2000, SL 1994: livelli 1998.5 e 1997
    orders = sorted(ea.orders.values(), key=lambda o: -o["price"])
    check([round(o["price"], 2) for o in orders] == [1998.5, 1998.5, 1997.0, 1997.0],
          "entrate in più: 2 livelli (una posizione per TP ciascuno)", orders)
    check(all(o["sl"] == 1994 and o["volume"] == 0.01 for o in orders) and
          sorted({o["tp"] for o in orders}) == [2003, 2005], "stesso SL, stessi TP, stesso lotto", orders)
    # il prezzo scende: si riempie il primo livello
    for t, o in list(ea.orders.items()):
        if round(o["price"], 2) == 1998.5:
            fill(t)
    await at(1998.4)
    check(len(pos()) == 4 and len(ea.orders) == 2, "prima entrata in più presa", pos())
    # «Close worst entries»: chiude le entrate più alte (2000) e tiene quelle a 1998.5
    await send("Close worst entries now")
    left = pos()
    check(len(left) == 2 and all(round(p["price_open"], 2) == 1998.5 for p in left),
          "«close worst entries»: chiuse le entrate più alte, tenute le migliori", left)
    # al TP1 le entrate in più non prese si cancellano
    await at(2003.2)
    await eng._auto_manage()
    await refresh()
    check(not ea.orders, "al TP1: cancellate le entrate in più non prese", ea.orders)

    # il TP1 toccato solo per un attimo: la sua posizione si è chiusa, il prezzo è già tornato giù → ordini cancellati
    await reset(tp_pick=[1, 2], scale_in=True, scale_in_count=1, scale_in_sl_points=300, max_trades_per_symbol=3)
    await at(2000.0)
    await send(FULL)
    check(len(ea.orders) == 2, "il limite nascosto per simbolo (3) non taglia le entrate in più", ea.orders)
    await eng._auto_manage()
    await refresh()
    check(len(ea.orders) == 2, "niente è cambiato: gli ordini restano", ea.orders)
    ea.positions.pop(pos()[0]["ticket"])
    await at(2001.0)
    await eng._auto_manage()
    await refresh()
    check(not ea.orders, "posizione del TP1 chiusa: entrate in più cancellate", ea.orders)
    # il limite che vedi tu («Posizioni aperte al massimo») vale sempre
    await reset(tp_pick=[1, 2], scale_in=True, scale_in_count=2, scale_in_sl_points=300, max_open_trades=3)
    await at(2000.0)
    await send(FULL)
    check(len(pos()) == 2 and len(ea.orders) == 1, "«Posizioni aperte al massimo» = 3: mai più di 3", ea.orders)
    # «chiudi tutto» del canale cancella anche gli ordini in attesa
    await send("CLOSING ALL NOWWW")
    check(not pos() and not ea.orders, "«closing all»: chiuse le posizioni e cancellate le entrate in più")

    # ---- entrata in più SOLO quando lo dice il canale (zona 2000-1997, SL 1994)
    Z = dict(tp_pick=[1, 2], fixed_lot=0.04, max_total_lots=5)

    async def tick(price=None):
        if price is not None:
            await at(price)
        await eng._auto_manage()
        await refresh()
    await reset(follow_add_entry=True, zone_add=True, **Z)
    await at(2000.0)
    await send(FULL)
    await tick(1997.2)
    check(len(pos()) == 2 and not ea.orders, "da solo non aggiunge mai niente", ea.orders)

    # il canale scrive che aggiunge, senza ripetere SL e TP (letto da Claude: entrata senza prezzo)
    async def add_now(**kw):
        k = max(eng.db.key_for(p["ticket"], p["comment"]) for p in pos())
        out = await eng._add_entry({"kind": "add_entry", "entry": None, "side": None, "sl": None, "tps": [], **kw},
                                   eng.settings_for(cid), [("pos", p) for p in pos()])
        await refresh()
        return k, out
    await reset(follow_add_entry=True, **Z)
    await at(2000.0)
    await send(FULL)
    _k, out = await add_now()
    check(len(pos()) == 2 and "più conveniente" in out[0], "aggiunge al prezzo della prima: no", out)
    await at(1998.0)
    _k, out = await add_now(side="sell")
    check(len(pos()) == 2, "direzione opposta: no", out)
    _k, out = await add_now()
    x = [p for p in pos() if round(p["price_open"], 2) == 1998.0]
    check(len(x) == 1 and (x[0]["sl"], x[0]["tp"], x[0]["volume"]) == (1994, 2003, 0.02), "aggiunge con SL e TP del segnale", out)
    _k, out = await add_now()
    check(len(pos()) == 3 and "c'è già" in out[0], "una sola per segnale", out)
    await reset(follow_add_entry=True, **Z)
    await at(2000.0)
    await send(FULL)
    await at(1994.5)
    _k, out = await add_now()
    check(len(pos()) == 2 and "attaccato" in out[0], "attaccato allo SL: no", out)
    await at(1996.5)                                    # 2,5 $ dallo SL: è lì che lo dice Mo
    _k, out = await add_now()
    check(len(pos()) == 3, "vicino allo SL: sì", out)
    # «Move SL to 1993 and place last entries now»: SL nuovo per tutte, anche per quella in più
    await reset(follow_add_entry=True, zone_add_tp=2, zone_add_lot_pct=25, **Z)
    await at(2000.0)
    await send(FULL)
    await at(1997.0)
    out = await eng.process({"kind": "move_sl", "new_sl": 1993.0, "also_add": True, "symbol": None}, eng.settings_for(cid), cid,
                            "Oro", 9999, None, "x", False)
    await refresh()
    x = [p for p in pos() if round(p["price_open"], 2) == 1997.0]
    check(len(pos()) == 3 and all(p["sl"] == 1993 for p in pos()) and (x[0]["tp"], x[0]["volume"]) == (2005, 0.01),
          "nuovo SL e entrata nello stesso messaggio", (out, pos()))
    for sl_on, add_on in ((False, True), (True, False)):
        await reset(follow_add_entry=add_on, follow_move_sl=sl_on, **Z)
        await at(2000.0)
        await send(FULL)
        await at(1997.0)
        out = await eng.process({"kind": "move_sl", "new_sl": 1993.0, "also_add": True, "symbol": None}, eng.settings_for(cid),
                                cid, "Oro", 9999, None, "x", False)
        await refresh()
        check(len(pos()) == (3 if add_on else 2) and all(p["sl"] == (1993 if sl_on else 1994) for p in pos()),
              f"SL e entrata: fa solo quello acceso (SL {sl_on}, entrata {add_on})", (out, pos()))
    await reset(**Z)
    await at(2000.0)
    await send(FULL)
    await at(1998.0)
    _k, out = await add_now()
    check(len(pos()) == 2 and "disattivato" in out[0], "«aggiungi un'entrata» spento: no", out)

    # pareggio al TP2: al TP1 non si muove niente
    await reset(be_on_tp1=True, be_tp_n=2, **dict(Z, tp_pick=[1, 2, 3]))
    await at(2000.0)
    await send(FULL)
    await tick()
    ea.price["XAUUSD.m"] = 2003.1
    for t in [t for t, p in ea.positions.items() if p["tp"] == 2003]:
        del ea.positions[t]
    await refresh()
    await tick()
    check([p["sl"] for p in pos()] == [1994, 1994], "pareggio al TP2: preso il TP1, SL fermo", pos())
    await tick(2005.1)
    check([p["sl"] for p in pos() if p["tp"] == 2007] == [2000.0], "pareggio al TP2: al TP2 va a pareggio", pos())
    await reset(be_on_tp1=True, be_tp_n=2, **Z)
    await at(2000.0)
    await send(FULL)
    await at(2002.0)
    await send("SET BREAKEVEN NOW")
    check(all(p["sl"] == 1994 for p in pos()), "pareggio da solo al TP2: il «set breakeven» del canale non conta", pos())
    await reset(**Z)
    await at(2000.0)
    await send(FULL)
    await tick(2003.1)
    check(all(p["sl"] == 1994 for p in pos()), "pareggio del canale: al TP1 da solo non fa niente", pos())
    # mai due insieme, da qualunque parte si accendano
    eng.settings.update({"be_on_tp1": True})
    check(not eng.settings["follow_breakeven"], "acceso quello al TP: spento quello del canale")
    eng.settings.update({"follow_breakeven": True})
    check(not eng.settings["be_on_tp1"], "e viceversa")
    eng.settings.update({"be_after_points": 200})
    check(not eng.settings["follow_breakeven"] and not eng.settings["be_on_tp1"], "anche «dopo X punti»")
    eng.settings.update({"be_after_points": 0, "follow_breakeven": True})
    # spento: niente; al TP1 anche se non hai una posizione con il TP1
    await reset(be_on_tp1=False, **Z)
    await at(2000.0)
    await send(FULL)
    await tick(2003.1)
    check(all(p["sl"] == 1994 for p in pos()), "pareggio al TP spento: niente")
    await reset(be_on_tp1=True, **dict(Z, tp_pick=[2, 3]))
    await at(2000.0)
    await send(FULL)
    await tick(2003.1)
    check([p["sl"] for p in pos()] == [2000.0, 2000.0], "solo TP2 e TP3: al TP1 pareggio lo stesso", pos())

    # «prendete profitto» con entrate a prezzi diversi: via le peggiori, solo se sono in guadagno
    await reset(tp_pick=[1, 2], scale_in=True, scale_in_count=1, scale_in_sl_points=300)
    await at(2000.0)
    await send(FULL)
    for t in list(ea.orders):
        fill(t)
    await at(1998.0)                                   # 1997 in guadagno, 2000 in perdita
    sent = await send("Keep taking profits")
    check(not sent and len(pos()) == 4, "le entrate peggiori sono in perdita: non chiude niente", sent)
    await at(2001.0)
    await send("Keep taking profits")
    left = pos()
    check(len(left) == 2 and all(round(p["price_open"], 2) == 1997.0 for p in left), "in guadagno: chiuse quelle a 2000", left)
    sent = await send("Keep taking profits")
    check(not sent and len(pos()) == 2, "di nuovo, 0,01 allo stesso prezzo: restano", sent)

    # «Chiudi le entrate più alte: quando il prezzo torna lì»
    await reset(tp_pick=[1, 2], scale_in=True, scale_in_count=1, scale_in_sl_points=300, close_top_mode="back")
    await at(2000.0)
    await send(FULL)                                   # una entrata in più a 1997
    for t in list(ea.orders):
        fill(t)
    await at(1997.5)
    await eng._auto_manage()
    check(len(pos()) == 4, "prezzo ancora sotto: niente", pos())
    await at(2000.1)
    await eng._auto_manage()
    await refresh()
    left = pos()
    check(len(left) == 2 and all(round(p["price_open"], 2) == 1997.0 for p in left),
          "prezzo tornato alle entrate più alte: chiuse a circa zero, tenute quelle a 1997", left)

    # «… al TP1» con metà lotto
    await reset(tp_pick=[2], scale_in=True, scale_in_count=1, scale_in_sl_points=300, scale_in_lot_pct=50,
                close_top_mode="tp1", fixed_lot=0.04)
    await at(2000.0)
    await send(FULL)
    o = next(iter(ea.orders.values()))
    check(o["volume"] == 0.02 and round(o["price"], 2) == 1997.0 and o["tp"] == 2005, "metà lotto, TP2", o)
    for t in list(ea.orders):
        fill(t)
    await at(2001.0)
    await eng._auto_manage()
    check(len(pos()) == 2, "prima del TP1: niente", pos())
    await at(2003.1)
    await eng._auto_manage()
    await refresh()
    left = pos()
    check(len(left) == 1 and round(left[0]["price_open"], 2) == 1997.0, "al TP1: chiusa l'entrata più alta", left)

    # SELL: le peggiori sono le più BASSE
    await reset(tp_pick=[1], scale_in=True, scale_in_count=1, scale_in_sl_points=200, follow_close_worst=True)
    await at(2000.0)
    await send("Gold sell now 2000 - 2003\nSL: 2006\nTP: 1997\nTP: 1994")
    o = next(iter(ea.orders.values()))
    check(o["side"] == "SELL" and round(o["price"], 2) == 2004.0, "SELL: entrata in più sopra, 2 $ prima dello SL", o)
    for t in list(ea.orders):
        fill(t)
    await at(2003.9)
    await send("Close worst entries now")
    left = pos()
    check(len(left) == 1 and round(left[0]["price_open"], 2) == 2004.0, "SELL: chiusa la più bassa", left)

    task.cancel()


def main():
    parser_tests()
    asyncio.run(engine_tests())
    print(f"TUTTI I {len(PASSED)} TEST DEL CANALE DELL'ORO SUPERATI")


if __name__ == "__main__":
    main()
