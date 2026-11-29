"""Assistente su Telegram: il bot delle notifiche risponde quando gli scrivi, come una chat.

Capisce l'italiano normale (anche con errori di battitura) grazie a brain.py e ricorda il discorso
(«e ieri?», «e l'oro?», «la precedente»). Risponde su: resoconti di qualsiasi periodo, operazioni aperte,
foto dei grafici, conto, prezzi e spread, mercato aperto o chiuso, canali e quale rende di più, ultimi segnali
e perché non sono stati copiati, perché un'operazione si è chiusa, impostazioni, calo massimo, stato del
programma… più due chiacchiere. Può chiudere operazioni, metterle a pareggio e mettere in pausa la copia,
ma sempre e solo dopo una conferma. Risponde soltanto alla chat collegata nelle Impostazioni.
Nessun servizio esterno oltre a Telegram: tutto gira nel programma.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import html
import json
import logging
import math
import random
import re
import time
import urllib.request
import uuid

from .brain import (ACTIONS, FOLLOW_UP, NICE, bounds, clean, half_requested, is_follow_up, match_symbols, mentions_period,
                    norm, period, route, symbol_names, tickets_in, understand)
from .notifier import API, money, num, price

__all__ = ["Assistant", "understand", "period", "match_symbols", "tickets_in", "norm"]
log = logging.getLogger(__name__)
CONFIRM_TTL = 180           # secondi di validità di una conferma
CONTEXT_TTL = 900           # per quanto ricorda l'argomento del discorso

MENU = {"keyboard": [["📊 Oggi", "📅 Settimana", "🗓 Mese"],
                     ["📂 Aperte", "📈 Ultima operazione", "💰 Conto"],
                     ["🥇 Prezzo oro", "📡 Ultimo segnale", "🏆 Canale migliore"],
                     ["⏸ Pausa", "▶️ Riprendi", "❓ Aiuto"]],
        "resize_keyboard": True, "is_persistent": True}

HELP = ("Scrivimi come scriveresti a una persona, anche con errori di battitura 🙂 Per esempio:\n\n"
        "📊 <b>Risultati</b>: «com'è andata oggi?», «e ieri?», «resoconto della settimana scorsa», "
        "«quanto ho fatto questo mese con l'oro?», «percentuale di vincite», «calo massimo del mese»\n"
        "📂 <b>Operazioni</b>: «cosa ho aperto?», «sto guadagnando?», «quanto manca al TP?», "
        "«ultime operazioni chiuse», «perché si è chiusa?»\n"
        "📈 <b>Grafici</b>: «fammi vedere l'ultima operazione», «foto dell'oro», poi «la precedente»\n"
        "📡 <b>Canali e segnali</b>: «quale canale rende di più?», «ultimo segnale», "
        "«perché non ha copiato?», «quali canali copi?»\n"
        "💰 <b>Conto e mercato</b>: «quanto ho sul conto?», «prezzo dell'oro», «spread», «il mercato è aperto?»\n"
        "⚙️ <b>Programma</b>: «tutto ok?», «che lotto uso?», «che versione sei?»\n"
        "🛠 <b>Azioni</b>: «chiudi tutto», «chiudi metà oro», «metti a pareggio», «pausa», «riprendi» "
        "(chiedo sempre conferma)")

JOKES = [
    "Perché il trader non gioca a nascondino? Perché ogni volta che si nasconde… lo Stop Loss lo trova 😅",
    "Il mio psicologo mi ha detto di lasciar correre i profitti. Il mercato ha capito «lascia correre le perdite» 🏃‍♂️",
    "Comprare sui massimi e vendere sui minimi: la strategia preferita di tutti… tranne che del conto 📉",
    "«Questa volta è diverso» sono le quattro parole più costose del trading 💸",
    "Un trader entra in un bar. Esce subito: lo spread era troppo alto 🍸",
    "Ho messo lo Stop Loss così stretto che si è chiuso prima ancora che aprissi MetaTrader 🙈",
]
WEEKDAYS_IT = ["lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"]
MONTHS_IT = ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre", "ottobre",
             "novembre", "dicembre"]


def _post_photo(token: str, chat_id: str, png: bytes, caption: str, markup: dict | None = None,
                timeout: float = 40) -> dict:
    """Manda un'immagine (multipart/form-data, senza librerie esterne)."""
    b = uuid.uuid4().hex
    parts = []
    fields = {"chat_id": chat_id, "caption": caption, "parse_mode": "HTML"}
    if markup:
        fields["reply_markup"] = json.dumps(markup)
    for k, v in fields.items():
        parts.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parts.append(f'--{b}\r\nContent-Disposition: form-data; name="photo"; filename="grafico.png"\r\n'
                 f'Content-Type: image/png\r\n\r\n'.encode() + png + b"\r\n")
    parts.append(f"--{b}--\r\n".encode())
    req = urllib.request.Request(f"{API}/bot{token}/sendPhoto", data=b"".join(parts),
                                 headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def _has(t: str, pattern: str) -> bool:
    return re.search(pattern, t) is not None


def _when(t: int | None) -> str:
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%d/%m %H:%M") if t else "–"


def _pick(*options: str) -> str:
    return random.choice(options)


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _ago(seconds: float) -> str:
    s = int(max(0, seconds))
    if s < 90:
        return "poco fa"
    if s < 3600:
        return f"{s // 60} minuti fa"
    if s < 2 * 3600:
        return "un'ora fa"
    if s < 86400:
        return f"{s // 3600} ore fa"
    return f"{s // 86400} giorni fa"


# ============================================================================ assistente
class Assistant:
    def __init__(self, engine):
        self.engine = engine
        self.renderer = None            # disegna il grafico come immagine (lo collega la finestra dell'app)
        self.post_photo = _post_photo   # sostituibile nei test
        self.pending: dict[str, dict] = {}
        self.ctx: dict = {}             # di cosa si stava parlando
        self.offset = None
        self._token = None
        self.started = time.time()

    @property
    def n(self):
        return self.engine.notifier

    def active(self, s=None) -> bool:
        s = s or self.engine.settings.get()
        return self.n.ready(s) and bool(s.get("notify_chat", True))

    # ------------------------------------------------------------ ascolto dei messaggi
    async def run(self):
        """Aspetta i messaggi che scrivi al bot (attesa lunga di Telegram: niente consumo inutile)."""
        while True:
            try:
                got = await self.poll()
            except Exception:       # noqa: BLE001 - l'assistente non deve mai fermare il programma
                log.exception("assistente")
                got = None
            if got is None:
                await asyncio.sleep(5)

    async def poll(self, wait: int = 25):
        """Un giro di ascolto. Ritorna il numero di messaggi gestiti, None se non attivo o in errore."""
        s = self.engine.settings.get()
        if not self.active(s):
            return None
        token = s["notify_bot_token"]
        if token != self._token:
            self._token, self.offset = token, None
        data = {"timeout": wait, "allowed_updates": json.dumps(["message", "callback_query"])}
        if self.offset is not None:
            data["offset"] = self.offset
        try:
            res = await asyncio.to_thread(self.n.post, token, "getUpdates", data, wait + 10)
        except Exception as e:      # noqa: BLE001 - rete assente: si riprova
            log.info("assistente: %s", e)
            return None
        if not res.get("ok"):
            return None
        done = 0
        for u in res.get("result", []):
            self.offset = u["update_id"] + 1
            try:
                await self.handle(u, s)
                done += 1
            except Exception:       # noqa: BLE001
                log.exception("assistente: messaggio")
                try:
                    await self.say("😵 Ops, qualcosa è andato storto mentre ti rispondevo. Riprova tra un attimo.")
                except Exception:   # noqa: BLE001
                    pass
        return done

    async def handle(self, u: dict, s: dict):
        mine = str(s.get("notify_chat_id", ""))
        if "callback_query" in u:
            q = u["callback_query"]
            chat = str(((q.get("message") or {}).get("chat") or {}).get("id", ""))
            if chat != mine:
                return
            await self._api("answerCallbackQuery", {"callback_query_id": q["id"]})
            await self.on_button(q.get("data", ""), (q.get("message") or {}).get("message_id"))
            return
        m = u.get("message") or {}
        if str((m.get("chat") or {}).get("id", "")) != mine:
            return                  # bot privato: risponde solo a te
        if m.get("date") and m["date"] < self.started - 120:
            return                  # messaggi vecchi (scritti mentre il programma era chiuso)
        text = m.get("text") or m.get("caption") or ""
        if not text and (m.get("sticker") or m.get("photo") or m.get("voice")):
            await self.say(_pick("Bello! 😄 Però io capisco solo i messaggi scritti.",
                                 "Purtroppo sticker, foto e vocali non li capisco: scrivimi pure 🙂"))
            return
        await self.on_text(text)

    # ------------------------------------------------------------ invio
    async def _api(self, method: str, data: dict) -> dict:
        s = self.engine.settings.get()
        try:
            return await asyncio.to_thread(self.n.post, s["notify_bot_token"], method, data)
        except Exception as e:      # noqa: BLE001
            log.warning("assistente %s: %s", method, e)
            return {}

    async def say(self, text: str, markup: dict | None = None) -> dict:
        s = self.engine.settings.get()
        data = {"chat_id": s["notify_chat_id"], "text": text[:4000], "parse_mode": "HTML",
                "disable_web_page_preview": "true"}
        if markup:
            data["reply_markup"] = json.dumps(markup)
        return await self._api("sendMessage", data)

    async def typing(self, action="typing"):
        s = self.engine.settings.get()
        await self._api("sendChatAction", {"chat_id": s["notify_chat_id"], "action": action})

    async def edit(self, message_id, text: str):
        s = self.engine.settings.get()
        if message_id is None:
            await self.say(text)
            return
        await self._api("editMessageText", {"chat_id": s["notify_chat_id"], "message_id": message_id,
                                            "text": text[:4000], "parse_mode": "HTML"})

    # ------------------------------------------------------------ dati
    def _ccy(self) -> str:
        return ((self.engine.state or {}).get("account") or {}).get("currency", "EUR")

    def _mt5(self) -> str | None:
        eng = self.engine
        if eng.bridge is None or not eng.mt5_connected():
            return ("⚠️ MetaTrader non è collegato in questo momento, quindi non riesco a leggere i dati. "
                    "Controlla che sia aperto con TelegramBridge sul grafico e Algo Trading acceso.")
        return None

    def _signal(self, pos: int, comment: str = "") -> dict:
        db = self.engine.db
        k = db.key_for(pos, comment)
        return (db.get(k) if k else None) or {}

    def _channel(self, pos: int, comment: str = "") -> str:
        return self._signal(pos, comment).get("channel", "")

    async def _deals(self, days: int):
        from .chart import fetch, parse_deals
        text, err, now = await fetch(self.engine.bridge, {"action": "HISTORY", "days": max(1, min(400, days))})
        if err:
            raise RuntimeError(err)
        return parse_deals(text or ""), now

    def _ours(self, deals):
        magic = int(self.engine.settings["magic"])
        mine = {d["pos"] for d in deals if d["entry"] == 0 and (d["magic"] == magic or d["comment"].startswith("TG#"))}
        return [d for d in deals if d["pos"] in mine]

    async def _trades(self, start: int | None = None, days: int | None = None):
        """Operazioni del programma chiuse (dal ponte), con risultato completo. Ritorna (chiuse, aperte_nel_periodo, ora)."""
        now_guess = int(time.time())
        if days is None:
            days = int(math.ceil(max(0, now_guess - (start or now_guess)) / 86400)) + 3
        deals, now = await self._deals(days)
        deals = self._ours(deals)
        open_now = {p["ticket"] for p in self.engine.my_positions()}
        by_pos: dict = {}
        for d in deals:
            by_pos.setdefault(d["pos"], []).append(d)
        closed, entries = [], []
        for pos, ds in by_pos.items():
            ds.sort(key=lambda x: (x["time"], x["ticket"]))
            ins = [x for x in ds if x["entry"] == 0]
            exits = [x for x in ds if x["entry"] in (1, 2, 3)]
            if ins:
                entries.append({"pos": pos, "time": ins[0]["time"], "symbol": ins[0]["symbol"]})
            if pos in open_now or not exits or not ins:
                continue
            d0 = ins[0]
            vol = sum(x["volume"] for x in exits) or 1
            closed.append({"pos": pos, "profit": sum(x["profit"] for x in ds), "symbol": d0["symbol"],
                           "side": "BUY" if d0["type"] == 0 else "SELL", "channel": self._channel(pos, d0["comment"]),
                           "entry_time": d0["time"], "time": exits[-1]["time"], "entry_price": d0["price"],
                           "exit_price": sum(x["price"] * x["volume"] for x in exits) / vol,
                           "tag": exits[-1].get("comment", "").lower(), "volume": sum(x["volume"] for x in ins)})
        closed.sort(key=lambda c: c["time"])
        return closed, entries, now

    @staticmethod
    def _nice(sym: str) -> str:
        """Nome comprensibile di uno strumento («XAUUSD.m» → «🥇 Oro (XAUUSD.m)»)."""
        for std in symbol_names(sym.split(".")[0]) or []:
            if std in NICE:
                return f"{NICE[std]} ({sym})"
        return sym

    def _brief(self) -> str:
        """Due righe sulla situazione, per i saluti."""
        st = self.engine.status_snapshot()
        if not st["mt5"]:
            return "⚠️ MetaTrader in questo momento non è collegato."
        ccy = (st["account"] or {}).get("currency", "EUR")
        parts = []
        if st["today_pl"] is not None:
            parts.append(f"oggi sei a <b>{money(st['today_pl'], ccy)}</b>")
        n = len(st["positions"])
        if n:
            fl = sum(float(p.get("profit") or 0) for p in st["positions"])
            parts.append(f"{_plural(n, 'operazione aperta', 'operazioni aperte')} (in corso {money(fl, ccy)})")
        else:
            parts.append("nessuna operazione aperta")
        out = "📌 " + " · ".join(parts)
        if st["paused"]:
            out += "\n⏸ La copia dei segnali è in pausa."
        return out

    # ------------------------------------------------------------ capire e rispondere
    async def on_text(self, text: str):
        intent = understand(text)
        # «sì» / «no» scritti invece di premere il pulsante
        if intent in ("yes", "no"):
            live = [k for k, v in self.pending.items() if time.time() - v["t"] < CONFIRM_TTL]
            if live:
                job = self.pending.pop(live[-1])
                if intent == "no":
                    await self.say("👌 Annullato, non ho fatto niente.")
                else:
                    await self.execute(job, None)
                return
        ctx = self.ctx if time.time() - self.ctx.get("time", 0) < CONTEXT_TTL else {}
        nav = _has(clean(text), r"\b(precedente|prima|un altra|altra|successiva|prossima|dopo)\b")
        if ctx.get("intent") in FOLLOW_UP and intent not in ACTIONS and (is_follow_up(text) or intent == "unknown" or
                                               (ctx["intent"] == "chart" and nav and intent in ("chart", "unknown"))):
            if mentions_period(text) or symbol_names(text) or (ctx["intent"] == "chart" and nav):
                intent = ctx["intent"]                    # «e ieri?», «e l'oro?», «la precedente»
                if intent == "history" and mentions_period(text):
                    intent = "report"                     # dopo lo storico, «e ieri?» = com'è andata ieri
                text = self._merge(text, ctx)
        elif intent == "unknown":
            intent = route(text)                          # «giovedì?» → resoconto, «oro?» → prezzo
        self.ctx = {"intent": intent, "time": time.time(),
                    "ptext": text if mentions_period(text) else ctx.get("ptext", "") if intent == ctx.get("intent") else "",
                    "stext": " ".join(symbol_names(text)) or (ctx.get("stext", "") if intent == ctx.get("intent") else ""),
                    "chart": ctx.get("chart"), "chart_i": ctx.get("chart_i", 0)}
        await getattr(self, f"do_{intent}")(text)

    def _merge(self, text: str, ctx: dict) -> str:
        extra = []
        if not mentions_period(text) and ctx.get("ptext"):
            extra.append(ctx["ptext"])
        if not symbol_names(text) and ctx.get("stext"):
            extra.append(ctx["stext"])
        return " ".join([text] + extra)

    # ------------------------------------------------------------ chiacchiere
    def _hello(self) -> str:
        h = dt.datetime.now().hour
        return "Buongiorno" if 5 <= h < 13 else ("Buon pomeriggio" if h < 18 else ("Buonasera" if h < 23 else "Ciao"))

    async def do_greet(self, _text):
        await self.say(f"👋 <b>{self._hello()}!</b> " + _pick("Sono qui, dimmi pure.", "Eccomi, cosa ti serve?",
                                                             "Ciao! Come posso aiutarti?") +
                       f"\n{self._brief()}\n\nPuoi chiedermi qualsiasi cosa sulle operazioni, oppure usa i pulsanti qui "
                       "sotto. Scrivi «aiuto» per vedere tutto quello che so fare.", MENU)

    async def do_help(self, _text):
        await self.say("🤖 <b>Ecco cosa posso fare per te</b>\n\n" + HELP, MENU)

    async def do_howareyou(self, _text):
        await self.say(_pick("Tutto bene, grazie! 😊 Sto tenendo d'occhio i canali per te.",
                             "Benissimo, sempre al lavoro 💪", "Alla grande! Grazie di avermelo chiesto 🙂")
                       + f"\n{self._brief()}")

    async def do_identity(self, _text):
        await self.say("🤖 Sono l'<b>assistente del tuo Telegram MT5 Copier</b>. Non sono una persona: sono il "
                       "programma che gira sul tuo Mac, legge i segnali dei canali, li copia su MetaTrader e ti tiene "
                       "aggiornato. Capisco le domande scritte normalmente e posso mostrarti risultati, grafici e "
                       "operazioni, o chiuderle se me lo chiedi (con conferma).")

    async def do_joke(self, _text):
        await self.say(_pick(*JOKES))

    async def do_thanks(self, _text):
        await self.say(_pick("Figurati! 😊", "Di nulla, sono qui 👌", "Quando vuoi! 🙌", "Prego, è un piacere 🙂"))

    async def do_praise(self, _text):
        await self.say(_pick("Grazie, mi fai arrossire 😊", "Troppo gentile! 🙏", "Faccio del mio meglio 💪"))

    async def do_insult(self, _text):
        await self.say(_pick("Mi dispiace 😕 Dimmi cosa non va e provo ad aiutarti meglio.",
                             "Ahi 😅 Forse non ho capito bene: prova a dirmelo con altre parole, oppure scrivi «aiuto»."))

    async def do_ack(self, _text):
        await self.say(_pick("👍", "Perfetto 👌", "Ok! Se ti serve altro sono qui.", "Ricevuto 🙂"))

    async def do_yes(self, _text):
        await self.say("Ok 👍 Dimmi pure cosa ti serve.")

    async def do_no(self, _text):
        await self.say("Va bene, nessun problema 🙂")

    async def do_goodnight(self, _text):
        await self.say(_pick("Buonanotte! 🌙 Io resto sveglio a controllare i canali.",
                             "A dopo! 👋 Ti scrivo io se succede qualcosa.",
                             "Riposati 😴 Al resto penso io (finché il Mac resta acceso)."))

    async def do_advice(self, _text):
        await self.say("🙏 Non posso dirti cosa comprare o vendere, né prevedere dove andrà il mercato: copio i "
                       "segnali dei tuoi canali e ti tengo aggiornato. Per decidere meglio però posso darti i numeri:\n"
                       "• «quale canale rende di più?»\n• «calo massimo del mese»\n• «resoconto del mese»\n"
                       "e nell'app trovi il <b>Radar</b> con le simulazioni dei canali.")

    async def do_howto(self, text):
        t = clean(text)
        if _has(t, r"chiud"):
            msg = ("Per chiudere scrivimi «chiudi tutto», «chiudi l'oro», «chiudi metà» oppure premi ✖️ sotto "
                   "un'operazione (scrivi «aperte» per vederle). Ti chiedo sempre conferma.")
        elif _has(t, r"pareggio|break"):
            msg = "Scrivimi «metti a pareggio» (o «metti a pareggio l'oro») oppure premi ⚖️ sotto un'operazione."
        elif _has(t, r"pausa|ferm|riprend"):
            msg = "Scrivimi «pausa» per fermare la copia dei nuovi segnali e «riprendi» per ripartire."
        elif _has(t, r"foto|grafic"):
            msg = "Scrivimi «fammi vedere l'ultima operazione» o «grafico dell'oro»; poi «la precedente» per andare indietro."
        elif _has(t, r"lott|rischi|impostaz"):
            msg = ("Le impostazioni si cambiano dall'app sul Mac: Impostazioni → Trading (o ⚙ accanto a un canale). "
                   "Qui posso dirti quelle attuali: scrivimi «che lotto uso?».")
        elif _has(t, r"canal"):
            msg = "I canali da copiare si scelgono nell'app: Impostazioni → Telegram. Qui posso dirti quali copio e come rendono."
        else:
            msg = HELP
        await self.say("💡 " + msg)

    async def do_time(self, _text):
        now = dt.datetime.now()
        await self.say(f"🕐 Sono le <b>{now:%H:%M}</b> di {WEEKDAYS_IT[now.weekday()]} {now.day} "
                       f"{MONTHS_IT[now.month - 1]} {now.year} (ora del Mac).")

    async def do_version(self, _text):
        from . import updater
        await self.say(f"🧩 Sono la versione <b>{html.escape(str(updater.local_version()))}</b> del Copier. Quando "
                       "esce un aggiornamento nell'app compare «Aggiorna ora».")

    async def do_unknown(self, text):
        await self.say(_pick("🤔 Non sono sicuro di aver capito.", "🤔 Mmm, questa non l'ho capita.",
                             "🤔 Scusa, non ho capito bene.")
                       + " Prova a dirmelo con altre parole, per esempio:\n"
                       + "\n".join("• " + x for x in random.sample(
                           ["«com'è andata oggi?»", "«operazioni aperte»", "«fammi vedere l'ultima operazione»",
                            "«quanto ho sul conto?»", "«quale canale rende di più?»", "«prezzo dell'oro»",
                            "«perché non ha copiato l'ultimo segnale?»", "«resoconto della settimana»",
                            "«il mercato è aperto?»", "«chiudi tutto»"], 4))
                       + "\n\nOppure scrivi «aiuto» per vedere tutto.", MENU)

    # ------------------------------------------------------------ stato, conto, impostazioni
    async def do_status(self, _text):
        st = self.engine.status_snapshot()
        ok = "✅"
        lines = ["🩺 <b>Stato del programma</b>",
                 f"{ok if st['telegram'] else '⚠️'} Telegram: " + (
                     f"in ascolto su {_plural(len(st['channels']), 'canale', 'canali')}"
                     if st["telegram"] else "non collegato"),
                 f"{ok if st['mt5'] else '⚠️'} MetaTrader: {'collegato' if st['mt5'] else 'non collegato'}",
                 ("⏸ Copia dei segnali in <b>pausa</b>" if st["paused"] else "▶️ Copia dei segnali attiva"),
                 ("🧪 Modalità prova: legge i segnali ma non apre ordini" if st["dry_run"] else "💼 Modalità reale")]
        lines.append(f"📂 Operazioni aperte: {len(st['positions'])} · ordini in attesa: {len(st['orders'])}")
        last = list(self.engine.journal)[-1:] if getattr(self.engine, "journal", None) else []
        if last:
            lines.append(f"📡 Ultimo messaggio dai canali: {_ago(time.time() - last[0]['t'])} "
                         f"({html.escape(last[0]['channel'])})")
        if st["telegram"] and st["mt5"] and not st["paused"]:
            lines.append("\n" + _pick("Tutto a posto 👌", "Tutto regolare, sto lavorando 💪", "Va tutto bene ✅"))
        await self.say("\n".join(lines))

    async def do_account(self, _text):
        why = self._mt5()
        if why:
            await self.say(why)
            return
        st = self.engine.status_snapshot()
        acc = st["account"] or {}
        ccy = acc.get("currency", "EUR")
        kind = {0: "Demo", 1: "Gara", 2: "Reale"}.get(acc.get("trade_mode"), "")
        floating = sum(float(p.get("profit") or 0) for p in st["positions"])
        lines = [f"💰 <b>Conto {kind} {html.escape(str(acc.get('login', '')))}</b>",
                 f"Patrimonio (equity): <b>{num(acc.get('equity', 0))} {ccy}</b>",
                 f"Saldo: {num(acc.get('balance', 0))} {ccy}",
                 f"Margine libero: {num(acc.get('free_margin', 0))} {ccy}"]
        if st["today_pl"] is not None:
            lines.append(f"Oggi: <b>{money(st['today_pl'], ccy)}</b>")
        lines.append(f"Operazioni aperte: {len(st['positions'])}"
                     + (f" · in corso {money(floating, ccy)}" if st["positions"] else ""))
        await self.say("\n".join(lines))

    async def do_settings(self, _text):
        s = self.engine.settings.get()
        ccy = self._ccy()
        lot = {"fixed": f"lotto fisso <b>{num(s['fixed_lot'])}</b> per posizione",
               "risk_percent": f"rischio <b>{num(s['risk_percent'], 1)}%</b> del saldo per segnale",
               "risk_money": f"rischio <b>{num(s['risk_money'])} {ccy}</b> per segnale"}.get(s["lot_mode"], s["lot_mode"])
        tp = {"split": "una posizione per ogni TP", "first": "solo il primo TP", "last": "solo l'ultimo TP",
              "index": f"solo il TP n° {s.get('tp_index', 1)}"}.get(s["multi_tp_mode"], s["multi_tp_mode"])
        lines = ["⚙️ <b>Impostazioni generali</b>",
                 ("🧪 Modalità prova (non apre ordini)" if s["dry_run"] else "💼 Modalità reale")
                 + (" · ⏸ in pausa" if s["paused"] else ""),
                 f"Lotto: {lot}",
                 f"Lotto massimo per operazione: {num(s['max_lot_per_trade'])}",
                 f"Operazioni aperte al massimo: {s['max_open_trades']} (per strumento: {s['max_trades_per_symbol']})",
                 f"Segnali con più TP: {tp}"]
        if s.get("min_sl_distance_pips"):
            lines.append(f"Distanza minima dallo Stop Loss: {s['min_sl_distance_pips']} pips")
        if s.get("zone_wait"):
            lines.append(f"Aspetta il prezzo del segnale: sì, fino a {s['zone_wait_seconds']} secondi")
        if s.get("daily_loss_limit"):
            lines.append(f"Stop alla perdita giornaliera: {num(s['daily_loss_limit'])} {ccy}")
        if s.get("daily_profit_target"):
            lines.append(f"Obiettivo giornaliero: {num(s['daily_profit_target'])} {ccy}")
        if s.get("channel_overrides"):
            lines.append(f"Canali con impostazioni personalizzate: {len(s['channel_overrides'])}")
        lines.append("\nSi cambiano dall'app sul Mac: Impostazioni → Trading (o ⚙ accanto a un canale).")
        await self.say("\n".join(lines))

    async def do_channels(self, _text):
        eng = self.engine
        s = eng.settings.get()
        copy = list(eng.channels.values())
        radar = [c.get("name", "?") for c in s.get("radar_channels", [])]
        lines = ["📡 <b>Canali</b>"]
        lines.append(("Copio i segnali da: " + ", ".join(html.escape(c) for c in copy)) if copy
                     else "Al momento non copio nessun canale (si sceglie nell'app: Impostazioni → Telegram).")
        if radar:
            lines.append("Osservo col Radar (senza copiare): " + ", ".join(html.escape(c) for c in radar))
        lines.append("\nVuoi sapere quale rende di più? Scrivimi «quale canale rende di più?»")
        await self.say("\n".join(lines))

    # ------------------------------------------------------------ prezzi e mercato
    async def _quotes(self, text):
        eng = self.engine
        stds = symbol_names(text)
        if not stds:
            stds = sorted({p["symbol"] for p in eng.my_positions()}) or ["XAUUSD"]
        out = []
        for std in stds[:4]:
            sym = eng.resolve_symbol(std) or std
            q = await eng._quote(sym)
            out.append((std, sym, q))
        return out

    async def do_price(self, text):
        why = self._mt5()
        if why:
            await self.say(why)
            return
        lines = []
        for std, sym, q in await self._quotes(text):
            name = NICE.get(std.upper(), html.escape(sym))
            if not q:
                lines.append(f"{name}: non disponibile sul tuo broker (o mercato chiuso)")
                continue
            bid, ask, point = q
            d = max(0, min(5, round(-math.log10(point)))) if point else 2
            lines.append(f"{name} ({html.escape(sym)}): <b>{num(bid, d)}</b> / {num(ask, d)} · spread "
                         f"{round((ask - bid) / point) if point else '?'} punti")
        await self.say("💹 " + "\n".join(lines))

    async def do_spread(self, text):
        await self.do_price(text)

    async def do_market(self, _text):
        now = dt.datetime.now(dt.timezone.utc)
        wd, h = now.weekday(), now.hour + now.minute / 60
        closed = wd == 5 or (wd == 6 and h < 22) or (wd == 4 and h >= 21.5)
        if closed:
            days = (6 - wd) % 7
            reopen = (now + dt.timedelta(days=days)).replace(hour=22, minute=0, second=0, microsecond=0)
            if reopen <= now:
                reopen += dt.timedelta(days=7)
            loc = reopen.astimezone()
            await self.say(f"😴 Ora il mercato è <b>chiuso</b> (fine settimana). Riapre {WEEKDAYS_IT[loc.weekday()]} "
                           f"verso le {loc:%H:%M} (ora del Mac). Le operazioni aperte restano lì fino alla riapertura.")
            return
        pause = 21 <= h < 22
        await self.say("✅ Il mercato è <b>aperto</b>." + (
            " Però in quest'ora l'oro e diversi strumenti fanno la pausa giornaliera, quindi può essere fermo."
            if pause else "") + " Chiude venerdì sera e riapre domenica sera.")

    # ------------------------------------------------------------ resoconti
    async def do_report(self, text):
        why = self._mt5()
        if why:
            await self.say(why)
            return
        await self.typing()
        label, kind, n = period(text)
        now_guess = int(time.time())
        start_guess, _ = bounds(kind, n, now_guess)
        closed, entries, now = await self._trades(start_guess)
        start, end = bounds(kind, n, now or now_guess)
        syms = match_symbols(text, {c["symbol"] for c in closed} | {e["symbol"] for e in entries})
        names = symbol_names(text)
        if names and not syms:
            await self.say(f"Non trovo operazioni su {', '.join(NICE.get(x, x) for x in names)} {label}.")
            return
        sel = [c for c in closed if start <= c["time"] < end and (not syms or c["symbol"] in syms)]
        opened = sum(1 for e in entries if start <= e["time"] < end and (not syms or e["symbol"] in syms))
        ccy = self._ccy()
        tot = sum(c["profit"] for c in sel)
        wins = [c for c in sel if c["profit"] > 0.005]
        losses = [c for c in sel if c["profit"] < -0.005]
        what = f" su {', '.join(sorted(self._nice(x) for x in syms))}" if syms else ""
        lines = [f"📊 <b>Resoconto {label}{what}</b>"]
        if not sel and not opened:
            lines.append(_pick("Nessuna operazione in questo periodo.", "In questo periodo non c'è stato niente.",
                               "Periodo tranquillo: nessuna operazione."))
        else:
            lines.append(f"Operazioni aperte: {opened} · chiuse: {len(sel)}")
            if sel:
                rate = round(100 * len(wins) / len(sel))
                ties = len(sel) - len(wins) - len(losses)
                lines.append(f"Vinte {len(wins)} · perse {len(losses)}" + (f" · pareggi {ties}" if ties else "")
                             + f" ({rate}% vinte)")
                lines.append(f"<b>Risultato: {money(tot, ccy)}</b>")
                days = max(1, round((min(end, (now or now_guess) // 86400 * 86400 + 86400) - start) / 86400))
                if days > 1:
                    lines.append(f"Media: {money(tot / days, ccy)} al giorno")
                if len(sel) > 1:
                    best = max(sel, key=lambda c: c["profit"])
                    worst = min(sel, key=lambda c: c["profit"])
                    lines.append(f"Migliore: {best['side']} {html.escape(best['symbol'])} {money(best['profit'], ccy)}"
                                 f" · peggiore: {worst['side']} {html.escape(worst['symbol'])} {money(worst['profit'], ccy)}")
                chans: dict = {}
                for c in sel:
                    chans[c["channel"] or "?"] = chans.get(c["channel"] or "?", 0) + c["profit"]
                if len(chans) > 1:
                    lines.append("")
                    lines.append("<i>Per canale:</i>")
                    for name, v in sorted(chans.items(), key=lambda kv: -kv[1]):
                        lines.append(f"• {html.escape(name)}: {money(v, ccy)}")
        st = self.engine.status_snapshot()
        if kind == "today" and not syms and st["today_pl"] is not None:
            lines.append(f"Guadagno della giornata (conto): <b>{money(st['today_pl'], ccy)}</b>")
        live = [p for p in st["positions"] if not syms or p["symbol"] in syms]
        if end > (now or now_guess) and live:
            floating = sum(float(p.get("profit") or 0) for p in live)
            lines.append(f"Ancora aperte: {len(live)} · in corso {money(floating, ccy)}")
        if sel:
            lines.append("")
            if tot > 0.005:
                lines.append(_pick("Bel risultato 💪", "Ottimo lavoro, si va avanti così 🚀", "Periodo positivo 👌",
                                   "Niente male! 😎"))
            elif tot < -0.005:
                lines.append(_pick("Periodo in perdita: capita, conta la costanza nel tempo 🧘",
                                   "Non è andata bene questa volta. Nel Radar puoi controllare il canale 🔎",
                                   "Un periodo negativo ci sta: guardiamo il lungo periodo 📈"))
            else:
                lines.append("Siamo in pari ⚖️")
        await self.say("\n".join(lines))

    async def do_drawdown(self, text):
        why = self._mt5()
        if why:
            await self.say(why)
            return
        await self.typing()
        label, kind, n = period(text, default="month")
        start_guess, _ = bounds(kind, n, int(time.time()))
        closed, _e, now = await self._trades(start_guess)
        start, end = bounds(kind, n, now or int(time.time()))
        sel = [c for c in closed if start <= c["time"] < end]
        ccy = self._ccy()
        if not sel:
            await self.say(f"Nessuna operazione chiusa {label}.")
            return
        cum = peak = dd = 0.0
        streak = worst_streak = good = best_streak = 0
        for c in sel:
            cum += c["profit"]
            peak = max(peak, cum)
            dd = min(dd, cum - peak)
            streak = streak + 1 if c["profit"] < -0.005 else 0
            good = good + 1 if c["profit"] > 0.005 else 0
            worst_streak, best_streak = max(worst_streak, streak), max(best_streak, good)
        await self.say(f"📉 <b>Calo massimo {label}</b>: <b>{money(dd, ccy)}</b>\n"
                       f"(la discesa più grande dal punto più alto, sulle operazioni chiuse)\n"
                       f"Serie peggiore: {_plural(worst_streak, 'perdita', 'perdite')} di fila · "
                       f"serie migliore: {_plural(best_streak, 'vincita', 'vincite')} di fila\n"
                       f"Risultato del periodo: {money(cum, ccy)} su {_plural(len(sel), 'operazione', 'operazioni')}")

    async def do_channels_rank(self, text):
        why = self._mt5()
        if why:
            await self.say(why)
            return
        await self.typing()
        label, kind, n = period(text, default="month")
        start_guess, _ = bounds(kind, n, int(time.time()))
        closed, _e, now = await self._trades(start_guess)
        start, end = bounds(kind, n, now or int(time.time()))
        sel = [c for c in closed if start <= c["time"] < end]
        if not sel:
            await self.say(f"Nessuna operazione chiusa {label}, quindi non posso fare la classifica dei canali.")
            return
        ccy = self._ccy()
        by: dict = {}
        for c in sel:
            b = by.setdefault(c["channel"] or "(sconosciuto)", {"n": 0, "w": 0, "tot": 0.0})
            b["n"] += 1
            b["w"] += c["profit"] > 0.005
            b["tot"] += c["profit"]
        rank = sorted(by.items(), key=lambda kv: -kv[1]["tot"])
        medals = ["🥇", "🥈", "🥉"]
        lines = [f"🏆 <b>Classifica dei canali {label}</b>"]
        for i, (name, b) in enumerate(rank):
            lines.append(f"{medals[i] if i < 3 else '•'} {html.escape(name)}: <b>{money(b['tot'], ccy)}</b> · "
                         f"{_plural(b['n'], 'operazione', 'operazioni')}, {round(100 * b['w'] / b['n'])}% vinte")
        if len(rank) > 1:
            lines.append(f"\nIl migliore è <b>{html.escape(rank[0][0])}</b>"
                         + (f", il peggiore {html.escape(rank[-1][0])}." if rank[-1][1]["tot"] < 0 else "."))
        await self.say("\n".join(lines))

    async def do_history(self, text):
        why = self._mt5()
        if why:
            await self.say(why)
            return
        await self.typing()
        closed, _e, _now = await self._trades(days=14)
        syms = match_symbols(text, {c["symbol"] for c in closed})
        rows = [c for c in closed if not syms or c["symbol"] in syms][::-1]
        if not rows:
            await self.say("Nessuna operazione chiusa negli ultimi 14 giorni.")
            return
        ccy = self._ccy()
        lines = ["🧾 <b>Ultime operazioni chiuse</b>"]
        for c in rows[:10]:
            icon = "✅" if c["profit"] > 0.005 else ("⚪️" if abs(c["profit"]) <= 0.005 else "❌")
            why = " (TP)" if c["tag"].startswith("[tp") else (" (SL)" if c["tag"].startswith("[sl") else "")
            lines.append(f"{icon} {c['side']} {html.escape(c['symbol'])} <b>{money(c['profit'], ccy)}</b>{why} · "
                         f"{_when(c['time'])}" + (f" · {html.escape(c['channel'])}" if c["channel"] else ""))
        kb = [[{"text": f"📈 #{c['pos']}", "callback_data": f"g:{c['pos']}"} for c in rows[i:i + 3]]
              for i in range(0, min(len(rows), 6), 3)]
        await self.say("\n".join(lines), {"inline_keyboard": kb})

    async def do_last_signal(self, _text):
        eng = self.engine
        items = [j for j in list(getattr(eng, "journal", [])) if not j.get("edited")][-3:]
        if not items:
            sigs = eng.db.data.get("signals", {})
            if not sigs:
                await self.say("Da quando il programma è acceso non è ancora arrivato nessun segnale 📭")
                return
            k = max(sigs, key=int)
            sg = sigs[k]
            await self.say(f"📡 <b>Ultimo segnale ricevuto</b> ({html.escape(sg.get('channel', '?'))}, "
                           f"{html.escape(str(sg.get('time', '')).replace('T', ' '))}):\n"
                           f"<blockquote>{html.escape(sg.get('text', '')[:500])}</blockquote>"
                           + ("Copiato ✅" if sg.get("tickets") else "Non copiato (scrivi «perché non ha copiato?»)"))
            return
        lines = ["📡 <b>Ultimi messaggi dai canali</b>"]
        for j in reversed(items):
            outcome = self._outcome(j)
            lines.append(f"\n<b>{html.escape(j['channel'])}</b> · {_ago(time.time() - j['t'])}\n"
                         f"<blockquote>{html.escape(j['text'][:300])}</blockquote>{outcome}")
        await self.say("\n".join(lines))

    @staticmethod
    def _outcome(j: dict) -> str:
        res = j.get("results") or []
        if any(r.startswith("APERTO") for r in res):
            return "✅ Copiato"
        if any(r.startswith("[PROVA") for r in res):
            return "🧪 Letto in modalità prova (nessun ordine inviato)"
        if j.get("kind") != "signal":
            return "ℹ️ " + html.escape(j.get("reading", ""))[:200]
        reasons = [r.replace("NON eseguito: ", "") for r in res if r]
        return "⛔️ Non copiato: " + html.escape("; ".join(reasons)[:300] or "nessun motivo registrato")

    # ------------------------------------------------------------ «perché?»
    async def do_why(self, text):
        t = clean(text)
        eng = self.engine
        if _has(t, r"\bpausa\b"):
            await self.say("⏸ La copia è in pausa perché è stata messa in pausa (dall'app o da qui). "
                           "Scrivimi «riprendi» per ripartire." if eng.settings["paused"] else
                           "La copia non è in pausa: è attiva ▶️")
            return
        about_close = _has(t, r"\b(chius\w*|chiuso|pers[oaie]|perdit\w*|stop|sl|male|negativ\w*|meno|tp|take)\b") and \
            not _has(t, r"\b(copiat\w*|copia|apert\w*|aperto|entrat\w*|pres[oa]|segnal\w*|ignorat\w*)\b")
        if about_close:
            await self._why_closed(text)
            return
        items = [j for j in list(getattr(eng, "journal", [])) if j.get("kind") == "signal" and not j.get("edited")]
        if not items:
            msg = "Da quando il programma è acceso non è arrivato nessun segnale, quindi non c'era niente da copiare 📭"
            if eng.settings["paused"]:
                msg += "\n⏸ In più la copia è in pausa."
            await self.say(msg)
            return
        j = items[-1]
        head = (f"L'ultimo segnale di <b>{html.escape(j['channel'])}</b> ({_ago(time.time() - j['t'])}):\n"
                f"<blockquote>{html.escape(j['text'][:300])}</blockquote>")
        res = j.get("results") or []
        if any(r.startswith("APERTO") for r in res):
            await self.say(head + "✅ In realtà questo l'ho copiato! Scrivimi «aperte» per vederlo.")
            return
        if any(r.startswith("[PROVA") for r in res):
            await self.say(head + "🧪 L'ho letto ma il programma è in <b>modalità prova</b>, quindi non apre ordini veri. "
                           "Si cambia nell'app: Impostazioni → Trading → Modalità prova.")
            return
        reasons = [self._explain(r.replace("NON eseguito: ", "")) for r in res if r]
        await self.say(head + "⛔️ Non l'ho copiato perché:\n" + "\n".join("• " + r for r in reasons or
                                                                         ["non è stato registrato un motivo"]))

    @staticmethod
    def _explain(reason: str) -> str:
        """Rende più chiaro il motivo tecnico."""
        r = reason.lower()
        extra = ""
        if "pausa" in r:
            extra = " (scrivimi «riprendi» per ripartire)"
        elif "stop loss" in r and ("distanza" in r or "vicino" in r or "oltre" in r):
            extra = " — il prezzo era già troppo vicino allo Stop Loss, entrare sarebbe stato rischioso"
        elif "doppi" in r or "duplicat" in r or "già" in r:
            extra = " — era la ripetizione di un segnale già ricevuto"
        elif "massimo" in r or "limite" in r:
            extra = " — era stato raggiunto un limite delle impostazioni"
        elif "spread" in r:
            extra = " — lo spread era troppo alto"
        elif "attesa" in r or "aspett" in r or "prezzo" in r:
            extra = " — il prezzo non è arrivato dove serviva entro il tempo di attesa"
        return html.escape(reason) + extra

    async def _why_closed(self, text):
        why = self._mt5()
        if why:
            await self.say(why)
            return
        await self.typing()
        closed, _e, _now = await self._trades(days=10)
        nums = tickets_in(text)
        syms = match_symbols(text, {c["symbol"] for c in closed})
        pool = [c for c in closed if (not nums or c["pos"] in nums) and (not syms or c["symbol"] in syms)]
        if not pool:
            await self.say("Non trovo operazioni chiuse negli ultimi 10 giorni.")
            return
        c = pool[-1]
        ccy = self._ccy()
        moved_small = abs(c["exit_price"] - c["entry_price"]) <= max(0.0005 * c["entry_price"], 1e-9) * 0.2
        if c["tag"].startswith("[tp"):
            reason = "ha raggiunto il <b>Take Profit</b> 🎯"
        elif c["tag"].startswith("[sl"):
            reason = ("lo Stop Loss era stato spostato a <b>pareggio</b>, quindi è uscita in pari ⚖️" if moved_small
                      else "ha toccato lo <b>Stop Loss</b> 🛑 (il prezzo è andato contro fino al livello di protezione)")
        else:
            reason = "è stata chiusa dal programma o a mano (non da TP/SL)"
            near = [j for j in list(getattr(self.engine, "journal", []))
                    if j.get("kind") in ("close", "partial", "tp_hit") and abs(j["t"] - time.time()) < 3 * 86400]
            if near:
                j = near[-1]
                reason = (f"il canale <b>{html.escape(j['channel'])}</b> ha scritto "
                          f"«{html.escape(j['text'][:120])}» e l'ho gestita come da impostazioni")
        await self.say(f"{'✅' if c['profit'] > 0 else '❌'} {c['side']} {html.escape(c['symbol'])} (#{c['pos']}) chiusa "
                       f"{_when(c['time'])} con <b>{money(c['profit'], ccy)}</b>: {reason}.\n"
                       f"Entrata {price(c['entry_price'])} → uscita {price(c['exit_price'])}"
                       + (f" · canale {html.escape(c['channel'])}" if c["channel"] else ""),
                       {"inline_keyboard": [[{"text": "📈 Vedi il grafico", "callback_data": f"g:{c['pos']}"}]]})

    # ------------------------------------------------------------ operazioni aperte
    async def do_floating(self, _text):
        why = self._mt5()
        if why:
            await self.say(why)
            return
        st = self.engine.status_snapshot()
        ccy = (st["account"] or {}).get("currency", "EUR")
        pos = st["positions"]
        if not pos:
            msg = "In questo momento non hai operazioni aperte 😌"
        else:
            fl = sum(float(p.get("profit") or 0) for p in pos)
            mood = "🟢 Sì, stai guadagnando" if fl > 0.005 else ("🔴 Al momento sei in perdita" if fl < -0.005
                                                                 else "⚪️ Sei in pari")
            msg = f"{mood}: {_plural(len(pos), 'operazione aperta', 'operazioni aperte')}, in corso <b>{money(fl, ccy)}</b>."
        if st["today_pl"] is not None:
            msg += f"\nOggi in tutto (conto): {money(st['today_pl'], ccy)}"
        await self.say(msg, {"inline_keyboard": [[{"text": "📂 Dettagli", "callback_data": "p:list"}]]} if pos else None)

    async def do_positions(self, text, intro: str = ""):
        why = self._mt5()
        if why:
            await self.say(why)
            return
        pos = self.engine.my_positions()
        orders = self.engine.my_orders()
        syms = match_symbols(text or "", {p["symbol"] for p in pos} | {o["symbol"] for o in orders})
        if syms:
            pos = [p for p in pos if p["symbol"] in syms]
            orders = [o for o in orders if o["symbol"] in syms]
        ccy = self._ccy()
        if not pos and not orders:
            await self.say((intro + "\n" if intro else "") + _pick("Non ci sono operazioni aperte in questo momento 😌",
                                                                   "Nessuna operazione aperta adesso.",
                                                                   "Tutto chiuso: nessuna operazione in corso 😌"))
            return
        lines = [intro] if intro else []
        if pos:
            floating = sum(float(p.get("profit") or 0) for p in pos)
            lines.append(f"📂 <b>Operazioni aperte ({len(pos)})</b> · in corso <b>{money(floating, ccy)}</b>")
        kb = []
        for p in pos[:10]:
            sig = self._signal(p["ticket"], p.get("comment", ""))
            cur = float(p.get("price_current") or 0)
            dist = ""
            if cur and (p.get("tp") or p.get("sl")):
                bits = []
                if p.get("tp"):
                    bits.append(f"al TP mancano {num(abs(p['tp'] - cur), 2 if cur >= 100 else 5)}")
                if p.get("sl"):
                    bits.append(f"allo SL {num(abs(cur - p['sl']), 2 if cur >= 100 else 5)}")
                dist = "\n" + " · ".join(bits) + f" (prezzo ora {price(cur)})"
            lines.append(f"\n{'🟢' if p['side'] == 'buy' else '🔴'} <b>{p['side'].upper()} {html.escape(p['symbol'])}</b> "
                         f"{num(p['volume'])} · #{p['ticket']}\n"
                         f"Aperta a {price(p['price_open'])} · SL {price(p.get('sl'))} · TP {price(p.get('tp'))}\n"
                         f"Ora: <b>{money(float(p.get('profit') or 0), ccy)}</b>"
                         + (f" · {html.escape(sig['channel'])}" if sig.get("channel") else "") + dist)
            kb.append([{"text": f"📈 #{p['ticket']}", "callback_data": f"g:{p['ticket']}"},
                       {"text": "⚖️ Pareggio", "callback_data": f"b:{p['ticket']}"},
                       {"text": "½ Chiudi metà", "callback_data": f"h:{p['ticket']}"},
                       {"text": "✖️ Chiudi", "callback_data": f"c:{p['ticket']}"}])
        if orders:
            lines.append(f"\n⏳ <b>Ordini in attesa ({len(orders)})</b>")
            for o in orders[:10]:
                lines.append(f"• {html.escape(o['type'])} {html.escape(o['symbol'])} {num(o['volume'])} a {price(o['price'])}")
        if len(pos) > 1:
            kb.append([{"text": "⚖️ Tutte a pareggio", "callback_data": "b:all"},
                       {"text": "✖️ Chiudi tutto", "callback_data": "c:all"}])
        await self.say("\n".join(lines), {"inline_keyboard": kb} if kb else None)

    # ------------------------------------------------------------ foto del grafico
    async def do_chart(self, text):
        nums = tickets_in(text)
        t = clean(text)
        step = 1 if _has(t, r"\b(precedente|prima|un altra|altra)\b") else (
            -1 if _has(t, r"\b(successiva|prossima|dopo)\b") else 0)
        await self.send_chart(nums[0] if nums else None, text, step)

    async def send_chart(self, ticket: int | None, text: str = "", step: int = 0):
        why = self._mt5()
        if why:
            await self.say(why)
            return
        if self.renderer is None:
            await self.say("Le foto del grafico si possono fare solo con la finestra del programma aperta.")
            return
        from .chart import auto_timeframe, build_trades, fetch, parse_deals, parse_rates, rates_range
        await self.typing("upload_photo")
        eng = self.engine
        txt, err, now = await fetch(eng.bridge, {"action": "HISTORY", "days": 30})
        if err:
            await self.say(f"Non riesco a leggere lo storico da MetaTrader: {html.escape(err)}")
            return
        trades = build_trades(parse_deals(txt or ""), int(eng.settings["magic"]), eng.my_positions(), eng.my_orders())
        if not trades:
            await self.say("Non trovo operazioni del programma negli ultimi 30 giorni.")
            return
        tr = None
        if ticket is not None:
            tr = next((t for t in trades if t.key == ticket), None)
            if tr is None:
                await self.say(f"Non trovo l'operazione #{ticket} negli ultimi 30 giorni.")
                return
            order = [t.key for t in sorted(trades, key=lambda t: -(t.entry_time or 0))]
            self.ctx.update(chart=order, chart_i=order.index(tr.key), intent="chart", time=time.time())
        else:
            syms = match_symbols(text, {t.symbol for t in trades})
            pool = [t for t in trades if t.symbol in syms] if syms else trades
            pool = [t for t in pool if not t.is_order] or pool
            pool.sort(key=lambda t: (-(t.entry_time or 0), -(t.exit_time or 0)))
            keys = [t.key for t in pool]
            i = 0
            if step and self.ctx.get("chart"):
                prev = self.ctx["chart"]
                i = max(0, min(len(prev) - 1, self.ctx.get("chart_i", 0) + step))
                if i == self.ctx.get("chart_i", 0):
                    await self.say("Non ce ne sono altre " + ("più vecchie" if step > 0 else "più recenti")
                                   + " negli ultimi 30 giorni.")
                    return
                keys = prev
            tr = next(t for t in trades if t.key == keys[i])
            self.ctx.update(chart=keys, chart_i=i, intent="chart", time=time.time())
        tf = "M15" if tr.entry_time is None else auto_timeframe(max((tr.exit_time or now or tr.entry_time) - tr.entry_time, 60) * 2)
        start, stop = rates_range(tr, tf, now or int(time.time()))
        rtxt, err, _now = await fetch(eng.bridge, {"action": "RATES", "symbol": tr.symbol, "tf": tf,
                                                   "from": max(0, start), "to": stop})
        bars = parse_rates(rtxt or "") if not err else []
        if not bars:
            await self.say(f"Non riesco ad avere le candele di {html.escape(tr.symbol)}"
                           + (f": {html.escape(err)}" if err else "."))
            return
        try:
            png = await asyncio.wait_for(asyncio.wrap_future(self.renderer(bars, tr, tf)), 30)
        except Exception as e:      # noqa: BLE001
            log.warning("foto del grafico: %s", e)
            await self.say("Non sono riuscito a disegnare il grafico, riprova tra poco.")
            return
        ccy = self._ccy()
        sig = self._signal(tr.key)
        buy = tr.side == "buy"
        head = f"{'🟢' if buy else '🔴'} <b>{tr.side.upper()} {html.escape(tr.symbol)}</b>"
        if tr.is_order:
            lines = [head + f" · ordine in attesa a {price(tr.entry_price)}"]
        else:
            lines = [head + f" · {num(tr.volume)} lotti · #{tr.key}",
                     f"Entrata {price(tr.entry_price)} ({_when(tr.entry_time)})"
                     + (f" → uscita {price(tr.exit_price)} ({_when(tr.exit_time)})" if tr.exit_time else " · ancora aperta")]
        if tr.sl or tr.tp:
            lines.append(f"SL {price(tr.sl)} · TP {price(tr.tp)}")
        if not tr.is_order:
            lines.append(f"Risultato: <b>{money(tr.profit, ccy)}</b>{' (in corso)' if tr.is_open else ''}")
        if sig.get("channel"):
            lines.append(f"Canale: {html.escape(sig['channel'])}")
        lines.append(f"<i>Candele {tf}</i>")
        row = [{"text": "⬅️ Precedente", "callback_data": "g:prev"}]
        if tr.is_open and not tr.is_order:
            row = [{"text": "🔄 Aggiorna", "callback_data": f"g:{tr.key}"},
                   {"text": "⚖️ Pareggio", "callback_data": f"b:{tr.key}"},
                   {"text": "✖️ Chiudi", "callback_data": f"c:{tr.key}"}]
        markup = {"inline_keyboard": [row]}
        s = eng.settings.get()
        try:
            res = await asyncio.to_thread(self.post_photo, s["notify_bot_token"], s["notify_chat_id"], png,
                                          "\n".join(lines)[:1000], markup)
            if not res.get("ok"):
                raise RuntimeError(res.get("description", "errore"))
        except Exception as e:      # noqa: BLE001
            log.warning("invio foto: %s", e)
            await self.say("Non sono riuscito a mandare la foto del grafico, riprova tra poco.")

    # ------------------------------------------------------------ azioni (sempre con conferma)
    def _choose(self, text: str) -> list[int] | None:
        """Posizioni nominate: ticket, simbolo, «tutto» (None = tutte). [] = non chiaro."""
        pos = self.engine.my_positions()
        t = clean(text)
        nums = [n for n in tickets_in(text) if n in {p["ticket"] for p in pos}]
        if nums:
            return nums
        syms = match_symbols(text, {p["symbol"] for p in pos})
        sel = [p for p in pos if p["symbol"] in syms] if syms else list(pos)
        side = None
        if _has(t, r"\b(buy|acquist\w*|long|rialzo)\b"):
            side = "buy"
        elif _has(t, r"\b(sell|vendit\w*|short|ribasso)\b"):
            side = "sell"
        if side:
            sel = [p for p in sel if p["side"] == side]
        if _has(t, r"\b(in perdita|in rosso|negativ\w*|che perdono)\b"):
            sel = [p for p in sel if float(p.get("profit") or 0) < 0]
        elif _has(t, r"\b(in guadagno|in profitto|in verde|positiv\w*|che guadagnano)\b"):
            sel = [p for p in sel if float(p.get("profit") or 0) > 0]
        filtered = bool(syms or side) or _has(t, r"\b(perdita|rosso|negativ|guadagno|profitto|verde|positiv)")
        if filtered:
            return [p["ticket"] for p in sel] if sel else []
        if _has(t, r"\b(tutt[oaie]|ogni|all)\b"):
            return None
        if len(pos) == 1:
            return [pos[0]["ticket"]]
        return []

    def _describe(self, tickets) -> str:
        pos = {p["ticket"]: p for p in self.engine.my_positions()}
        ccy = self._ccy()
        out = []
        for t in tickets:
            p = pos.get(t)
            if p:
                out.append(f"{p['side'].upper()} {html.escape(p['symbol'])} {num(p['volume'])} (#{t}, ora "
                           f"{money(float(p.get('profit') or 0), ccy)})")
        return ", ".join(out)

    async def ask(self, action: str, tickets, question: str, percent: float = 50):
        nonce = uuid.uuid4().hex[:10]
        now = time.time()
        self.pending = {k: v for k, v in self.pending.items() if now - v["t"] < CONFIRM_TTL}
        self.pending[nonce] = {"action": action, "tickets": tickets, "t": now, "what": question, "percent": percent}
        yes = {"close": "✅ Sì, chiudi", "half": "✅ Sì, chiudi", "breakeven": "✅ Sì, a pareggio",
               "pause": "✅ Sì, metti in pausa", "resume": "✅ Sì, riprendi"}[action]
        await self.say(f"❓ {question}\n<i>(puoi anche rispondere «sì» o «no»)</i>",
                       {"inline_keyboard": [[{"text": yes, "callback_data": f"y:{nonce}"},
                                             {"text": "Annulla", "callback_data": f"n:{nonce}"}]]})

    async def do_close(self, text):
        why = self._mt5()
        if why:
            await self.say(why)
            return
        pct = half_requested(text)
        await self.ask_close(self._choose(text), pct)

    async def ask_close(self, tickets, percent: float | None = None):
        pos = self.engine.my_positions()
        if not pos and not self.engine.my_orders():
            await self.say("Non c'è niente di aperto da chiudere 😌")
            return
        if tickets == []:
            await self.do_positions("", intro="Quale vuoi chiudere? Scegli qui sotto 👇")
            return
        part = f"il <b>{percent:g}%</b> di " if percent else ""
        if tickets is None:
            if percent:
                await self.ask("half", [p["ticket"] for p in pos],
                               f"Chiudo {part}tutte le operazioni aperte ({len(pos)})?", percent)
            else:
                n_ord = len(self.engine.my_orders())
                await self.ask("close", None, f"Chiudo <b>TUTTE</b> le operazioni aperte ({len(pos)})"
                               + (f" e cancello gli ordini in attesa ({n_ord})" if n_ord else "") + "?")
            return
        await self.ask("half" if percent else "close", tickets, f"Chiudo {part}{self._describe(tickets)}?",
                       percent or 100)

    async def do_breakeven(self, text):
        why = self._mt5()
        if why:
            await self.say(why)
            return
        await self.ask_breakeven(self._choose(text))

    async def ask_breakeven(self, tickets):
        pos = self.engine.my_positions()
        if not pos:
            await self.say("Non ci sono operazioni aperte da mettere a pareggio.")
            return
        if tickets == []:
            await self.do_positions("", intro="Quale vuoi mettere a pareggio? Scegli qui sotto 👇")
            return
        if tickets is None:
            await self.ask("breakeven", None, f"Metto a pareggio tutte le operazioni aperte ({len(pos)})?")
            return
        await self.ask("breakeven", tickets, f"Metto a pareggio {self._describe(tickets)}?")

    async def do_pause(self, _text):
        if self.engine.settings["paused"]:
            await self.say("La copia dei segnali è già in pausa ⏸\nScrivimi «riprendi» quando vuoi ripartire.")
            return
        await self.ask("pause", None, "Metto in <b>pausa</b> la copia dei segnali? I nuovi segnali verranno ignorati; "
                                      "le operazioni già aperte continuano a essere gestite.")

    async def do_resume(self, _text):
        if not self.engine.settings["paused"]:
            await self.say("La copia dei segnali è già attiva ▶️")
            return
        await self.ask("resume", None, "Riprendo la copia dei segnali?")

    async def on_button(self, data: str, message_id):
        kind, _, arg = data.partition(":")
        if kind == "g":
            if arg == "prev":
                await self.send_chart(None, "", 1)
            else:
                await self.send_chart(int(arg) if arg.isdigit() else None)
        elif kind in ("c", "h", "b"):
            why = self._mt5()
            if why:
                await self.say(why)
                return
            tickets = None if arg == "all" else [int(arg)]
            if tickets and tickets[0] not in {p["ticket"] for p in self.engine.my_positions()}:
                await self.say(f"L'operazione #{arg} non è più aperta.")
                return
            if kind == "b":
                await self.ask_breakeven(tickets)
            else:
                await self.ask_close(tickets, 50 if kind == "h" else None)
        elif kind == "p":
            await self.do_positions("")
        elif kind in ("y", "n"):
            job = self.pending.pop(arg, None)
            if job is None or time.time() - job["t"] > CONFIRM_TTL:
                await self.edit(message_id, "⌛️ Richiesta scaduta: chiedimelo di nuovo.")
                return
            if kind == "n":
                await self.edit(message_id, "👌 Annullato, non ho fatto niente.")
                return
            await self.execute(job, message_id)

    async def execute(self, job: dict, message_id):
        eng = self.engine
        action, tickets = job["action"], job["tickets"]
        if action in ("pause", "resume"):
            eng.settings.update({"paused": action == "pause"})
            eng.ui.on_log("Da Telegram: " + ("copia in pausa" if action == "pause" else "copia ripresa"), "warn")
            eng.ui.on_status(eng.status_snapshot())
            await self.edit(message_id, "⏸ Fatto: copia dei segnali in pausa. Scrivimi «riprendi» per ripartire."
                            if action == "pause" else "▶️ Fatto: la copia dei segnali è di nuovo attiva.")
            return
        why = self._mt5()
        if why:
            await self.edit(message_id, why)
            return
        if action == "close":
            res = await eng.button("close", tickets, 100)
        elif action == "half":
            res = await eng.button("close", tickets, job.get("percent") or 50)
        else:
            res = await eng.button("breakeven", tickets)
        name = {"close": "chiusura", "half": "chiusura parziale", "breakeven": "pareggio"}[action]
        eng.ui.on_log(f"Da Telegram: {name}", "trade")
        for r in res:
            eng.ui.on_log(f"→ {r}", "trade")
        lines = []
        for r in res:
            if r.startswith("OK "):
                lines.append("✅ " + html.escape(r[3:]))
            elif r.startswith("[PROVA"):
                lines.append("🧪 " + html.escape(r) + " (modalità prova: non inviato a MetaTrader)")
            else:
                lines.append("⚠️ " + html.escape(r))
        await self.edit(message_id, "<b>Fatto</b>\n" + "\n".join(lines or ["nessuna operazione"]))
