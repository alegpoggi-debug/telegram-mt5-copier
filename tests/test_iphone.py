"""L'app per iPhone (3.90): il servizio sul Mac. Chiave, cifratura, chat, conferme e pulsanti; e la copia non ne risente.
python -m tests.test_iphone
"""
import asyncio
import base64
import http.client
import json
import os
import ssl
import stat
import time

from tests import test_fixes as F
from tests.phone_demo import SIGNAL, demo
from tests.test_fixes import CID, check, PASSED

from app import iphone as P


class Client:
    """Il telefono: la chiave solo nella prima richiesta, poi il cookie."""

    def __init__(self, link, port):
        self.link, self.port, self.cookie = link, port, ""
        self.ctx = ssl.create_default_context()
        self.ctx.check_hostname, self.ctx.verify_mode = False, ssl.CERT_NONE

    def req(self, method, path, body=None, **head):
        c = http.client.HTTPSConnection("127.0.0.1", self.port, timeout=30, context=self.ctx)
        if self.cookie:
            head.setdefault("Cookie", self.cookie)
        c.request(method, path, None if body is None else json.dumps(body), head)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r, data

    async def get(self, path, **h):
        return await asyncio.to_thread(self.req, "GET", path, None, **h)

    async def post(self, path, body, app="1"):
        r, d = await asyncio.to_thread(self.req, "POST", path, body, **({"X-App": app} if app else {}))
        return r.status, json.loads(d)

    async def live(self, since=0, boot=""):
        r, d = await self.get(f"/api/live?since={since}&boot={boot}")
        return json.loads(d)


async def until(cond, secs=8.0):
    end = time.time() + secs
    while time.time() < end:
        v = await cond()
        if v:
            return v
        await asyncio.sleep(0.05)
    return None


