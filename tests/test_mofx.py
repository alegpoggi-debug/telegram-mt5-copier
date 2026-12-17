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
    ("Close worst entries now at TP1 and reduce risk", "partial+worst"),
    ("Close your top entries and only hold bottom entries now 💰💪🏽", "partial+worst"),
    ("Close worst entris now", "partial+worst"),
    ("I‘ll close worst entries now and set breakeven on my bottom entries for zero risk!! 🤑🤑🙏🏽", "partial+worst+be"),
    # istruzioni al TP
    ("At TP1 we close worst entries ok", "partial+worst@tp1"),
    ("Once TP1 hit, set Breakeven immediately ok", "breakeven@tp1"),
    ("Once we hit TP2 you can set breakeven ok🙏🏽🤑", "breakeven@tp2"),
    ("At TP3 I‘ll close half profits again 🤑🤑🚀", "partial@tp3"),
    ("At TP2 I‘ll be closing more ok", "partial@tp2"),
    ("I‘ll close my worst entries at Tp1 ok", "partial+worst@tp1"),
    ("SET BREAKEVEN FOR ZERO RISK AS SOON AS WE HIT TP2 !!!", "breakeven@tp2"),
    # chiudere a un prezzo
    ("Guys I will not adjust any SL here, if it hits 4972, I'll close everything.", "close_at"),
    ("If it hits 3782 I‘ll cut loss and close ok", "close_at"),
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
    check(r["kind"] == "close_at" and r["new_sl"] == 4972, "chiudere tutto a 4972", r)
    check(rd("Close my top 2 entries now")["worst_n"] == 2, "le 2 entrate peggiori")


