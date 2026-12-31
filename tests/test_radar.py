"""Il piccolo radar del Diario (3.97) e la lettura delle immagini, per adesso non collegata a niente.
python -m tests.test_radar
"""
import asyncio
import datetime as dt
import json
import os
import re
import time
from pathlib import Path

from tests import test_fixes as F
from tests.test_fixes import CID, PASSED, check

from app import eyes as E
from app import radar as R

A = "Gold buy now 2000 - 1997\n\nSL: 1994\n\nTP: 2003\nTP: 2010"
BUY = {"side": "buy", "entry": 2000.0, "sl": 1994.0, "tps": [2003.0, 2010.0], "type": "market", "symbol": "XAUUSD"}
SELL = {"side": "sell", "entry": 2000.0, "sl": 2006.0, "tps": [1997.0, 1990.0], "type": "market", "symbol": "XAUUSD"}


def bars(closes, t0=600_000):
    out, o = [], closes[0]
    for i, c in enumerate(closes):
        out.append((t0 + i * 60, o, max(o, c), min(o, c), c))
        o = c
    return out


def look(sig, closes, now=10**9, t=600_030):
    return R.run(sig, t, bars(closes), 60, now)


def paths():
    r = look(BUY, [2000, 2001, 2003.5, 2004, 1993])
    check(r["tp"] == 1 and r["sl"] and r["end"] and "TP1 in 2 min · poi è tornato allo SL · massimo +40 pips" == r["text"], "TP1 e poi SL", r)
    r = look(SELL, [2000, 1996, 1989])
    check(r["tp"] == 2 and not r["sl"] and r["end"] and "TP2 in 2 min" in r["text"], "sell: tutti i TP", r)
    r = look(BUY, [2000, 2001.2, 1993])
    check(r["tp"] == 0 and r["sl"] and r["text"].startswith("SL in 2 min, nessun TP preso") and "+12 pips" in r["text"], "solo SL", r)
    r = look(BUY, [2000, 2001, 2002], now=600_200)
    check(not r["end"] and "ancora in corso" in r["text"], "non ancora finito", r)
    check(look(BUY, [2000, 2001, 2002])["end"], "dopo un giorno è finito comunque")
    b = [(600_000, 2000, 2000, 2000, 2000), (600_060, 2000, 2004, 1993, 2001)]
    r = R.run(BUY, 600_030, b, 60, 10**9)
    check(r["sl"] and r["tp"] == 0, "SL e TP nella stessa candela: conta lo SL", r)
    check(R.run(BUY, 500_000, b, 60, 10**9) is None and R.run(BUY, 700_000, b, 60, 10**9) is None, "senza le candele di quel momento non inventa")
    r = R.run(BUY, 600_030, [(600_000, 2000, 2004, 1990, 2000), (600_060, 2000, 2001, 1999, 2000)], 60, 600_100)
    check(r["tp"] == 0 and not r["sl"], "la candela del messaggio non conta: poteva essere prima", r)
    lim = dict(BUY, type="limit", entry=1998.0)
    r = look(lim, [2000, 2004, 1998, 1999, 2003.5])
    check(r["tp"] == 1 and "TP1 in 3 min" in r["text"], "ordine in attesa: conta da quando il prezzo ci arriva", r)
    check("non è arrivato" in look(lim, [2000, 2004, 2011])["text"], "mai arrivato all'entrata")
    check("oltre lo SL" in look(BUY, [1993, 1992])["text"], "già oltre lo SL")
    check(R.levels({"side": "buy", "sl": None}) is None and R.levels({"side": "sell", "sl": 5, "tps": [1, None, 3]})["tps"] == [3, 1], "livelli")
    a, b = {"tp": 1, "sl": True, "end": True}, {"tp": 0, "sl": True, "end": True}
    check(R.summary([{"id": 3, "cid": 1, "mid": 5, "radar": a}, {"id": 2, "cid": 1, "mid": 5, "radar": b}, {"id": 1, "radar": b}, {"id": 0}]) ==
          "2 segnali · 1 al TP1 · 1 allo SL" and R.summary([]) == "", "riepilogo: un segnale corretto si conta una volta")


