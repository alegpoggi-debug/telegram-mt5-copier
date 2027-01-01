"""Due Claude (4.09): Opus legge messaggi e regole, Sonnet parla; la riserva, la memoria in comune e «Prova un messaggio».

Eseguire con:  python -m tests.test_models
"""
import asyncio
import json
import os
import time
from types import SimpleNamespace as N

from tests import test_offline as off
from app import claude_reader as CR
from app.parser import parse_message
from app.settings import DEFAULTS
from tests.test_offline import UI

OK = []


def check(cond, name, detail=""):
    if not cond:
        raise AssertionError(f"FALLITO: {name} {detail}")
    OK.append(name)


class Ses:
    """Un Claude finto. broken = modelli che non si possono usare; seen = (modello, domanda)."""
    made, seen, broken, answer, real = [], [], {}, {"a": "none"}, {}

    def __init__(self, exe, model, system):
        self.model, self.system, self.asked, self.dead = model, system, 0, False
        self.real = Ses.real.get(model, "")
        Ses.made.append(model)

    def alive(self):
        return not self.dead

    def close(self):
        self.dead = True

    def ask(self, text, timeout):
        Ses.seen.append((self.model, text))
        if self.model in Ses.broken:
            raise Ses.broken[self.model]
        self.asked += 1
        return json.dumps(Ses.answer)


def fresh(**broken):
    Ses.made, Ses.seen, Ses.broken, Ses.answer, Ses.real = [], [], broken, {"a": "close_all", "why": "chiude"}, {}


def reader():
    s = dict(DEFAULTS, claude_mode="on")
    t = "we are done here folks"
    mine = parse_message(t, s, ["XAUUSD"])

    def new(**kw):
        logs, bad = [], []
        c = CR.ClaudeReader(lambda x, level="": logs.append(x), bad.append, **kw)
        c.find, c.make = (lambda: "claude"), Ses
        return c, logs, bad
    fresh()
    Ses.real = {"opus": "claude-opus-5-6"}
    c, logs, bad = new()
    r, note = c.read(t, s, {}, mine)
    check(r["kind"] == "close" and Ses.made == ["opus"], "i messaggi li legge Opus", Ses.made)
    check("Opus 5.6" in c.status(s)[1], "la pagina Claude dice chi legge", c.status(s))
    c.close()
    # Opus finito o non nel piano: lo stesso messaggio lo legge Sonnet
    fresh(opus=RuntimeError("You've hit your Opus limit"))
    c, logs, bad = new()
    r, note = c.read(t, s, {}, mine)
    check(r["kind"] == "close" and Ses.made == ["opus", "sonnet"] and "ha letto il programma" not in note, "limite di Opus: legge Sonnet, senza perdere il messaggio", (r, note))
    check(not bad and sum("Sonnet" in x for x in logs) == 1 and "non è disponibile" in c.status(s)[1], "lo dice una volta", (logs, c.status(s)))
    c.read(t, s, {}, mine)
    check(Ses.made == ["opus", "sonnet"], "il messaggio dopo va dritto a Sonnet", Ses.made)
    Ses.broken, c.spare_until = {}, time.time() - 1
    check(c.stale(), "passato il tempo si riprova con Opus")
    c.read(t, s, {}, mine)
    check(Ses.made[-1] == "opus", "Opus riprende", Ses.made)
    c.close()
    # finiti tutti e due: il programma, come prima
    fresh(opus=RuntimeError("usage limit reached"), sonnet=RuntimeError("usage limit reached"))
    c, logs, bad = new()
    r, note = c.read(t, s, {}, mine)
    check(r is mine and "ha letto il programma" in note and len(bad) == 1, "limiti finiti: legge il programma", note)
    c.close()
    for e, why in ((RuntimeError("Please run /login"), "non collegato"), (TimeoutError(), "lento")):
        fresh(opus=e)
        c, logs, bad = new()
        r, note = c.read(t, s, {}, mine)
        c.closed = True
        check(r is mine and "sonnet" not in Ses.made, f"{why}: Sonnet non servirebbe", Ses.made)
    fresh()
    Ses.real = {"opus": "claude-opus-5-1-20270101"}
    c, logs, bad = new()
    c.warm()
    check(sum("claude update" in x for x in logs) == 1, "Claude Code vecchio: dice come aggiornarlo", logs)
    c.close()
    check([CR.nice(x) for x in ("claude-opus-5-6", "claude-sonnet-5-6-20270101", "sonnet", "", "<synthetic>")] == ["Opus 5.6", "Sonnet 5.6", "Sonnet", "", ""], "nomi")


