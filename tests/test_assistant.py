"""Test dell'assistente su Telegram (bot finto, MetaTrader simulato: nessun messaggio parte davvero).
QT_QPA_PLATFORM=offscreen python -m tests.test_assistant
"""
import collections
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

    def state(self):
        lines = ["account|555|0|10000.00|10123.40|EUR|9000.00|Demo-Server", "time|x",
                 "sym|XAUUSD|0.01|2|1|0|0"]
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
SENT, PHOTOS = [], []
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
    return {"ok": True, "result": {"message_id": len(SENT)}}


def fake_photo(token, chat_id, png, caption, markup=None, timeout=40):
    PHOTOS.append((png, caption, markup))
    return {"ok": True}


def write(text, chat=CHAT):
    UID[0] += 1
    INBOX.append({"update_id": UID[0], "message": {"chat": {"id": chat, "type": "private"}, "date": int(time.time()),
                                                   "text": text}})


def press(data, message_id=77):
    UID[0] += 1
    INBOX.append({"update_id": UID[0], "callback_query": {"id": f"q{UID[0]}", "data": data,
                                                          "message": {"message_id": message_id, "chat": {"id": CHAT}}}})


def texts(since=0, method="sendMessage"):
    return [d["text"] for m, d in SENT[since:] if m == method]


def reply(text, method="sendMessage"):
    """Scrive al bot e aspetta la risposta. Ritorna (testo, dati)."""
    n = len(SENT)
    write(text)

    def mine(m, d):     # le notifiche automatiche (es. «Chiusa …») possono arrivare in mezzo
        return m == method and "<b>Chiusa " not in d.get("text", "")
    ok = wait_until(lambda: any(mine(m, d) for m, d in SENT[n:]))
    check(ok, f"risposta a «{text}»", [m for m, _ in SENT[n:]])
    m, d = next((m, d) for m, d in SENT[n:] if mine(m, d))
    return d.get("text", ""), d


def replies(text, n_msgs, method="sendMessage"):
    """Scrive al bot e aspetta n risposte (per i messaggi con più domande)."""
    n = len(SENT)
    write(text)
    ok = wait_until(lambda: len([1 for m, d in SENT[n:] if m == method and "<b>Chiusa " not in d.get("text", "")])
                    >= n_msgs)
    check(ok, f"{n_msgs} risposte a «{text}»", [d.get("text", "")[:40] for _m, d in SENT[n:]])
    return [d.get("text", "") for m, d in SENT[n:] if m == method and "<b>Chiusa " not in d.get("text", "")]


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
    eng.notifier.post = fake_post
    eng.assistant.post_photo = fake_photo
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
    check("mercato" in t, "mercato aperto o chiuso", t)
    t, _d = reply("quale canale rende di più?")
    check("Classifica dei canali" in t and t.index("Canale Oro VIP") < t.index("Segnali Pro") and "+29,80 €" in t,
          "classifica dei canali", t)
    t, _d = reply("calo massimo del mese")
    check("Calo massimo" in t and "−18,20 €" in t and "1 perdita di fila" in t, "calo massimo", t)
    t, _d = reply("che lotto uso?")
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
