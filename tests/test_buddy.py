"""L'assistente (3.83): Claude racconta e risponde sul bot, gli ordini del capo partono solo dopo un «sì».
python -m tests.test_buddy
"""
import asyncio
import datetime as dt
import json
import os
import time

from tests import test_fixes as F
from tests.test_fixes import CID, PASSED, check

from app import buddy as B

A = "Gold buy now 2000 - 1997\n\nSL: 1994\n\nTP: 2003\nTP: 2010"
TOKEN, ME = "123456789:ABCdefGhIJKlmNoPQRstuVWXyz_0123456", 77


def candles(ea, price, drift=0.0, seed=7):
    """Dà al ponte finto le candele dell'oro: un cammino a caso che finisce al prezzo di adesso."""
    import random
    real, asked = ea.handle, []
    now = int(time.time()) + 7200

    def bars(secs, n, size):
        r = random.Random(seed + secs)
        c = [0.0]
        for _ in range(n):
            c.append(c[-1] + r.gauss(drift * size, size))
        c = [x - c[-1] + price for x in c]
        t0 = now // secs * secs
        out = []
        for i in range(n):
            o, k = c[i], c[i + 1]
            out.append((t0 - (n - 1 - i) * secs, o, max(o, k) + abs(r.gauss(0, size / 2)), min(o, k) - abs(r.gauss(0, size / 2)), k))
        return out
    data = {"D1": bars(86400, 16, 30), "H1": bars(3600, 130, 6), "M5": bars(300, 340, 1.6), "M1": bars(60, 400, 0.7),
            "M15": bars(900, 300, 3), "H4": bars(14400, 200, 12)}

    def handle(kv):
        if kv["action"] != "RATES":
            return real(kv)
        asked.append(kv["tf"])
        f = f"data_{len(asked)}.txt"
        (ea.dir / f).write_text("\r\n".join("|".join(f"{x:.2f}" if i else str(x) for i, x in enumerate(b)) + "|20" for b in data[kv["tf"]]))
        return {"ok": 1, "msg": f, "price": now}
    ea.handle = handle
    return data, asked


class Fake:
    """Un Claude finto: risponde quello che gli si dice e ricorda cosa ha visto."""
    say, seen, broken = {"say": "Tutto a posto capo"}, [], False

    def __init__(self, exe, model, system):
        self.asked = 0

    def alive(self):
        return True

    def ask(self, text, timeout):
        Fake.seen.append(text)
        self.asked += 1
        if Fake.broken:
            raise RuntimeError("usage limit reached")
        return Fake.say if isinstance(Fake.say, str) else json.dumps(Fake.say)

    def close(self):
        pass


def pure():
    f = B.fill
    check(f("oggi {OGGI}", {"OGGI": "+1,00 €"}) == "oggi +1,00 €" and f("oggi +{OGGI} euro.", {"OGGI": "+1,00 €"}) == "oggi +1,00 €.",
          "i soldi entrano una volta sola, senza doppi segni")
    check(f("{BOH}", {}) is None and f("{oggi", {"OGGI": "1"}) is None, "segnaposto inventato: testo scartato")
    check(not B.strange("Tre posizioni, SL a 1.994,5", "SL 1994.5") and B.strange("SL a 1995", "SL 1994"), "numeri inventati: scartati")
    check(B.strange("aperto un sell", "BUY oro") == "sell", "direzione sbagliata: scartata")
    check(B.strange("1 lotto sono 100 once", "", False) is None and B.strange("hai 250 € oggi", "", False), "nelle spiegazioni i numeri vanno, i soldi no")