async def shared():
    eng = off.Engine(UI()) if hasattr(off, "Engine") else __import__("app.engine", fromlist=["Engine"]).Engine(UI())
    b = eng.buddy
    b.make, b._exe = Ses, ("claude", time.monotonic())
    eng.claude.find = eng.buddy.eng.claude.find = lambda: "claude"
    b.on = lambda s=None: True
    b.turns.append(("capo", "oggi vado piano"))
    b.turns.append(("tu", "Va bene capo"))
    fresh()
    Ses.answer = {"items": [], "remove": [], "say": "Quanti lotti?"}
    p = await eng.rules.plan("usa meno lotti")
    check(Ses.made == ["opus"] and "oggi vado piano" in Ses.seen[-1][1], "le regole le legge Opus, e sa cosa avevi detto a Sonnet", (Ses.made, p))
    check("uanti lotti?" in str(p.get("say")) and "usa meno lotti" in b.talk() and "uanti lotti?" in b.talk(), "e Sonnet sa cosa hai chiesto a Opus", b.talk())
    fresh(opus=RuntimeError("Opus is not available on your plan"))
    Ses.answer = {"items": [], "remove": [], "say": "Quanti lotti?"}
    p = await eng.rules.plan("usa meno lotti")
    check(Ses.made == ["opus", "sonnet"] and "uanti lotti?" in str(p.get("say")), "regole: se Opus non c'è ci pensa Sonnet", Ses.made)
    fresh()
    await asyncio.to_thread(b.ask, "ciao")
    check(Ses.made == ["sonnet"], "la chiacchierata resta di Sonnet", Ses.made)
    eng.state = {"account": {"login": "98765432", "name": "Tizio Caio", "server": "Broker-Live"}}
    b.turns.append(("capo", "il conto 98765432 su Broker-Live"))
    ctx = eng._claude_context(-100, N(id=5, reply_to_msg_id=None), False)
    text = CR.ClaudeReader.prompt("Close half", ctx)
    check("oggi vado piano" in text or "usa meno lotti" in text, "chi legge i canali sa di cosa parlate", text)
    check("98765432" not in text and "Broker-Live" not in text, "mai il conto o il server", text)
    eng.state = {}
    eng.journal.append({"t": time.time(), "channel": "GTMO VIP", "text": "milk it", "kind": "partial", "reading": "Gestione: chiusura parziale · Claude: 3.2 s · incassa una parte",
                        "results": ["OK chiuso"], "edited": False, "cid": -100, "msg_id": 4})
    f = b._facts()
    check("letto così: Gestione: chiusura parziale · Claude: incassa una parte" in f, "Sonnet sa come e perché l'altro ha letto un messaggio", f)

    # «Prova un messaggio»: un trade finto, così «chiudete metà» vuol dire qualcosa
    lab = CR.ClaudeReader()
    lab.find, lab.make = (lambda: "claude"), Ses
    eng._claude_lab = lab
    s = dict(eng.settings.get(), claude_mode="on", fixed_lot=0.02, follow_partial=True, follow_move_sl=True, follow_close=True)
    for t, ans, want in (("Close half now", dict(a="close_part", percent=50), "Cosa farebbe: Chiudo"),
                         ("CLOSE ALL NOW", dict(a="close_all"), "Cosa farebbe: Chiuso tutto"),
                         ("Move SL to 4099", dict(a="move_sl", level=4099), "Cosa farebbe: SL spostato a 4099"),
                         ("Good morning", dict(a="none"), "Cosa farebbe: Niente"),
                         ("SL 4405 TP 4422 TP 4430", dict(a="levels", sl=4405, tps=[4422, 4430]), "Cosa farebbe: Aperto BUY con SL 4405")):
        Ses.answer = ans
        out = await asyncio.to_thread(eng.test_message, t, s)
        ask = Ses.seen[-1][1]
        check(want in out and "Trade d'esempio (finto)" in out, f"prova: {t}", out)
        check("WAITING FOR SL" in ask if ans["a"] == "levels" else "OPEN TRADES OF THIS CHANNEL:\n- BUY" in ask, f"Claude vede il trade d'esempio: {t}", ask)
    for t, side in (("we hit TP1 on the sells, close half", "SELL"), ("TP1 hit, close half", "BUY")):
        Ses.answer = dict(a="close_part", percent=50)
        out = await asyncio.to_thread(eng.test_message, t, s)
        check(f"un {side} aperto" in out, f"il verso giusto: {t}", out)
    check("TP1 appena preso" in out, "TP1 preso", out)
    Ses.answer = dict(a="open", side="buy", entry=4419.4, entry2=4416, sl=4413, tps=[4422, 4424])
    out = await asyncio.to_thread(eng.test_message, "Gold buy now 4419.4 - 4416\nSL: 4413\nTP: 4422\nTP: 4424", s)
    check(out.startswith("SEGNALE BUY") and "esempio" not in out and "OPEN TRADES OF THIS CHANNEL:\nnone" in Ses.seen[-1][1], "un segnale si prova da solo", out)
    out = await asyncio.to_thread(eng.test_message, "Close half now", dict(s, claude_mode="off"))
    check("Cosa farebbe: Chiudo" in out, "anche con Claude spento", out)
    check(not eng.db.data["signals"], "la prova non lascia niente nel programma")
    eng._close_lab()


def main():
    reader()
    asyncio.run(shared())
    print(f"TUTTI OK ({len(OK)} controlli)")
    os._exit(0)


if __name__ == "__main__":
    main()
