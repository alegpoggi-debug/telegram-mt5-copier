"""«Claude gestisce il rischio» (sperimentale, 3.81): il piano lo fa Claude, il tetto lo fa rispettare il programma.
python -m tests.test_risk_ai
"""
import asyncio
import os

from tests import test_fixes as F
from tests.test_fixes import CID, PASSED, check

from app import claude_reader as CR
from app import risk as R
from app.settings import DEFAULTS

A = "Gold buy now 2000 - 1997\n\nSL: 1994\n\nTP: 2003\nTP: 2005\nTP: 2010"      # 6 dollari: 0,01 lotti = 6 (0,06% di 10000)


def plan(*legs, be="channel"):
    return {"legs": [{"tp": n, "lots": v} for n, v in legs], "be": be, "why": "prova"}


def pure():
    s = dict(DEFAULTS, claude_risk="on")
    check(DEFAULTS["claude_risk"] == "off" and R.mode(DEFAULTS) == "off", "di base è spenta")
    check(R.mode(s) == "on" and R.mode(dict(s, claude_mode="off")) == "off" and R.mode(dict(s, reverse=True)) == "off",
          "senza Claude o coi segnali al contrario non lavora")
    b = R.RiskBrain(None)
    for legs in ([(1, 5), (2, 3), (3, 1)], [(1, 1), (2, 1), (3, 1)], [(3, 40)], [(1, 2), (2, 9)]):
        for fit in range(1, 60):
            c = b.cut(legs, fit)
            check_ok = c and sum(x for _n, x in c) <= max(1, fit) and all(x >= 1 for _n, x in c)
            assert check_ok, (legs, fit, c)
    check(True, "i lotti ridotti stanno sempre nel tetto")
    for bad in (None, "x", [], {"legs": "x"}, {"legs": [{"tp": 9, "lots": 1}]}, {"legs": [{"tp": 1, "lots": -1}]},
                {"legs": [{"tp": 1, "lots": float("nan")}]}, {"legs": [{"tp": 1, "lots": float("inf")}]}, {"legs": [7]}):
        check(b._legs(bad, 3, s)[0] == [], f"piano rotto scartato: {bad}")
    check(b._legs(plan((1, 50)), 3, dict(s, max_lot_per_trade=0.1))[0] == [(1, 10)], "mai oltre il lotto massimo")
    check(b._legs(plan((1, 0.29)), 3, dict(s, max_lot_per_trade=5))[0] == [(1, 29)], "0,29 resta 0,29")


