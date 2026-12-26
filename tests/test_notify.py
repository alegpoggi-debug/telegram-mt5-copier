"""Test delle notifiche su Telegram (bot finto: nessun messaggio parte davvero).
QT_QPA_PLATFORM=offscreen python -m tests.test_notify
"""
import asyncio
import collections
import os
import sys
import tempfile
import time
import types
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
TMP = Path(tempfile.mkdtemp())
os.environ["TGMT5_DATA"] = str(TMP / "data")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import notifier  # noqa: E402
from app.engine import Engine  # noqa: E402
from app.settings import DEFAULTS  # noqa: E402
from tests.test_zone import FakeEA  # noqa: E402

PASSED = []
SENT = []
TOKEN = "123456789:ABCdefGhIJKlmNoPQRstuVWXyz_0123456"


def check(cond, name, detail=""):
    if not cond:
        raise AssertionError(f"FALLITO: {name} {detail}")
    PASSED.append(name)


def fake_post(token, method, data, timeout=15):
    if token != TOKEN:
        return {"ok": False, "description": "Unauthorized"}
    if method == "getMe":
        return {"ok": True, "result": {"username": "mio_copier_bot"}}
    if method == "getUpdates":
        return {"ok": True, "result": [{"message": {"chat": {"id": 4242, "type": "private"}}}]}
    SENT.append((method, dict(data)))
    return {"ok": True, "result": {}}


class UI:
    def __init__(self):
        self.logs = []

    def on_log(self, t, level="info"):
        self.logs.append((t, level))

    def on_status(self, st):
        pass


