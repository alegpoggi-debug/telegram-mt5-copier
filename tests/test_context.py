"""Contesto di Claude (3.80): cosa gli arriva, messaggi ripetuti apposta o per errore, correzioni.
python -m tests.test_context
"""
import asyncio
import datetime as dt
import os
import types

from tests import test_fixes as F
from tests.test_fixes import A, CID, check, PASSED

from app import claude_reader as CR
from app.parser import parse_message
from app.replay import Tape
from app.settings import DEFAULTS

C = "Gold buy now 2001 - 1997\n\nSL: 1993\n\nTP: 2004\nTP: 2006"


async def repeats(L):
    e, rep, seen = L.eng, [None], []

    def read(text, s, ctx, mine):
        seen.append(ctx)
        return (dict(mine, rep=rep[0]) if rep[0] else mine), "prova"
    real, e.claude.read = e.claude.read, read

    async def two(second, how, later=0, **kw):
        """A, poi (dopo «later» minuti) il secondo messaggio con quello che ne pensa Claude."""
        rep[0] = None
        await L.reset(claude_mode="on", tp_pick=[1, 2])
        e.settings.update(kw)
        await L.send(A)
        for k in list(e._seen):
            e._seen[k] -= later * 60
        rep[0] = how
        out = await L.send(second)
        return len(L.pos()), out
    n, out = await two(A, "mistake")
    check(n == 2 and "doppio ignorato" in out, "stesso segnale, sembra un errore: non apre", out)
    n, out = await two(A, "mistake", later=40)
    check(n == 2 and "per errore" in out, "… anche dopo 40 minuti, se il trade è ancora aperto", out)
    n, out = await two(A, "wanted")
    check(n == 4 and "apposta" in out, "«ne apro un altro»: apre anche il secondo", (n, out))
    n, _ = await two(A, None)
    check(n == 2, "Claude non dice niente: vale la protezione di sempre")
    n, _ = await two(A, None, later=40)
    check(n == 4, "… e dopo il tempo scelto è un segnale nuovo")
    n, _ = await two(A, "mistake", ignore_duplicates=False)
    check(n == 4, "protezione dai doppi spenta: apre sempre")
    n, _ = await two(C, None)
    check(n == 4, "segnale diverso: apre")
    n, _ = await two(A, "wanted", max_open_trades=3)
    check(n == 3, "apposta, ma mai oltre le posizioni scelte", n)
    # correzione: aggiorna il trade aperto
    n, out = await two(A.replace("2003", "2004").replace("1994", "1993"), "fix")
    check(n == 2 and [(p["sl"], p["tp"]) for p in L.pos()] == [(1993, 2004), (1993, 2005)], "segnale corretto: aggiorna SL e TP",
          (L.pos(), out))
    rep[0] = None
    await L.send(A.replace("2003", "2004").replace("1994", "1993"))
    check(len(L.pos()) == 2, "la correzione rimandata: è un doppione")
    n, _ = await two(C, "fix")
    check(n == 4, "«correzione» che non somiglia al trade aperto: è un segnale nuovo", n)
    n, _ = await two("Gold sell now 2000 - 2003\n\nSL: 2006\n\nTP: 1997\nTP: 1995", "fix")
    check(n == 4, "«correzione» nell'altra direzione: è un segnale nuovo", n)
    # istruzioni
    for how, want in (("mistake", [0.05, 0.05]), ("wanted", [0.03, 0.02])):
        rep[0] = None
        await L.reset(claude_mode="on", tp_pick=[1, 2], fixed_lot=0.1)
        await L.send(A)
        await L.send("Close half now")
        rep[0] = how
        await L.send("Close half now")
        check(sorted(L.lots()) == sorted(want), f"«close half» di nuovo ({how})", L.lots())

    # quello che arriva a Claude
    rep[0] = None
    await L.reset(claude_mode="on", tp_pick=[1, 2])
    e.journal.clear()
    await L.send(A)
    for i in range(24):
        await L.send(f"chiacchiera {i}")
    c = seen[-1]
    check(len(c["recent"]) == CR.RECENT and c["recent"][-1]["text"] == "chiacchiera 22", "ultimi 20 messaggi", len(c["recent"]))
    await L.send("Close all now")
    await L.send("ciao")
    c = seen[-1]
    check(c["trades"] == [] and c["over"][0]["entry"] == 2000 and c["recent"][-1]["what"] == "done", "il trade finito resta nel contesto", c)
    e.claude.read = real

    # messaggi di prima dell'avvio: letti da Telegram, mai eseguiti
    now = dt.datetime.now(dt.timezone.utc)

    class TG:
        async def iter_messages(self, cid, limit=None):
            for i, (mins, t) in enumerate(((1, "sto per aggiungere"), (6, "TP1 checkk"), (9, A), (2000, "vecchio"))):
                yield types.SimpleNamespace(id=90 - i, message=t, date=now - dt.timedelta(minutes=mins))
    await L.reset()
    e.journal.clear()
    e.tg = TG()
    n = len(L.ea.received)
    await e._load_past()
    ctx = e._claude_context(CID, types.SimpleNamespace(id=5000, reply_to_msg_id=None), False)
    check([x["text"] for x in ctx["recent"]] == [A, "TP1 checkk", "sto per aggiungere"], "dopo un riavvio Claude sa cosa si diceva", ctx["recent"])
    check(ctx["recent"][0]["what"] == "opened", "… e cosa aveva fatto il programma (dal diario)", ctx["recent"][0])
    check(len(L.ea.received) == n and not L.pos(), "… senza eseguire niente")

    class Bad:
        def iter_messages(self, *a, **k):
            raise OSError("rete")
    e.tg = Bad()
    await e._load_past()
    check(True, "Telegram non risponde: si va avanti lo stesso")
    e.tg = None


