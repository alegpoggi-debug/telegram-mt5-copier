"""Test dell'avviso dopo 3 Stop Loss di fila (conto per canale e analisi dei motivi).
python -m tests.test_streak
"""
import asyncio
import datetime as dt
import os
import sys
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp())
os.environ["TGMT5_DATA"] = str(TMP / "data")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import streak as ST  # noqa: E402
from app.settings import DEFAULTS, SettingsStore, for_channel  # noqa: E402

PASSED = []


def check(cond, name, detail=""):
    if not cond:
        raise AssertionError(f"FALLITO: {name} {detail}")
    PASSED.append(name)


def bars_flat(t0, n, step, price, rng):
    """Candele piatte attorno a price con escursione rng."""
    return [(t0 + i * step, price, price + rng / 2, price - rng / 2, price) for i in range(n)]


def local_ts(y, mo, d, h, mi):
    from zoneinfo import ZoneInfo
    return dt.datetime(y, mo, d, h, mi, tzinfo=ZoneInfo("Europe/Rome")).timestamp()


def case(key, side="sell", sym="XAUUSD", open_t=100_000, close_t=103_600, entry=2000.0, po=2000.0, sl=2005.0,
         tps=(1990.0,), open_local=None):
    return {"key": str(key), "symbol": sym, "side": side, "entry": entry, "sl_signal": sl, "tps": list(tps),
            "price_open": po, "sl": sl, "close_px": sl, "open_t": open_t, "close_t": close_t, "signal_t": open_t,
            "open_local": open_local, "close_local": None}


def test_book():
    b = ST.StreakBook(TMP / "serie.json")
    check(b.record(-1, 1, "SL", {"a": 1}) is None and b.record(-1, 2, "SL") is None, "1° e 2° SL: niente avviso")
    check(b.record(-1, 2, "SL") is None and b.ch(-1)["n"] == 2, "stesso segnale (altro TP) conta una volta",
          b.ch(-1)["n"])
    check(b.record(-1, 3, "pareggio") is None and b.ch(-1)["n"] == 2, "pareggio: non cambia il conto")
    check(b.record(-2, 9, "SL") is None and b.ch(-2)["n"] == 1, "canali separati")
    check(b.record(-1, 4, "SL") == 3, "3° SL di fila: avviso")
    check(len(b.cases(-1)) == 3 and b.cases(-1)[0]["key"] == "1", "casi ricordati per l'analisi", b.cases(-1))
    check(b.record(-1, 5, "SL") is None and b.record(-1, 6, "SL") is None, "4° e 5°: niente avviso")
    check(b.record(-1, 7, "SL") == 6, "6° di fila: secondo avviso")
    b.record(-1, 8, "TP")
    check(b.ch(-1)["n"] == 0 and not b.cases(-1), "un TP azzera il conto")
    check(b.record(-1, 8, "SL") is None and b.ch(-1)["n"] == 0, "segnale già andato a TP1: lo SL degli altri TP non conta")
    b2 = ST.StreakBook(TMP / "serie.json")
    check(b2.ch(-2)["n"] == 1 and b2.results(-1)[-1] == 1, "salvato su disco")