async def main():
    common = TMP / "Common/Files"
    ea = FakeEA(common)
    ea.write_state()
    ui = UI()
    eng = Engine(ui)
    eng.loop = asyncio.get_running_loop()
    eng.lock = asyncio.Lock()
    base = {k: v for k, v in DEFAULTS.items() if not k.startswith("tg_")}
    base.update(be_on_tp1=False, follow_breakeven=True)       # un pareggio solo: quello del canale
    base.update({"mt5_dir": str(common), "dry_run": False, "max_trades_per_symbol": 99, "max_open_trades": 99,
                 "max_total_lots": 99, "ignore_duplicates": False, "days": list(range(7)), "zone_wait": False,
                 "min_sl_distance_pips": 0, "fixed_lot": 0.03, "multi_tp_mode": "split"})
    eng.settings.update(base)
    eng.setup_bridge()
    eng.channels = {-1: "Canale <Oro> & Co"}
    eng.recent_ids = {-1: collections.deque(maxlen=50)}
    asyncio.create_task(ea.run())
    await asyncio.sleep(0.2)
    eng.state = eng.bridge.read_state()
    eng._track_day()
    eng.notifier.post = fake_post
    n = eng.notifier

    # ---- non collegato: non manda niente, nessun errore
    ea.bid, ea.ask = 2347.80, 2348.00
    await eng._handle(types.SimpleNamespace(id=1, message="BUY GOLD 2348 SL 2340 TP 2360", reply_to_msg_id=None), -1, False)
    check(not SENT, "senza bot collegato non manda niente")

    # ---- collegamento del bot
    try:
        await n.connect("999:sbagliato_______________________")
        check(False, "codice sbagliato rifiutato")
    except RuntimeError as e:
        check("non valido" in str(e), "codice sbagliato: spiegazione chiara", str(e))
    name = await n.connect(TOKEN)
    s = eng.settings.get()
    check(name == "mio_copier_bot" and s["notify_chat_id"] == "4242" and s["notify_enabled"], "bot collegato", s["notify_chat_id"])
    check(SENT and "Notifiche collegate" in SENT[-1][1]["text"] and SENT[-1][1]["chat_id"] == "4242",
          "messaggio di prova inviato")
    SENT.clear()

    # ---- operazione aperta: dettagli + messaggio del canale
    ea.positions.clear()
    await asyncio.sleep(0.1)
    eng.state = eng.bridge.read_state()
    text = "XAUUSD BUY NOW 2348\nSL 2340\nTP 2355\nTP 2360 <forte>"
    await eng._handle(types.SimpleNamespace(id=2, message=text, reply_to_msg_id=None), -1, False)
    check(len(SENT) == 1, "un solo messaggio per segnale (anche con più TP)", len(SENT))
    t = SENT[-1][1]["text"]
    check("Aperta BUY XAUUSD" in t and "Lotti: 0,06 (2 posizioni)" in t and "SL 2.340,00" in t and "TP 2.355,00 / 2.360,00" in t,
          "dettagli dell'apertura", t)
    check("Canale &lt;Oro&gt; &amp; Co" in t and "<blockquote>" in t and "&lt;forte&gt;" in t,
          "messaggio del canale allegato (testo protetto)", t)
    check(SENT[-1][1]["parse_mode"] == "HTML", "formattazione")

    # ---- operazione chiusa: risultato esatto dal ponte e motivo
    await asyncio.sleep(0.1)
    eng.state = eng.bridge.read_state()
    await n.check_closed()                       # primo giro: ricorda le posizioni
    tickets = sorted(ea.positions)
    SENT.clear()
    deals = [{"ticket": 1, "pos": tickets[0], "time": int(time.time()), "type": 0, "entry": 0, "price": 2348.0,
              "volume": 0.03, "profit": -0.21, "symbol": "XAUUSD.m", "magic": eng.settings["magic"], "comment": "TG#1"},
             {"ticket": 2, "pos": tickets[0], "time": int(time.time()), "type": 1, "entry": 1, "price": 2355.0,
              "volume": 0.03, "profit": 21.0, "symbol": "XAUUSD.m", "magic": eng.settings["magic"], "comment": "[tp 2355]"}]

    async def fake_deals(days):
        return deals, int(time.time())
    n._deals = fake_deals
    ea.positions[tickets[0]]["price"] = ea.positions[tickets[0]]["price"]
    del ea.positions[tickets[0]]
    ea.bid, ea.ask = 2355.0, 2355.2
    await asyncio.sleep(0.1)
    eng.state = eng.bridge.read_state()
    await n.check_closed()
    check(len(SENT) == 1, "una notifica per la posizione chiusa", len(SENT))
    t = SENT[-1][1]["text"]
    check("Chiusa BUY XAUUSD.m +20,79 €" in t and "(TP)" in t and "Canale &lt;Oro&gt;" in t,
          "risultato esatto (commissioni comprese) e motivo", t)
    # senza storico dal ponte: risultato approssimato, dichiarato
    SENT.clear()

    async def no_deals(days):
        return [], 0
    n._deals = no_deals
    del ea.positions[tickets[1]]
    await asyncio.sleep(0.1)
    eng.state = eng.bridge.read_state()
    await n.check_closed()
    check(SENT and "circa" in SENT[-1][1]["text"], "senza storico: «circa»", SENT and SENT[-1][1]["text"])

    # ---- riepilogo della giornata: all'ora scelta, una volta sola
    SENT.clear()
    n._deals = fake_deals
    eng.settings.update({"notify_summary_time": "00:00"})
    await n.tick()
    await n.tick()
    sums = [x for x in SENT if "Riepilogo di oggi" in x[1]["text"]]
    check(len(sums) == 1, "riepilogo inviato una volta al giorno", len(sums))
    t = sums[0][1]["text"]
    check("Operazioni aperte oggi: 1" in t and "Chiuse: 1 (1 vinte, 0 perse)" in t and "+20,79 €" in t
          and "Guadagno della giornata" in t and "Nessuna operazione aperta" in t, "contenuto del riepilogo", t)
    # con operazioni aperte: elenco con il loro messaggio
    SENT.clear()
    await eng._handle(types.SimpleNamespace(id=3, message="SELL GOLD 2356 SL 2365 TP 2340", reply_to_msg_id=None), -1, False)
    await asyncio.sleep(0.1)
    eng.state = eng.bridge.read_state()
    ok = await n.summary(force=True)
    t = SENT[-1][1]["text"]
    check(ok and "Operazioni ancora aperte (1)" in t and "SELL" in t and "SELL GOLD 2356" in t, "aperte nel riepilogo", t)

    # ---- riepilogo come video (con il componente video vero, se c'è)
    from app import video as V
    if V.installed():
        from PySide6.QtGui import QGuiApplication
        _qapp = QGuiApplication.instance() or QGuiApplication([])
        VIDS = []

        def fake_video(token, chat_id, path, caption, timeout=120):
            VIDS.append((path, caption, Path(path).stat().st_size))
            return {"ok": True}
        n.post_video = fake_video
        data = await n.day_data()
        check(data["closed"] == 1 and data["wins"] == 1 and data["trades"][0]["symbol"] == "XAUUSD.m"
              and data["curve"][-1] > 20 and data["best_channel"], "dati della giornata per il video", data)
        SENT.clear()
        ok = await n.video_summary(force=True)
        check(ok and VIDS and VIDS[0][2] > 100_000 and "La tua giornata" in VIDS[0][1], "video mandato su Telegram",
              VIDS)
        import av
        with av.open(str(VIDS[0][0])) as c:
            kinds = sorted(s.type for s in c.streams)
            dur = float(c.streams.video[0].duration * c.streams.video[0].time_base)
        check(kinds == ["audio", "video"] and 20 <= dur <= 25, "video mp4 con audio, circa 23 secondi", (kinds, dur))
        check(not SENT, "con il video non arriva anche il testo")
        # se il video non riesce: arriva il riepilogo scritto
        real = V.render
        V.render = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("rotto"))
        ok = await n.video_summary(force=True)
        V.render = real
        check(ok and SENT and "Riepilogo di oggi" in SENT[-1][1]["text"], "video rotto: riepilogo scritto")
        # all'ora scelta, in sottofondo (il ciclo del programma non si ferma)
        notifier.STATE.unlink(missing_ok=True)
        eng.settings.update({"notify_summary_format": "video", "notify_summary_time": "00:00"})
        VIDS.clear()
        t0 = time.time()
        await n.tick()
        check(time.time() - t0 < 2, "il video non blocca il ciclo del programma", time.time() - t0)
        await n._video_task
        check(len(VIDS) == 1, "video della sera inviato una volta")
        await n.tick()
        check(len(VIDS) == 1, "non due volte nello stesso giorno")
        eng.settings.update({"notify_summary_format": "text"})
    else:
        print("  (componente video non installato: prova del video saltata)")

    # ---- scelte: niente notifica di apertura se spenta
    SENT.clear()
    eng.settings.update({"notify_open": False})
    await eng._handle(types.SimpleNamespace(id=4, message="BUY GOLD 2356 SL 2345 TP 2370", reply_to_msg_id=None), -1, False)
    check(not SENT, "notifica di apertura spenta")
    eng.settings.update({"notify_open": True})

    # ---- errore di rete: il programma continua, avviso una sola volta
    def broken(*a, **k):
        raise OSError("rete assente")
    eng.notifier.post = broken
    n_logs = len(ui.logs)
    opens0 = len([c for c in ea.received if c["action"] == "OPEN"])
    await eng._handle(types.SimpleNamespace(id=5, message="BUY GOLD 2357 SL 2345 TP 2370", reply_to_msg_id=None), -1, False)
    await eng._handle(types.SimpleNamespace(id=6, message="BUY GOLD 2358 SL 2345 TP 2371", reply_to_msg_id=None), -1, False)
    opens1 = len([c for c in ea.received if c["action"] == "OPEN"])
    warns = [x for x in ui.logs[n_logs:] if "Notifica Telegram non inviata" in x[0]]
    check(opens1 == opens0 + 2 and len(warns) == 1, "senza rete le operazioni si aprono lo stesso, un solo avviso",
          (opens1 - opens0, len(warns)))

    # ---- formati
    check(notifier.money(1234.5) == "+1.234,50 €" and notifier.money(-3.2, "USD") == "−3,20 $", "importi in italiano")
    print(f"TUTTI I {len(PASSED)} TEST DELLE NOTIFICHE SUPERATI")
    os._exit(0)


if __name__ == "__main__":
    asyncio.run(main())