async def engine_tests():
    from app import engine as engine_mod
    common = off.TMP / "Common_mofx/Files"
    ea = FakeEA(common)
    ea.quotes = True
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
        await eng._handle(msg(mid[0], text, reply), cid, False)
        await refresh()
        return mid[0]

    async def reset(**kw):
        ea.positions.clear()
        ea.orders.clear()
        base = {k: v for k, v in DEFAULTS.items() if not k.startswith("tg_")}
        base.update({"mt5_dir": str(common), "dry_run": False, "ignore_duplicates": False, "days": list(range(7)),
                     "max_open_trades": 20, "max_trades_per_symbol": 20, "zone_wait": False})
        base.update(kw)
        eng._seen.clear()
        eng.instant.clear()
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

    # ------------------------------------------------- A. «Gold buy now» → entra subito, poi SL e TP del canale
    await reset(tp_pick=[1, 2])
    await at(2000.0)
    await send(FULL)                                      # un segnale completo prima: distanza tipica 6 $, 3 TP
    check(len(pos()) == 2, "segnale completo: 2 posizioni (TP1 e TP2)", pos())
    ea.positions.clear()
    await refresh()
    await at(2001.0)
    await send("Gold buy now")
    p = pos()
    check(len(p) == 2, "«Gold buy now»: entrato subito con 2 posizioni (i TP scelti)", p)
    check(all(abs(x["sl"] - 1995.0) < 1e-6 and not x["tp"] for x in p), "SL provvisorio a 6 $ (tipico), senza TP", p)
    await send("Gold buy now")
    check(len(pos()) == 2, "«Gold buy now» ripetuto: nessuna posizione in più")
    await send(FULL)
    p = pos()
    check(len(p) == 2, "segnale completo dopo il «now»: nessuna posizione in più", p)
    check([x["tp"] for x in p] == [2003, 2005] and all(x["sl"] == 1994 for x in p),
          "SL e TP del canale sulle posizioni già aperte", p)
    sig = eng.db.get(eng.db.key_for(p[0]["ticket"], p[0]["comment"]))
    check(sig["entry"] == 2000 and sig["sl"] == 1994 and sig["tps"][:2] == [2003, 2005] and not sig.get("instant"),
          "il segnale ricorda entrata, SL e TP del canale (per il pareggio)", sig)

    # SL e TP in un messaggio a parte, senza direzione
    await reset(tp_pick=[1, 2])
    await at(2001.0)
    await send("Gold buy now")
    await send("SL: 1994\nTP: 2003\nTP: 2005\nTP: 2007")
    p = pos()
    check(len(p) == 2 and [x["tp"] for x in p] == [2003, 2005] and all(x["sl"] == 1994 for x in p),
          "livelli in un messaggio a parte: completano le posizioni", p)

    # prezzo già oltre lo SL del canale quando arriva il segnale completo: chiude
    await reset(tp_pick=[1])
    await at(2001.0)
    await send("Gold buy now")
    check(len(pos()) == 1, "entrato al now (1 TP scelto)")
    await at(1995.5)
    await send("Gold buy now 2000 - 1997\nSL: 1996\nTP: 2003\nTP: 2005")
    check(not pos(), "prezzo già sotto lo SL del canale: posizione chiusa", pos())

    # nessun segnale completo entro 3 minuti: avviso, le posizioni restano protette
    await reset(tp_pick=[1, 2])
    await at(2001.0)
    await send("Gold buy now")
    eng.instant[cid]["t"] -= 10_000
    await eng._auto_manage()
    check(cid not in eng.instant and any("non ha mandato SL e TP" in t for _l, t in ui.logs[-5:]),
          "senza segnale completo: avviso nel registro")
    check(all(x["sl"] for x in pos()), "restano con lo SL provvisorio")

    # spento: come prima, aspetta il segnale completo
    await reset(tp_pick=[1, 2], instant_entry=False)
    await at(2001.0)
    await send("Gold buy now")
    check(not pos() and cid in eng.waiting, "«entra subito» spento: aspetta SL e TP, non apre")
    await send("SL: 1994\nTP: 2003\nTP: 2005")
    check(len(pos()) == 2, "poi apre col segnale completo", pos())

    # ------------------------------------------------- B. «Close worst entries»
    await reset(tp_pick=[])
    await at(2000.0)
    await send("Gold buy now 2000 - 1997\nSL: 1990\nTP: 2003\nTP: 2005\nTP: 2007\nTP: 2009")
    p = pos()
    check(len(p) == 4, "4 posizioni", p)
    # entrate diverse (il canale entra a scaglioni): la peggiore di un BUY è la più alta
    ea.positions[p[3]["ticket"]]["price"] = 2002.0
    ea.positions[p[2]["ticket"]]["price"] = 2001.0
    await refresh()
    await at(2001.5)
    await send("Close worst entries now")
    left = pos()
    check(len(left) == 2 and [x["tp"] for x in left] == [2003, 2005], "chiuse le 2 entrate peggiori (le più alte)", left)
    await send("Close worst entries now")
    check(len(pos()) == 1, "di nuovo: ne resta una", pos())
    vol = pos()[0]["volume"]
    await send("Close worst entries now")
    check(len(pos()) == 1 and pos()[0]["volume"] < vol, "una sola posizione: ne chiude una parte", pos())

    # ------------------------------------------------- C. «Breakeven hit, out of all trades»
    await reset(tp_pick=[1, 2])
    await at(2000.0)
    await send(FULL)
    await send("Breakeven hit")
    check(len(pos()) == 2, "«Breakeven hit»: solo un'informazione, non chiude")
    await send("Breakeven hit, out of all trades for now!")
    check(not pos(), "«…out of all trades»: chiude tutto", pos())

    # ------------------------------------------------- D. istruzioni al TP e «se tocca X chiudo tutto»
    await reset(tp_pick=[2, 3])
    await at(2000.0)
    await send(FULL)
    check([x["tp"] for x in pos()] == [2005, 2007], "TP2 e TP3", pos())
    await send("Once we hit TP2 you can set breakeven ok")
    check(all(x["sl"] == 1994 for x in pos()), "regola ricordata, niente subito")
    await at(2004.0)
    await eng._auto_manage()
    check(all(x["sl"] == 1994 for x in pos()), "prezzo non ancora al TP2: niente")
    await at(2005.2)
    await eng._auto_manage()
    await refresh()
    check(all(abs(x["sl"] - 2000) < 1e-6 for x in pos()), "prezzo al TP2: SL a pareggio (entrata del canale)", pos())
    sig = eng.db.get(eng.db.key_for(pos()[0]["ticket"], pos()[0]["comment"]))
    check(not sig.get("rules"), "regola eseguita una volta sola")

    # «At TP1 close worst entries» con le posizioni TP1 e TP2: la posizione del TP1 fa già la presa di profitto
    await reset(tp_pick=[1, 2])
    await at(2000.0)
    await send(FULL)
    await send("At TP1 we close worst entries ok")
    ea.positions.pop(pos()[0]["ticket"])                 # la posizione del TP1 si chiude da sola al TP1
    await at(2003.1)
    await eng._auto_manage()
    await refresh()
    check(len(pos()) == 1 and pos()[0]["tp"] == 2005, "al TP1: non chiude anche la posizione del TP2", pos())

    # stessa istruzione copiando solo il TP3: al TP1 chiude metà
    await reset(tp_pick=[3])
    await at(2000.0)
    await send(FULL)
    v0 = pos()[0]["volume"]
    await send("At TP1 we close worst entries ok")
    await at(2003.1)
    await eng._auto_manage()
    await refresh()
    check(len(pos()) == 1 and pos()[0]["volume"] < v0, "solo TP3: al TP1 chiude una parte", pos())

    # prezzo già al TP quando arriva il messaggio: subito
    await reset(tp_pick=[2])
    await at(2000.0)
    await send(FULL)
    await at(2003.5)
    await send("Once TP1 hit, set Breakeven immediately ok")
    check(abs(pos()[0]["sl"] - 2000) < 1e-6, "prezzo già oltre il TP1: pareggio subito", pos())

    # «if it hits X I'll close everything»
    await reset(tp_pick=[1, 2])
    await at(2000.0)
    await send(FULL)
    await send("Guys I will not adjust any SL here, if it hits 1996, I'll close everything.")
    check(all(x["sl"] == 1996 for x in pos()), "chiusura sotto il prezzo: diventa lo SL", pos())
    await send("If it hits 2004 I'll close everything")
    check([x["tp"] for x in pos()] == [2003, 2004], "sopra il prezzo: TP (solo dove il TP è più lontano)", pos())
    await send("If it hits 1990 I'll cut loss and close ok")
    check(all(x["sl"] == 1996 for x in pos()), "SL già più stretto: non lo allarga", pos())

    # ------------------------------------------------- E. solo quando ha senso
    # «Set breakeven» col prezzo appena sopra l'entrata: lo SL verrebbe preso subito dal normale movimento → no
    await reset(tp_pick=[1, 2])
    await at(2000.0)
    await send(FULL)                                     # entrata 2000, SL 1994: rischio 6 $, serve almeno 0,6 $
    await at(2000.3)
    await send("Set breakeven")
    check(all(x["sl"] == 1994 for x in pos()), "pareggio col prezzo a +0,3 $: non messo", pos())
    check(any("pareggio del canale NON messo" in t for _l, t in ui.logs[-4:]), "il registro dice perché")
    # prima del TP1 ma con il prezzo andato in guadagno: sì
    await at(2002.0)
    await send("Set breakeven")
    check(all(abs(x["sl"] - 2000) < 1e-6 for x in pos()), "pareggio prima del TP1, prezzo a +2 $: messo", pos())
    # già a pareggio (per esempio dopo il TP1): non lo rifà
    n0 = len(ea.received)
    await send("Set breakeven now")
    check(not [c for c in ea.received[n0:] if c["action"] == "MODIFY"], "già a pareggio: nessuna modifica")

    # «Take some profits» solo dalle posizioni in guadagno
    await reset(tp_pick=[1, 2])
    await at(2000.0)
    await send(FULL)
    p = pos()
    ea.positions[p[0]["ticket"]]["price"] = 2003.0          # questa entrata è peggiore del prezzo attuale
    await refresh()
    await at(2001.0)
    v = {x["ticket"]: x["volume"] for x in pos()}
    await send("Take some profitssss")
    after = {x["ticket"]: x["volume"] for x in pos()}
    check(after[p[0]["ticket"]] == v[p[0]["ticket"]] and after[p[1]["ticket"]] < v[p[1]["ticket"]],
          "«take some profits»: chiude una parte solo di quella in guadagno", after)
    # «close half» (non parla di profitti): vale per tutte
    await send("Close half")
    after2 = {x["ticket"]: x["volume"] for x in pos()}
    check(after2[p[0]["ticket"]] < after[p[0]["ticket"]], "«close half»: anche quella in perdita", after2)

    # di base «entra subito» è acceso
    check(DEFAULTS["instant_entry"] is True, "«BUY NOW senza livelli: entra subito» acceso di base")

    task.cancel()


def main():
    parser_tests()
    asyncio.run(engine_tests())
    print(f"TUTTI I {len(PASSED)} TEST DEL CANALE DELL'ORO SUPERATI")


if __name__ == "__main__":
    main()
