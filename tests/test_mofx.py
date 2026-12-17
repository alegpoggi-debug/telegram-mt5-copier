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
    ("Close worst entries now at TP1 and reduce risk", "ignore"),
    ("Close your top entries and only hold bottom entries now 💰💪🏽", "ignore"),
    ("Close worst entris now", "ignore"),
    ("I‘ll close worst entries now and set breakeven on my bottom entries for zero risk!! 🤑🤑🙏🏽", "breakeven"),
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
    # «Milk some profits now»: chiusura parziale come «take some profits»
    await reset(tp_pick=[1, 2], partial_percent=50)
    await at(2000.0)
    await send(FULL)
    await at(2002.0)
    v0 = sum(x["volume"] for x in pos())
    await send("Milk some profits now")
    check(len(pos()) == 2 and sum(x["volume"] for x in pos()) < v0, "«Milk some profits now»: parziale", pos())
    # nessuna impostazione nuova
    check("instant_entry" not in DEFAULTS, "niente «entra subito»")

    task.cancel()


def main():
    parser_tests()
    asyncio.run(engine_tests())
    print(f"TUTTI I {len(PASSED)} TEST DEL CANALE DELL'ORO SUPERATI")


if __name__ == "__main__":
    main()
