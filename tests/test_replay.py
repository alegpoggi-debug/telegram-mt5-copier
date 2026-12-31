"""«Rivedi i messaggi di prima»: Claude rilegge i messaggi vecchi, niente viene eseguito. Senza rete, Claude finto.
python -m tests.test_replay
"""
import asyncio
import datetime as dt
import json
import os
import tempfile
import threading
import time
import types
from pathlib import Path

from app.claude_reader import ClaudeReader
from app.diary import PAST, Diary
from app.parser import parse_message
from app.replay import BEFORE, Tape, small_talk
from app.settings import DEFAULTS
from tests.test_offline import FakeEA, UI

PASSED = []
FULL = "Gold buy now 2000 - 1997\n\nSL: 1994\n\nTP: 2003\nTP: 2005\nTP: 2007"


def check(cond, name, detail=""):
    if not cond:
        raise AssertionError(f"FALLITO: {name} {detail}")
    PASSED.append(name)
    print("  ✓", name)


def tape_tests():
    s = dict(DEFAULTS, tp_pick=[1, 2], follow_breakeven=True, be_on_tp1=False, follow_partial=True, follow_add_entry=False)
    t = Tape(s)
    now = [1000.0]

    def say(text, **kw):
        now[0] += 60
        t.context(now[0], None)
        return t.apply(dict(parse_message(text, s, ["XAUUSD"]), **kw), text, now[0])
    check("non c'erano operazioni" in say("Set breakeven now"), "pareggio senza operazioni: niente")
    check("aspettato SL e TP" in say("Gold buy now") and t.waiting, "«buy now»: aspetta i livelli")
    out = say(FULL)
    check("BUY con SL 1994 e TP 2003, 2005" in out and len(t.trades) == 1 and not t.waiting, "segnale: apre i TP scelti", out)
    say("TakeProfit 1 checkkk 🤑")
    check(t.trades[0]["seen"] == 1 and "TP1 preso" in t.describe()[0], "TP1 preso, detto dal canale")
    out = say("Take some profits and set breakeven now")
    check("chiuso il 30%" in out and "pareggio" in out and t.trades[0]["sl"] == 2000, "due ordini insieme", out)
    check("meno di 10 minuti" in say("Take some profits now"), "ripetuto subito: niente")
    s["follow_partial"] = s["follow_breakeven"] = False
    out = say("Take some profits and set breakeven now")
    check(out.startswith("Niente") and "è spento" in out, "impostazioni spente: lo dice", out)
    check("SL spostato a 1999" in say("Move SL to 1999") and t.trades[0]["sl"] == 1999, "nuovo SL")
    check(say("Good morning") == "Niente" and say("Closing all now") == "Avrebbe chiuso tutto" and not t.trades, "chiude tutto")
    say(FULL)
    t.context(now[0] + 7 * 3600, None)
    check(not t.trades, "un segnale vecchio di ore non resta aperto per sempre")


class Ses:
    """Claude finto: risponde quello che dice `brain`."""
    seen: list = []
    brain = staticmethod(lambda msg: {"a": "none", "why": "commento"})

    def __init__(self, exe, model, system):
        self.system, self.asked, self.ok = system, 0, True

    def alive(self):
        return self.ok

    def close(self):
        self.ok = False

    def ask(self, prompt, timeout):
        self.asked += 1
        Ses.seen.append((prompt, self.system))
        return json.dumps(Ses.brain(prompt.split("<message>\n")[1].split("\n</message>")[0]))


class TG:
    def __init__(self, texts, step=60):
        t0 = time.time() - 86400
        self.msgs = [types.SimpleNamespace(id=i + 1, message=x, reply_to_msg_id=None,
                                           date=dt.datetime.fromtimestamp(t0 + i * step, dt.timezone.utc)) for i, x in enumerate(texts)]

    def is_connected(self):
        return True

    async def iter_messages(self, cid, limit=None):
        for m in list(reversed(self.msgs))[:limit]:
            yield m


