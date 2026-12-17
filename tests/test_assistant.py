"""Test dell'assistente su Telegram (bot finto, MetaTrader simulato: nessun messaggio parte davvero).
QT_QPA_PLATFORM=offscreen python -m tests.test_assistant
"""
import collections
import datetime as dt
import json
import math
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
TMP = Path(tempfile.mkdtemp())
os.environ["TGMT5_DATA"] = str(TMP / "data")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import telethon  # noqa: E402,F401
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app import assistant as A  # noqa: E402
from app.bridge import _parse_kv  # noqa: E402
from app.chart import ChartPhotos  # noqa: E402
from app.engine import Engine  # noqa: E402

PASSED = []
TOKEN = "123456789:ABCdefGhIJKlmNoPQRstuVWXyz_0123456"
CHAT = 4242
M = 770077
NOW = 1763550000 // 86400 * 86400 + 15 * 3600       # "ora del broker": oggi alle 15:00
TF = {"M1": 60, "M5": 300, "M15": 900, "M30": 1800, "H1": 3600, "H4": 14400, "D1": 86400}


def check(cond, name, detail=""):
    if not cond:
        raise AssertionError(f"FALLITO: {name} {detail}")
    PASSED.append(name)


def wait_until(cond, timeout=8.0):
    end = time.time() + timeout
    while time.time() < end:
        QTest.qWait(30)
        if cond():
            return True
    return False


def price_at(t):
    return 2000 + 8 * math.sin(t / 5000) + 3 * math.sin(t / 700)


class FakeEA(threading.Thread):
    """Ponte simulato: stato, HISTORY, RATES, CLOSE, MODIFY."""

    def __init__(self, d: Path):
        super().__init__(daemon=True)
        self.dir = d / "TGBridge"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.positions, self.deals, self.received = {}, [], []
        self.lock = threading.Lock()
        self.ver = 200                  # 210 = ponte nuovo (nome del conto, leva, screenshot)

    def state(self):
        lines = ["account|555|0|10000.00|10123.40|EUR|9000.00|Demo-Server" + (
            "|Mario Rossi|IC Markets Ltd|500|250.00|4049.36|8.20" if self.ver >= 210 else ""), "time|x",
            "sym|XAUUSD|0.01|2|1|0|0"] + (["ver|210"] if self.ver >= 210 else [])
        with self.lock:
            for t, p in self.positions.items():
                lines.append(f"pos|{t}|{p['symbol']}|{0 if p['side'] == 'buy' else 1}|{p['volume']}|{p['price']}|"
                             f"{p['sl']}|{p['tp']}|{p['profit']}|{M}|TG#{p['key']}|{price_at(NOW):.2f}")
        tmp = self.dir / "state.tmp"
        tmp.write_text("\r\n".join(lines) + "\r\n")
        os.replace(tmp, self.dir / "state.txt")

    def run(self):
        while True:
            for f in sorted(self.dir.glob("cmd_*.txt")):
                kv = _parse_kv(f.read_text())
                f.unlink()
                self.received.append(kv)
                cid = f.name[4:-4]
                res = self.handle(kv, cid)
                tmp = self.dir / f"rtmp_{cid}"
                tmp.write_text("\r\n".join(f"{k}={v}" for k, v in res.items()) + "\r\n")
                os.replace(tmp, self.dir / f"res_{cid}.txt")
            self.state()
            time.sleep(0.02)

    def handle(self, kv, cid):
        a = kv["action"]
        if a == "RATES":
            sec = TF[kv["tf"]]
            start = int(kv["from"]) // sec * sec
            stop = int(kv["to"]) or NOW
            lines, t = [], start
            while t <= stop and len(lines) < 3000:
                o, c = price_at(t), price_at(t + sec)
                lines.append(f"{t}|{o:.2f}|{max(o, c) + 0.6:.2f}|{min(o, c) - 0.6:.2f}|{c:.2f}")
                t += sec
            (self.dir / f"data_{cid}.txt").write_text("\r\n".join(lines) + "\r\n")
            return {"ok": 1, "msg": f"data_{cid}.txt", "price": NOW}
        if a == "HISTORY":
            lines = [f"deal|{'|'.join(map(str, d))}" for d in self.deals]
            (self.dir / f"data_{cid}.txt").write_text("\r\n".join(lines) + "\r\n")
            return {"ok": 1, "msg": f"data_{cid}.txt", "price": NOW}
        if a == "SHOT":
            if self.ver < 210:
                return {"ok": 0, "msg": "azione sconosciuta: SHOT"}
            (self.dir / f"data_{cid}.png").write_bytes(b"\x89PNG-finto-" + cid.encode())
            return {"ok": 1, "msg": f"data_{cid}.png;{kv.get('symbol') or 'EURUSD'};"
                                    f"{ {'M1': 60, 'M5': 300, 'H1': 3600}.get(kv.get('tf'), 900)}", "price": NOW}
        if a == "SPEC":
            (self.dir / f"data_{cid}.txt").write_text("tick_value=1.0\r\ntick_size=0.01\r\npoint=0.01\r\n")
            return {"ok": 1, "msg": f"data_{cid}.txt", "price": NOW}
        if a == "QUOTE":
            if not kv.get("symbol", "").startswith("XAU"):
                return {"ok": 0, "msg": "simbolo sconosciuto"}
            return {"ok": 1, "price": 2000.10, "msg": "ask:2000.35 point:0.01000000"}
        if a == "CLOSE":
            with self.lock:
                self.positions.pop(int(kv["ticket"]), None)
            return {"ok": 1, "msg": "done", "retcode": 10009}
        if a == "MODIFY":
            with self.lock:
                p = self.positions.get(int(kv["ticket"]))
                if p and float(kv["sl"]) >= 0:
                    p["sl"] = float(kv["sl"])
            return {"ok": 1, "msg": "done", "retcode": 10009}
        return {"ok": 0, "msg": "?"}


class UI:
    def __init__(self):
        self.logs = []

    def on_log(self, t, level="info"):
        self.logs.append((t, level))

    def on_status(self, st):
        pass


INBOX = collections.deque()       # messaggi "scritti dall'utente" che il bot finto restituisce
SENT, PHOTOS, MEDIA = [], [], []
UID = [100]


def fake_post(token, method, data, timeout=15):
    if token != TOKEN:
        return {"ok": False, "description": "Unauthorized"}
    if method == "getUpdates":
        off = data.get("offset")
        out = [u for u in list(INBOX) if off is None or u["update_id"] >= off]
        if not out:
            time.sleep(0.05)
        return {"ok": True, "result": out}
    SENT.append((method, dict(data)))
    if method == "getFile":
        return {"ok": True, "result": {"file_path": f"voice/{data['file_id']}.oga"}}
    return {"ok": True, "result": {"message_id": len(SENT)}}


def fake_photo(token, chat_id, png, caption, markup=None, timeout=40):
    PHOTOS.append((png, caption, markup))
    return {"ok": True, "result": {"message_id": 900 + len(PHOTOS)}}


def fake_media(token, chat_id, message_id, png, caption, markup=None, timeout=40):
    MEDIA.append((message_id, png, caption, markup))
    return {"ok": True}


def write(text, chat=CHAT):
    UID[0] += 1
    INBOX.append({"update_id": UID[0], "message": {"chat": {"id": chat, "type": "private"}, "date": int(time.time()),
                                                   "text": text}})


def forward(text, chan_id, title, photo=False):
    """Un messaggio inoltrato al bot da un canale (come lo manda Telegram)."""
    UID[0] += 1
    m = {"chat": {"id": CHAT, "type": "private"}, "date": int(time.time()),
         "forward_origin": {"type": "channel", "chat": {"id": chan_id, "title": title, "type": "channel"},
                            "message_id": 77, "date": int(time.time()) - 60}}
    if photo:
        m["photo"] = [{"file_id": "f1", "width": 90, "height": 90}]
        if text:
            m["caption"] = text
    else:
        m["text"] = text
    INBOX.append({"update_id": UID[0], "message": m})


def speak(file_id, duration=3):
    UID[0] += 1
    INBOX.append({"update_id": UID[0], "message": {"chat": {"id": CHAT, "type": "private"}, "date": int(time.time()),
                                                   "voice": {"file_id": file_id, "duration": duration}}})


def press(data, message_id=77):
    UID[0] += 1
    INBOX.append({"update_id": UID[0], "callback_query": {"id": f"q{UID[0]}", "data": data,
                                                          "message": {"message_id": message_id, "chat": {"id": CHAT}}}})


def texts(since=0, method="sendMessage"):
    return [d["text"] for m, d in SENT[since:] if m == method]


def auto(d) -> bool:
    """Notifica automatica del programma (non una risposta): operazione chiusa o riepilogo della sera (dopo le 22 le
    prove la vedono arrivare in mezzo)."""
    t = d.get("text", "")
    return "<b>Chiusa " in t or "<b>Riepilogo di oggi</b>" in t


def reply(text, method="sendMessage"):
    """Scrive al bot e aspetta la risposta. Ritorna (testo, dati)."""
    n = len(SENT)
    write(text)

    def mine(m, d):     # le notifiche automatiche («Chiusa …», il riepilogo della sera) possono arrivare in mezzo
        return m == method and not auto(d)
    ok = wait_until(lambda: any(mine(m, d) for m, d in SENT[n:]))
    check(ok, f"risposta a «{text}»", [m for m, _ in SENT[n:]])
    m, d = next((m, d) for m, d in SENT[n:] if mine(m, d))
    return d.get("text", ""), d


def replies(text, n_msgs, method="sendMessage"):
    """Scrive al bot e aspetta n risposte (per i messaggi con più domande)."""
    n = len(SENT)
    write(text)
    ok = wait_until(lambda: len([1 for m, d in SENT[n:] if m == method and not auto(d)]) >= n_msgs)
    check(ok, f"{n_msgs} risposte a «{text}»", [d.get("text", "")[:40] for _m, d in SENT[n:]])
    return [d.get("text", "") for m, d in SENT[n:] if m == method and not auto(d)]


