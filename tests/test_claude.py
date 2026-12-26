"""Claude legge i messaggi: risposta → istruzione, controlli, ripieghi, modalità. Con un Claude finto (un piccolo
programma che parla come Claude Code): nessuna richiesta vera.

Eseguire con:  python -m tests.test_claude
"""
import asyncio
import json
import os
import stat
import sys
import tempfile
import time
from pathlib import Path

from app import claude_reader as CR
from app.parser import parse_message
from app.settings import DEFAULTS
from tests import test_offline as off
from tests.test_offline import FakeEA, UI, msg

PASSED = []


def check(cond, name, detail=""):
    if not cond:
        raise AssertionError(f"FALLITO: {name} {detail}")
    PASSED.append(name)


S = dict(DEFAULTS)
FULL = "Gold buy now 2000 - 1997\n\nSL: 1994\n\nTP: 2003\nTP: 2005\nTP: 2007\nTP: open"


def mine(t):
    return parse_message(t, S, ["XAUUSD"])


def rd(text, **ans):
    return CR.to_reading(dict({"a": "none"}, **ans), text, mine(text))


def answers():
    # la stessa cosa del programma: si tiene la sua lettura (con la fascia di entrata)
    r, _w = rd(FULL, a="open", side="buy", entry=2000, entry2=1997, sl=1994, tps=[2003, 2005, 2007])
    check(r["kind"] == "signal" and r["entry2"] == 1997 and r["tps"] == [2003, 2005, 2007], "segnale uguale", r)
    t = "Alright team lets ride this one long from here, protection sits at 1994, first goal 2003 then 2005"
    r, _w = rd(t, a="open", side="buy", sl=1994, tps=[2005, 2003])
    check(r["kind"] == "signal" and r["side"] == "buy" and r["sl"] == 1994 and r["tps"] == [2003, 2005]
          and r["symbol"] == "XAUUSD", "segnale scritto in un modo mai visto: lo apre Claude", r)
    for name, ans in (("SL inventato", dict(sl=1990, tps=[2003])), ("TP inventato", dict(sl=1994, tps=[2011])),
                      ("SL dalla parte sbagliata", dict(sl=2005, tps=[2003])), ("senza SL", dict(tps=[2003]))):
        r, why = rd(t, a="open", side="buy", **ans)
        check(r is None and why, f"{name}: risposta scartata", (r, why))
    r, _w = rd("Gold buy now", a="wait", side="buy")
    check(r["kind"] == "signal" and r["sl"] is None, "«buy now»: aspetta i livelli")
    r, _w = rd("put your stop where we got in, 4560,30 is fine", a="move_sl", level=4560.3)
    check(r["kind"] == "move_sl" and r["new_sl"] == 4560.3, "nuovo SL con la virgola", r)
    t = "Adjust SL to 4099 for now ok"
    r, _w = rd(t, a="move_sl", level=4099)
    check(CR.same_reading(r, mine(t)), "stesso SL letto da tutti e due: d'accordo")
    r, _w = rd("Milk some profits & set breakeven now", a="close_part", be=True)
    check(CR.same_reading(r, mine("Milk some profits & set breakeven now")), "stesso parziale e pareggio: d'accordo", r)
    r, why = rd("move the stop a bit", a="move_sl", level=4550)
    check(r is None, "nuovo SL che nel messaggio non c'è: scartato", why)
    r, _w = rd("lock in half and protect the rest at entry", a="close_part", percent=50, be=True)
    check((r["kind"], r["percent"], r["also_breakeven"]) == ("partial", 50, True), "metà e pareggio", r)
    r, _w = rd("CLOSING ALL NOWWW", a="none", why="racconta")
    check(r["kind"] == "ignore" and r["guarded"] == "close" and "Claude" in r["info"], "Claude dice di no: non si esegue", r)
    r, _w = rd("we are done here folks", a="close_all")
    check(r["kind"] == "close", "«we are done here»: chiude")
    check(CR.parse_answer('ok ```{"a":"breakeven","side":null}```')["a"] == "breakeven", "risposta con testo attorno")
    for raw in ("", "boh", '{"a":"delete_files"}', "[1]", '{"a":'):
        check(CR.parse_answer(raw) is None, f"risposta non valida {raw!r}: scartata")
    p = CR.ClaudeReader.prompt("ciao", {"trades": [{"side": "buy", "symbol": "XAUUSD", "entry": 2000, "sl": 1994,
                                                   "tps": [2003], "positions": 2, "price": 2001}]})
    check("BUY XAUUSD, entry 2000" in p and "<message>\nciao" in p, "Claude vede le operazioni aperte", p)