async def diary():
    L = await F.Lab().start()
    e, off = L.eng, 7200
    await L.reset(2000.0)
    e.claude.find = lambda: None
    t0 = int(time.time()) // 60 * 60 - 7200
    path = [2000, 2001, 2003.5, 2005, 2004] + [2004] * 100
    real, asked = L.ea.handle, []

    def handle(kv):
        if kv["action"] != "RATES":
            return real(kv)
        asked.append(kv)
        rows = [b for b in bars(path, t0) if int(kv["from"]) - off <= b[0] <= int(kv["to"]) - off] if kv["tf"] == "M1" and gives else []
        if not rows:
            return {"ok": 0, "msg": "niente"}
        f = f"data_{len(asked)}.txt"
        (L.ea.dir / f).write_text("\r\n".join(f"{b[0] + off}|" + "|".join(f"{x:.2f}" for x in b[1:]) + "|20" for b in rows))
        return {"ok": 1, "msg": f, "price": int(time.time()) + off}
    gives = True
    L.ea.handle = handle
    e.buddy.gold.off = None
    from app import gold
    gold.usual_offset, keep = (lambda now=None: 10800), gold.usual_offset        # questo broker ha un'ora diversa dal solito
    gold.closed, shut = (lambda now=None: None), gold.closed

    async def read():
        e.buddy.gold.server = time.time() + off
        return {"price": 2000}
    e.buddy.gold.read = read
    dy, rd = e.diary, e.radar
    await L.send(A)
    x = dy.entries[-1]
    check(x["mid"] == L.mid and x["cid"] == CID and x["sig"]["tps"] == [2003.0, 2010.0], "il diario tiene i livelli del segnale", x)
    await L.send("Good morning traders")
    check(dy.entries[-1]["sig"] is None and rd.signal(dy.entries[-1]) is None, "i commenti non hanno radar")
    x["t"] = t0 + 30
    pos, before = [dict(p) for p in L.pos()], e.settings.get()
    items = [dict(i) for i in dy.entries]
    check(len(rd.todo(items)) == 1 and await rd.fill(items) == 1, "lo guarda")
    check(x["radar"]["tp"] == 1 and "TP1 in 2 min · ancora in corso" in x["radar"]["text"], "TP1 preso, ancora in corso", x["radar"])
    check([p["ticket"] for p in L.pos()] == [p["ticket"] for p in pos] and e.settings.get() == before, "guardare non tocca trade e impostazioni")
    check(e.buddy.gold.off == 7200, "chiede al broker che ore sono, non lo dà per scontato", e.buddy.gold.off)
    old = [dict(x, id=77, radar={"text": "x", "tp": 0, "sl": True, "end": True}), dict(x, id=78, radar={"text": "x", "tp": 0, "sl": True, "end": True, "v": 1})]
    check([i["id"] for i in rd.todo(old)] == [77], "i risultati della 3.97 si ricontrollano, quelli nuovi no")
    check(rd.todo(dy.entries) == [], "non lo richiede in continuazione")
    from app.diary import Diary
    check(Diary(dy.path).entries[-2]["radar"] == x["radar"] and "sul grafico: TP1" in dy.export(dy.day(x)), "salvato, e c'è in «Copia per Claude»")
    old = dict(x, id=900, sig=None, mid=None, radar=None, t=time.time())
    sig = e.db.get(old["key"])
    check(rd.signal(old)["sl"] == 1994 and rd.signal(dict(old, t=time.time() - 9000)) is None, "vale anche per i segnali salvati prima della 3.97", sig)
    gives = False
    p = dy.past_add(t=t0 + 30, text=A, kind="signal", read="x", sig=dict(BUY))
    for _ in range(5):
        rd.at.clear()
        await rd.fill([dict(p)])
    n = len(asked)
    rd.at.clear()
    await rd.fill([dict(p)])
    check(not p.get("radar") and len(asked) == n, "niente candele: ci prova tre volte e basta")
    gold.usual_offset, gold.closed = keep, shut

    # la pagina
    from PySide6.QtWidgets import QApplication
    from app import gui
    app = QApplication.instance() or QApplication([])
    dlg = gui.SettingsDialog(None, e, "Claude")
    app.processEvents()
    check("1 segnale · 1 al TP1 · 0 allo SL" in dlg.lbl_radar.text() and not dlg.lbl_radar.isHidden(), "il riepilogo del giorno" , dlg.lbl_radar.text())
    row = next(r for r in dlg.diary_rows if r.e["id"] == x["id"])
    check(any("Il prezzo dopo il segnale" in w.text() and "TP1 in 2 min" in w.text() for w in row.findChildren(gui.QLabel)), "e la riga sotto il segnale")
    dlg.close()


