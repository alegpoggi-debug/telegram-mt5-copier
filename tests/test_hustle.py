"""achustle VIP (3.93): si copia anche lui, ma entra solo se il TP è abbastanza lontano rispetto allo SL. Mo non cambia.
python -m tests.test_hustle
"""
import asyncio
import collections
import os

from tests import test_fixes as F
from tests.test_fixes import PASSED, check, msg

from app import channels as C
from app import rules as R
from app.claude_reader import ClaudeReader
from app.parser import parse_message
from app.settings import DEFAULTS

VIP = -100777


def pure():
    check(DEFAULTS['hustle_min_rr'] == 0, 'di partenza è spento: lo mette il capo')
    check(R.value('hustle_min_rr', 1.4) == 1.4 and R.shown('hustle_min_rr', 1.4) == '1:1,4' and R.shown('hustle_min_rr', 0) == 'spento', 'si imposta a parole')
    for n in ("AC Hustle VIP", "achustle vip", "ACHUSTLE 🔥", "𝗔𝗖 𝗛𝘂𝘀𝘁𝗹𝗲 VIP", "Ac-Hustle_vip"):
        check(C.is_hustle(n) and C.who(n) == "achustle", f"riconosce {n}")
    for n in ("GTMoFx", "goldtradermo", "", None):
        check(not C.is_hustle(n) and C.who(n) == "Mo", f"non è achustle: {n}")
    check(C.ratio("buy", 4400, 4393, [4405, 4410]) == (70, 100), "conta il TP più lontano")
    check(C.ratio("sell", 4400, 4405, [4390]) == (50, 100), "sell")
    check(C.ratio("buy", None, None, [], 70, [50, 100]) == (70, 100), "tutto in pips")
    check(C.ratio("buy", 4400, 4393, []) is None and C.ratio("buy", 4400, None, [4410]) is None and C.ratio("buy", None, 4393, [4410]) is None, "manca qualcosa")
    check("achustle" in ClaudeReader.prompt("x", {"style": C.HUSTLE}) and "achustle" not in ClaudeReader.prompt("x", {}), "per Mo le istruzioni sono quelle di prima")


async def main():
    pure()
    L = await F.Lab().start()
    e = L.eng
    e.channels[VIP] = "AC Hustle VIP 🔥"
    e.recent_ids[VIP] = collections.deque(maxlen=50)

    async def fresh(price=2000.0, **kw):
        await L.reset(price, **dict(dict(hustle_min_rr=1.4), **kw))
        e._low.clear()

    async def vip(text, edit=None):
        if edit is None:
            L.mid += 1
        n = len(L.ui.logs)
        await e._handle(msg(edit or L.mid, text), VIP, edit is not None)
        await L.refresh()
        return " | ".join(t for _l, t in L.ui.logs[n:])

    sig = lambda sl, *tp: f"GOLD BUY NOW 2000\nSL {sl}\n" + "\n".join(f"TP {x}" for x in tp)      # noqa: E731
    for sl, tps, ok in ((1995, [2010], 1), (1993, [2010], 1), (1992, [2010], 0), (1990, [2010], 0), (1992, [2003, 2010, 2012], 1), (1995, [2007], 1), (1995, [2006.9], 0)):
        await fresh()
        t = await vip(sig(sl, *tps))
        check(bool(L.pos()) == bool(ok), f"SL {sl} TP {tps}: {'entra' if ok else 'non entra'}", t)
    await fresh()
    t = await vip(sig(1992, 2010))
    check("NON eseguito: SL 80 pips, TP 100 pips: rapporto 1:1,25, per achustle il minimo è 1:1,4" in t, "dice il perché", t)
    await fresh()
    await L.send(sig(1990, 2010))
    check(L.pos(), "Mo con 1:1 entra come sempre")
    await fresh()
    t = await vip("GOLD BUY NOW\nSL 80 pips\nTP 100 pips")
    check(not L.pos() and "1:1,25" in t, "in pips: no", t)
    await fresh()
    t = await vip("GOLD BUY NOW\nSL 70 pips\nTP 100 pips")
    check(L.pos(), "in pips: sì", t)
    await fresh()
    t = await vip("GOLD SELL NOW\nSL 2008\nTP 1990")
    check(not L.pos() and "SL 80 pips" in t, "senza entrata: il prezzo di adesso", t)
    await fresh()
    t = await vip("GOLD BUY 2001 - 1999\nSL 1993\nTP 2010")
    check(L.pos() or L.eng.my_orders(), "fascia: conta la metà", t)
    await fresh(tp_pick=[1])
    t = await vip(sig(1993, 2005, 2015))
    check(not L.pos() and "TP 50 pips" in t, "conta solo i TP che si copiano", t)
    await fresh(hustle_min_rr=0)
    await vip(sig(1990, 2010))
    check(L.pos(), "spento: entra")
    await fresh(hustle_min_rr=1.0)
    await vip(sig(1990, 2010))
    check(L.pos(), "minimo cambiato a 1:1")
    # SL e TP nel messaggio dopo
    await fresh()
    await vip("GOLD BUY NOW")
    t = await vip("SL 1992\nTP 2010")
    check(not L.pos() and "1:1,25" in t, "livelli dopo: no", t)
    await fresh()
    await vip("GOLD BUY NOW")
    t = await vip("SL 1994\nTP 2010")
    check(L.pos(), "livelli dopo: sì", t)
    await fresh()
    t = await vip("GOLD BUY NOW 2000\nSL 1994")
    check(not L.pos() and "senza Take Profit" in t, "senza TP aspetta", t)
    t = await vip("TP 2010")
    check(L.pos(), "arriva il TP: entra", t)
    # messaggio corretto dal canale
    await fresh()
    await vip(sig(1992, 2010))
    n = L.mid
    t = await vip(sig(1991, 2010), edit=n)
    check(not L.pos() and "ancora no" in t, "corretto ma ancora no", t)
    t = await vip(sig(1995, 2010), edit=n)
    check(L.pos(), "corretto e va bene: entra", t)
    n0 = len(L.pos())
    t = await vip(sig(1992, 2010), edit=n)
    check(len(L.pos()) == n0, "un trade già aperto non si chiude per il rapporto", t)
    # i messaggi di uno non toccano i trade dell'altro
    await fresh()
    await L.send(sig(1994, 2010))
    await vip(sig(1995, 2012))
    k = {e.db.key_for(p["ticket"], p["comment"]) for p in L.pos()}
    check(len(k) == 2, "due canali, due trade", L.pos())
    await vip("Close now")
    left = {e.db.get(e.db.key_for(p["ticket"], p["comment"]))["chat_id"] for p in L.pos()}
    check(left == {F.CID}, "«close now» di achustle chiude solo i suoi", left)
    check(e.diary.entries[-1]["chan"] == "achustle" and e.diary.entries[0]["chan"] in ("Mo", "achustle"), "nel diario c'è chi ha scritto")
    out = await asyncio.to_thread(e.test_message, sig(1992, 2010), e.settings.get(), (parse_message(sig(1992, 2010), e.settings.get(), ["XAUUSD.m"]), ""))
    check("Se l'avesse scritto achustle: non entrerei" in out, "«Prova un messaggio» lo dice", out)
    print(f"TUTTI OK ({len(PASSED)} controlli)", flush=True)
    os._exit(0)


if __name__ == "__main__":
    asyncio.run(main())