FAKE = r'''#!%s
import json, os, sys, time
rules = json.load(open(os.environ["FAKE_RULES"]))
open(os.environ["FAKE_LOG"], "a").write(json.dumps({"argv": sys.argv[1:], "key": os.environ.get("ANTHROPIC_API_KEY"),
                                                    "cwd": os.listdir(".")}) + "\n")
if rules.get("_login"):
    sys.stderr.write("Not logged in. Please run /login\n"); sys.exit(1)
for line in sys.stdin:
    t = json.loads(line)["message"]["content"]
    open(os.environ["FAKE_LOG"], "a").write(json.dumps({"q": t}) + "\n")
    body = t.split("<message>")[1]
    ans, err = {"a": "none", "why": "commento"}, False
    for k, v in rules.items():
        if k in body:
            if v == "SLOW": time.sleep(30)
            elif v == "LIMIT": ans, err = "You've hit your session limit", True
            elif v == "DIE": sys.exit(1)
            else: ans = v
    print(json.dumps({"type": "system"}), flush=True)
    print(json.dumps({"type": "result", "is_error": err, "result": ans if isinstance(ans, str) else json.dumps(ans)}), flush=True)
''' % sys.executable


async def engine():
    from app import engine as engine_mod
    d = Path(tempfile.mkdtemp())
    exe = d / "claude"
    exe.write_text(FAKE)
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    os.environ.update(FAKE_RULES=str(d / "rules.json"), FAKE_LOG=str(d / "log.txt"), ANTHROPIC_API_KEY="sk-finta")

    def rules(**kw):
        (d / "rules.json").write_text(json.dumps(kw))
        eng.claude._drop()                       # riparte con le regole nuove
        eng.claude.pause_until = 0

    def log():
        return [json.loads(x) for x in (d / "log.txt").read_text().splitlines()] if (d / "log.txt").exists() else []
    common = off.TMP / "Common_claude/Files"
    ea = FakeEA(common)
    ea.write_state()
    ui = UI()
    eng = engine_mod.Engine(ui)
    eng.claude.find = lambda: str(exe)
    eng.loop = asyncio.get_running_loop()
    eng.lock = asyncio.Lock()
    base = {k: v for k, v in DEFAULTS.items() if not k.startswith("tg_")}
    base.update(be_on_tp1=False, follow_breakeven=True)       # un pareggio solo: quello del canale
    base.update({"mt5_dir": str(common), "dry_run": False, "ignore_duplicates": False, "days": list(range(7)),
                 "max_open_trades": 20, "max_trades_per_symbol": 20, "zone_wait": False, "tp_pick": [1, 2]})
    eng.settings.update(base)
    eng.setup_bridge()
    cid = -555
    eng.channels = {cid: "GTMoFx"}
    task = asyncio.create_task(ea.run())
    mid = [500]

    async def refresh():
        await asyncio.sleep(0.12)
        eng.state = eng.bridge.read_state()

    async def send(text, **kw):
        mid[0] += 1
        await eng._handle(msg(mid[0], text, **kw), cid, False)
        await refresh()

    def pos():
        return sorted(eng.my_positions(), key=lambda p: p["tp"])

    def said(t):
        return any(t in x for _l, x in ui.logs[-8:])
    await refresh()
    check(eng.settings["claude_mode"] == "on", "di base Claude legge sempre")

    # segnale: aspetta Claude e apre
    rules(**{"Gold buy now 2000": dict(a="open", side="buy", entry=2000, entry2=1997, sl=1994, tps=[2003, 2005, 2007], why="segnale completo")})
    await send(FULL)
    check(len(pos()) == 2 and [p["tp"] for p in pos()] == [2003, 2005], "segnale letto da Claude: aperto", pos())
    check(said("Claude: SEGNALE BUY"), "il registro dice che ha letto Claude", ui.logs[-6:])
    first = log()[0]
    check(first["key"] is None and first["cwd"] == ["errori.txt"] and first["argv"][first["argv"].index("--tools") + 1] == "",
          "nessuna chiave API, nessun file, nessuno strumento", first)
    # messaggio mai visto: lo capisce Claude, con le operazioni aperte davanti
    rules(**{"stop where we jumped in": dict(a="breakeven", why="SL all'entrata")})
    ea.price["XAUUSD.m"] = 2002.0
    await refresh()
    txt = "nothing can hurt us anymore if you park the stop where we jumped in"
    check(mine(txt)["kind"] in ("none", "ignore"), "il lettore da solo non lo capisce")
    await send(txt)
    check(all(p["sl"] == 2000 for p in pos()), "Claude sì: pareggio", pos())
    q = [x["q"] for x in log() if "q" in x][-1]
    check("BUY XAUUSD, entry 2000" in q and "open positions 2" in q, "a Claude arrivano le operazioni aperte", q)
    check(not any(w in q for w in ("123456", "10000", "Demo-Server")), "mai conto, saldo o server", q)
    check("EARLIER MESSAGES OF THE CHANNEL" in q and "0 min ago: \"Gold buy now 2000 - 1997" in q and "signal, done" in q
          and "targets touched so far: 0" in q and "minutes ago" in q, "a Claude arrivano i messaggi di prima e il momento", q)
    check("TG#" not in q and "ticket" not in q, "niente numeri interni", q)
    e = eng.diary.entries[-1]
    check(e["text"] == txt and "pareggio" in e["read"] and e["did"] and "BUY 0.01 da 2000" in e["trades"][0] and e["key"],
          "il diario ha messaggio, lettura, operazioni e cosa ha fatto", e)

    async def deals(_days):
        t = pos()[0]
        return [{"pos": t["ticket"], "entry": 0, "magic": int(eng.settings["magic"]), "comment": t.get("comment", ""),
                 "profit": -0.5}], 0
    eng.assistant._deals = deals
    res = await eng.diary_results()
    check("aperte" in res.get(str(e["key"]), ""), "il diario sa com'è il segnale", res)
    # una correzione dal diario arriva a Claude dal messaggio dopo
    eng.diary.judge(e["id"], False, "non mettere mai il pareggio prima del TP1")
    await send("Good evening")
    argv = [x["argv"] for x in log() if "argv" in x][-1]
    check("non mettere mai il pareggio prima del TP1" in argv[argv.index("--system-prompt") + 1], "Claude riceve la regola")
    eng.diary.judge(e["id"], True)
    # Claude non è d'accordo con il lettore: decide Claude
    rules(**{"CLOSED": dict(a="none", why="racconto di un iscritto")})
    await send("CLOSED ALL NOW")
    check(len(pos()) == 2 and said("il programma avrebbe letto"), "Claude dice niente: non chiude, e il registro lo dice")
    # solo a guardare: decide il programma, il registro dice cosa avrebbe fatto Claude
    eng.settings.update({"claude_mode": "watch"})
    await send("CLOSED ALL NOW")
    check(not pos() and said("NON è d'accordo"), "solo a guardare: decide il programma", ui.logs[-4:])
    eng.settings.update({"claude_mode": "on"})

    # non risponde in tempo: legge il programma, il segnale non si perde
    rules(**{"Gold buy now 2000": "SLOW"})
    eng.settings.update({"claude_timeout": 3})
    ea.price["XAUUSD.m"] = 2000.0
    await refresh()
    t0 = time.monotonic()
    await send(FULL)
    check(len(pos()) == 2 and time.monotonic() - t0 < 6 and said("non ha risposto in tempo"), "in ritardo: apre il programma")
    # si chiude da solo: idem, e al messaggio dopo è di nuovo acceso
    rules(**{"BREAKEVENNN": "DIE", "all done": dict(a="close_all")})
    ea.price["XAUUSD.m"] = 2002.0
    await refresh()
    await send("SET BREAKEVENNN NOW")
    check(all(p["sl"] == 2000 for p in pos()), "Claude si chiude: legge il programma")
    eng.settings.update({"claude_timeout": 15})
    await send("guys all done for today, flat")
    check(not pos() and not eng.claude.problem, "riavviato da solo: legge il messaggio dopo", eng.claude.problem)
    # limite del piano: avvisa una volta e si mette in pausa, il programma continua
    alerts = []

    async def fake_send(text, *a, **k):
        alerts.append(text)
    eng.notifier.send = fake_send
    rules(hello="LIMIT")
    await send("hello traders")
    await send("hello again")
    await asyncio.sleep(0.05)
    check("limiti" in eng.claude.problem and eng.claude.pause_until > time.time() and len(alerts) == 1,
          "limite del piano: pausa e un solo avviso", (eng.claude.problem, alerts))
    check(eng.claude.status(eng.settings.get())[0] == "warn", "stato giallo nella finestra")
    rules(_login=True)
    eng.claude.warm()
    check("non è collegato" in eng.claude.problem, "non collegato: dice cosa fare", eng.claude.problem)
    # spento: Claude non viene chiamato
    rules()
    eng.settings.update({"claude_mode": "off"})
    n = len(log())
    await send("Good morning")
    check(len(log()) == n and eng.claude.status(eng.settings.get())[0] == "off", "spento: nessuna richiesta")
    eng.settings.update({"claude_mode": "on"})
    # messaggi recuperati in ritardo: subito il programma
    await send("Good morning", ago=20 * 60)
    check(len(log()) == n, "messaggi vecchi: non passano da Claude")

    # prove dalla finestra e dal bot: con un Claude a parte
    rules(**{"set breakevennn": dict(a="breakeven"), "Gold buy now": dict(a="open", side="buy", sl=4413, tps=[4422, 4424])})
    out = await asyncio.to_thread(eng.test_message, "TP2 set breakevennn now", eng.settings.get())
    check(out.startswith("Gestione: SL a pareggio") and "Claude: " in out and eng.claude.session is None, "«Prova un messaggio»", out)
    ok, text = await asyncio.to_thread(eng.lab().probe)
    check(ok and "3 su 3" in text, "«Prova adesso»", text)
    eng._close_lab()

    # conversazione nuova ogni tanto, già pronta
    CR.RECYCLE, keep = 3, CR.RECYCLE
    rules()
    for i in range(3):
        await send(f"chatter {i}")
    for _ in range(40):
        if eng.claude.session is not None and eng.claude.session.asked == 1:
            break
        await asyncio.sleep(0.1)
    check(eng.claude.session.asked == 1 and eng.claude.session.alive(), "ogni tanto riparte da capo, già acceso")
    CR.RECYCLE = keep
    p = eng.claude.session.p
    eng.claude.close()
    check(p.poll() is not None, "chiudendo il programma si chiude anche Claude")
    task.cancel()


def main():
    answers()
    asyncio.run(engine())
    print(f"TUTTI I {len(PASSED)} TEST DI CLAUDE SUPERATI")
    os._exit(0)


if __name__ == "__main__":
    main()