def run_tests():
    from app.engine import Engine
    common = Path(tempfile.mkdtemp()) / "Common/Files"
    ea = FakeEA(common)
    ea.write_state()
    eng = Engine(UI())
    eng.settings.update({"mt5_dir": str(common), "dry_run": False, "allow_real": True, "follow_breakeven": True,
                         "follow_partial": True})
    eng.setup_bridge()
    eng.loop = asyncio.new_event_loop()
    threading.Thread(target=eng.loop.run_forever, daemon=True).start()
    rp = eng.replay
    check("collega Telegram" in rp.start(20) and not rp.running, "senza Telegram: lo dice")
    eng.channels, eng.tg_authorized = {-5: "Oro"}, True
    filler = [f"Keep holding {i}" for i in range(BEFORE + 10)]
    eng.tg = TG(filler + [FULL, None, "", "TP1 checkk take profitsss 🤑", "Set breakeven now", "Closing all now"])

    def brain(m):
        if m.startswith("Gold buy"):
            return {"a": "open", "side": "buy", "entry": 2000, "entry2": 1997, "sl": 1994, "tps": [2003, 2005, 2007]}
        return {"a": {"Set": "breakeven", "Clo": "close_all"}.get(m[:3], "none"), "why": "prova"}
    Ses.brain = staticmethod(brain)
    eng.claude.find = lambda: "/bin/true"

    def fake():
        c = ClaudeReader()
        c.make = Ses
        return c
    rp.make = fake

    def go(n, wait=20):
        why = rp.start(n)
        t0 = time.time()
        while rp.running and time.time() - t0 < wait:
            time.sleep(0.02)
        return why
    real = eng.diary.add(text="vero", kind="none", read="x")
    n_sig, j0 = len(eng.db.data["signals"]), len(eng.journal)
    go(6)
    past = eng.diary.of_day(PAST)
    check(not rp.error and rp.done == 6 and len(past) == 6, "rilegge gli ultimi 6 con testo", (rp.error, rp.done, len(past)))
    check([e["text"][:3] for e in past[:4]] == ["Clo", "Set", "TP1", "Gol"], "dal più recente, saltando quelli vuoti")
    check(past[3]["did"][0].startswith("Avrebbe aperto BUY") and "pareggio" in past[1]["did"][0] and
          past[0]["did"] == ["Avrebbe chiuso tutto"] and "in guadagno l'operazione al TP1" in past[2]["did"][0], "cosa avrebbe fatto", past)
    check("BUY da 2000" in past[2]["trades"][0], "operazione ricostruita")
    p = next(x for x, _s in Ses.seen if "\nClosing all now\n" in x)
    check("Set breakeven now" in p and "stop now 2000" in p and "OPEN TRADES" in p, "a Claude arriva il contesto di allora", p)
    check(not ea.received and not list((common / "TGBridge").glob("cmd_*")) and len(eng.db.data["signals"]) == n_sig and
          len(eng.journal) == j0 and not eng.waiting and not eng.done_msgs, "niente eseguito: nessun comando, nessun segnale")
    check([e["id"] for e in eng.diary.entries] == [real["id"]], "il diario vero non cambia")

    # insegnare da qui e rivedere: la regola arriva a Claude
    eng.diary.judge(past[2]["id"], False, "se festeggia non chiudere")
    Ses.seen.clear()
    go(6)
    check("se festeggia non chiudere" in Ses.seen[-1][1], "la regola nuova vale già nella rilettura dopo")
    ids = [e["id"] for e in eng.diary.past]
    check(len(set(ids)) == 6 and not set(ids) & {eng.diary.rules[0]["entry"], real["id"]}, "numeri mai riusati", ids)
    d2 = Diary(eng.diary.path)
    check(len(d2.past) == 6 and len(d2.rules) == 1 and len(d2.entries) == 1, "resta salvato")

    # Claude che non risponde: si ferma e lo dice, senza spacciare la lettura del programma per la sua
    def limit(_m):
        raise RuntimeError("usage limit reached")
    Ses.brain = staticmethod(limit)
    go(6)
    check("limiti del tuo piano" in rp.error and rp.done == 0 and not eng.claude.problem and not eng.claude.pause_until,
          "limiti finiti: si ferma; il Claude che copia non si tocca", rp.error)
    # «Ferma»
    Ses.brain = staticmethod(lambda m: time.sleep(0.05) or {"a": "none"})
    rp.start(20)
    check(rp.start(20).startswith("Sto già"), "una rilettura alla volta")
    while rp.done < 2:
        time.sleep(0.01)
    rp.stop()
    t0 = time.time()
    while rp.running and time.time() - t0 < 5:
        time.sleep(0.01)
    check(not rp.running and 2 <= rp.done < 20 and not rp.error, "«Ferma»: si ferma subito", rp.done)
    eng.tg = TG([])
    go(20)
    check("non ho trovato messaggi" in rp.error, "canale vuoto: lo dice", rp.error)

    # la cartella del canale e le regole accese: si vede cosa avrebbero fatto; i saluti non vanno a Claude
    from app import pack
    mo = Path(__file__).with_name("mo.txt").read_text(encoding="utf-8")
    eng.channels = {-5: "GTMoFx"}
    eng.settings.update({"tg_channels": [{"id": -5, "name": "GTMoFx"}]})
    pack.confirm(eng, asyncio.run_coroutine_threadsafe(pack.plan(eng, mo, -5, "GTMoFx"), eng.loop).result(10)["data"])
    zone = next(x["id"] for x in eng.rules.rows if x["on"] == "message")
    talk = [FULL, "Boooommm 🚀", "Placing my last entries at the bottom of the zone", "Good morning everyone", "Close half now", "Close half again",
            "TP1 hit ✅", "Im out of all trades"]
    eng.tg = TG(talk, step=700)
    Ses.brain = staticmethod(lambda m: brain(m) if m.startswith("Gold") else dict(
        {"Pla": {"a": "add_entry", "own": [zone]}, "Clo": {"a": "close_part", "percent": 50}, "TP1": {"a": "tp_hit"}, "Im ": {"a": "close_all"}}[m[:3]], why="prova"))
    Ses.seen.clear()
    go(500)
    past = {e["text"][:9]: e for e in eng.diary.of_day(PAST)}
    did = {k: " ".join(e["did"]) for k, e in past.items()}
    check(not rp.error and rp.done == 8 and rp.left == 0 and len(Ses.seen) == 6, "8 messaggi, 6 a Claude: i 2 commenti si saltano", (rp.error, rp.done, rp.left, len(Ses.seen)))
    check("TP 2003, 2005" in did["Gold buy "] and "TP 2003, 2005, 2007" not in did["Gold buy "], "la cartella: solo i primi 2 TP", did)
    check("Apro altre 3 da 0,01" in did["Placing m"], "la regola delle entrate in più", did)
    a, b = [" ".join(e["did"]) for e in reversed(eng.diary.of_day(PAST)) if e["text"].startswith("Close half")]
    check("Chiudo le 2 aperte a 2000" in a and "Chiudo quella al TP3" in b, "«close half» due volte: come nelle regole", (a, b))
    check("TP1" in did["TP1 hit ✅"] and did["Im out of"] == "Avrebbe chiuso tutto", "TP preso e fuori da tutto", did)
    only = [e["text"][:3] for e in eng.diary.of_day(PAST, True)]
    check("Boo" not in only and "Goo" not in only and "TP1" in only and len(only) == 6, "solo segnali, modifiche e azioni", only)
    # quello che conta non si salta mai
    for x in ("Take profitsss", "BE now", "I'm out", "Closed", "re-entry", "4412", "Let it run", "hold", "All out", "Buyyy", "milking the cow", "set sl 4405", "adding more"):
        check(not small_talk(x), f"a Claude ci va: {x}")
    check(small_talk("Boooom guys 🚀") and not small_talk("fondo della casa", ["fondo"]), "saluti saltati, ma mai le parole delle tue regole")
    sell = Tape(dict(DEFAULTS, direction_filter="sell", ignore_duplicates=False))
    check("copi solo i SELL" in sell.apply(parse_message(FULL, DEFAULTS, ["XAUUSD"]), FULL, 1000.0) and not sell.trades, "solo SELL: il BUY non si apre")
    bad = Tape(dict(DEFAULTS, hustle_min_rr=1.4, tp_pick=[1]), hustle=True).apply(parse_message(FULL, DEFAULTS, ["XAUUSD"]), FULL, 1000.0)
    check("pips" in bad and "1:1.4" in bad, "achustle: rapporto troppo basso", bad)


if __name__ == "__main__":
    tape_tests()
    run_tests()
    print(f"\nTUTTI I {len(PASSED)} TEST DELLA RILETTURA SUPERATI")
    os._exit(0)