async def main():
    L = await F.Lab().start()
    e, ph = L.eng, L.eng.iphone
    # spenta: non ascolta, non raccoglie, non cambia niente
    check(not ph.on and e.settings["iphone"] is False, "di serie è spenta")
    await L.reset()
    await L.send("Gold buy now 2000 - 1997\n\nSL: 1994\n\nTP: 2003\nTP: 2010")
    check(len(L.pos()) == 2 and not ph.feed.items and not e.notifier.ready(), "spenta: la copia lavora e l'app non raccoglie niente")
    L.task.cancel()

    L = await demo()
    e, ph = L.eng, L.eng.iphone
    d = json.loads(base64.urlsafe_b64decode(ph.link().split("d=")[1] + "=="))
    check(d["p"] == ph.port and len(d["t"]) >= 40 and len(d["f"]) == 64 and "login" not in json.dumps(d), "il codice QR ha solo strada, chiave e impronta")
    mode = [stat.S_IMODE(os.stat(p).st_mode) for p in (ph.keys.tok, ph.keys.key, ph.keys.dir)]
    check(mode == [0o600, 0o600, 0o700], "chiave e certificato li legge solo il tuo utente", [oct(m) for m in mode])
    der = await asyncio.to_thread(ssl.get_server_certificate, ("127.0.0.1", ph.port))
    import hashlib
    check(hashlib.sha256(ssl.PEM_cert_to_DER_cert(der)).hexdigest() == d["f"], "l'impronta è quella del certificato vero")

    c = Client(d, ph.port)
    for path in ("/", "/app.js", "/api/live", "/api/candles?tf=M5", "/ping", "/photo/f1"):
        r, body = await c.get(path)
        check(r.status == 401 and b"chiave" in body, f"senza chiave niente: {path}", (r.status, body[:80]))
    st, _ = await c.post("/api/ask", {"do": "c"})
    check(st == 401, "senza chiave niente comandi")
    ph.server.bad.clear()
    for _ in range(10):
        await c.get("/ping", Authorization="Bearer sbagliata")
    r, _b = await c.get("/ping", Authorization="Bearer " + d["t"])
    check(r.status == 401, "dopo dieci chiavi sbagliate si aspetta un minuto")
    ph.server.bad.clear()
    r, body = await c.get("/ping", Authorization="Bearer " + d["t"])
    check(r.status == 200 and isinstance(json.loads(body)["hosts"], list), "con la chiave giusta entra")
    r, body = await c.get("/", Authorization="Bearer " + d["t"])
    ck = r.getheader("Set-Cookie")
    check(b"<div id=\"app\">" in body and all(x in ck for x in ("Secure", "HttpOnly", "SameSite=Strict")) and d["t"] not in ck
          and "default-src 'none'" in r.getheader("Content-Security-Policy"), "la pagina arriva, protetta", ck)
    c.cookie = ck.split(";")[0]
    for path in ("/app.js", "/app.css", "/charts.js", "/inter.ttf", "/sora.ttf"):
        r, body = await c.get(path)
        check(r.status == 200 and len(body) > 1000, "file " + path)
    for path in ("/../main.py", "/%2e%2e/main.py", "/app/iphone.py", "/photo/../token"):
        r, _b = await c.get(path)
        check(r.status == 404, "altri file del Mac non escono: " + path, r.status)

    # quello che si vede
    v = await c.live()
    raw = json.dumps(v)
    check(v["feed"] == [] and v["mt5"] and v["quote"]["bid"] == 4418.5, "prezzo, e la chat è vuota: i messaggi di Mo stanno nella loro pagina", raw[:400])
    acc = e.state["account"]
    check(acc["login"] not in raw and acc["server"] not in raw and v["account"]["real"] is False, "numero di conto e server non escono")
    ph.feed.add("io", "ciao")
    v = await c.live()
    check((await c.live(v["seq"], v["boot"]))["feed"] == [] and len((await c.live(v["seq"], "altro"))["feed"]) == 1,
          "manda solo le novità; se il programma è ripartito, tutto")
    r, body = await c.get("/api/candles?tf=M5")
    k = json.loads(body)["bars"]
    check(len(k) > 200 and all(a[0] < b[0] for a, b in zip(k, k[1:])) and abs(k[-1][4] - 4418.5) < 0.01, "candele in ordine fino ad adesso")
    zone = time.localtime().tm_gmtoff
    check(abs(k[-1][0] - zone - time.time()) < 3700, "ora delle candele: quella del Mac", k[-1][0] - zone - time.time())
    check("error" in json.loads((await c.get("/api/candles?tf=M7"))[1]), "periodo sconosciuto")
    n0, t0 = sum(x["action"] == "RATES" for x in L.ea.received), time.time()
    many = await asyncio.gather(*(c.get(f"/api/candles?tf={x}") for x in ("M1", "M15", "H1", "H4", "D1") * 4))
    check(all(json.loads(b)["bars"] for _r, b in many) and sum(x["action"] == "RATES" for x in L.ea.received) - n0 <= 5 and time.time() - t0 < 5,
          "venti grafici insieme: MetaTrader ne legge uno per periodo")
    q0 = sum(x["action"] == "QUOTE" for x in L.ea.received)
    await asyncio.gather(*(c.live() for _ in range(12)))
    check(sum(x["action"] == "QUOTE" for x in L.ea.received) - q0 <= 2, "il prezzo si legge una volta anche con tante richieste")

    # un segnale di Mo
    await L.send(SIGNAL)
    check(len(L.pos()) == 3, "il segnale si copia come sempre", L.pos())
    v2 = await c.live(v["seq"], v["boot"])
    check(sorted(p["tp"] for p in v2["positions"]) == [4422, 4424, 4430] and all(p["sl"] == 4413 and p["gold"] for p in v2["positions"]), "trade con SL e TP")

    async def said(what, since):
        async def look():
            x = await c.live(since, v["boot"])
            return [m for m in x["feed"] if what in m["text"]]
        return await until(look)
    one = await said("Aperta BUY", v["seq"])
    check(len(one) == 1 and one[0]["who"] == "news" and "Gold buy now" not in one[0]["text"], "senza bot su Telegram: una novità sola, senza ripetere Mo", one)
    n = len(ph.feed.items)
    await L.send(SIGNAL.replace("4430", "4431"), edit=L.mid)
    top = json.loads((await c.get("/api/mo?all=0"))[1])["items"]
    check(sum("4431" in x["text"] for x in top) == 1, "messaggio modificato: nella pagina Mo c'è", n)
    await L.send("Good job team <b>& all</b>")
    check(not any("Good job" in x["text"] for x in ph.feed.items.values()), "i commenti di Mo non finiscono nella chat né nelle novità")

    # comandi: prima la domanda, poi il sì
    q = ph.feed.seq
    st, r = await c.post("/api/ask", {"do": "c"}, app=None)
    check(st == 401 and len(L.pos()) == 3, "un comando senza l'intestazione dell'app non passa")
    st, r = await c.post("/api/ask", {"do": "c", "ticket": None})
    ask = (await said("Chiudo", q))[0]
    check(r["ok"] and len(L.pos()) == 3 and [b["data"][:2] for b in ask["buttons"][0]] == ["y:", "n:"], "chiudi tutto: prima chiede", ask)
    st, r = await c.post("/api/press", {"id": ask["id"], "data": "y:inventato"})
    check(not r["ok"], "un pulsante che non c'è non si preme")
    no = next(b["data"] for b in ask["buttons"][0] if b["data"].startswith("n:"))
    await c.post("/api/press", {"id": ask["id"], "data": no})
    check(await said("Annullato", q) and len(L.pos()) == 3, "annulla: non succede niente")
    yes = no.replace("n:", "y:")
    st, r = await c.post("/api/press", {"id": ask["id"], "data": yes})
    check(not r["ok"] and len(L.pos()) == 3, "e la domanda di prima non vale più")
    t = L.pos()[0]["ticket"]
    q = ph.feed.seq
    await c.post("/api/ask", {"do": "c", "ticket": t})
    ask = (await said("Chiudo", q))[0]
    yes = ask["buttons"][0][0]["data"]
    got = await asyncio.gather(*(c.post("/api/press", {"id": ask["id"], "data": yes}) for _ in range(3)))
    check(await said("Fatto", q), "sì: eseguito", got)
    await L.refresh()
    check(t not in [p["ticket"] for p in L.pos()] and len(L.pos()) == 2 and sum(x["action"] == "CLOSE" for x in L.ea.received) == 1,
          "chiude solo quello, una volta sola anche con tre tocchi")
    check(any("Da iPhone" in x for _l, x in L.ui.logs), "nell'attività c'è scritto che arriva dall'iPhone")
    q = ph.feed.seq
    await c.post("/api/ask", {"do": "b"})
    check(await said("pareggio", q), "pareggio: chiede")
    for bad in ({"do": "zz"}, {"do": "c", "ticket": "1"}, {"do": "c", "ticket": True}, {}):
        check(not (await c.post("/api/ask", bad))[1]["ok"], f"comando strano rifiutato {bad}")

    # chiacchiere
    q = ph.feed.seq
    await c.post("/api/say", {"text": "come sta <l'oro>?"})
    out = await said("tirando il fiato", q)
    mine = [x for x in ph.feed.items.values() if x["who"] == "io"][-1]
    check(out and mine["text"] == "come sta &lt;l'oro&gt;?", "scrivi e Claude risponde nell'app", (out, mine))
    check(not (await c.post("/api/say", {"text": "  "}))[1]["ok"], "messaggio vuoto")
    slow = ph.eng.buddy.make.ask
    ph.eng.buddy.make.ask = lambda self, text, timeout: (time.sleep(3), slow(self, text, timeout))[1]
    await c.post("/api/say", {"text": "dimmi tutto"})
    q, t0 = ph.feed.seq, time.time()
    await c.post("/api/ask", {"do": "c"})
    check(await said("Chiudo", q) and time.time() - t0 < 2, "i comandi non aspettano la risposta di Claude")
    check((await c.live())["typing"], "intanto si vede «sta scrivendo»")
    ph.eng.buddy.make.ask = slow

    # la pagina «Mo»: cosa ha capito e cosa ha fatto
    d1 = json.loads((await c.get("/api/mo?day=&all=0"))[1])
    d2 = json.loads((await c.get("/api/mo?day=&all=1"))[1])
    top = [x for x in d1["items"] if x["word"] == "Aperto"][0]
    check(len(d2["items"]) > len(d1["items"]) and "4419" in top["text"] and top["word"] == "Aperto" and any("Aperto BUY" in x for x in top["did"]),
          "ogni messaggio con quello che ha fatto", d1)
    raw = json.dumps([d1, d2])
    check("#" not in raw and "ticket" not in raw and acc["login"] not in raw, "senza numeri delle posizioni e del conto", raw[:300])
    check([x["word"] for x in d2["items"] if "Good job" in x["text"]] == ["Commento"], "i commenti si riconoscono")
    res = json.loads((await c.get("/api/results"))[1])
    check(isinstance(res, dict), "com'è finito ogni trade", res)
    check(json.loads((await c.get("/api/mo?day=2001-01-01&all=1"))[1])["day"] == d1["day"], "un giorno che non c'è: l'ultimo")

    # le regole si scrivono sul Mac (Impostazioni → Il mio piano → Regole a parole mie) o in chat, non in una pagina dell'app
    check((await c.get("/api/rules"))[0].status == 404 and not (await c.post("/api/rule", {"text": "x"}))[1].get("ok"), "niente pagina Regole sul telefono")
    q = ph.feed.seq
    await c.post("/api/say", {"text": "da ora in poi se mo scrive high risk metti metà lotto"})
    ask = (await said("ho capito così", q))[0]
    check(not e.rules.rows, "in chat una regola si può chiedere: prima fa vedere cosa ha capito", ask)
    await c.post("/api/press", {"id": ask["id"], "data": ask["buttons"][0][0]["data"]})
    check(await said("Fatto capo", q) and len(e.rules.rows) == 1, "e si salva col sì")
    e.rules.remove(1)

    # insieme al bot su Telegram
    await asyncio.sleep(4)
    sent = []
    e.notifier.post = lambda token, method, data, timeout=15: (sent.append((method, dict(data))), {"ok": True, "result": {"message_id": 500 + len(sent)}})[1]
    e.settings.update({"notify_enabled": True, "notify_bot_token": "1:finto", "notify_chat_id": 77})
    q = ph.feed.seq
    await c.post("/api/say", {"text": "e adesso?"})
    check(await said("tirando", q) and not [x for m, x in sent if "tirando" in str(x)], "parli dall'app: su Telegram non arriva niente", sent)
    q = ph.feed.seq
    up = {"message": {"chat": {"id": 77}, "text": "che dici?", "date": time.time()}}
    await e.assistant.handle(up, e.settings.get())
    x = await said("tirando", q)
    check(len(x) == 1 and [x for m, x in sent if "tirando" in str(x)] and await said("che dici?", q), "parli su Telegram: la stessa chat si vede nell'app")
    sent.clear()
    q = ph.feed.seq
    check(await e.notifier.send("<b>Prova</b>") and len(sent) == 1 and len(await said("Prova", q)) == 1, "app chiusa: la novità arriva su Telegram, e nell'app la ritrovi una volta")
    sent.clear()
    v = await c.live()

    async def hand(me):                      # il telefono in mano, con l'app aperta
        n = v["seq"]
        while True:
            _r, b = await c.get(f"/api/live?since={n}&boot={v['boot']}&me={me}")
            n = json.loads(b)["seq"]
            await asyncio.sleep(0.3)
    for me, many, name in ((1, 0, "app aperta e in uso: su Telegram non te la riscrive"), (0, 1, "app aperta ma lasciata lì: Telegram scrive")):
        ph.got = (0, 0.0)
        t = asyncio.ensure_future(hand(me))
        await asyncio.sleep(0.8)
        sent.clear()
        ok = await e.notifier.send(f"<b>Novità {me}</b>")
        t.cancel()
        check(ok and len(sent) == many and sum(f"Novità {me}" in x["text"] for x in ph.feed.items.values()) == 1, name, sent)
    ph.got = (0, 0.0)
    again = type(ph.feed)(ph.feed.file)
    check([x["text"] for x in again.items.values() if x["who"] == "io"] == [x["text"] for x in ph.feed.items.values() if x["who"] == "io"]
          and not any(x["who"] == "act" for x in again.items.values()), "il programma riparte: la chat resta")

    def down(*a, **k):
        raise OSError("rete assente")
    e.notifier.post = down
    q = ph.feed.seq
    await e.notifier.send("<b>Senza rete</b>")
    check(len(await said("Senza rete", q)) == 1, "Telegram giù: nell'app arriva lo stesso, una volta")

    # se l'app ha un problema, la copia non se ne accorge
    keep, ph.feed.add = ph.feed.add, lambda *a, **k: 1 / 0
    await L.reset(4418.5, iphone=True, claude_mode="watch")
    await L.send(SIGNAL.replace("4419", "4418"))
    check(len(L.pos()) == 3, "app rotta: il segnale si copia lo stesso", L.pos())
    ph.feed.add = keep

    # scollega e spegni
    port = ph.port
    ph.renew()
    check((await c.get("/api/live"))[0].status == 401 and (await c.get("/ping", Cookie="", Authorization="Bearer " + d["t"]))[0].status == 401,
          "scollega: il telefono di prima non entra più")
    fp = ph.keys.fingerprint()
    ph.stop()
    try:
        await c.get("/ping")
        up = True
    except OSError:
        up = False
    check(not up and not ph.on, "spenta: non risponde più nessuno")
    ph.port = port
    check(ph.start() and ph.keys.fingerprint() == fp, "riaccesa: stessa impronta, il codice resta valido")
    other = P.Phone(e)
    other.port = port
    check(not other.start() and "porta" in other.error, "porta occupata: lo dice", other.error)
    ph.stop()
    print(f"\nTutti i test dell'app per iPhone superati ({len(PASSED)}).")


if __name__ == "__main__":
    asyncio.run(main())
    os._exit(0)