async def trades(L):
    e, ans, seen = L.eng, [{}], []

    async def value(sym):
        return 100.0
    e.assistant._value_per_price = value

    def read(text, s, ctx, mine):
        seen.append(ctx)
        return dict(mine, **ans[0]), "prova"
    real, e.claude.read = e.claude.read, read

    async def go(p, text=A, price=2000.0, **kw):
        top = kw.pop("max_open_trades", 20)
        await L.reset(price, **dict(dict(claude_mode="on", claude_risk="on", claude_risk_pct=1.0, max_lot_per_trade=5), **kw))
        e.settings.update({"max_open_trades": top})
        e.risk.unit.clear()
        ans[0] = {"plan": p} if p is not None else {}
        return await L.send(text)

    def risk():
        return sum((p["price_open"] - p["sl"]) * p["volume"] * 100 for p in L.pos())
    out = await go(plan((1, 0.05), (3, 0.03), be=2))
    check([(p["tp"], p["volume"]) for p in L.pos()] == [(2003, 0.05), (2010, 0.03)], "apre i TP e i lotti scelti da Claude", (L.pos(), out))
    check("piano di Claude" in out and "pareggio" not in out, "e lo scrive nell'Attività", out)
    e.settings.update({"be_on_tp1": True, "be_tp_n": 1, "follow_breakeven": False, "be_after_points": 100})
    for px in (2003.5, 2005.5):
        await L.tick(px)
        check(L.pos() and all(p["sl"] == 1994 for p in L.pos()), f"a {px:g} nessun pareggio da solo", L.pos())
    ans[0] = {}
    await L.send("Set breakeven now")
    check(L.pos() and all(p["sl"] >= 2000 for p in L.pos()), "… si mette quando lo scrive Mo", L.pos())
    await go(plan((1, 0.5), (2, 0.5), (3, 0.5)))
    check(L.pos() and risk() <= 100.01, "piano troppo grande: ridotto al tetto", (risk(), L.lots()))
    check(sum(L.lots()) >= 0.14, "… ma non più del necessario", L.lots())
    await go(plan((1, 0.5)), price=2004.0, skip_past_tp1=False, text=A.replace("2003", "2006"))
    check(L.pos() and risk() <= 100.01, "prezzo peggiore dell'entrata: il rischio si calcola da lì", (risk(), L.lots()))
    out = await go(plan((1, 0.01)), claude_risk_pct=0.05)
    check(not L.pos() and "NON eseguito" in out and "0,01 lotti" in out, "nemmeno 0,01 ci sta: non apre e dice perché", out)
    out = await go(None)
    check(0 < risk() <= 50.01 and "piano di programma" in out, "Claude non dà un piano: prudente, dentro metà del tetto", (risk(), out))
    out = await go(plan((1, 0.05), (2, 0.05), (3, 0.05)), max_open_trades=2)
    check(len(L.pos()) == 2, "mai oltre le posizioni scelte", L.lots())
    out = await go(plan((3, 0.05)), claude_risk="watch", fixed_lot=0.02, tp_pick=[1, 2])
    check([(p["tp"], p["volume"]) for p in L.pos()] == [(2003, 0.02), (2005, 0.02)] and "solo a guardare" in out,
          "solo a guardare: valgono le impostazioni", (L.pos(), out))
    out = await go(plan((3, 0.05)), claude_risk="off", fixed_lot=0.02, tp_pick=[1, 2])
    check(L.lots() == [0.02, 0.02] and "piano" not in out and seen[-1]["risk"] is None, "spenta: come prima", out)
    out = await go(plan((1, 0.01)), text="Gold buy now 2000\nTP: 2003", no_sl_mode="open")
    check(not L.pos(), "senza Stop Loss non apre", out)
    # pareggio: uno solo
    await go(plan((1, 0.02), (2, 0.02), be=1), be_on_tp1=True, follow_breakeven=False)
    await L.at(2002.0)
    ans[0] = {}
    await L.send("Set breakeven now")
    check(all(p["sl"] >= 2000 for p in L.pos()), "pareggio di Mo anche se Claude ne propone un altro", L.pos())
    await go(plan((1, 0.02), (2, 0.02)), tp_hit_action="breakeven")
    await L.at(2002.0)
    ans[0] = {}
    await L.send("TP1 hit ✅")
    check([p["sl"] for p in L.pos()] == [1994, 1994], "«TP1 preso» non è un ordine di pareggio", L.pos())
    # prendete profitto
    await go(plan((1, 0.1)))
    await L.at(2002.0)
    ans[0] = {"take": 60}
    await L.send("Take some profits now")
    check(L.lots() == [0.04], "«prendete profitto»: chiude quanto dice Claude", L.lots())
    await go(plan((1, 0.1)))
    await L.at(2002.0)
    ans[0] = {"take": 60}
    await L.send("Close half now")
    check(L.lots() == [0.05], "… ma se Mo dice quanto, vale Mo", L.lots())
    await go(plan((1, 0.1)), follow_partial=False)
    await L.at(2002.0)
    ans[0] = {"take": 60}
    await L.send("Take some profits now")
    check(L.lots() == [0.1], "… e se l'hai spento non chiude niente", L.lots())
    # entrate in più: solo nel rischio che resta
    await go(plan((1, 0.16)), follow_add_entry=True, zone_add_lot_pct=100)
    key = max(e._channel_signals(CID))
    before = sum(L.lots())
    await L.at(1997.0)
    ans[0] = {}
    await e._add_now(key, R.with_plan(e.settings_for(CID), e.db.get(key)))
    await L.refresh()
    check(risk() <= 100.01, "entrata in più: il trade resta nel tetto", (before, L.lots(), risk()))
    # il segnale corretto tiene i TP di Claude
    await go(plan((1, 0.02), (3, 0.02)))
    ans[0] = {}
    await L.send(A.replace("2010", "2012"), edit=L.mid)
    check([p["tp"] for p in L.pos()] == [2003, 2012], "messaggio modificato: ogni posizione tiene il suo TP", L.pos())
    # cosa vede Claude
    check("when the channel says it" in (seen[-1]["owner"] or ""), "sa quale pareggio vale per il trade aperto", seen[-1]["owner"])
    e.settings.update({"claude_risk_about": "sono prudente"})
    e.risk.last = [120.0, -80.5]
    L.ea.equity = 9876.54
    await L.refresh()
    row = e._claude_context(CID, F.msg(9, "x"), False)
    text = CR.ClaudeReader().prompt("ciao", row)
    check("RISK:" in text and "1% of the account" in text and "sono prudente" in text, "riceve tetto e descrizione", text)
    check(not any(x in text for x in ("9876", "10000", "10,000", "120", "80.5", "EUR", "Demo-Server", str(L.ea.login))),
          "mai saldo, valuta, soldi, server o numero di conto", text)
    e.claude.read = real
    # i dati che mancano
    async def none(sym):
        return None
    e.assistant._value_per_price = none
    e.claude.read = read
    out = await go(plan((1, 0.02)))
    check(not L.pos() and "non so quanto vale" in out, "se non sa calcolare il rischio non apre", out)
    e.claude.read = real


async def main():
    pure()
    L = await F.Lab().start()
    try:
        await trades(L)
    finally:
        L.task.cancel()
    print(f"\nTutti i test del rischio superati ({len(PASSED)}).")


if __name__ == "__main__":
    asyncio.run(main())
    os._exit(0)