def main():
    # ------------------------------------------------ 1) capire le frasi (i casi completi sono in test_brain)
    cases = {"ciao": "greet", "com'è andata oggi?": "report", "operazioni aperte": "positions", "chiudi tutto": "close",
             "fammi vedere l'ultima operazione": "chart", "pausa": "pause", "asdfgh": "unknown"}
    wrong = {k: (A.understand(k), v) for k, v in cases.items() if A.understand(k) != v}
    check(not wrong, "capisce le frasi scritte normalmente", wrong)

    # ------------------------------------------------ 2) programma avviato con MetaTrader simulato
    app = QApplication.instance() or QApplication([])
    ea = FakeEA(TMP / "Common/Files")
    ea.positions = {
        5001: dict(symbol="XAUUSD", side="buy", volume=0.03, price=2001.5, sl=1990.0, tp=2015.0, profit=12.3, key=7),
        5002: dict(symbol="XAUUSD", side="sell", volume=0.03, price=2006.0, sl=2015.0, tp=1995.0, profit=-4.1, key=8),
    }
    ea.deals = [  # ticket, pos, time, type, entry, price, vol, profit, symbol, magic, comment
        (1, 4001, NOW - 3 * 86400, 0, 0, 1990.0, 0.03, -0.2, "XAUUSD", M, "TG#1"),
        (2, 4001, NOW - 3 * 86400 + 3600, 1, 1, 2000.0, 0.03, 30.0, "XAUUSD", 0, "[tp 2000]"),
        (3, 4002, NOW - 2 * 3600, 1, 0, 2004.0, 0.03, -0.2, "XAUUSD", M, "TG#2"),
        (4, 4002, NOW - 3600, 0, 1, 2010.0, 0.03, -18.0, "XAUUSD", 0, "[sl 2010]"),
        (5, 4003, NOW - 2 * 3600, 0, 0, 1.0800, 0.10, 0.0, "EURUSD", 123, "manuale"),   # non del programma
        (6, 4003, NOW - 3000, 1, 1, 1.0810, 0.10, 9.0, "EURUSD", 123, ""),
        (7, 5001, NOW - 1800, 0, 0, 2001.5, 0.03, -0.2, "XAUUSD", M, "TG#7"),
        (8, 5002, NOW - 1200, 1, 0, 2006.0, 0.03, -0.2, "XAUUSD", M, "TG#8"),
        # operazioni più vecchie (40-60 giorni fa): servono alle analisi su 90 giorni e all'anno
        (11, 3001, NOW - 40 * 86400 - 18000, 0, 0, 1980.0, 0.03, 0.0, "XAUUSD", M, "TG#11"),
        (12, 3001, NOW - 40 * 86400 - 10800, 1, 1, 1995.0, 0.03, 15.0, "XAUUSD", 0, "[tp 1995]"),
        (13, 3002, NOW - 45 * 86400 - 3600, 1, 0, 1990.0, 0.03, 0.0, "XAUUSD", M, "TG#12"),
        (14, 3002, NOW - 45 * 86400, 0, 1, 1993.5, 0.03, -10.0, "XAUUSD", 0, "[sl 1993.5]"),
        (15, 3003, NOW - 50 * 86400 - 7200, 0, 0, 1970.0, 0.03, 0.0, "XAUUSD", M, "TG#13"),
        (16, 3003, NOW - 50 * 86400, 1, 1, 1977.0, 0.03, 22.0, "XAUUSD", 0, "[tp 1977]"),
        (17, 3004, NOW - 55 * 86400 - 7200, 0, 0, 1960.0, 0.03, 0.0, "XAUUSD", M, "TG#14"),
        (18, 3004, NOW - 55 * 86400, 1, 1, 1961.7, 0.03, 5.0, "XAUUSD", 0, ""),
        (19, 3005, NOW - 60 * 86400 - 7200, 1, 0, 1950.0, 0.03, 0.0, "XAUUSD", M, "TG#15"),
        (20, 3005, NOW - 60 * 86400, 0, 1, 1946.0, 0.03, 12.0, "XAUUSD", 0, "[tp 1946]"),
    ]
    ea.start()
    ui = UI()
    eng = Engine(ui)
    eng.settings.update({"mt5_dir": str(TMP / "Common/Files"), "dry_run": False, "magic": M,
                         "notify_enabled": True, "notify_bot_token": TOKEN, "notify_chat_id": str(CHAT)})
    eng.db.data = {"next_key": 9, "signals": {
        "7": {"channel": "Canale Oro VIP", "text": "BUY GOLD 2001", "tickets": [5001], "chat_id": -1},
        "8": {"channel": "Segnali Pro", "text": "SELL GOLD 2006", "tickets": [5002], "chat_id": -1},
        "1": {"channel": "Canale Oro VIP", "tickets": [4001], "chat_id": -1}, "2": {"channel": "Segnali Pro", "tickets": [4002], "chat_id": -1},
        "11": {"channel": "Canale Oro VIP", "tickets": [3001], "chat_id": -1},
        "12": {"channel": "Segnali Pro", "tickets": [3002], "chat_id": -1},
        "13": {"channel": "Canale Oro VIP", "tickets": [3003], "chat_id": -1},
        "14": {"channel": "Segnali Pro", "tickets": [3004], "chat_id": -1},
        "15": {"channel": "Segnali Pro", "tickets": [3005], "chat_id": -1}}}
    # ---- Radar e «Migliora impostazioni» salvati sul disco, come li salva l'app
    from app import optimizer as O, radar as R
    eng.settings.update({"radar_channels": [{"id": -100, "name": "Segnali Pro"}, {"id": -300, "name": "Oro Radar Club"}]})
    R.save_prefs(lot=0.1, commission=0.0)
    now_l = int(time.time())

    def rsig(i, status, pts, hours_ago):
        t = now_l - hours_ago * 3600
        return R.RSignal(msg_id=i, t=t, symbol="XAUUSD", side="buy", otype="MARKET", entry=2000.0, entry2=None,
                         sl=1990.0, tps=[2010.0], text="BUY GOLD 2000", status=status, points=pts, entry_t=t,
                         exit_t=t + 3600, vpp=1.0, vpp_acc=1.0)
    gen = (dt.datetime.now() - dt.timedelta(hours=2)).strftime("%d/%m/%Y %H:%M")
    R.save_report(R.Report(-100, "Segnali Pro", 30, gen,
                           [rsig(1, "vinto", 500, 30), rsig(2, "perso", -300, 60), rsig(3, "vinto", 400, 90),
                            rsig(4, "ignorato: doppione", 0, 100), rsig(5, "senza prezzi", 0, 120)],
                           [], {"duplicates": 1}, [], currency="EUR", usd_to_acc=1.0, precise=True))
    R.save_report(R.Report(-300, "Oro Radar Club", 30, gen, [rsig(1, "vinto", 1000, 40)], [], {}, [],
                           currency="EUR", usd_to_acc=1.0, precise=True))
    cur_cfg = {"multi_tp_mode": "split", "tp_index": 1, "be_on_tp1": False, "lot_split": "", "zone_wait": False,
               "zone_margin_points": 0, "zone_wait_seconds": 15, "be_after_points": 0, "tp_hit_action": "none",
               "min_sl_distance_pips": 40}
    best_cfg = dict(cur_cfg, zone_wait=True, zone_margin_points=500, zone_wait_seconds=7200)
    O.save_result(-100, {"current": {"cfg": cur_cfg, "m": {"tot": 59.84, "dd": 30.0, "n": 3}},
                         "picks": {"consigliata": {"cfg": best_cfg, "m": {"tot": 89.76, "dd": 10.0, "n": 3}}},
                         "tested": 1234, "weeks": 13}, {"saved_at": "28/11/2026 10:00", "lot": 0.1})
    eng.notifier.post = fake_post
    eng.assistant.post_photo = fake_photo
    eng.assistant.post_media = fake_media
    photos = ChartPhotos()
    eng.assistant.renderer = photos
    eng.start()
    check(wait_until(lambda: eng.mt5_connected() and len(eng.my_positions()) == 2), "MetaTrader simulato collegato")

    # ------------------------------------------------ 3) privato: gli sconosciuti non ricevono niente
    write("ciao", chat=999)
    write("operazioni aperte", chat=999)
    QTest.qWait(600)
    check(not SENT, "risponde solo alla tua chat", SENT)

    # ------------------------------------------------ 4) conversazione
    t, d = reply("ciao")
    check("aiuto" in t and "oggi sei a" in t and "2 operazioni aperte" in t and "keyboard" in d.get("reply_markup", ""),
          "saluto con la situazione e i pulsanti del menu", t)
    t, _d = reply("tutto ok?")
    check("MetaTrader: collegato" in t and "Operazioni aperte: 2" in t, "stato del programma", t)
    t, _d = reply("quanto ho sul conto?")
    check("10.123,40 EUR" in t and "Demo" in t and "Margine libero: 9.000,00" in t, "conto", t)
    t, _d = reply("com'è andata oggi?")
    check("Resoconto di oggi" in t and "chiuse: 1" in t and "−18,20 €" in t and "Ancora aperte: 2" in t,
          "resoconto di oggi (solo le operazioni del programma)", t)
    t, _d = reply("resoconto della settimana")
    check("della settimana" in t and "chiuse: 2" in t and "+11,60 €" in t and "50% vinte" in t
          and "Canale Oro VIP: +29,80 €" in t and "Segnali Pro: −18,20 €" in t, "resoconto della settimana con i canali", t)
    t, d = reply("operazioni aperte")
    kb = d.get("reply_markup", "")
    check("Operazioni aperte (2)" in t and "+8,20 €" in t and "Canale Oro VIP" in t and "g:5001" in kb
          and "c:5002" in kb and "b:all" in kb and "c:all" in kb, "elenco delle aperte con i pulsanti", t)
    t, d = reply("ultime operazioni chiuse")
    check("Ultime operazioni chiuse" in t and "(SL)" in t and "(TP)" in t and "EURUSD" not in t, "storico", t)

    # ------------------------------------------------ 4v) messaggi vocali
    from app import voice as V
    V.installed, V.model_ready = (lambda: True), (lambda: True)
    heard = {"v1": "Quanto ho sul conto?", "v2": "", "v3": "chiudi tutto"}
    eng.assistant.fetch_file = lambda url: b"OggS-finto-" + url.encode()
    eng.assistant.transcribe = lambda path: heard[path.read_bytes().decode().split("/")[-1].split(".")[0]]
    n = len(SENT)
    speak("v1")
    check(wait_until(lambda: any("10.123,40 EUR" in x for x in texts(n))), "vocale: capito e risposto", texts(n))
    check(any("«Quanto ho sul conto?»" in x for x in texts(n)), "vocale: ti fa vedere cosa ha capito", texts(n))
    check(any(m == "getFile" and d["file_id"] == "v1" for m, d in SENT[n:]), "vocale scaricato da Telegram")
    check(not list((TMP / "data").glob("vocale_*")), "vocale: il file temporaneo viene cancellato")
    n = len(SENT)
    speak("v2")
    check(wait_until(lambda: any("Non ho sentito niente" in x for x in texts(n))), "vocale vuoto: lo dice", texts(n))
    n = len(SENT)
    speak("v3")
    check(wait_until(lambda: any("y:" in d.get("reply_markup", "") for m, d in SENT[n:] if m == "sendMessage")),
          "vocale «chiudi tutto»: chiede conferma come sempre", texts(n))
    check(not [c for c in ea.received if c["action"] == "CLOSE"], "vocale: niente chiuso senza conferma")
    n = len(SENT)
    speak("v4", duration=400)
    check(wait_until(lambda: any("più corto" in x for x in texts(n))), "vocale troppo lungo: lo dice", texts(n))
    n = len(SENT)
    write("no")
    check(wait_until(lambda: any("Annullato" in x for x in texts(n))), "«no» dopo il vocale annulla")

    # ------------------------------------------------ 4a) conto, screenshot di MetaTrader, quanto rischio
    t, _d = reply("come si chiama il conto?")
    check("Conto Demo 555" in t and "aggiorna il ponte" in t and "Intestato" not in t,
          "ponte vecchio: il conto c'è, e spiega come vedere anche nome e leva", t)
    np_ = len(PHOTOS)
    t, _d = reply("mandami uno screenshot")
    check("aggiorna il ponte" in t and not any(c["action"] == "SHOT" for c in ea.received),
          "ponte vecchio: niente screenshot, spiega come aggiornarlo", t)
    check(wait_until(lambda: len(PHOTOS) > np_), "… e intanto manda il grafico disegnato dal programma")
    t, _d = reply("quanto rischio adesso?")
    check("−61,50 €" in t and "Se prendessero tutti lo stop loss" in t, "quanto rischio: ricavato dal profitto", t)
    ea.ver = 210
    check(wait_until(lambda: (eng.state or {}).get("ea_version") == 210), "ponte nuovo letto")
    t, _d = reply("come si chiama il conto?")
    check("Intestato a: <b>Mario Rossi</b>" in t and "IC Markets Ltd" in t and "Leva: 1:500" in t
          and "Demo-Server" in t and "250,00" in t and "aggiorna il ponte" not in t, "nome, broker e leva del conto", t)
    t, _d = reply("quanti soldi ho sopra")
    check("10.123,40 EUR" in t, "«quanti soldi ho sopra» = il conto", t)
    np_ = len(PHOTOS)
    write("screenshot dell'oro a 5 minuti")
    check(wait_until(lambda: len(PHOTOS) > np_), "screenshot mandato")
    png, cap, mk = PHOTOS[-1]
    shot = [c for c in ea.received if c["action"] == "SHOT"][-1]
    check(png.startswith(b"\x89PNG") and "📸" in cap and "XAUUSD M5" in cap and "+8,20 €" in cap
          and "s:live" in json.dumps(mk) and "s:r" in json.dumps(mk), "foto di MetaTrader con conto e pulsanti", cap)
    check(shot["symbol"] == "XAUUSD" and shot["tf"] == "M5", "chiede al ponte il grafico giusto", shot)
    np_ = len(PHOTOS)
    write("mi fai vedere metatrader")
    check(wait_until(lambda: len(PHOTOS) > np_), "«mi fai vedere metatrader» = screenshot")
    eng.assistant.LIVE_EVERY, eng.assistant.LIVE_FOR = 0.3, 30
    nm = len(MEDIA)
    press("s:live", message_id=901)
    check(wait_until(lambda: len(MEDIA) >= nm + 3), "in diretta: la foto si aggiorna da sola")
    check(all(m[0] == 901 and "In diretta" in m[2] and "s:stop" in json.dumps(m[3]) for m in MEDIA[nm:nm + 3]),
          "in diretta: stesso messaggio, con «Ferma»", MEDIA[nm][2])
    press("s:stop", message_id=901)
    check(wait_until(lambda: "s:live" in json.dumps(MEDIA[-1][3])), "«Ferma»: torna ai pulsanti normali")
    QTest.qWait(800)
    nm = len(MEDIA)
    QTest.qWait(800)
    check(len(MEDIA) == nm, "dopo «Ferma» non si aggiorna più")
    eng.assistant.LIVE_FOR = 1.0
    press("s:live", message_id=901)
    check(wait_until(lambda: len(MEDIA) > nm + 1 and "s:live" in json.dumps(MEDIA[-1][3]) and eng.assistant.live is None),
          "la diretta finisce da sola dopo il tempo stabilito")
    nm = len(MEDIA)
    press("s:tf:H1", message_id=901)
    check(wait_until(lambda: len(MEDIA) > nm) and " H1 " in MEDIA[-1][2], "pulsante del periodo: H1", MEDIA[-1][2])
    t, _d = reply("quanto rischio adesso?")
    check("−61,50 €" in t and "0,6% del saldo" in t, "quanto rischio: dal valore del contratto", t)
    t, _d = reply("com'è andata oggi?")
    t, _d = reply("e quanto vale l'oro?")
    check("2.000,10" in t, "«e quanto vale l'oro?» dopo il resoconto: il prezzo, non il resoconto", t)
    ea.ver = 200
    check(wait_until(lambda: (eng.state or {}).get("ea_version") == 200), "di nuovo il ponte vecchio")

    # ------------------------------------------------ 4b) domande di ogni tipo e discorso che continua
    eng.journal.append({"t": time.time() - 600, "channel": "Segnali Pro", "text": "BUY GOLD 1999 SL 1990 TP 2010",
                        "kind": "signal", "reading": "SEGNALE BUY", "edited": False,
                        "results": ["NON eseguito: prezzo troppo vicino allo Stop Loss (35 pips, minimo 40)"]})
    t, _d = reply("e ieri?")
    check("Resoconto di ieri" in t, "«e ieri?» continua il resoconto", t)
    t, _d = reply("resoconto della settimana")
    t, _d = reply("e l'oro?")
    check("della settimana" in t and "su 🥇 Oro (XAUUSD)" in t, "«e l'oro?»: stesso periodo, solo l'oro", t)
    t, _d = reply("scusa mi dici le operazoni aperet per favore?")
    check("Operazioni aperte (2)" in t, "capisce anche con errori e parole in più", t)
    t, _d = reply("e l'oro?")
    check("Operazioni aperte (2)" in t, "«e l'oro?» dopo le aperte: le aperte dell'oro", t)
    t, _d = reply("perché non ha copiato l'ultimo segnale?")
    check("Non l'ho copiato" in t and "Stop Loss" in t and "Segnali Pro" in t and "rischioso" in t,
          "spiega perché un segnale non è stato copiato", t)
    t, _d = reply("perché si è chiusa in perdita?")
    check("Stop Loss" in t and "−18,20 €" in t and "#4002" in t, "spiega perché un'operazione si è chiusa", t)
    t, _d = reply("ultimo segnale")
    check("Segnali Pro" in t and "BUY GOLD 1999" in t and "Non copiato" in t, "ultimo segnale ricevuto", t)
    t, _d = reply("prezzo dell'oro")
    check("2.000,10" in t and "spread 25 punti" in t, "prezzo e spread dall'EA", t)
    t, _d = reply("quanto vale il bitcoin?")
    check("non disponibile" in t, "strumento non disponibile: lo dice", t)
    t, _d = reply("il mercato è aperto?")
    check("mercato" in t or "pausa giornaliera" in t, "mercato aperto o chiuso (o pausa giornaliera dell'oro)", t)
    t, _d = reply("quale canale rende di più?")
    check("Classifica dei canali" in t and t.index("Canale Oro VIP") < t.index("Segnali Pro") and "+29,80 €" in t,
          "classifica dei canali", t)
    t, _d = reply("calo massimo del mese")
    check("Calo massimo" in t and "−18,20 €" in t and "1 perdita di fila" in t, "calo massimo", t)
    t, _d = reply("che lotto uso?")
    check("<b>Lotto</b>: lotto fisso <b>0,01</b>" in t and "Dimensione" in t, "il lotto attuale e dove si cambia", t)
    t, _d = reply("che impostazioni ho?")
    check("Lotto" in t and "Modalità reale" in t, "impostazioni attuali", t)
    t, _d = reply("sto guadagnando?")
    check("stai guadagnando" in t and "+8,20 €" in t, "profitto in corso", t)
    t, _d = reply("quali canali copi?")
    check("Canali" in t, "elenco dei canali", t)
    for q, want in [("come stai?", "Brief"), ("chi sei?", "assistente"), ("raccontami una barzelletta", ""),
                    ("che ore sono?", "Sono le"), ("che versione sei?", "versione"), ("devo comprare?", "Non posso"),
                    ("grazie!", ""), ("sei stupido", ""), ("buonanotte", ""), ("👍", ""),
                    ("come faccio a chiudere?", "chiudi tutto")]:
        t, _d = reply(q)
        check(t and (want in t or want == "Brief" and "operazioni aperte" in t), f"risponde a «{q}»", t)

    # ------------------------------------------------ 4c) spiegazioni, analisi, canali, più domande, imparare
    t, d = reply("com'è andata oggi?")
    check("t:confronta oggi con ieri" in d.get("reply_markup", ""), "il resoconto propone come continuare")
    t, _d = reply("cos'è lo spread?")
    check("<b>Spread</b>" in t and "differenza" in t, "spiega le parole del trading", t)
    t, _d = reply("che differenza c'è tra saldo ed equity?")
    check("<b>Saldo</b>" in t and "<b>Patrimonio (equity)</b>" in t, "spiega due parole insieme", t)
    t, _d = reply("come funziona?")
    check("Come funziona il Copier" in t, "spiega come funziona il programma", t)
    t, _d = reply("cos'è il blablabla?")
    check("non la conosco" in t, "parola sconosciuta: lo dice", t)
    t, _d = reply("cosa sono le operazioni aperte")
    check("Operazioni aperte (2)" in t, "«cosa sono le aperte?»: le mostra", t)
    t, _d = reply("aggiornami")
    check("punto della situazione" in t and "Segnali Pro" in t and "Chiuse oggi: 1" in t, "riassunto della situazione", t)
    t, _d = reply("oggi rispetto a ieri")
    check("Confronto" in t and "<b>Oggi</b>" in t and "<b>Ieri</b>" in t and "−18,20 €" in t, "confronto tra periodi", t)
    t, _d = reply("la settimana scorsa era meglio?")
    check("Confronto" in t and "Questa settimana" in t and "Settimana scorsa" in t, "confronto con la settimana attuale", t)
    t, _d = reply("meglio le buy o le sell?")
    check("<b>BUY</b>: +29,80 €" in t and "<b>SELL</b>: −18,20 €" in t and "Meglio <b>BUY</b>: 48,00 € in più" in t,
          "confronto BUY/SELL", t)
    t, _d = reply("a che ora guadagno di più?")
    check("Quando guadagni di più" in t and "Fascia oraria migliore" in t and "7 operazioni" in t, "giorni e orari migliori", t)
    t, _d = reply("guadagno medio")
    check("Per operazione: <b>+5,80 €</b>" in t and "Profit factor: <b>1,64</b>" in t and "Durata media" in t, "medie", t)
    t, _d = reply("se continuo così quanto faccio a fine mese?")
    check("Se continua così" in t and "Al mese" in t and "A fine mese" in t and "garanzia" in t, "stima per il futuro", t)
    t, _d = reply("quante di fila ho vinto?")
    check("L'ultima è stata persa" in t and "3 vinte di fila" in t, "serie di fila", t)
    t, d = reply("il mio record")
    check("+29,80 €" in t and "−18,20 €" in t and "g:4001" in d.get("reply_markup", ""), "record", t)
    t, _d = reply("come va Segnali Pro?")
    check("<b>Segnali Pro</b>" in t and "Resoconto" in t and "di Segnali Pro" in t and "−18,20 €" in t
          and "+29,80" not in t, "scheda del canale con il suo resoconto", t)
    t, _d = reply("resoconto della settimana")
    t, _d = reply("e Segnali Pro?")
    check("della settimana" in t and "di Segnali Pro" in t and "+29,80" not in t, "«e Segnali Pro?» continua il discorso", t)
    got = replies("com'è andata oggi e cosa ho aperto?", 2)
    check(any("Resoconto di oggi" in x for x in got) and any("Operazioni aperte (2)" in x for x in got),
          "due domande nello stesso messaggio: due risposte", got)
    t, _d = reply("come faccio a vedere quanto ho guadagnato oggi?")
    check("Resoconto di oggi" in t, "«come faccio a vedere…?»: risponde direttamente", t)
    t, d = reply("chiudi tutto")
    t, _d = reply("non chiudere niente")
    check("non tocco niente" in t and "annullato" in t and not eng.assistant.pending, "«non chiudere» annulla", t)
    check(not [c for c in ea.received if c["action"] == "CLOSE"], "non ha chiuso niente")
    # non sicuro: chiede «Intendevi…?», impara dalla scelta e la volta dopo risponde subito
    t, d = reply("mostrami tutto")
    kb = d.get("reply_markup", "")
    check("Intendevi" in t or "Vuoi dire" in t or "Ho capito bene" in t, "non è sicuro: chiede", t)
    check("i:positions:" in kb and "i:none:" in kb and "i:close" not in kb, "propone le interpretazioni (mai comandi)", kb)
    cb = "i:positions:" + kb.split("i:positions:")[1].split('"')[0]
    n0 = len(SENT)
    press(cb)
    check(wait_until(lambda: any("Operazioni aperte (2)" in x for x in texts(n0))), "dopo la scelta risponde")
    check(any("ricorderò" in x for x in texts(n0, "editMessageText")), "dice che se lo ricorda")
    t, _d = reply("mostrami tutto")
    check("Operazioni aperte (2)" in t, "la seconda volta ha imparato", t)
    import json as _json
    from app.assistant import MEMORY
    check(["positions", "mostrami tutto"] in _json.loads(MEMORY.read_text())["learned"], "impara anche dopo il riavvio")
    t, _d = reply("i dati")
    check("Prova a dirmelo" in t, "frase senza senso: non tira a indovinare", t)

    # ------------------------------------------------ 4d) Radar, impostazioni consigliate, l'app, notifiche, «ripeti»…
    t, _d = reply("cosa dice il radar?")
    check("Radar" in t and t.index("Oro Radar Club") < t.index("Segnali Pro") and "+100,00 €" in t and "+60,00 €" in t
          and "Il migliore secondo il Radar: <b>Oro Radar Club</b>" in t, "risultati del Radar di tutti i canali", t)
    t, _d = reply("e Segnali Pro?")
    check("Radar · Segnali Pro" in t, "«e Segnali Pro?» dopo il Radar: il Radar di quel canale", t)
    t, d = reply("quanto avrei guadagnato con oro radar club?")
    check("Radar · Oro Radar Club" in t and "+100,00 €" in t and "con 0,10 lotti" in t, "«quanto avrei guadagnato…»", t)
    t, d = reply("il radar di segnali pro")
    check("Vinti 2 · persi 1" in t and "67% vinti" in t and "ignorati: 1" in t and "senza prezzi: 1" in t
          and "<b>Risultato con 0,10 lotti: +60,00 €</b>" in t and "Calo massimo: −30,00 €" in t and "Doppioni: 1" in t
          and "+30,00 €" in t and '"k:-100"' in d.get("reply_markup", "") and '"m:-100"' in d.get("reply_markup", ""),
          "dettagli del Radar di un canale (con l'ottimizzazione salvata)", t)
    t, _d = reply("impostazioni consigliate per segnali pro")
    check("Migliora impostazioni · Segnali Pro" in t and "+20,00 € al mese" in t and "+30,00 € al mese" in t
          and "Aspetta il prezzo del segnale: spento → <b>acceso</b>" in t and "1234 combinazioni" in t,
          "risultato di «Migliora impostazioni»", t)
    t, _d = reply("cosa consiglia migliora impostazioni per oro radar club?")
    check("Per <b>Oro Radar Club</b> non ho ancora fatto «Migliora impostazioni»" in t and "Vuoi che lo faccia" in t
          and '"m:-300"' in _d.get("reply_markup", ""), "nessun calcolo salvato: propone di farlo adesso", t)
    t, _d = reply("aggiorna il radar")
    check("«analizza» e il nome" in t, "aggiornare il Radar senza dire il canale: spiega come chiederlo", t)
    t, _d = reply("cosa significa ignorato nel radar")
    check("Segnale «ignorato» (Radar)" in t, "spiega gli esiti del Radar", t)
    t, _d = reply("quando arriva il prossimo segnale?")
    check("Non posso sapere" in t and "Di solito arrivano" in t, "prossimo segnale: quando arrivano di solito", t)
    t, _d = reply("dove trovo il radar?")
    check("Impostazioni → <b>Radar</b>" in t, "dove si trova il Radar", t)
    t, _d = reply("come aggiungo un canale?")
    check("interruttore «Copia»" in t, "come si aggiunge un canale", t)
    t, _d = reply("come collego metatrader?")
    check("Installa il ponte" in t, "come si collega MetaTrader", t)
    t, _d = reply("cambia il lotto a 0,05")
    check("Per sicurezza" in t and "lotto fisso 0,01" in t, "cambiare il lotto: spiega dove e dice quello attuale", t)
    t, _d = reply("il programma è sicuro?")
    check("Sicurezza" in t and "massimo 6 operazioni" in t and "server del broker" in t, "sicurezza", t)
    t, _d = reply("che impostazioni ha segnali pro?")
    check("Impostazioni di Segnali Pro" in t and "usa quelle generali" in t, "impostazioni di un canale", t)
    t, _d = reply("le notifiche sono attive?")
    check("🔔 Notifiche: aperture ✅" in t, "stato delle notifiche", t)
    t, _d = reply("su che server sono?")
    check("Server del broker: Demo-Server" in t, "server del broker", t)
    t, _d = reply("com'è andata oggi?")
    check("Pips: −60,0" in t, "i resoconti dicono anche i pips", t)
    # notifiche dal bot (con conferma)
    t, d = reply("riepilogo alle 21")
    check("Ti mando il riepilogo ogni sera alle 21:00?" in t, "cambiare l'ora del riepilogo: chiede", t)
    press("y:" + d["reply_markup"].split('"y:')[1].split('"')[0])
    check(wait_until(lambda: eng.settings["notify_summary_time"] == "21:00"), "ora del riepilogo cambiata")
    t, d = reply("non mandarmi le notifiche delle chiusure")
    check("Smetto di mandarti le notifiche delle chiusure?" in t, "spegnere le notifiche delle chiusure: chiede", t)
    n0 = len(SENT)
    write("sì")
    check(wait_until(lambda: eng.settings["notify_close"] is False and any("🔔 Fatto" in x for x in texts(n0))),
          "notifiche delle chiusure spente")
    t, d = reply("riattiva le notifiche")
    press("y:" + d["reply_markup"].split('"y:')[1].split('"')[0])
    check(wait_until(lambda: eng.settings["notify_close"] is True), "notifiche riattivate")
    # «ripeti», «non ho capito», domande non capite
    t1, _d = reply("guadagno medio")
    QTest.qWait(400)                      # la risposta può arrivare in più messaggi: aspetto che finisca
    n0 = len(SENT)
    write("ripeti")
    check(wait_until(lambda: any(x.startswith("🔁") for x in texts(n0))), "risposta a «ripeti»", texts(n0))
    t = next(x for x in texts(n0) if x.startswith("🔁"))
    check(t.startswith("🔁") and "Per operazione" in t, "ripete l'ultima risposta", t)
    t, d = reply("non ho capito")
    kb = d.get("reply_markup", "")
    check("quale parte" in t and "t:cos e profit factor" in kb, "«non ho capito»: propone di spiegare le parole", kb)
    n0 = len(SENT)
    press("t:cos e profit factor")
    check(wait_until(lambda: any("<b>Profit factor</b>" in x for x in texts(n0))), "spiega la parola scelta")
    t, _d = reply("xyzzy plugh")
    t, _d = reply("cosa non hai capito?")
    check("«xyzzy plugh»" in t and "«mostrami tutto»" not in t, "elenco delle domande non capite (non quelle imparate)", t)
    from app.assistant import MEMORY as _MEM
    import json as _json2
    check(any(q == "xyzzy plugh" for _ts, q in _json2.loads(_MEM.read_text())["missed"]), "le domande non capite restano salvate")

    # ------------------------------------------------ 4e) «analizza» e «migliora le impostazioni» fatti da Telegram
    import types as _types
    from app import improve as IMP
    calls = {"scan": [], "opt": []}
    saved_tg = (eng.tg, eng.tg_authorized)
    saved_radar = list(eng.settings["radar_channels"])

    async def fake_analyze(engine, cid, name, days, progress=lambda t: None):
        calls["scan"].append((cid, name, days))
        progress("Leggo i messaggi del canale…")
        import asyncio as _a
        await _a.sleep(0.2)
        rep = R.Report(cid, name, days, dt.datetime.now().strftime("%d/%m/%Y %H:%M"),
                       [rsig(1, "vinto", 700, 30), rsig(2, "perso", -200, 50)], [], {}, [], currency="EUR",
                       usd_to_acc=1.0, precise=True,
                       settings_sig=R.settings_sig(R.effective_settings(engine.settings.get(), cid)))
        R.save_report(rep)
        return rep

    class FakeRun:
        def __init__(self, cid, fail=None):
            self.cid, self.cancelled, self.error, self.result = cid, False, None, None
            self.phase, self.done, self.total = "Prima ricerca…", 0, 3000
            self.fail = fail
            self.th = threading.Thread(target=self.work, daemon=True)
            self.th.start()

        def work(self):
            time.sleep(0.6)
            self.done = 3000
            if self.fail:
                self.error = self.fail
                return
            cur = {k: R.effective_settings(eng.settings.get(), self.cid).get(k) for k in O.KEYS}
            best = dict(cur, multi_tp_mode="first", sl_adjust_points=300, zone_wait=True, zone_margin_points=500,
                        zone_wait_seconds=7200)
            calm = dict(cur, multi_tp_mode="first", be_after_points=200)
            self.result = {"current": {"cfg": cur, "m": {"tot": 100.0, "dd": 80.0, "n": 20}},
                           "picks": {"consigliata": {"cfg": best, "m": {"tot": 160.0, "dd": 40.0, "n": 20}},
                                     "tranquilla": {"cfg": calm, "m": {"tot": 120.0, "dd": 15.0, "n": 20}}},
                           "tested": 3000, "weeks": 26}
            self.meta = {"saved_at": "30/11/2026 18:00", "lot": 0.1,
                         "settings_sig": R.settings_sig(R.effective_settings(eng.settings.get(), self.cid))}
            O.save_result(self.cid, self.result, self.meta)

        def alive(self):
            return self.th.is_alive()

    def fake_start(engine, cid, lot=None, commission=None, workers=None, plan=None):
        calls["opt"].append(cid)
        return FakeRun(cid), None

    IMP.analyze, IMP.start_optimizer = fake_analyze, fake_start
    eng.tg, eng.tg_authorized = _types.SimpleNamespace(is_connected=lambda: True), True

    async def fake_chats():
        return [{"id": -777, "name": "Gold Nuovo Canale"}, {"id": -100, "name": "Segnali Pro"}]
    eng.tg_list_chats = fake_chats

    # «quanto potrebbe guadagnare X?»: risponde con l'analisi salvata
    t, _d = reply("quanto potrebbe guadagnare oro radar club?")
    check("Radar · Oro Radar Club" in t and not calls["scan"], "«quanto potrebbe guadagnare…»: analisi salvata", t)
    # «analizza X col radar»: fa partire il Radar da qui
    n0 = len(SENT)
    write("analizza oro radar club col radar")
    check(wait_until(lambda: any("Radar · Oro Radar Club" in x and "Vinti 1 · persi 1" in x for x in texts(n0))),
          "«analizza … col radar»: analisi fatta da Telegram e risultato", texts(n0))
    check(calls["scan"][-1] == (-300, "Oro Radar Club", 30), "periodo del Radar scelto nell'app", calls["scan"])
    check(any("Leggo i messaggi" in d.get("text", "") for m, d in SENT[n0:] if m == "editMessageText")
          or any("Leggo i messaggi" in x for x in texts(n0)), "avanzamento mostrato mentre lavora")
    # «migliora le impostazioni di X»: Radar (almeno 6 mesi), poi Migliora impostazioni, poi le proposte
    n0 = len(SENT)
    write("migliora le impostazioni di segnali pro")
    check(wait_until(lambda: any("Vuoi che applichi" in x for x in texts(n0)), 10),
          "«migliora le impostazioni di …»: Radar, calcolo e proposte", texts(n0))
    allt = "\n".join(texts(n0))
    check("Analizza e migliora · Segnali Pro" in allt and "Non apre nessuna operazione" in allt,
          "spiega cosa sta per fare", allt[:300])
    check(calls["scan"][-1][2] >= 180 and calls["opt"][-1] == -100, "per migliorare usa almeno 6 mesi di dati",
          calls["scan"][-1])
    prop = next(d for m, d in SENT[n0:] if m == "sendMessage" and "Vuoi che applichi" in d["text"])
    check("Stop Loss più largo di: no (come il segnale) → <b>300 punti</b>" in prop["text"] and
          "★ Consigliata" in prop["text"] and "😌 Più tranquilla" in prop["text"] and "3000 combinazioni" in prop["text"],
          "proposte con le impostazioni che cambiano", prop["text"])
    import json as _js

    def _kb(dd):
        return _js.dumps(_js.loads(dd.get("reply_markup", "{}")), ensure_ascii=False)
    kb = _kb(prop)
    check("Applica «Consigliata»" in kb and "Applica «Più tranquilla»" in kb and "No, lascia così" in kb,
          "un pulsante per ogni proposta e «No»", kb)
    check(eng.settings["channel_overrides"].get("-100") in (None, {}), "prima del «sì» non cambia niente")
    # «no» scritto: niente cambia e le proposte spariscono
    t, _d = reply("no")
    check("Annullato" in t and not any((v.get("data") or {}).get("group") for v in eng.assistant.pending.values()),
          "«no»: annulla tutte le proposte", (t, eng.assistant.pending))
    # dalla scheda salvata: «sì» = la consigliata
    t, d = reply("impostazioni consigliate per segnali pro")
    check("Vuoi che applichi" in t, "le proposte salvate si possono applicare anche dopo", t)
    n0 = len(SENT)
    write("sì")
    check(wait_until(lambda: (eng.settings["channel_overrides"].get("-100") or {}).get("sl_adjust_points") == 300),
          "«sì»: applica la consigliata al canale")
    over = eng.settings["channel_overrides"]["-100"]
    check(over.get("multi_tp_mode") == "first" and over.get("zone_margin_points") == 500 and
          "be_after_points" in over, "impostazioni del canale scritte come con «Applica» nell'app", over)
    check(wait_until(lambda: any("✅ Fatto: impostazioni «Consigliata» messe per <b>Segnali Pro</b>" in x
                                 for x in texts(n0))), "conferma di quello che ha fatto")
    check(any("impostazioni «Consigliata» messe" in x for x, _l in ui.logs), "scritto anche nell'Attività dell'app")
    # dopo l'applicazione il calcolo è «vecchio»: non propone di applicarlo di nuovo
    t, d = reply("impostazioni consigliate per segnali pro")
    check("rifallo" in t and "Applica" not in _kb(d) and '"m:-100"' in d.get("reply_markup", ""),
          "calcolo fatto con impostazioni diverse: propone di rifarlo", t)
    # pulsante «Più tranquilla»
    eng.settings.update({"channel_overrides": {}})
    t, d = reply("impostazioni consigliate per segnali pro")
    nonce = _kb(d).split("Applica «Più tranquilla»")[1].split('"y:')[1].split('"')[0]
    press("y:" + nonce)
    check(wait_until(lambda: (eng.settings["channel_overrides"].get("-100") or {}).get("be_after_points") == 200),
          "pulsante: applica la proposta scelta")
    check(not any((v.get("data") or {}).get("group") for v in eng.assistant.pending.values()),
          "scelta una proposta, le altre non si possono più applicare")
    # canale nuovo, mai aggiunto nell'app: lo trova su Telegram, lo mette nel Radar e lo migliora
    n0 = len(SENT)
    write("ottimizza gold nuovo canale")
    check(wait_until(lambda: any("Vuoi che applichi" in x and "Gold Nuovo Canale" in x for x in texts(n0)), 10),
          "canale nuovo di Telegram: analizzato e migliorato", texts(n0))
    check(any(c["id"] == -777 for c in eng.settings["radar_channels"]), "canale nuovo aggiunto al Radar")
    check(any("Aggiunto al Radar" in x for x in texts(n0)), "dice che l'ha aggiunto al Radar")
    # mentre lavora non ne fa partire un altro uguale
    n0 = len(SENT)
    write("migliora le impostazioni di segnali pro")
    QTest.qWait(150)
    write("migliora le impostazioni di segnali pro")
    check(wait_until(lambda: any("Sto già lavorando su <b>Segnali Pro</b>" in x for x in texts(n0))),
          "un calcolo alla volta per canale")
    check(wait_until(lambda: any("Vuoi che applichi" in x for x in texts(n0)), 10), "il primo finisce")
    # pulsante ⚡ della scheda del Radar
    n0 = len(SENT)
    press("m:-300")
    check(wait_until(lambda: any("Analizza e migliora · Oro Radar Club" in x for x in texts(n0))),
          "pulsante ⚡: analizza e migliora quel canale")
    check(wait_until(lambda: any("Vuoi che applichi" in x for x in texts(n0)), 10), "pulsante ⚡: proposte")
    reply("no")
    # senza canale: chiede quale
    t, d = reply("migliora le impostazioni")
    check("Di quale canale?" in t and '"m:-100"' in d.get("reply_markup", ""), "senza canale: chiede quale", t)
    # calcolo non riuscito
    IMP.start_optimizer = lambda *a, **k: (FakeRun(-100, fail="dati insufficienti"), None)
    n0 = len(SENT)
    write("migliora le impostazioni di segnali pro")
    check(wait_until(lambda: any("non è riuscito: dati insufficienti" in x for x in texts(n0)), 10),
          "errore del calcolo spiegato")
    IMP.start_optimizer = lambda *a, **k: (None, "Servono almeno 6 settimane di dati")
    n0 = len(SENT)
    write("migliora le impostazioni di segnali pro")
    check(wait_until(lambda: any("non si può fare: Servono almeno 6 settimane" in x for x in texts(n0)), 10),
          "dati insufficienti: spiega il motivo")
    # senza MetaTrader: non parte
    eng.bridge, saved_b = None, eng.bridge
    t, _d = reply("migliora le impostazioni di segnali pro")
    check("servono Telegram collegato nell'app e MetaTrader" in t, "senza MetaTrader: spiega cosa serve", t)
    eng.bridge = saved_b
    check(wait_until(lambda: eng.mt5_connected()), "MetaTrader di nuovo collegato")
    eng.tg, eng.tg_authorized = saved_tg
    eng.settings.update({"channel_overrides": {}, "radar_channels": saved_radar})

    # ------------------------------------------------ 4f) «quali canali funzionano meglio insieme?»
    t, _d = reply("quali canali funzionano meglio insieme?")
    check("🧩" in t and ("periodi diversi" in t or "almeno 2 canali" in t), "pochi dati: spiega cosa serve", t)
    saved_radar = list(eng.settings["radar_channels"])

    def long_rep(cid, name, vals):
        sigs, msgs = [], []
        for i, pts in enumerate(vals):
            tt = now_l - (len(vals) - i) * 86400
            sigs.append(R.RSignal(i, tt, "XAUUSD", "buy", "market", 2000.0, None, 1990.0, [2010.0], "BUY",
                                  status="vinto" if pts > 0 else "perso", points=pts, entry_t=tt + 60, exit_t=tt + 3600,
                                  vpp=1.0, vpp_acc=1.0))
            msgs.append(R.RMessage(i, tt, "BUY", "segnale"))
        R.save_report(R.Report(cid, name, 60, gen, sigs, msgs, {}, [], currency="EUR", usd_to_acc=1.0, precise=True))
    wave = [(300 if (i // 3) % 2 else -250) for i in range(60)]
    long_rep(-501, "Oro Alfa", [v + 40 for v in wave])
    long_rep(-502, "Oro Beta", [-v + 40 for v in wave])
    long_rep(-503, "Oro Gamma", [-200 if i % 2 else 150 for i in range(60)])
    eng.settings.update({"radar_channels": [{"id": -501, "name": "Oro Alfa"}, {"id": -502, "name": "Oro Beta"},
                                            {"id": -503, "name": "Oro Gamma"}]})
    t, _d = reply("quali canali funzionano meglio insieme?")
    check("Canali insieme" in t and "★ Lavorano meglio insieme</b>: Oro Alfa + Oro Beta" in t and "Da solo il migliore" in t
          and "calo massimo" in t, "trova i canali che lavorano meglio insieme", t)
    t, _d = reply("oro alfa e oro gamma insieme come vanno?")
    check("<b>Oro Alfa + Oro Gamma</b>" in t and "Oro Alfa da solo" in t and "° posto" in t,
          "due canali nominati: quel gruppo e ciascuno da solo", t)
    eng.settings.update({"radar_channels": saved_radar})

    # ------------------------------------------------ 4g) domande precise e spinose (mai un'azione)
    eng.journal.append({"t": time.time() - 300, "channel": "Segnali Pro", "cid": -100, "kind": "signal",
                        "text": "BUY GOLD 2020 SL 2010 TP 2030", "edited": False,
                        "reading": "SEGNALE BUY MARKET XAUUSD — entrata 2020, SL 2010, TP 2030",
                        "results": ["NON eseguito: prezzo 2031 già oltre il primo TP 2030: segnale in ritardo"]})
    ncl = len([c for c in ea.received if c["action"] in ("CLOSE", "MODIFY", "OPEN")])
    qa_cases = [
        ("quanti stop ho preso con canale oro vip?", ["🔢 <b>0</b> operazioni chiuse allo Stop Loss", "Canale Oro VIP"]),
        ("quante volte segnali pro ha preso lo stop?", ["🔢 <b>2</b> operazioni chiuse allo Stop Loss", "−18,20 €"]),
        ("quanti tp ho preso questo mese?", ["operazioni chiuse al Take Profit di questo mese"]),
        ("mi avvisi se prendo 3 stop di fila?", ["Avviso dopo 3 Stop Loss di fila</b>: acceso"]),
        ("cosa succede se il canale scrive chiudete metà?", ["Se il canale scrive «chiudete metà»", "50%"]),
        ("se il canale scrive tp1 preso cosa fai?", ["Se il canale scrive «TP1 preso»"]),
        ("cosa succede se due canali mandano lo stesso segnale?", ["Vale anche tra canali diversi"]),
        ("cosa succede se il segnale arriva a mercato chiuso?", ["Se il segnale arriva a mercato chiuso"]),
        ("ho il trailing stop attivo?", ["<b>Trailing stop</b>: spento"]),
        ("quanto aspetta il programma il prezzo del segnale?", ["Aspetta il prezzo del segnale",
                                                              "Tempo massimo di attesa del prezzo"]),
        ("cosa vuol dire margine del pareggio?", ["<b>Margine del pareggio</b>"]),
        ("cosa fa il bottone pareggio?", ["Il bottone «Pareggio»"]),
        ("perché ha aperto 2 operazioni per un solo segnale?", ["Perché più posizioni per un segnale",
                                                              "una posizione per ogni TP"]),
        ("perché il lotto è diverso da quello che ho messo?", ["Perché il lotto può essere diverso", "lotto fisso"]),
        ("perché non ha copiato l'ultimo segnale?", ["BUY GOLD 2020", "già oltre il primo TP"]),
        ("quanto perdo se tutte le operazioni aperte prendono lo stop?", ["Se prendono tutte lo SL", "#5001", "#5002"]),
        ("a quanti pips dal tp è la sell?", ["#5002", "al TP mancano", "pips"]),
        ("da quanto è aperta la sell?", ["#5002", "aperta il"]),
        ("quale operazione aperta va peggio?", ["Quella che va peggio", "#5002"]),
        ("se chiudo tutto adesso quanto guadagno?", ["Se chiudi tutte e 2", "chiudi tutto"]),
        ("qual è stata la peggior operazione di segnali pro", ["Operazione peggiore", "−18,20 €"]),
        ("il programma copia anche le crypto?", ["Quali strumenti copia", "BTCUSD"]),
        ("cosa succede se spengo il mac?", ["Se spegni il Mac", "SL e TP sono su MetaTrader"]),
        ("il programma è gratis?", ["gratis", "niente abbonamenti"]),
        ("la notte copia?", ["<b>Orari di lavoro</b>"]),
        ("posso copiare solo i primi 3 tp?", ["<b>TP da copiare</b>: tutti i TP del segnale", "Segnali"]),
        ("come faccio a copiare solo il secondo tp?", ["<b>TP da copiare</b>", "menu a tendina"]),
        ("cosa sono le impostazioni per canale?", ["Impostazioni per canale", "⚙ accanto al canale"]),
        # non capite dalle regole: la risposta dalla ricerca in tutto quello che so
        ("il canale manda il segnale in due messaggi separati", ["Se SL e TP arrivano in un messaggio dopo il segnale",
                                                                "Ho capito così"]),
        # «AI, …» con l'AI spenta: risponde il bot alla domanda, non sullo stato dell'AI
        ("AI, quanto ho fatto oggi?", ["Resoconto di oggi"]),
        ("l'intelligenza artificiale è collegata?", ["Lettore AI"]),
    ]
    for q, want in qa_cases:
        t, d = reply(q)
        check(all(w in t for w in want) and '"y:' not in d.get("reply_markup", ""),
              f"domanda precisa: «{q}»", t)
    check(len([c for c in ea.received if c["action"] in ("CLOSE", "MODIFY", "OPEN")]) == ncl,
          "le domande non fanno mai niente su MetaTrader")
    t, d = reply("stop")
    check("Metto in <b>pausa</b>" in t and '"y:' in d.get("reply_markup", ""), "«stop» da solo è ancora la pausa", t)
    press("n:" + d["reply_markup"].split('"y:')[1].split('"')[0])
    QTest.qWait(300)
    check(not eng.settings["paused"], "pausa annullata")
    from app.qa import knowledge_text
    kt = knowledge_text(eng.settings.get())
    check("Pareggio: dove va lo SL" in kt and "Se due canali mandano lo stesso segnale" in kt and "Il bottone" in kt
          and "<b>" not in kt, "l'AI del bot riceve tutto come funziona il programma, in testo semplice", kt[:300])

    # ------------------------------------------------ 4h) prova un messaggio (come nell'app, ma da Telegram)
    def acts():
        return len([c for c in ea.received if c["action"] in ("OPEN", "MODIFY", "CLOSE", "CANCEL")])
    nact = acts()
    saved_over = eng.settings.get().get("channel_overrides") or {}
    eng.channels[-200] = "Canale Copiato"                       # un canale che copi, con il suo lotto
    eng.settings.update({"channel_overrides": dict(saved_over, **{"-200": {"fixed_lot": 0.05}})})
    t, _d = reply("prova: BUY GOLD 2000 SL 1990 TP 2010")
    check("Prova del messaggio</b> (impostazioni generali)" in t and "<blockquote>BUY GOLD 2000 SL 1990 TP 2010</blockquote>"
          in t and "SEGNALE BUY MARKET XAUUSD" in t and "Aprirei" in t and "lotti 0.01" in t and "non ho aperto" in t,
          "«prova: …»: come lo legge e cosa farebbe", t)
    t, _d = reply("prova un messaggio")
    check("Mandami il messaggio" in t and "inoltramelo" in t, "«prova un messaggio»: chiede il messaggio", t)
    t, _d = reply("SL a pareggio")
    check("Prova del messaggio" in t and "Gestione: SL a pareggio" in t and "Cosa farei" in t
          and "prezzo di entrata scritto dal canale" in t, "il messaggio dopo viene provato: cosa farebbe col pareggio",
          t)
    t, _d = reply("prova per Segnali Pro: chiudete metà")
    check("con le impostazioni di <b>Segnali Pro</b> (lo osservi col Radar" in t and "chiusura parziale 50%" in t,
          "«prova per NOME: …»: con le impostazioni di quel canale", t)
    t, _d = reply("prova questo messaggio:\nGood morning traders! Today we will make money 💰")
    check("Prova del messaggio" in t and "niente: non è un segnale" in t, "un messaggio di chiacchiere: niente", t)
    t, _d = reply("prova: GOLD BUY NOW")
    check("Non lo copierei" not in t and "entrerei subito a mercato con uno SL provvisorio" in t,
          "segnale senza SL: dice che entra subito con SL provvisorio e poi mette SL e TP del canale", t)
    eng.settings.update({"instant_entry": False})
    t, _d = reply("prova: GOLD BUY NOW")
    check("Non lo copierei" in t and "aspetterei fino a 3 minuti" in t,
          "«entra subito» spento: dice che dal vivo aspetta SL e TP nel messaggio dopo", t)
    eng.settings.update({"instant_entry": True})
    t, _d = reply("prova il segnale XYZABC BUY 12 SL 10 TP 15")
    check("Prova del messaggio" in t and "non riconosco lo strumento" in t, "strumento sconosciuto: lo dice", t)
    n = len(SENT)
    forward("BUY GOLD 2000 SL 1990 TP 2010", -200, "Canale Copiato")
    check(wait_until(lambda: any("Prova del messaggio inoltrato" in x for x in texts(n))), "messaggio inoltrato: provato")
    t = next(x for x in texts(n) if "Prova del messaggio inoltrato" in x)
    check("con le impostazioni di <b>Canale Copiato</b>" in t and "lotti 0.05" in t,
          "inoltrato da un canale che copi: le SUE impostazioni (lotto 0,05)", t)
    n = len(SENT)
    forward("SELL GOLD 2010 SL 2020 TP 2000", -999, "Canale Sconosciuto")
    check(wait_until(lambda: any("Canale Sconosciuto" in x for x in texts(n))), "inoltrato da un canale che non copi")
    t = next(x for x in texts(n) if "Canale Sconosciuto" in x)
    check("non lo copi: uso le impostazioni generali" in t and "SEGNALE SELL" in t, "canale che non copi: generali", t)
    n = len(SENT)
    forward("", -200, "Canale Copiato", photo=True)
    check(wait_until(lambda: any("non ha testo" in x for x in texts(n))), "foto inoltrata senza testo: lo dice")
    t, d = reply("prova a chiudere la sell")
    check("Prova del messaggio" not in t, "«prova a chiudere…» non è una prova di un messaggio", t)
    if '"y:' in d.get("reply_markup", ""):
        press("n:" + d["reply_markup"].split('"y:')[1].split('"')[0])
        QTest.qWait(300)
    t, _d = reply("come leggi i segnali?")
    check("Prova del messaggio" not in t, "domanda su come legge: non è una prova", t)
    check(acts() == nact, "la prova di un messaggio non manda mai niente a MetaTrader")
    del eng.channels[-200]
    eng.settings.update({"channel_overrides": saved_over})

    # ------------------------------------------------ 5) foto del grafico
    n = len(PHOTOS)
    write("fammi vedere l'ultima operazione")
    check(wait_until(lambda: len(PHOTOS) > n, 15), "foto dell'ultima operazione inviata")
    png, cap, mk = PHOTOS[-1]
    check(png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) > 20000, "è un'immagine vera del grafico", len(png))
    check("SELL XAUUSD" in cap and "#5002" in cap and "ancora aperta" in cap and "Segnali Pro" in cap
          and "c:5002" in str(mk), "didascalia e pulsanti dell'operazione", cap)
    n = len(PHOTOS)
    press("g:4001")
    check(wait_until(lambda: len(PHOTOS) > n, 15), "foto di un'operazione chiusa dal pulsante")
    check("#4001" in PHOTOS[-1][1] and "uscita" in PHOTOS[-1][1] and "+29,80 €" in PHOTOS[-1][1], "chiusa: risultato",
          PHOTOS[-1][1])
    n = len(PHOTOS)
    write("fammi vedere l'ultima operazione")
    check(wait_until(lambda: len(PHOTOS) > n, 15), "di nuovo l'ultima")
    n = len(PHOTOS)
    write("la precedente")
    check(wait_until(lambda: len(PHOTOS) > n, 15) and "#5001" in PHOTOS[-1][1], "«la precedente»: quella prima",
          PHOTOS[-1][1])
    n = len(PHOTOS)
    press("g:prev")
    check(wait_until(lambda: len(PHOTOS) > n, 15) and "#4002" in PHOTOS[-1][1], "pulsante «Precedente»", PHOTOS[-1][1])

    # ------------------------------------------------ 6) azioni: sempre con conferma
    closes = lambda: [c for c in ea.received if c["action"] == "CLOSE"]        # noqa: E731
    t, d = reply("chiudi tutto")
    check("TUTTE" in t and "y:" in d["reply_markup"] and not closes(), "chiudere tutto chiede conferma", t)
    nonce = d["reply_markup"].split('"y:')[1].split('"')[0]
    n = len(SENT)
    press(f"n:{nonce}")
    check(wait_until(lambda: any(m == "editMessageText" for m, _ in SENT[n:])), "annulla")
    QTest.qWait(300)
    check(not closes() and "Annullato" in texts(n, "editMessageText")[-1], "annullato: non chiude niente")
    n = len(SENT)
    press(f"y:{nonce}")
    check(wait_until(lambda: any(m == "editMessageText" for m, _ in SENT[n:])), "pulsante dopo annulla")
    check("scaduta" in texts(n, "editMessageText")[-1] and not closes(), "un pulsante già usato non vale più")

    t, d = reply("chiudi l'oro buy")
    check("BUY XAUUSD 0,03 (#5001" in t and "SELL" not in t, "chiude solo quella nominata", t)
    nonce = d["reply_markup"].split('"y:')[1].split('"')[0]
    n = len(SENT)
    press(f"y:{nonce}")
    check(wait_until(lambda: any(m == "editMessageText" for m, _ in SENT[n:])), "conferma")
    check([int(c["ticket"]) for c in closes()] == [5001] and "Fatto" in texts(n, "editMessageText")[-1],
          "chiusa solo dopo la conferma", closes())
    check(any("Da Telegram" in x[0] for x in ui.logs), "scritto anche nell'Attività dell'app")
    wait_until(lambda: len(eng.my_positions()) == 1)

    t, d = reply("metti a pareggio")          # una sola aperta: è quella
    check("pareggio" in t and "#5002" in t, "pareggio: chiede conferma per l'unica aperta", t)
    nonce = d["reply_markup"].split('"y:')[1].split('"')[0]
    press(f"y:{nonce}")
    check(wait_until(lambda: any(c["action"] == "MODIFY" for c in ea.received)), "pareggio eseguito")
    mod = next(c for c in ea.received if c["action"] == "MODIFY")
    check(int(mod["ticket"]) == 5002 and abs(float(mod["sl"]) - 2006.0) < 0.5, "SL spostato all'entrata", mod)

    t, d = reply("pausa")
    nonce = d["reply_markup"].split('"y:')[1].split('"')[0]
    check(not eng.settings["paused"], "pausa: prima chiede conferma")
    n = len(SENT)
    press(f"y:{nonce}")
    check(wait_until(lambda: eng.settings["paused"]), "copia in pausa da Telegram")
    t, _d = reply("pausa")
    check("già in pausa" in t, "già in pausa", t)
    t, d = reply("riprendi")
    n = len(SENT)
    write("sì")
    check(wait_until(lambda: not eng.settings["paused"] and any("di nuovo attiva" in x for x in texts(n))),
          "«sì» scritto vale come conferma")
    t, d = reply("pausa")
    n = len(SENT)
    write("no")
    check(wait_until(lambda: any("Annullato" in x for x in texts(n))) and not eng.settings["paused"],
          "«no» scritto annulla")
    eng.settings.update({"paused": True})
    t, d = reply("riprendi")
    press("y:" + d["reply_markup"].split('"y:')[1].split('"')[0])
    check(wait_until(lambda: not eng.settings["paused"]), "copia ripresa da Telegram")

    # pulsanti delle notifiche
    t, d = (None, None)
    n = len(SENT)
    press("c:5002")
    check(wait_until(lambda: any(m == "sendMessage" for m, _ in SENT[n:])), "pulsante «Chiudi» della notifica")
    check(wait_until(lambda: any("Chiudo SELL XAUUSD" in x for x in texts(n))) and len(closes()) == 1,
          "dal pulsante: prima la conferma", texts(n))

    # ------------------------------------------------ 7) casi difficili
    t, _d = reply("asdfgh")
    check("Prova a dirmelo" in t and "aiuto" in t, "frase non capita: spiega cosa sa fare", t)
    eng.assistant.renderer = lambda *a: (_ for _ in ()).throw(RuntimeError("rotto"))
    t, _d = reply("grafico")
    check("Non sono riuscito a disegnare" in t, "errore nel disegno: messaggio chiaro", t)
    eng.assistant.renderer = photos
    eng.settings.update({"notify_chat": False})
    QTest.qWait(400)
    n = len(SENT)
    write("ciao")
    QTest.qWait(600)
    check(not texts(n), "assistente spento: non risponde")
    eng.settings.update({"notify_chat": True})
    check(wait_until(lambda: any("aiuto" in x for x in texts(n))), "riacceso: risponde (anche al messaggio di prima)")

    # avviso «3 SL di fila»: pulsanti per smettere di copiare il canale e riprenderlo
    n = len(SENT)
    press("q:p:-1")
    check(wait_until(lambda: any("non apro più segnali nuovi" in x for x in texts(n))), "pulsante: canale in pausa",
          texts(n))
    check("-1" in (eng.settings.get().get("paused_channels") or {}) and eng.settings_for(-1)["channel_paused"],
          "pausa salvata per quel canale", eng.settings.get().get("paused_channels"))
    check(not eng.settings_for(-2)["channel_paused"], "gli altri canali non sono in pausa")
    t, d = reply("riprendi")
    check("in pausa" in t and "q:r:-1" in d.get("reply_markup", ""), "«riprendi»: mostra i canali in pausa", t)
    n = len(SENT)
    press("q:r:-1")
    check(wait_until(lambda: any("ricomincio a copiare" in x for x in texts(n))), "pulsante: canale ripreso", texts(n))
    check(not (eng.settings.get().get("paused_channels") or {}), "pausa tolta")
    n = len(SENT)
    press("q:ok:-1")
    check(wait_until(lambda: any("continuo a copiare" in x for x in texts(n))), "pulsante: continua", texts(n))

    # ------------------------------------------------ AI nel bot (Gemini finto: nessuna richiesta vera)
    from app.ai_reader import NetError
    asked = []

    class FakeGemini:
        def __init__(self):
            self.fail = None

        def __call__(self, url, headers, body, timeout):
            if url.endswith("/models?pageSize=1000"):
                return 200, {"models": [{"name": "models/gemini-3.5-flash-lite",
                                         "supportedGenerationMethods": ["generateContent"]}]}
            asked.append((url, body, timeout))
            if self.fail:
                return self.fail(url, body) if not isinstance(self.fail, Exception) else (_ for _ in ()).throw(
                    self.fail)
            q = body["contents"][-1]["parts"][0]["text"]
            sysmsg = body["systemInstruction"]["parts"][0]["text"]
            ans = (f"## Ecco\n**Risposta** a «{q}» <script> & co: dati "
                   f"{'OK' if 'RISULTATI VERI' in sysmsg and 'IMPOSTAZIONI GENERALI' in sysmsg else 'NO'}\n- punto uno")
            return 200, {"candidates": [{"content": {"parts": [{"text": ans}]}}]}
    fg = FakeGemini()
    eng.ai.http = fg
    t, _d = reply("mi posso fidare di questo canale?")
    check(not t.startswith("🧠") and not asked, "AI nel bot senza chiave: risponde come sempre, nessuna richiesta", t)
    eng.settings.update({"ai_key": "AIzaFINTA-chiave-di-prova-123456", "ai_provider": "gemini", "ai_enabled": False})
    t, _d = reply("mi posso fidare di questo canale?")
    check(t.startswith("🧠") and "<b>Risposta</b>" in t and "&lt;script&gt; &amp; co" in t and "• punto uno" in t
          and "<b>Ecco</b>" in t and "dati OK" in t,
          "domanda libera: risponde l'AI (testo protetto, grassetto, elenchi, con i dati del programma)", t)
    url, body, tmo = asked[-1]
    sysmsg = body["systemInstruction"]["parts"][0]["text"]
    check(f"OPERAZIONI APERTE ({len(ea.positions)})" in sysmsg and "#5002 SELL XAUUSD" in sysmsg and "Ultime operazioni chiuse" in sysmsg and
          "Demo-Server" not in sysmsg and "Mario Rossi" not in sysmsg and "IC Markets" not in sysmsg and
          "COSA SA FARE IL BOT" in sysmsg and "chiudi tutto" in sysmsg and "COME FUNZIONA IL PROGRAMMA" in sysmsg,
          "l'AI riceve tutti i dati del programma ma non nome, server o numero del conto",
          sysmsg[sysmsg.find("DATI DEL PROGRAMMA:"):][:5000])
    gen = body["generationConfig"]
    check(tmo >= 39 and gen.get("thinkingConfig") == {"thinkingLevel": "low"} and "responseMimeType" not in gen,
          "nel bot l'AI può pensare un po' e si aspetta fino a 40 s", (tmo, gen))
    n = len(asked)
    t, _d = reply("e il mese scorso?")
    check(t.startswith("🧠") and len(asked[-1][1]["contents"]) == 3 and len(asked) == n + 1,
          "seguito della conversazione: l'AI ricorda la domanda di prima", (t, asked[-1][1]["contents"]))
    real_post = eng.notifier.post

    def picky(token, method, data, timeout=15):     # Telegram che rifiuta la formattazione
        if method == "sendMessage" and data.get("parse_mode") == "HTML" and data["text"].startswith("🧠"):
            raise OSError("HTTP Error 400: Bad Request: can't parse entities")
        return real_post(token, method, data, timeout)
    eng.notifier.post = picky
    t, d = reply("AI, e la settimana scorsa?")
    eng.notifier.post = real_post
    check(t.startswith("🧠") and "parse_mode" not in d and "**Risposta**" in t,
          "Telegram rifiuta la formattazione: la risposta arriva lo stesso, come testo semplice", d)
    n = len(asked)
    t, _d = reply("com'è andata oggi?")
    check(not t.startswith("🧠") and len(asked) == n, "domande che il bot sa già: risponde lui, subito e preciso", t)
    t, _d = reply("conviene ancora questo canale?")
    check(t.startswith("🧠"), "domande di opinione: risponde l'AI", t)
    n = len(asked)
    t, _d = reply("AI, quanto ho fatto oggi?")
    check(t.startswith("🧠") and "quanto ho fatto oggi?" in t and len(asked) == n + 1,
          "«AI, …»: la domanda va direttamente all'AI", t)
    n, nc = len(asked), len(closes())
    t, d = reply("chiudi tutto")
    check(not t.startswith("🧠") and len(asked) == n and "y:" in d.get("reply_markup", "") and len(closes()) == nc,
          "azioni: mai all'AI, il bot chiede conferma come sempre", t)
    press("n:" + d["reply_markup"].split('"y:')[1].split('"')[0])
    QTest.qWait(300)
    check(len(closes()) == nc, "azione annullata: non chiude niente")
    fg.fail = NetError("timed out")
    t, _d = reply("mi posso fidare di questo canale?")
    check(not t.startswith("🧠"), "l'AI non risponde: il bot risponde da solo come sempre", t)
    ts = replies("AI, conviene?", 2)
    check(ts[0].startswith("🧠 L'AI non ha risposto") and "lento" in ts[0] and not ts[1].startswith("🧠"),
          "«AI, …» senza risposta: lo dice e risponde il bot", ts)
    fg.fail = None
    eng.settings.update({"ai_bot": False})
    n = len(asked)
    t, _d = reply("mi posso fidare di questo canale?")
    check(not t.startswith("🧠") and len(asked) == n, "interruttore «AI nel bot» spento: come prima", t)
    eng.settings.update({"ai_bot": True, "ai_key": "", "ai_enabled": True})

    # affidabilità dei canali (il rilevatore di onestà non c'è più) e cacciatore
    t, _d = reply("quali canali sono disonesti?")
    check("Quanto fidarsi" in t and "rilevatore di onestà non c'è più" in t, "«canali disonesti»: dal Radar", t)
    t, _d = reply("cerca canali nuovi")
    check("Cacciatore" in t or "servono Telegram" in t, "«cerca canali nuovi»: cacciatore", t)

    # MetaTrader scollegato
    eng.bridge, saved = None, eng.bridge
    t, _d = reply("operazioni aperte")
    check("MetaTrader non è collegato" in t, "senza MetaTrader: spiega cosa fare", t)
    eng.bridge = saved

    # notifica di apertura: pulsanti sotto il messaggio
    n = len(SENT)
    import asyncio
    asyncio.run_coroutine_threadsafe(eng.notifier.send("prova", None, [[{"text": "📈 Grafico", "callback_data": "g:1"}]]),
                                     eng.loop).result(5)
    check("g:1" in SENT[n][1].get("reply_markup", ""), "le notifiche hanno i pulsanti dell'assistente")
    eng.settings.update({"notify_chat": False})
    n = len(SENT)
    asyncio.run_coroutine_threadsafe(eng.notifier.send("prova", None, [[{"text": "x", "callback_data": "g:1"}]]),
                                     eng.loop).result(5)
    check("reply_markup" not in SENT[n][1], "assistente spento: niente pulsanti inutili")

    app.processEvents()
    print(f"TUTTI I {len(PASSED)} TEST DELL'ASSISTENTE SUPERATI")
    os._exit(0)


if __name__ == "__main__":
    main()