def test_analyze():
    # SL stretti rispetto al movimento normale (ATR 10, SL a 5) e notizie USA
    m15 = {"XAUUSD": bars_flat(0, 400, 900, 2000, 10)}
    news_t = local_ts(2026, 3, 3, 14, 35)                # martedì 14:35 in Italia = 8:35 a New York
    cs = [case(1, open_t=200_000, open_local=news_t), case(2, open_t=250_000), case(3, open_t=300_000)]
    rs = ST.analyze(cs, {"m15": m15})
    keys = [r.key for r in rs]
    check("tight" in keys, "SL più stretti dell'ATR", keys)
    check("news" in keys and "14:30" in next(r.text for r in rs if r.key == "news"), "notizie USA delle 14:30", keys)
    check("insist" in keys, "3 SELL sullo stesso simbolo in poco tempo: insistenza", keys)
    check(rs == sorted(rs, key=lambda r: -r.score), "ordinati per evidenza")

    # entrate in ritardo: il prezzo era già andato avanti del 60% della distanza dallo SL
    cs = [case(1, side="buy", entry=2000, po=2006, sl=1990, tps=(2020,)),
          case(2, side="buy", entry=2000, po=2005, sl=1990, tps=(2020,), open_t=300_000),
          case(3, side="buy", entry=2000, po=2001, sl=1990, tps=(2020,), open_t=500_000)]
    rs = ST.analyze(cs, {})
    check(rs and rs[0].key == "late" and rs[0].who == "esecuzione", "entrate in ritardo: motivo principale", rs)
    check("👉 Il canale non è il problema" in ST.advice(rs), "consiglio: colpa dell'esecuzione")

    # SL preso e poi il prezzo va al TP (stop «per un soffio»)
    def path(t0, pts):
        return [(t0 + i * 60, p, p + 0.5, p - 0.5, p) for i, p in enumerate(pts)]
    cs, m1 = [], {}
    for k in range(3):
        t0 = 1_000_000 + k * 100_000
        c = case(k, side="buy", entry=2000, po=2000, sl=1995, tps=(2010,), open_t=t0, close_t=t0 + 600)
        cs.append(c)
        m1[str(k)] = path(t0, [2000, 1998, 1996, 1995, 1994.6, 1995, 1996, 1997, 1998, 1999, 2001, 2004, 2007,
                               2010, 2012])
    rs = ST.analyze(cs, {"m1": m1})
    check(rs[0].key == "hunted", "SL presi per un soffio, poi TP", [r.key for r in rs])
    # TP1 toccato e poi tornato allo SL, senza «Pareggio al TP1»
    m1 = {str(k): path(c["open_t"], [2000, 2004, 2010.2, 2006, 2000, 1996, 1994.8]) for k, c in enumerate(cs)}
    rs = ST.analyze(cs, {"m1": m1, "settings": {"be_on_tp1": False}})
    check("be" in [r.key for r in rs], "TP1 toccato e poi SL: consiglia il pareggio", [r.key for r in rs])
    rs = ST.analyze(cs, {"m1": m1, "settings": {"be_on_tp1": True}})
    check("be" not in [r.key for r in rs], "pareggio già acceso: non lo consiglia")

    # contro la tendenza (media a 50 ore)
    h1 = [(i * 3600, 2000 + i, 2000 + i + 1, 2000 + i - 1, 2000 + i) for i in range(200)]
    cs = [case(1, side="sell", open_t=150 * 3600), case(2, side="sell", open_t=180 * 3600),
          case(3, side="buy", open_t=190 * 3600)]
    rs = ST.analyze(cs, {"h1": {"XAUUSD": h1}})
    check("trend" in [r.key for r in rs], "SELL con il prezzo che sale: contro tendenza", [r.key for r in rs])

    # mercato agitato: ATR delle operazioni 2,5 volte quello dei giorni prima
    calm = bars_flat(0, 300, 900, 2000, 4)
    wild = bars_flat(300 * 900, 100, 900, 2000, 12)
    cs = [case(1, open_t=350 * 900, sl=2050), case(2, open_t=360 * 900, sl=2050, side="buy"),
          case(3, open_t=370 * 900, sl=1950)]
    rs = ST.analyze(cs, {"m15": {"XAUUSD": calm + wild}})
    check("volatile" in [r.key for r in rs], "mercato più agitato del solito", [r.key for r in rs])

    # storia nel Radar, risultati peggiori di prima, onestà, impostazioni
    cs = [case(1), case(2, open_t=900_000), case(3, open_t=2_000_000, side="buy")]
    rs = ST.analyze(cs, {"report": {"worst_streak": 5, "winrate": 62.0, "executed": 80, "days": 30}})
    check(rs and rs[0].key == "normal" and "👉 Rientra nella normalità" in ST.advice(rs), "per questo canale è normale")
    rs = ST.analyze(cs, {"report": {"worst_streak": 2, "winrate": 70.0, "executed": 80, "days": 30}})
    check(rs[0].key == "new" and "ti consiglio di smettere" in ST.advice(rs), "mai successo: allarme")
    rs = ST.analyze(cs, {"results": [1] * 14 + [1, 0, 1, 0, 0, 0, 1, 0, 0, 0]})
    check("worse" in [r.key for r in rs], "ultime 10 peggio di prima")
    rs = ST.analyze(cs, {"honesty": [{"kind": "deleted"}]})
    check("honesty" not in [r.key for r in rs], "il rilevatore di onestà non c'è più: nessun motivo «onestà»")
    rs = ST.analyze(cs, {"settings": {"sl_adjust_points": -50}})
    check(rs[0].key == "settings_sl" and "50 punti" in rs[0].text, "le tue impostazioni stringono lo SL")
    check("non trovo un motivo chiaro" in ST.advice([]).lower(), "nessun motivo: lo dice")
    msg = ST.message("Oro <VIP>", 3, rs)
    check("3 Stop Loss di fila" in msg and "&lt;VIP&gt;" in msg and "👉" in msg, "messaggio protetto e completo", msg)
    check("<" not in ST.plain(msg).replace("<VIP>", ""), "testo semplice per l'app")