def chart():
    from app import gold as G
    utc = dt.timezone.utc
    check(G.closed(dt.datetime(2026, 12, 26, 12, tzinfo=utc)) and G.closed(dt.datetime(2026, 12, 25, 23, tzinfo=utc))
          and not G.closed(dt.datetime(2026, 12, 28, 12, tzinfo=utc)) and "pausa" in G.closed(dt.datetime(2026, 12, 28, 22, 30, tzinfo=utc)),
          "sa quando il mercato è chiuso")
    up = [2000 + i for i in range(80)]
    check(G.trend(up, 2) == "in salita" and G.trend(up[::-1], 2) == "in discesa" and G.trend([2000.0] * 80, 2) == "laterale"
          and "ritracciando" in G.trend(up + [2060], 2), "andamento")
    check(G.rsi(up) == 100 and G.rsi(up[::-1]) == 0 and 40 < G.rsi([2000 + i % 2 for i in range(60)]) < 60, "RSI")
    check(G.usual_offset(dt.datetime(2026, 12, 28, tzinfo=utc)) == 7200 and G.usual_offset(dt.datetime(2026, 7, 1, tzinfo=utc)) == 10800,
          "ora del broker d'inverno e d'estate")
    wave = [(i, 0, 2010 - abs(i % 10 - 5), 1990 + abs((i + 5) % 10 - 5), 0) for i in range(60)]
    hi, lo = G.levels(wave, 2000, 4)
    check(hi[0][0] == 2010 and hi[0][1] >= 4 and lo[0][0] == 1990, "zone dove il prezzo si è girato", (hi, lo))


async def wait(cond, t=6.0):
    end = time.time() + t
    while time.time() < end and not cond():
        await asyncio.sleep(0.05)
    return cond()