def prompt():
    s = dict(DEFAULTS, tp_pick=[1, 2], be_on_tp1=True, be_tp_n=2, follow_add_entry=True)
    q = CR.ClaudeReader.prompt("ciao", {"owner": CR.owner_choices(s), "gates": [{"side": "buy", "entry": 2000, "sl": 1994, "tps": [2003],
                                        "age": 1, "tp_seen": 0}], "over": [], "recent": [{"ago": 3, "text": "x" * 900, "kind": "signal",
                                                                                          "what": "opened"}]})
    check("targets copied: TP1, TP2; breakeven: on, by itself at TP2" in q and "adding entries: on" in q, "le tue scelte arrivano a Claude", q)
    check("NOT OPEN YET" in q and "signal, opened" in q and "x" * 400 in q and "x" * 401 not in q, "segnali in attesa e testi tagliati", q)
    check(CR.outcome(["  x", "APERTO BUY"]) == "opened" and CR.outcome(["RIFIUTATO ..."]).startswith("NOT done")
          and CR.outcome(None) == "nothing done", "esito in poche parole, senza numeri del conto")
    # la ripetizione vale solo se la risposta è una di quelle previste, e passa dai controlli di sempre
    c = CR.ClaudeReader()
    c.find = lambda: "claude"
    raw = ['{"a":"open","side":"buy","entry":2000,"entry2":1997,"sl":1994,"tps":[2003,2005],"rep":"wanted"}']

    class Ses:
        def __init__(self, *a):
            self.system, self.asked = a[2], 0

        def alive(self):
            return True

        def ask(self, q, t):
            return raw[0]

        def close(self):
            pass
    c.make = Ses
    mine = parse_message(A, s, ["XAUUSD"])
    r, _ = c.read(A, dict(s, claude_mode="on"), {}, mine)
    check(r["rep"] == "wanted" and "rep" not in mine, "«apposta» arriva al programma")
    raw[0] = raw[0].replace("wanted", "boh")
    r, _ = c.read(A, dict(s, claude_mode="on"), {}, mine)
    check(not r.get("rep"), "parola non prevista: ignorata")
    r, _ = c.read(A, dict(s, claude_mode="watch"), {}, mine)
    check(not r.get("rep"), "solo a guardare: decide il programma")
    # «Rivedi»
    t = Tape(dict(s, ignore_duplicates=True))
    t.apply(dict(mine), A, 0)
    check("per errore" in t.apply(dict(mine, rep="mistake"), A, 60) and len(t.trades) == 1, "Rivedi: doppione")
    t.apply(dict(mine, rep="fix", tps=[2004.0, 2005.0]), A, 90)
    check(len(t.trades) == 1 and t.trades[0]["tps"] == [2004.0, 2005.0], "Rivedi: correzione")
    t.apply(dict(mine, rep="wanted"), A, 120)
    check(len(t.trades) == 2, "Rivedi: apposta")


async def main():
    prompt()
    L = await F.Lab().start()
    await repeats(L)
    print(f"\n{len(PASSED)} prove superate")


if __name__ == "__main__":
    asyncio.run(main())
    os._exit(0)