class FakeSettings:
    def __init__(self):
        self.d = dict(DEFAULTS)

    def get(self):
        return dict(self.d)

    def update(self, ch):
        self.d.update(ch)

    def __getitem__(self, k):
        return self.d[k]


class FakeEngine:
    def __init__(self):
        self.settings = FakeSettings()
        self.bridge = None
        self.logs, self.alerts, self.sent = [], [], []
        eng = self

        class UI:
            def on_log(self, t, lvl="info"):
                eng.logs.append((t, lvl))

            def on_alert(self, info):
                eng.alerts.append(info)

        class N:
            async def send(self, text, s=None, buttons=None):
                eng.sent.append((text, buttons))
                return True
        self.ui, self.notifier = UI(), N()

    def mt5_connected(self):
        return False

    def settings_for(self, cid):
        return for_channel(self.settings.get(), cid)


async def run_watcher():
    eng = FakeEngine()
    w = ST.Watcher(eng, TMP / "serie2.json")
    eng.streak = w
    sig = {"channel": "Canale Oro", "chat_id": -5, "side": "sell", "symbol": "XAUUSD", "entry": 2000, "sl": 2005,
           "tps": [1990], "time": "2026-03-03T10:00:00"}
    for k in range(1, 4):
        p = {"ticket": 100 + k, "symbol": "XAUUSD", "side": "sell", "price_open": 2000, "sl": 2005, "tp": 1990}
        deals = [{"pos": 100 + k, "time": 1000 * k, "entry": 0, "price": 2000},
                 {"pos": 100 + k, "time": 1000 * k + 500, "entry": 1, "price": 2005}]
        await w.on_closed(p, "SL", -5.0, k, dict(sig), deals, 2005.0)
    for t in list(w.tasks):
        await t
    check(len(eng.sent) == 1 and "3 Stop Loss di fila" in eng.sent[0][0], "avviso su Telegram al 3° SL", eng.sent)
    check(eng.sent[0][1][0][0]["callback_data"] == "q:p:-5", "pulsante per smettere di copiarlo", eng.sent[0][1])
    check(eng.alerts and eng.alerts[0]["cid"] == -5 and "Stop Loss" in eng.alerts[0]["title"], "avviso nell'app",
          eng.alerts)
    check(any(lvl == "error" and "Stop Loss di fila" in t for t, lvl in eng.logs), "scritto nel registro")
    # SL spostato in guadagno: non è una perdita
    await w.on_closed({"ticket": 200, "symbol": "XAUUSD", "side": "sell", "price_open": 2000, "sl": 1995}, "SL",
                      3.0, 9, dict(sig), [], 1995.0)
    check(w.book.ch(-5)["n"] == 0, "SL in guadagno azzera la serie")
    # spento dalle impostazioni
    eng.settings.update({"streak_alert": False})
    for k in range(20, 23):
        await w.on_closed({"ticket": k, "symbol": "XAUUSD", "side": "sell", "price_open": 2000, "sl": 2005}, "SL",
                          -5.0, k, dict(sig), [], 2005.0)
    check(len(eng.sent) == 1, "avviso spento: niente messaggi")
    # pausa del canale
    ST.pause_channel(eng, -5, "prova")
    s = for_channel(eng.settings.get(), -5)
    check(s["channel_paused"] and not for_channel(eng.settings.get(), -6)["channel_paused"], "pausa solo di quel canale")
    check(ST.resume_channel(eng, -5) and not for_channel(eng.settings.get(), -5)["channel_paused"], "pausa tolta")


def test_engine_block():
    from app.engine import Engine
    store = SettingsStore(TMP / "s.json")
    store.update({"paused_channels": {"-7": {"since": "x"}}})
    s = for_channel(store.get(), -7)
    eng = Engine.__new__(Engine)
    eng.state, eng.day = None, None
    why = Engine._blocked_reason(eng, dict(s, days=list(range(7)), hours_enabled=False), "buy", "XAUUSD", "XAUUSD")
    check(why and "in pausa" in why, "segnale nuovo di un canale in pausa: non copiato", why)
    s2 = for_channel(store.get(), -8)
    check(Engine._blocked_reason(eng, dict(s2, days=list(range(7)), hours_enabled=False), "buy", "XAUUSD",
                                 "XAUUSD") is None, "gli altri canali sì")


def main():
    test_book()
    test_analyze()
    asyncio.run(run_watcher())
    test_engine_block()
    print(f"TUTTI I {len(PASSED)} TEST DELLA SERIE DI SL SUPERATI")


if __name__ == "__main__":
    main()