async def bot(L):
    e, sent = L.eng, []
    b, a = e.buddy, e.assistant

    def post(token, method, data, timeout=15):
        if method in ("sendMessage", "editMessageText"):
            sent.append(dict(data))
        return {"ok": True, "result": {}}
    e.notifier.post = post
    b.make, b.quiet = Fake, 0.3
    e.claude.find = lambda: "/finto/claude"
    e.claude.pause_until = time.time() + 1e6              # i messaggi del canale li legge il programma

    async def fresh(price=2000.0, **kw):
        await L.reset(price, **dict(dict(notify_enabled=True, notify_bot_token=TOKEN, notify_chat_id=str(ME), claude_mode="on",
                                         be_on_tp1=False, follow_breakeven=True), **kw))
        await asyncio.sleep(0.4)
        sent.clear(), Fake.seen.clear(), b.events.clear(), b.turns.clear(), a.pending.clear()
        b.orders.rows, b.orders.last_skip = [], (None, 0.0)
        b._exe, b.pause_until, Fake.broken, Fake.say = (None, -1e9), 0.0, False, {"say": "Tutto a posto capo"}
        e.notifier._prev = {}
        await e.notifier.check_closed()

    async def user(text, say=None):
        if say is not None:
            Fake.say = say
        n = len(sent)
        await a.handle({"message": {"chat": {"id": ME}, "text": text, "date": int(time.time())}}, e.settings.get())
        return " | ".join(x["text"] for x in sent[n:])

    # --- aggiornamenti
    await fresh()
    Fake.say = {"say": "Ho seguito Mo e ho aperto il buy, stop a 1994."}
    await L.send(A)
    check(await wait(lambda: sent), "apertura: scrive")
    await asyncio.sleep(0.6)
    t = sent[0]["text"]
    check(len(sent) == 1 and t.startswith("Capo, ho seguito Mo") and "Aperta BUY" in t and "1.994,00" in t, "parole di Claude e numeri del programma", sent)
    check("reply_markup" in sent[0] and "2.003,00" in Fake.seen[-1] and "Mo" in Fake.seen[-1], "coi pulsanti di sempre", sent[0])
    await L.at(2001.5)
    sent.clear()
    Fake.say = {"say": "Pareggio messo come ha chiesto Mo, capo."}
    await L.send("Set breakeven now")
    check(await wait(lambda: sent) and "come ha chiesto Mo" in sent[0]["text"], "pareggio di Mo: lo racconta", sent)
    check("#" not in Fake.seen[-1], "senza numeri delle posizioni", Fake.seen[-1])
    sent.clear()
    n = len(Fake.seen)
    await L.send("Good morning traders, great day ahead!")
    await asyncio.sleep(0.8)
    check(not sent and len(Fake.seen) == n, "un commento non fa scrivere niente", sent)
    # due chiusure insieme → un messaggio solo, coi soldi del programma
    Fake.say = {"say": "Chiuso tutto capo: {R1} e {R2}, oggi {OGGI}."}
    await e.notifier.check_closed()
    L.ea.positions.clear()
    await L.refresh()
    await e.notifier.check_closed()
    check(await wait(lambda: sent), "chiusura: scrive")
    await asyncio.sleep(0.6)
    t = sent[0]["text"]
    check(len(sent) == 1 and "Chiuse 2 posizioni" in t and t.count("Chius") <= 2 and "{" not in t and "€" in t and "Oggi:" in t, "due chiusure, un messaggio", sent)
    seen = Fake.seen[-1]
    check("€" not in seen and "10000" not in seen and str(L.ea.login) not in seen and "Demo-Server" not in seen, "a Claude niente soldi né conto", seen)
    # Claude sbaglia o non c'è → notifica di sempre
    for how in ({"say": "Aperto a 2055 capo"}, {"say": "capo {SALDO}"}, "boh", {"say": ""}, {"say": "Aperto un sell capo"}):
        await fresh()
        Fake.say = how
        await L.send(A)
        check(await wait(lambda: sent) and sent[0]["text"].startswith("🟢 <b>Aperta BUY") and "Canale" in sent[0]["text"], f"risposta non buona ({how}): notifica di sempre", sent)
    await fresh()
    Fake.broken = True
    await L.send(A)
    check(await wait(lambda: sent) and "Aperta BUY" in sent[0]["text"] and not b.on(), "Claude senza limiti: notifica di sempre, poi pausa", sent)
    await fresh(buddy=False)
    await L.send(A)
    check(sent and "Canale" in sent[0]["text"] and not Fake.seen, "spento: come prima, subito", sent)
    await fresh()
    await L.send(A.replace("SL: 1994", ""))
    await fresh(paused=True)
    out = await L.send(A)
    check(await wait(lambda: sent) and "✋" in sent[0]["text"], "segnale non aperto: dice perché", (sent, out))
    # --- chiacchierata
    await fresh()
    await L.send(A)
    await wait(lambda: sent)
    out = await user("come va?", {"say": "Bene capo, oggi {OGGI} e sul conto {CONTO}."})
    check("€" in out and "10.000" in out and "10000" not in Fake.seen[-1], "risponde coi soldi giusti senza averli visti", out)
    check("trade aperto: BUY" in Fake.seen[-1] and "Mo ha scritto" in Fake.seen[-1], "sa cosa c'è aperto e cosa ha scritto Mo", Fake.seen[-1])
    out = await user("operazioni?", {"say": "", "ask": "operazioni aperte"})
    check("XAUUSD" in out and "2.000" in out, "i dati precisi li dà il programma", out)
    n = len(Fake.seen)
    out = await user("📂 Aperte")
    check(len(Fake.seen) == n and "XAUUSD" in out, "i pulsanti restano immediati", out)
    out = await user("chiudi", {"say": "", "ask": "chiudi tutto"})
    check("❓" in out and len(L.pos()) == 2, "chiudere chiede sempre conferma", out)
    await user("no")
    out = await user("mah", {"say": "", "ask": "sì"})
    check(len(L.pos()) == 2, "Claude non può dire «sì» al posto del capo", out)
    Fake.broken = True
    out = await user("operazioni aperte")
    check("XAUUSD" in out, "Claude non risponde: il bot di sempre", out)
    # --- ordini
    await fresh()
    await L.send(A)
    order = {"when": "price", "dir": "up", "value": 2002, "do": "close"}
    out = await user("se tocca 2002 chiudi tutto", {"say": "", "order": order})
    check("confermi" in out and "2.002" in out and "mezzanotte" in out and not b.orders.rows, "ordine: prima la conferma", out)
    await L.at(2002.5)
    await b.tick()
    await L.refresh()
    check(len(L.pos()) == 2, "senza «sì» non succede niente")
    await L.at(2000.5)
    out = await user("sì")
    check(len(b.orders.rows) == 1 and "Ricevuto capo" in out, "col «sì» l'ordine è preso", out)
    check(B.Orders(e).rows == b.orders.rows, "resta anche dopo un riavvio")
    await b.tick()
    await L.refresh()
    check(len(L.pos()) == 2 and b.orders.rows, "prezzo non ancora lì: aspetta")
    sent.clear()
    Fake.say = {"say": "Fatto capo, come mi avevi chiesto."}
    await L.at(2002.1)
    await b.tick()
    await L.refresh()
    check(not L.pos() and not b.orders.rows, "prezzo toccato: chiude, una volta sola", L.pos())
    check(await wait(lambda: sent) and "🎯" in " ".join(x["text"] for x in sent), "e lo racconta", sent)

    async def put(d):
        o, why = b.orders.make(d)
        assert o, why
        return b.orders.add(o)
    await fresh(fixed_lot=0.1)
    await L.send(A)
    await put({"when": "time", "value": "18:00", "do": "part", "percent": 50})
    b.orders.rows[0]["at"] = time.time() - 1
    await b.tick()
    await L.refresh()
    check(L.lots() == [0.05, 0.05], "all'ora scelta chiude metà", L.lots())
    await put({"when": "today_profit", "dir": "down", "value": -100, "do": "pause"})
    await b.tick()
    check(not e.settings["paused"], "perdita non raggiunta: niente")
    e.state["account"]["equity"] = e.day["start_equity"] - 101
    await b.tick()
    check(e.settings["paused"] and not b.orders.rows, "raggiunta: pausa")
    o = await put({"when": "price", "dir": "up", "value": 1000, "do": "close"})
    o["until"] = time.time() - 1
    await b.tick()
    await L.refresh()
    check(not b.orders.rows and len(L.pos()) == 2, "ordine scaduto: tolto, non eseguito")
    o = await put({"when": "price", "dir": "up", "value": 1000, "do": "close"})
    o["login"] = "999"
    await b.tick()
    await L.refresh()
    check(len(L.pos()) == 2, "ordine di un altro conto: fermo")
    out = await user("toglilo", {"say": "", "cancel": [o["id"]]})
    check(not b.orders.rows and "cancellato" in out, "cancellato", out)
    # prossimi segnali
    await fresh(fixed_lot=0.1)
    await put({"when": "signal", "do": "lots", "percent": 50, "times": 1})
    await L.send(A)
    check(L.lots() == [0.05, 0.05] and not b.orders.rows, "il prossimo con metà lotto", L.lots())
    await L.send(A.replace("1994", "1993").replace("1997", "1996"))
    check(L.lots() == [0.05, 0.05, 0.1, 0.1], "… solo quello", L.lots())
    await fresh()
    await put({"when": "signal", "do": "skip", "side": "buy", "until": "23:58"})
    await L.send(A)
    check(not L.pos(), "niente buy")
    await L.send("Gold sell now 2000 - 2003\n\nSL: 2006\n\nTP: 1997\nTP: 1990")
    check(len(L.pos()) == 2, "i sell sì", L.pos())
    await fresh()
    await put({"when": "signal", "do": "skip", "times": 1})
    await L.send(A)
    e._seen.clear()
    await L.send(A)
    check(not L.pos() and not b.orders.rows, "salta il prossimo, anche se Mo lo manda due volte", L.pos())
    # ordini senza senso
    for bad in (None, {}, {"when": "price", "do": "close", "dir": "up"}, {"when": "price", "value": -3, "dir": "up", "do": "close"},
                {"when": "price", "value": 2000, "do": "close"}, {"when": "open_profit", "dir": "up", "value": True, "do": "close"},
                {"when": "price", "value": 2000, "dir": "up", "do": "part"}, {"when": "price", "value": 2000, "dir": "up", "do": "buy"},
                {"when": "time", "value": "25:00", "do": "close"}, {"when": "signal", "do": "close"},
                {"when": "open_profit", "dir": "up", "value": float("nan"), "do": "close"}, {"when": "signal", "do": "lots", "percent": 900}):
        check(b.orders.make(bad)[0] is None, f"ordine non valido: {bad}")
    now = dt.datetime.now()
    check(b.orders._clock(f"{now.hour:02d}:{now.minute:02d}", now) > now, "un'ora già passata è quella di domani")
    # --- grafico dell'oro
    await fresh()
    await L.send(A)
    await wait(lambda: sent)
    out = await user("come sta l'oro?", {"say": "Tranquillo capo"})
    check("non disponibile adesso" in Fake.seen[-1] and "Tranquillo" in out, "senza grafico risponde lo stesso")
    data, asked = candles(L.ea, 2000.0)
    await user("come sta l'oro?")
    t = Fake.seen[-1]
    check("ORO ADESSO 2000.00" in t and "zone dove si è girato" in t and "ultime candele da 5 minuti" in t and "RSI" in t, "vede il grafico", t)
    check("allo SL 1994 mancano 6.0 dollari; al TP 2003 mancano 3.0" in t, "e quanto manca a SL e TP", t)
    hi = max(data["D1"][-1][2], 2000.0)
    check(f"massimo {hi:.2f}" in t, "massimo di oggi giusto", (hi, t))
    n = len(asked)
    await L.at(2001.0)
    await user("e adesso?")
    check(len(asked) == n and "ORO ADESSO 2001.00" in Fake.seen[-1], "prezzo sempre di adesso, senza rileggere tutte le candele")
    out = await user("analisi?", {"say": "Guarda la zona 2010 capo.\n\nSotto 2000 cambia."})
    check("Guarda la zona 2010 capo.\n\nSotto" in out, "zone tonde e paragrafi vanno bene", out)
    from app.buddy import strange
    fx = "prezzo 4415.80, massimo 4459.86"
    check(not strange("sotto 4416, zona 4425", fx, strict=False) and strange("siamo a 4452", fx, strict=False)
          and strange("sotto 4416", fx) and strange("hai fatto 4416 euro", fx, strict=False), "arrotondare al dollaro va bene solo in chat")
    answers = [{"say": "Siamo a 1750 capo"}, {"say": "Siamo a 2001 capo"}]
    real_ask = Fake.ask
    Fake.ask = lambda self, text, timeout: (Fake.seen.append(text), json.dumps(answers.pop(0)))[1]
    out = await user("quanto fa?")
    Fake.ask = real_ask
    check("2001" in out and "1750" not in out and not answers, "prezzo inventato: glielo fa correggere", out)
    called = []

    async def screen(text):
        called.append(text)
    a.do_screen, keep = screen, a.do_screen
    out = await user("fammi vedere il grafico", {"say": "Eccolo capo", "ask": "screenshot oro a 5 minuti"})
    a.do_screen = keep
    check("Eccolo" in out and called, "commenta e manda la foto del grafico", (out, called))
    # avvisi
    out = await user("avvisami a 2005", {"say": "", "order": {"when": "price", "dir": "up", "value": 2005, "do": "tell", "note": "zona di ieri"}})
    check("🔔" in out and "zona di ieri" in out and len(b.orders.rows) == 1 and not a.pending, "avviso: preso subito, non tocca niente", out)
    sent.clear()
    pos = len(L.pos())
    L.ea.price["XAUUSD.m"] = 2005.2
    e.state = {**e.state, "symbols": {}, "positions": []}
    await b.tick()
    check(await wait(lambda: sent) and "🔔" in sent[0]["text"] and pos == 2, "arrivato al prezzo: avvisa", sent)
    # riepilogo
    await fresh()
    Fake.say = {"say": "Giornata finita capo: {OGGI}."}
    await e.notifier.summary(force=True)
    check("Giornata finita capo" in sent[-1]["text"] and "Riepilogo di oggi" in sent[-1]["text"], "riepilogo con due parole", sent)
    b.used, b.session = time.time() - 9999, Fake("", "", "")
    await b.tick()
    check(b.session is None, "se non serve si spegne")


async def main():
    pure()
    chart()
    L = await F.Lab().start()
    try:
        await bot(L)
    finally:
        L.task.cancel()
    print(f"\nTutti i test dell'assistente Claude superati ({len(PASSED)}).")


if __name__ == "__main__":
    asyncio.run(main())
    os._exit(0)