def eyes():
    good = {"kind": "signal", "side": "buy", "entry": 2000, "sl": 1994, "tps": [2010, 2003], "say": "Un buy"}
    c = lambda **k: E.check("ecco: " + json.dumps(dict(good, **k)))        # noqa: E731
    check(c()["tps"] == [2003, 2010] and c()["kind"] == "signal", "un segnale letto")
    check(c(sl=2005)["sl"] is None and "sl" in c(sl=2005)["unsure"], "SL dalla parte sbagliata: dubbio, non numero")
    check(c(tps=[1990, 2005])["tps"] == [2005] and "tps" in c(tps=[1990, 2005])["unsure"], "TP dalla parte sbagliata")
    check(c(side=None)["kind"] == "chart" and c(sl="x", tps="y")["kind"] == "chart", "senza direzione o livelli non è un segnale")
    check(c(entry=True, marks=[{"price": -1}, 3, {"price": 5, "what": None}])["marks"] == [{"price": 5.0, "what": ""}], "pezzi storti")
    for bad in ("", "boh", "[]", '{"kind": "xx"}', "{rotto"):
        try:
            E.check(bad)
            check(False, bad)
        except RuntimeError:
            pass
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QImage
    im = QImage(3000, 1000, QImage.Format_RGB32)
    im.fill(0x336699)
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    im.save(buf, "PNG")
    data, mime = E.shrink(bytes(buf.data()))
    check(mime == "image/png" and QImage.fromData(data).width() == E.SIDE, "un'immagine enorme si rimpicciolisce")
    for bad in (b"", b"ciao", b"\x89PNGrotta"):
        try:
            E.shrink(bad)
            check(False, "non è un'immagine")
        except ValueError:
            pass
    seen = []

    class Ses:
        def __init__(self, exe, model, system):
            seen.append(system)

        def ask(self, content, timeout):
            seen.append(content)
            raise TimeoutError

        def close(self):
            seen.append("chiuso")
    try:
        E.look("x", data, "Gold  buy", make=Ses)
    except TimeoutError:
        pass
    check([p["type"] for p in seen[1]] == ["image", "text"] and "Gold buy" in seen[1][1]["text"] and seen[-1] == "chiuso", "immagine e didascalia insieme, e Claude si chiude sempre")
    app = Path(E.__file__).parent
    who = [p.name for p in list(app.glob("*.py")) + [app.parent / "main.py"] if p.name != "eyes.py" and re.search(r"(from \.|import |app\.)\s*eyes\b|\beyes\.look", p.read_text(encoding="utf-8"))]
    check(who == [], "per adesso non la usa nessuno", who)


if __name__ == "__main__":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    paths()
    eyes()
    asyncio.run(diary())
    print(f"TUTTI OK ({len(PASSED)} controlli)", flush=True)
    os._exit(0)
