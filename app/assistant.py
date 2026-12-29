"""Assistente su Telegram: il bot delle notifiche risponde quando gli scrivi, come una chat.

Capisce l'italiano normale (anche con errori di battitura e abbreviazioni) grazie a brain.py, ricorda il discorso
(«e ieri?», «e l'oro?», «la precedente»), risponde a più domande nello stesso messaggio e, quando non è sicuro,
chiede «Intendevi…?» e impara dalla risposta (le frasi imparate restano salvate).
Risponde su: resoconti di qualsiasi periodo, canale o strumento, operazioni aperte, foto dei grafici, conto, prezzi,
mercato, canali, ultimi segnali e perché non sono stati copiati, perché un'operazione si è chiusa, confronti,
giorni e orari migliori, medie, stime, serie, record, impostazioni, significato delle parole del trading…
più due chiacchiere. Può chiudere operazioni, metterle a pareggio e mettere in pausa la copia, ma sempre e
solo dopo una conferma. Risponde soltanto alla chat collegata nelle Impostazioni.
Nessun servizio esterno oltre a Telegram e nessun costo: tutto gira nel programma.
"""
from __future__ import annotations

import asyncio
import collections
import datetime as dt
import html
import json
import logging
import math
import random
import re
import time
import urllib.error
import urllib.request
import uuid

from . import knowledge
from .brain import (ACTIONS, CHAT, DANGER, FOLLOW_UP, LABELS, NICE, Semantic, analyze, bounds, clean, find_channels,
                    core_intent, half_requested, is_follow_up, match_symbols, mentions_period, norm, period, period_words,
                    route, sides_named, split_multi, symbol_names, tickets_in, timeframe, understand)
from .brain_examples import pairs as _example_pairs
from .config import DATA_DIR
from .notifier import API, money, num, price

__all__ = ["Assistant", "understand", "period", "match_symbols", "tickets_in", "norm"]
log = logging.getLogger(__name__)
CONFIRM_TTL = 180           # secondi di validità di una conferma
CONTEXT_TTL = 900           # per quanto ricorda l'argomento del discorso
MEMORY = DATA_DIR / "assistente.json"   # frasi che l'assistente ha imparato da te

MENU = {"keyboard": [["📊 Oggi", "📅 Settimana", "🗓 Mese"],
                     ["📂 Aperte", "📈 Ultima operazione", "💰 Conto"],
                     ["🥇 Prezzo oro", "📡 Ultimo segnale", "🏆 Canale migliore"],
                     ["⏸ Pausa", "▶️ Riprendi", "🎛 Setup"],
                     ["📸 Screenshot", "❓ Aiuto"]],
        "resize_keyboard": True, "is_persistent": True}

HELP = ("Scrivimi come scriveresti a una persona, anche con errori o abbreviazioni, e anche più domande insieme 🙂 "
        "Puoi anche mandarmi un <b>vocale</b> 🎙: lo ascolto sul Mac e ti rispondo. Per esempio:\n\n"
        "📊 <b>Risultati</b>: «com'è andata oggi?», «e ieri?», «resoconto di novembre», «quanto ho fatto il 15/11?», "
        "«quanto ho fatto con l'oro questa settimana?», «come va Segnali Pro?»\n"
        "🔎 <b>Analisi</b>: «oggi rispetto a ieri», «meglio le buy o le sell?», «a che ora guadagno di più?», "
        "«guadagno medio», «se continuo così quanto faccio a fine mese?», «quante di fila?», «il mio record», "
        "«calo massimo»\n"
        "📂 <b>Operazioni</b>: «cosa ho aperto?», «sto guadagnando?», «quanto manca al TP?», "
        "«ultime chiuse», «perché si è chiusa?»\n"
        "📈 <b>Grafici</b>: «fammi vedere l'ultima operazione», «foto dell'oro», poi «la precedente»\n"
        "📸 <b>MetaTrader dal vivo</b>: «screenshot», «screenshot dell'oro a 5 minuti»; con «🔴 In diretta» la foto si "
        "aggiorna da sola ogni 5 secondi\n"
        "📡 <b>Canali e segnali</b>: «quale canale rende di più?», «ultimo segnale», «perché non ha copiato?», "
        "«aggiornami»\n"
        "🧪 <b>Prova un messaggio</b>: «prova: BUY GOLD 2350 SL 2340 TP 2360», «prova per Segnali Pro: …», oppure "
        "<b>inoltrami</b> un messaggio dal canale: ti dico come lo leggo e cosa farei (senza aprire niente)\n"
        "💰 <b>Conto e mercato</b>: «quanto ho sul conto?», «come si chiama il conto?», «quanto rischio adesso?», "
        "«prezzo dell'oro», «il mercato è aperto?»\n"
        "🎬 <b>Video</b>: «mandami il video della giornata»\n"
        "📖 <b>Spiegazioni</b>: «cos'è lo spread?», «cosa vuol dire pareggio?», «come funziona il pareggio?»\n"
        "🧭 <b>L'app</b>: «dove cambio il lotto?», «come aggiungo un canale?», «il programma è sicuro?»\n"
        "🔔 <b>Notifiche</b>: «riepilogo alle 21», «non mandarmi le notifiche delle chiusure»\n"
        "⚙️ <b>Programma</b>: «tutto ok?», «che lotto uso?», «che versione sei?»\n"
        "🛠 <b>Azioni</b>: «chiudi tutto», «chiudi metà oro», «metti a pareggio», «pausa», «riprendi» "
        "(chiedo sempre conferma)\n"
        "\n"
        "Se non sono sicuro di aver capito ti chiedo «Intendevi…?»: dalla tua risposta imparo. Puoi anche dirmi "
        "«ripeti», «non ho capito» o chiedermi «cosa non hai capito?».")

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


def _post_media(token: str, chat_id: str, message_id: int, png: bytes, caption: str, markup: dict | None = None,
                timeout: float = 40) -> dict:
    """Sostituisce la foto di un messaggio già mandato (per lo screenshot in diretta)."""
    b = uuid.uuid4().hex
    media = {"type": "photo", "media": "attach://photo", "caption": caption, "parse_mode": "HTML"}
    fields = {"chat_id": chat_id, "message_id": str(message_id), "media": json.dumps(media)}
    if markup:
        fields["reply_markup"] = json.dumps(markup)
    parts = [f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items()]
    parts.append(f'--{b}\r\nContent-Disposition: form-data; name="photo"; filename="metatrader.png"\r\n'
                 f'Content-Type: image/png\r\n\r\n'.encode() + png + b"\r\n")
    parts.append(f"--{b}--\r\n".encode())
    req = urllib.request.Request(f"{API}/bot{token}/editMessageMedia", data=b"".join(parts),
                                 headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:            # Telegram risponde 400/429 con una spiegazione
        try:
            return json.loads(e.read().decode())
        except ValueError:
            return {"ok": False, "description": str(e)}


def _has(t: str, pattern: str) -> bool:
    return re.search(pattern, t) is not None


def _when(t: int | None) -> str:
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%d/%m %H:%M") if t else "–"


def _cb(data: str) -> str:
    """Dati di un pulsante: Telegram ne accetta al massimo 64 byte."""
    b = data.encode("utf-8")[:64]
    return b.decode("utf-8", "ignore")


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


# ============================================================================ AI nel bot
AI_TTL = 1800               # per quanto l'AI ricorda la conversazione
AI_SYSTEM = """Sei l'assistente del programma «Telegram MT5 Copier», che gira sul Mac dell'utente: legge i segnali dei
canali Telegram che l'utente ha scelto e li copia su MetaTrader 5. Ora parli con l'utente nel suo bot di Telegram.

Come rispondere:
- In italiano, informale e chiaro, come un amico esperto di trading. Breve: di solito 5-15 righe; di più solo se
  l'utente chiede un'analisi o un elenco.
- Usa SOLO i DATI DEL PROGRAMMA qui sotto. Non inventare numeri, date, operazioni o canali. Se un dato non c'è dillo
  chiaramente e, se puoi, spiega dove trovarlo (nell'app o con una frase da scrivere al bot).
- Puoi fare calcoli sui dati (somme, medie, percentuali, confronti): falli con attenzione e mostra il conto in breve.
- Puoi dare la tua opinione su canali e impostazioni in base ai dati, dicendo sempre i rischi e quanto sono affidabili i
  numeri (pochi dati = poco affidabile). Non prevedere dove andrà il prezzo e non promettere guadagni.
- Non puoi fare azioni (aprire, chiudere, spostare lo SL, mettere in pausa, cambiare impostazioni). Se l'utente lo
  chiede, digli la frase esatta da scrivere al bot (vedi COSA SA FARE IL BOT) oppure dove farlo nell'app; le azioni del
  bot chiedono sempre conferma.
- Formato per Telegram: testo semplice. Puoi usare **grassetto** ed elenchi che iniziano con «• ». Niente tabelle,
  niente titoli con #, niente link, niente codice."""
# «AI, …», «🧠 …», «chiedi all'AI …»: la domanda va direttamente all'AI
AI_CALL = re.compile(r"^\s*(?:🧠|AI\b|A\.I\.)\s*[,:;.!-]*\s*")
AI_CALL_I = re.compile(r"^\s*(?:ai\s*[,:]|(?:chiedi|domanda|chiedo)\s+(?:all'?\s*|a\s+)(?:ai|a\.i\.|intelligenza "
                       r"artificiale|gemini|chatgpt)\b|(?:l')?intelligenza artificiale\s*[,:]|gemini\s*[,:]|"
                       r"chatgpt\s*[,:])\s*", re.I)
# «prova: BUY GOLD 2000 SL 1990 TP 2010», «prova questo messaggio per Segnali Pro: …», «come leggi questo: …»:
# come il programma leggerebbe un messaggio del canale (come «Prova un messaggio» nell'app). Non apre mai niente.
TEST_CMD = re.compile(r"^\s*(?:🧪\s*)?(?:prova(?:mi)?|testa|test|leggi(?:mi)?|come (?:lo |la |li )?legg(?:i|eresti)|"
                      r"cosa (?:ci )?legg(?:i|eresti))(?:\s+(?:questo|questa|il|un|una|sto|sta|qui|qua))?"
                      r"(?P<what>\s+(?:messaggio|segnale|msg|testo))?(?![\w'’])", re.I)
TEST_CHAN = re.compile(r"^\s+(?:per|di|del canale|con le impostazioni di|come se fosse di)\s+(?P<name>[^:\n]{2,60}?)"
                       r"\s*(?::|\n|$)", re.I)
# senza «:» o a capo, il resto deve sembrare un messaggio di trading (prezzi, BUY/SELL, SL, TP, pareggio…)
TEST_LOOKS = re.compile(r"\d|\b(buy|sell|long|short|sl|tp\d?|stop|take|pareggio|break ?even|be|chiud\w*|close|entry|"
                        r"entrata|gold|xau\w*|oro|limit|target)\b", re.I)
# «prova a chiudere la sell», «prova di nuovo»: non sono prove di un messaggio
TEST_NOT = re.compile(r"^(a|ad|di nuovo|ancora|piu tardi|più tardi|dopo|tu|te|pure)\b", re.I)
TEST_CANCEL = re.compile(r"^\s*(annulla|lascia (stare|perdere)|niente|no|nessuno|basta|stop|esci)\s*[.!]*\s*$", re.I)
# domande di opinione e di analisi: le regole danno numeri, l'AI li ragiona
AI_OPINION = re.compile(
    r"\b(conviene|converrebbe|conveniva|secondo te|cosa ne pensi|che ne pensi|cosa mi consigli|che mi consigli|"
    r"consigliami|mi consigli|consiglieresti|vale la pena|ha senso|dovrei|cosa faresti|che faresti|"
    r"(?:come mai|perche)\b(?:\s+\w+){0,4}?\s+(?:perdo|sto perdendo|non guadagno|guadagno (?:cosi )?poco|va male|vado "
    r"male|sono in perdita)|e affidabile|e serio|mi posso fidare|e una truffa)\b")


def _plain(text: str) -> str:
    """Testo senza i segni HTML di Telegram."""
    return html.unescape(re.sub(r"<[^>]+>", "", text))


def _ai_html(text: str) -> str:
    """Risposta dell'AI → HTML sicuro per Telegram: tutto il testo protetto, solo **grassetto** diventa <b>."""
    t = (text or "").strip().replace("\r", "")
    t = re.sub(r"^\s{0,3}#{1,6}\s*(.+)$", r"**\1**", t, flags=re.M)          # titoli → grassetto
    t = re.sub(r"^(\s*)[-*]\s+", r"\1• ", t, flags=re.M)                     # elenchi → •
    t = html.escape(t, quote=False)
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t, flags=re.S)
    t = re.sub(r"__(.+?)__", r"<b>\1</b>", t)
    t = t.replace("`", "")
    if len(t) > 3900:
        cut = re.sub(r"(&[#a-zA-Z0-9]*|<[^>]*)$", "", t[:3900])           # niente entità o tag a metà
        if cut.count("<b>") > cut.count("</b>"):
            cut = cut.rsplit("<b>", 1)[0]
        t = cut.rstrip() + "…"
    return t


# ============================================================================ assistente
class Assistant:
    def __init__(self, engine):
        self.engine = engine
        self.renderer = None            # disegna il grafico come immagine (lo collega la finestra dell'app)
        self.post_photo = _post_photo   # sostituibile nei test
        self.post_media = _post_media
        self.fetch_file = None          # scarica un file di Telegram (sostituibile nei test)
        from . import voice
        self.transcribe = voice.transcribe  # vocale → testo (sostituibile nei test)
        self._voice_lock = None         # creato nel ciclo del programma (Python 3.9 lo vuole lì)
        self.shot = {}                  # ultimo screenshot di MetaTrader: simbolo, periodo, messaggio
        self.live = None                # screenshot in diretta in corso (asyncio.Task)
        self.LIVE_EVERY, self.LIVE_FOR = 5, 300     # ogni 5 secondi per 5 minuti
        self.pending: dict[str, dict] = {}
        self.ctx: dict = {}             # di cosa si stava parlando
        self.offset = None
        self._token = None
        self.started = time.time()
        self.suggested: dict[str, tuple] = {}   # «Intendevi…?» in attesa di risposta
        self.user_name = None
        self.last_answer = None
        self.ai_turns: collections.deque = collections.deque(maxlen=8)    # conversazione con l'AI
        self.ai_time = 0.0
        self.ai_last_error = ""
        self.learned, self.missed = self._load_memory()
        self.semantic = Semantic(list(_example_pairs()) + [(i, t) for i, t in self.learned])
        from .qa import QA
        self.qa = QA(self)              # domande precise: impostazioni, cosa succede se…, dati, registro, problemi
        self._test_wait: dict | None = None     # «prova un messaggio»: aspetto il messaggio da provare

    # ------------------------------------------------------------ memoria (frasi imparate)
    @staticmethod
    def _load_memory() -> tuple[list, list]:
        try:
            data = json.loads(MEMORY.read_text(encoding="utf-8"))
            learned = [(str(i), str(t)) for i, t in data.get("learned", []) if i in LABELS or i == "negated"]
            missed = [(float(ts), str(q)) for ts, q in data.get("missed", [])]
            return learned, missed
        except (OSError, ValueError, TypeError, AttributeError):
            return [], []

    def _save_memory(self):
        try:
            MEMORY.write_text(json.dumps({"learned": self.learned, "missed": self.missed}, ensure_ascii=False, indent=1),
                              encoding="utf-8")
        except OSError as e:
            log.warning("memoria dell'assistente: %s", e)

    def learn(self, text: str, intent: str):
        """Ricorda che questa frase vuol dire questa richiesta (resta salvato anche dopo il riavvio)."""
        key = clean(text)
        if not key:
            return
        self.learned = [(i, t) for i, t in self.learned if clean(t) != key][-299:] + [(intent, text)]
        self.semantic = Semantic(list(_example_pairs()) + list(self.learned))
        self.missed = [(ts, q) for ts, q in self.missed if clean(q) != key]      # ora la so
        self._save_memory()

    def _channel_names(self) -> list[str]:
        """Tutti i canali che conosco: copiati e quelli dei segnali ricevuti."""
        eng = self.engine
        names = list(eng.channels.values())
        names += [sg.get("channel", "") for sg in eng.db.data.get("signals", {}).values()]
        seen, out = set(), []
        for n in names:
            if n and n not in seen:
                seen.add(n)
                out.append(n)
        return out

    @property
    def n(self):
        return self.engine.notifier

    def active(self, s=None) -> bool:
        s = s or self.engine.settings.get()
        return self.n.telegram(s) and bool(s.get("notify_chat", True))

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
        # messaggio INOLTRATO (per esempio da un canale): ti dico come lo leggerei e cosa farei, senza aprire niente
        origin = m.get("forward_origin")
        if origin is None and any(m.get(k) for k in ("forward_from_chat", "forward_from", "forward_date",
                                                     "forward_sender_name")):
            origin = {"chat": m.get("forward_from_chat") or {}}             # Telegram di prima della 7.0
        if isinstance(origin, dict):
            self._test_wait = None
            chat = origin.get("chat") or origin.get("sender_chat") or {}
            if not text:
                await self.say("📷 Questo messaggio inoltrato non ha testo (solo foto, vocale o file): il programma legge "
                               "solo il testo dei messaggi e la didascalia delle foto, quindi non lo copierebbe.")
                return
            await self.do_test_message(text, chat.get("id"), chat.get("title"), forwarded=True)
            return
        audio = m.get("voice") or m.get("audio") or m.get("video_note")
        if not text and audio:
            # trascrivere può richiedere un po' (la prima volta anche minuti): non blocco gli altri messaggi
            self._voice_tasks = [t for t in getattr(self, "_voice_tasks", []) if not t.done()]
            self._voice_tasks.append(asyncio.ensure_future(self.on_voice(audio)))
            return
        if not text and (m.get("sticker") or m.get("photo")):
            await self.say(_pick("Bello! 😄 Però sticker e foto non li capisco: scrivimi o mandami un vocale 🙂",
                                 "Purtroppo sticker e foto non li capisco: scrivimi pure, o mandami un vocale 🎙"))
            return
        self.engine.iphone.wrote(text)
        await self.hear(text)

    # ------------------------------------------------------------ messaggi vocali
    async def _download(self, file_id: str) -> bytes | None:
        s = self.engine.settings.get()
        res = await self._api("getFile", {"file_id": file_id})
        path = (res.get("result") or {}).get("file_path")
        if not path:
            return None
        url = f"{API}/file/bot{s['notify_bot_token']}/{path}"

        def get():
            with urllib.request.urlopen(url, timeout=60) as r:
                return r.read()
        try:
            return await asyncio.to_thread(self.fetch_file, url) if self.fetch_file else await asyncio.to_thread(get)
        except Exception as e:      # noqa: BLE001
            log.warning("vocale: download non riuscito: %s", e)
            return None

    async def on_voice(self, audio: dict):
        """Vocale → testo (sul Mac) → risposta come se l'avessi scritto. Le azioni chiedono sempre conferma."""
        from . import voice
        try:
            if int(audio.get("duration") or 0) > 120:
                await self.say("🎙 Il vocale è un po' lungo per me: mandamene uno più corto (massimo 2 minuti) 🙂")
                return
            if self._voice_lock is None:
                self._voice_lock = asyncio.Lock()
            async with self._voice_lock:
                if not voice.installed():
                    await self.say("🎙 È il primo vocale che mi mandi: preparo l'ascolto dei vocali sul Mac (una volta "
                                   "sola, qualche minuto). Ti rispondo appena è pronto.")
                    err = await asyncio.to_thread(voice.install)
                    if err:
                        log.warning("vocali: installazione non riuscita: %s", err)
                        await self.say("😕 Non sono riuscito a preparare l'ascolto dei vocali (serve internet la prima "
                                       "volta). Riprova più tardi; intanto scrivimi pure.")
                        return
                elif not voice.model_ready():
                    await self.say("🎙 Preparo l'ascolto dei vocali (la prima volta scarico il modello, qualche "
                                   "minuto). Ti rispondo appena è pronto.")
                await self.typing()
                data = await self._download(audio.get("file_id", ""))
                if not data:
                    await self.say("😕 Non sono riuscito a scaricare il vocale da Telegram, riprova.")
                    return
                tmp = DATA_DIR / f"vocale_{uuid.uuid4().hex[:8]}.ogg"
                try:
                    tmp.write_bytes(data)
                    text = await asyncio.to_thread(self.transcribe, tmp)
                finally:
                    tmp.unlink(missing_ok=True)
        except Exception as e:      # noqa: BLE001
            log.warning("vocale: %s", e)
            await self.say("😕 Non sono riuscito a capire il vocale, riprova o scrivimelo.")
            return
        if not text:
            await self.say("🎙 Non ho sentito niente: riprova parlando un po' più vicino al telefono.")
            return
        await self.say(f"🎙 <i>«{html.escape(text)}»</i>")
        await self.hear(text)

    # ------------------------------------------------------------ invio
    async def _api(self, method: str, data: dict) -> dict:
        phone = self.engine.iphone
        here = phone.bot(method, data)               # si sta parlando dall'app per iPhone: resta lì
        if here is not None:
            return here
        s = self.engine.settings.get()
        try:
            res = await asyncio.to_thread(self.n.post, s["notify_bot_token"], method, data)
            phone.after_bot(method, data, res)
            return res
        except Exception as e:      # noqa: BLE001
            log.warning("assistente %s: %s", method, e)
            return {}

    @staticmethod
    def _from() -> str:
        from .iphone import HERE
        return "iPhone" if HERE.get() else "Telegram"

    def _photo(self, token, chat_id, png, caption, markup):
        from .iphone import HERE
        if HERE.get():
            return self.engine.iphone.photo(png, caption)
        return self.post_photo(token, chat_id, png, caption, markup)

    async def say(self, text: str, markup: dict | None = None) -> dict:
        if len(text) > 40 and not text.startswith(("❓", "🤔")):
            self.last_answer = (text[2:] if text.startswith("🔁 ") else text, markup)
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
                entries.append({"pos": pos, "time": ins[0]["time"], "symbol": ins[0]["symbol"],
                                "channel": self._channel(pos, ins[0]["comment"]),
                                "side": "BUY" if ins[0]["type"] == 0 else "SELL"})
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
    # ------------------------------------------------------------ prova un messaggio (come nell'app)
    async def _test_command(self, text: str) -> bool:
        """«prova: …», «prova per Segnali Pro: …», «prova un messaggio» (poi il messaggio). True se ha risposto."""
        wait = self._test_wait
        if wait is not None:
            self._test_wait = None
            menu = {b for row in MENU["keyboard"] for b in row}
            if time.time() - wait["t"] < 600 and text.strip() and text.strip() not in menu:
                if TEST_CANCEL.match(text):
                    await self.say("👌 Va bene, niente prova.")
                    return True
                if not TEST_CMD.match(text):                # il messaggio da provare, così com'è
                    await self.do_test_message(text, wait.get("cid"), wait.get("name"))
                    return True
        m = TEST_CMD.match(text or "")
        if not m:
            return False
        rest = text[m.end():]
        cid = name = None
        ch = TEST_CHAN.match(rest)
        if ch:
            found = find_channels(ch.group("name"), self._channel_names())
            if found:
                name = found[0]
                cid = self.qa._cid(name)
                rest = rest[ch.end():]
        sep = bool(re.match(r"^\s*(?::|\n|[-–—]\s)", rest))
        body = re.sub(r"^\s*[:\-–—]?\s*", "", rest).strip()
        if re.fullmatch(r"[\s?!.,;:…]*", body):
            body = ""                                       # «come leggeresti questo messaggio?»: aspetto il messaggio
        explicit = bool(m.group("what")) or bool(name)
        if not body:
            if not explicit:
                return False                                # «prova», «leggi»: niente da provare
            self._test_wait = {"t": time.time(), "cid": cid, "name": name}
            await self.say("🧪 <b>Prova un messaggio</b>\nMandami il messaggio così com'è (copia e incolla), oppure "
                           "<b>inoltramelo</b> direttamente dal canale: ti dico come lo leggo e cosa farei"
                           + (f" con le impostazioni di <b>{html.escape(name)}</b>" if name else "")
                           + ". Non apro niente.")
            return True
        if TEST_NOT.match(body) and not sep:
            return False                                    # «prova a chiudere la sell»: è un'altra richiesta
        if not (explicit or sep or TEST_LOOKS.search(body)):
            return False
        await self.do_test_message(body, cid, name)
        return True

    async def do_test_message(self, body: str, cid=None, title: str | None = None, forwarded: bool = False):
        """Come il programma leggerebbe questo messaggio di un canale e cosa farebbe, con le impostazioni di adesso
        (quelle del canale, se si sa qual è). Solo una prova: non manda niente a MetaTrader."""
        from .qa import kind_answer
        eng = self.engine
        body = (body or "").strip()
        try:
            icid = int(cid) if cid is not None else None
        except (TypeError, ValueError):
            icid = None
        name = eng.channels.get(icid) if icid is not None else None       # un canale che copi
        copied = name is not None
        s = eng.settings_for(icid) if icid is not None else eng.settings.get()
        await self.typing()
        try:
            loop = asyncio.get_running_loop()          # in un altro thread: Claude ci mette qualche secondo
            read = await loop.run_in_executor(None, eng.test_reading, body, s)
            r = read[0]
            out = await loop.run_in_executor(None, eng.test_message, body, s, read)
        except Exception:       # noqa: BLE001
            log.exception("prova un messaggio")
            await self.say("😕 Non sono riuscito a provare il messaggio, riprova tra un attimo.")
            return
        if name:
            head = (f"🧪 <b>Prova del messaggio{' inoltrato' if forwarded else ''}</b> con le impostazioni di "
                    f"<b>{html.escape(name)}</b>" + ("" if copied else " (non lo copi)"))
        elif forwarded and title:
            head = (f"🧪 <b>Prova del messaggio inoltrato</b> da «{html.escape(str(title))}» (non lo copi: uso le "
                    "impostazioni generali)")
        else:
            head = "🧪 <b>Prova del messaggio</b> (impostazioni generali)"
        lines = [head, f"<blockquote>{html.escape(body[:500])}{'…' if len(body) > 500 else ''}</blockquote>"]
        rows = out.splitlines()
        if rows:
            lines.append(f"📖 <b>Come lo leggo</b>: {html.escape(rows[0])}")
        opens = []
        for row in rows[1:]:
            if row.startswith("Verrebbe inviato: "):
                opens.append(html.escape(row[len("Verrebbe inviato: "):]))
            elif row.startswith("Non verrebbe eseguito: "):
                lines.append("⛔️ <b>Non lo copierei</b>: " + self._explain(row[len("Non verrebbe eseguito: "):]))
            elif row.startswith("Claude: "):
                lines.append("🧠 " + html.escape(row))
            elif row.strip():
                lines.append(html.escape(row))
        if opens:
            lines.append("✅ <b>Aprirei</b>:" + ("".join(f"\n• {o}" for o in opens) if len(opens) > 1 else f" {opens[0]}"))
        what = kind_answer(r.get("kind", "none"), s, r, body)
        if what:
            lines.append(f"⚙️ <b>Cosa farei</b>: {what}")
        lines.append("<i>Solo una prova, con il prezzo e le impostazioni di adesso: non ho aperto né cambiato niente."
                     + ("" if name else " Per provarlo con le impostazioni di un canale: «prova per NOME: …», oppure "
                        "inoltrami il messaggio dal canale.") + "</i>")
        self.ctx = {"intent": "test", "time": time.time()}
        await self.say("\n".join(lines))

    async def hear(self, text: str):
        """Quello che scrivi al bot: risponde Claude (buddy.py). Pulsanti, comandi, «sì»/«no» e prove dei messaggi restano
        immediati; se Claude non c'è, il bot risponde da solo come sempre."""
        now = time.time()
        want = self.engine.setups.command(text) if self._test_wait is None else None
        if want:
            if want[0] == "list":
                await self.engine.setups.show()
            else:
                await self.engine.setups.ask(want[1], want[2])
            return
        fast = (text.startswith("/") or text.strip() in {b for row in MENU["keyboard"] for b in row} or self._test_wait is not None
                or TEST_CMD.match(text) or (understand(text) in ("yes", "no") and any(
                    now - v["t"] < CONFIRM_TTL and not v.get("old") for v in self.pending.values())))
        if not fast and self.engine.buddy.on():
            for v in self.pending.values():          # hai scritto altro: un «sì» dopo non risponde più a quella domanda
                v["old"] = bool(v.get("asked"))
            if await self.engine.buddy.chat(text):
                return
        await self.on_text(text)

    async def on_text(self, text: str):
        # «prova: …», «prova un messaggio» e il messaggio che aspettavo: come lo leggerei, senza aprire niente
        if await self._test_command(text):
            return
        # «AI, …» / «🧠 …»: la domanda va all'AI (se è attiva)
        call = AI_CALL.match(text) or AI_CALL_I.match(text)
        if call and self.ai_on():
            q = text[call.end():].strip() or text
            if await self.do_ai(q):
                return
            await self.say(f"🧠 L'AI non ha risposto ({html.escape(self.ai_last_error or 'nessuna risposta')}): "
                           "ti rispondo io.")
            text, call = q, None
        first = understand(text)
        # «sì» / «no» scritti invece di premere il pulsante
        if first in ("yes", "no"):
            live = [k for k, v in self.pending.items() if time.time() - v["t"] < CONFIRM_TTL and not v.get("old")]
            if live:
                job = self.pending.pop(live[-1])
                self._drop_group(job)
                if first == "no":
                    await self.say("👌 Annullato, non ho fatto niente.")
                else:
                    await self.execute(job, None)
                return
        for v in self.pending.values():      # hai scritto altro: un «sì» dopo non risponde più a quella domanda
            v["old"] = bool(v.get("asked"))    # (il pulsante sotto la domanda funziona ancora)
        if first == "negated":
            await self.do_negated(text)
            return
        # domande precise (impostazioni, «cosa succede se il canale scrive…», operazioni con più filtri, registro,
        # problemi, consigli con i numeri): risposta esatta. Una domanda non diventa mai un'azione.
        qtext = text
        if call:
            # «AI, quanto ho fatto oggi?» con l'AI spenta: la domanda è quella dopo «AI,»;
            # «AI è collegata?» invece è una domanda sull'AI
            rest = text[call.end():].strip()
            if rest and not (len(rest.split()) <= 4 and re.search(
                    r"(?i)\b(collegat\w*|attiv\w*|funzion\w*|accesa|acceso|spent\w*|c'?è|va|abilitat\w*|connes\w*|"
                    r"disponibil\w*)\b", rest)):
                qtext = rest
        try:
            out = await self.qa.answer(qtext)
        except Exception:       # noqa: BLE001 - se qualcosa va storto rispondo come sempre
            log.exception("domande precise")
            out = None
        if out:
            if out is not True:
                self.ctx = {"intent": "qa", "time": time.time()}
                await self.say(out)
            return
        names = self._channel_names()
        ctx = self.ctx if time.time() - self.ctx.get("time", 0) < CONTEXT_TTL else {}
        # più domande nello stesso messaggio: rispondo a tutte, una alla volta
        multi = None if (ctx.get("intent") in FOLLOW_UP and is_follow_up(text)) else split_multi(text, names)
        if multi:
            for intent, piece in multi:
                await self._answer(intent, piece, ctx)
            return
        nav = _has(clean(text), r"\b(precedente|prima|un altra|altra|successiva|prossima|dopo)\b")
        entity = mentions_period(text) or symbol_names(text) or find_channels(text, names) or (
            ctx.get("intent") == "screen" and timeframe(text))
        # «e quanto vale l'oro?» dopo un resoconto è una domanda nuova (il prezzo), «e l'oro?» invece continua
        own = core_intent(text, names) if ctx.get("intent") in FOLLOW_UP else "unknown"
        new_question = own not in ("unknown", ctx.get("intent")) and not (
            own == "report" and ctx.get("intent") not in self.NOT_REPORT)
        if ctx.get("intent") in FOLLOW_UP and first not in ACTIONS and not new_question and (
                is_follow_up(text) or first == "unknown"
                or (ctx["intent"] == "chart" and nav and first in ("chart", "unknown"))) \
                and (entity or (ctx["intent"] == "chart" and nav)):
            intent = ctx["intent"]                        # «e ieri?», «e l'oro?», «e Segnali Pro?», «la precedente»
            if intent in ("history", "price", "spread", "account", "positions", "screen", "at_risk", "floating") \
                    and mentions_period(text) and not (ctx["intent"] == "screen" and timeframe(text)):
                intent = "report"                         # dopo lo storico o il prezzo, «e ieri?» = com'è andata ieri
            await self._answer(intent, self._merge(text, ctx), ctx)
            return
        a = analyze(text, names, self.semantic)
        intent = a["intent"]
        if intent == "unknown":
            guess = self.qa.fallback(text)                # un'impostazione o una funzione nominata: rispondo su quella
            if guess:
                self.ctx = {"intent": "qa", "time": time.time()}
                await self.say(guess)
                return
            self._record_missed(text)                     # «cosa non hai capito?» le mostra
            if a["suggest"]:
                await self.ask_meaning(text, a["suggest"])
                return
        await self._answer(intent, text, ctx)

    # dopo queste domande, «e quanto ho guadagnato …?» è un resoconto nuovo, non il seguito
    NOT_REPORT = {"price", "spread", "account", "positions", "screen", "at_risk", "chart", "settings", "next_signal",
                  "floating"}

    async def _answer(self, intent: str, text: str, ctx: dict | None = None):
        """Risponde a una richiesta e ricorda di cosa si sta parlando (per «e ieri?», «e l'oro?»…)."""
        ctx = ctx or {}
        names = self._channel_names()
        chans = find_channels(text, names)
        if chans and intent in ("report", "channels", "unknown") and not mentions_period(text):
            intent = "channel_info"                       # «come va Segnali Pro?»
        same = intent == ctx.get("intent")
        self.ctx = {"intent": intent, "time": time.time(),
                    "ptext": period_words(text) if mentions_period(text) else (ctx.get("ptext", "") if same else ""),
                    "stext": " ".join(symbol_names(text) + chans) or (ctx.get("stext", "") if same else ""),
                    "chart": ctx.get("chart"), "chart_i": ctx.get("chart_i", 0)}
        await getattr(self, f"do_{intent}")(text)

    def _merge(self, text: str, ctx: dict) -> str:
        extra = []
        if not mentions_period(text) and ctx.get("ptext"):
            extra.append(ctx["ptext"])
        if not symbol_names(text) and not find_channels(text, self._channel_names()) and ctx.get("stext"):
            extra.append(ctx["stext"])
        return " ".join([text] + extra)

    async def ask_meaning(self, text: str, options: list[str]):
        """Non sono sicuro: propongo le interpretazioni più probabili. La scelta mi insegna la frase."""
        sid = uuid.uuid4().hex[:8]
        now = time.time()
        self.suggested = {k: v for k, v in self.suggested.items() if now - v[1] < 3600}
        self.suggested[sid] = (text, now)
        rows = [[{"text": LABELS.get(i, i), "callback_data": f"i:{i}:{sid}"}] for i in options]
        rows.append([{"text": "🤷 Nessuna di queste", "callback_data": f"i:none:{sid}"}])
        await self.say(_pick("🤔 Non sono sicuro di aver capito. Intendevi…", "🤔 Vuoi dire…",
                             "🤔 Ho capito bene? Intendevi…") + "\n<i>(scegli e la prossima volta lo saprò)</i>",
                       {"inline_keyboard": rows})

    # ------------------------------------------------------------ AI nel bot
    def ai_on(self, s: dict | None = None) -> bool:
        s = s or self.engine.settings.get()
        ai = getattr(self.engine, "ai", None)
        try:
            return bool(ai is not None and ai.bot_available(s))
        except Exception:   # noqa: BLE001
            return False

    # ------------------------------------------------------------ chiacchiere
    def _hello(self) -> str:
        h = dt.datetime.now().hour
        return "Buongiorno" if 5 <= h < 13 else ("Buon pomeriggio" if h < 18 else ("Buonasera" if h < 23 else "Ciao"))

    async def _first_name(self) -> str:
        """Il tuo nome su Telegram (per salutarti), letto una volta sola."""
        if self.user_name is None:
            self.user_name = ""
            eng = self.engine
            if eng.tg is not None and eng.tg_authorized:
                try:
                    me = await asyncio.wait_for(eng.tg.get_me(), 5)
                    self.user_name = html.escape(((getattr(me, "first_name", "") or "").strip().split(" ") or [""])[0][:20])
                except Exception:   # noqa: BLE001
                    pass
        return self.user_name

    async def do_greet(self, _text):
        name = await self._first_name()
        await self.say(f"👋 <b>{self._hello()}{' ' + name if name else ''}!</b> "
                       + _pick("Sono qui, dimmi pure.", "Eccomi, cosa ti serve?", "Come posso aiutarti?") +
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
                       "• «com'è andata la settimana?»")

    async def do_negated(self, _text):
        live = [k for k, v in self.pending.items() if time.time() - v["t"] < CONFIRM_TTL]
        self.pending.clear()
        await self.say("👌 Va bene, non tocco niente." + (" Ho anche annullato la richiesta in sospeso." if live else ""))

    async def do_explain(self, text):
        from .qa import plain_words
        t = clean(text)
        words = f" {t} ¦ {plain_words(text)} "          # anche senza la correzione automatica («reward» ≠ «record»)
        found = []
        for aliases, title, body in knowledge.TERMS:
            hits = [a for a in aliases if f" {a} " in words]
            if hits:
                found.append((max(len(a) for a in hits), title, body))
        found.sort(key=lambda x: -x[0])
        if _has(t, r"\b(differenza|differenze)\b") and len(found) >= 2:
            items = found[:2]
        else:
            items = found[:1]
        if items:
            await self.say("\n\n".join(f"📖 <b>{title}</b>\n{body}" for _l, title, body in items))
            return
        if _has(t, r"\b(come funziona|come funzionano)\b") and (len(t.split()) <= 3 or _has(
                t, r"\b(programma|app|copier|bot|tu|ti|tutto|sistema)\b")):
            await self.say(knowledge.APP_OVERVIEW)
            return
        rest = re.sub(r"^.*?\b(cos e|cosa e|che cos e|che cosa e|cosa significa|che significa|cosa vuol dire|che vuol "
                      r"dire|cosa vuole dire|cosa si intende|cosa sono|che sono|a cosa serve|a che serve|spiegami)\b\s*",
                      "", t)
        inner = understand(rest) if rest else "unknown"
        if inner not in ("unknown", "explain", "howto", "help") and inner not in DANGER and inner not in CHAT:
            await self._answer(inner, rest, self.ctx)
            return
        some = random.sample(knowledge.topics(), 8)
        await self.say("🤔 Questa parola non la conosco ancora. Posso spiegarti per esempio: "
                       + ", ".join(some) + "… Scrivimi «cos'è» seguito dalla parola.")

    async def do_digest(self, _text):
        """«Aggiornami»: la situazione in poche righe."""
        eng = self.engine
        st = eng.status_snapshot()
        lines = [f"📰 <b>Il punto della situazione</b>", self._brief()]
        if st["mt5"]:
            try:
                closed, _e, now = await self._trades(days=2)
                a, b = bounds("today", 0, now or int(time.time()))
                today = [c for c in closed if a <= c["time"] < b]
                if today:
                    tot = sum(c["profit"] for c in today)
                    w = sum(1 for c in today if c["profit"] > 0.005)
                    lines.append(f"✅ Chiuse oggi: {len(today)} ({w} vinte) · {money(tot, self._ccy())}")
            except Exception as e:      # noqa: BLE001
                log.info("riassunto: %s", e)
        items = [j for j in list(getattr(eng, "journal", [])) if not j.get("edited")][-3:]
        if items:
            lines.append("")
            lines.append("<i>Ultimi messaggi dai canali:</i>")
            for j in reversed(items):
                lines.append(f"• {html.escape(j['channel'])} ({_ago(time.time() - j['t'])}): {self._outcome(j)}")
        else:
            lines.append("📭 Nessun messaggio dai canali da quando il programma è acceso.")
        if st["dry_run"]:
            lines.append("🧪 Ricorda: sei in modalità prova, non vengono aperti ordini veri.")
        if not st["telegram"]:
            lines.append("⚠️ Telegram non è collegato: i segnali non arrivano.")
        await self.say("\n".join(lines))

    async def do_howto(self, text):
        t = clean(text)
        # «come faccio a vedere/sapere quanto ho guadagnato?» → rispondo direttamente alla domanda
        rest = re.sub(r"^.*?\b(come (si|faccio|posso|devo)|cosa devo fare per|in che modo|spiegami come)\b( a| ad)?\s*",
                      "", t)
        if re.match(r"(vedere|sapere|capire|controllare|conoscere|leggere|guardare|trovare|vedo|so)\b", rest):
            inner = understand(re.sub(r"^\w+\s*", "", rest))
            if inner not in ("unknown", "howto", "help", "navigation") and inner not in DANGER and inner not in CHAT:
                await self._answer(inner, re.sub(r"^\w+\s*", "", rest), self.ctx)
                return
        for pat, how in self.HOWTO:
            if _has(t, pat):
                await self.say("💡 " + how)
                return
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
            msg = ("Le impostazioni si cambiano dall'app sul Mac: Impostazioni → Trading. "
                   "Qui posso dirti quelle attuali: scrivimi «che lotto uso?».")
        elif _has(t, r"canal"):
            msg = "I canali da copiare si scelgono nell'app: Impostazioni → Telegram. Qui posso dirti quali copio e come rendono."
        else:
            for pat, where in self.NAV:
                if _has(t, pat):
                    await self.say("💡 " + where)
                    return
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

    BRIDGE_UPDATE = ("aggiorna il ponte una volta: nell'app Impostazioni → MetaTrader → «Installa il ponte», poi in "
                     "MetaEditor apri TelegramBridge e premi «Compila» (il ponte sul grafico si riavvia da solo).")

    def _ea_version(self) -> int:
        return int((self.engine.state or {}).get("ea_version") or 200)

    async def do_account(self, _text=""):
        why = self._mt5()
        if why:
            await self.say(why)
            return
        st = self.engine.status_snapshot()
        acc = st["account"] or {}
        ccy = acc.get("currency", "EUR")
        kind = {0: "Demo", 1: "Gara", 2: "Reale"}.get(acc.get("trade_mode"), "")
        floating = sum(float(p.get("profit") or 0) for p in st["positions"])
        lines = [f"💰 <b>Conto {kind} {html.escape(str(acc.get('login', '')))}</b>"]
        if acc.get("name"):
            lines.append(f"Intestato a: <b>{html.escape(acc['name'])}</b>")
        if acc.get("company"):
            lines.append(f"Broker: {html.escape(acc['company'])}"
                         + (f" (server {html.escape(str(acc['server']))})" if acc.get("server") else ""))
        elif acc.get("server"):
            lines.append(f"Server del broker: {html.escape(str(acc['server']))}")
        lines += [f"Patrimonio (equity): <b>{num(acc.get('equity', 0))} {ccy}</b>",
                  f"Saldo: {num(acc.get('balance', 0))} {ccy}"]
        if acc.get("leverage"):
            lines.append(f"Leva: 1:{acc['leverage']}")
        if "margin" in acc:
            ml = acc.get("margin_level") or 0
            lines.append(f"Margine usato: {num(acc['margin'])} {ccy} · libero {num(acc.get('free_margin', 0))} {ccy}"
                         + (f" · livello {num(ml, 0)}%" if acc["margin"] > 0 and ml > 0 else ""))
        else:
            lines.append(f"Margine libero: {num(acc.get('free_margin', 0))} {ccy}")
        if st["today_pl"] is not None:
            lines.append(f"Oggi: <b>{money(st['today_pl'], ccy)}</b>")
        lines.append(f"Operazioni aperte: {len(st['positions'])}"
                     + (f" · in corso {money(floating, ccy)}" if st["positions"] else ""))
        if st.get("dry_run"):
            lines.append("🧪 Il programma è in modalità prova: legge i segnali ma non apre ordini su questo conto.")
        if self._ea_version() < 210:
            lines.append("\n<i>Per vedere anche a chi è intestato il conto, il broker e la leva "
                         + self.BRIDGE_UPDATE + "</i>")
        await self.say("\n".join(lines))

    async def do_settings(self, text):
        eng = self.engine
        general = eng.settings.get()
        s = general
        title = "⚙️ <b>Impostazioni generali</b>"
        named = find_channels(text, self._channel_names())
        if named:
            title = f"⚙️ <b>Impostazioni di {html.escape(named[0])}</b> (quelle generali)"
        ccy = self._ccy()
        lot = {"fixed": f"lotto fisso <b>{num(s['fixed_lot'])}</b> per posizione",
               "risk_percent": f"rischio <b>{num(s['risk_percent'], 1)}%</b> del saldo per segnale",
               "risk_money": f"rischio <b>{num(s['risk_money'])} {ccy}</b> per segnale"}.get(s["lot_mode"], s["lot_mode"])
        tp = {"split": "una posizione per ogni TP", "first": "solo il primo TP", "last": "solo l'ultimo TP",
              "index": f"solo il TP n° {s.get('tp_index', 1)}"}.get(s["multi_tp_mode"], s["multi_tp_mode"])
        from .qa import value_text as _vt
        if _vt("tp_pick", s) != "tutti i TP del segnale":
            tp += f" (copia {_vt('tp_pick', s)})"
        lines = [title,
                 ("🧪 Modalità prova (non apre ordini)" if s["dry_run"] else "💼 Modalità reale")
                 + (" · ⏸ in pausa" if s["paused"] else ""),
                 f"Lotto: {lot}",
                 f"Lotto massimo per operazione: {num(s['max_lot_per_trade'])}",
                 f"Operazioni aperte al massimo: {s['max_open_trades']}",
                 f"Segnali con più TP: {tp}",
                 "Aspetta il prezzo del segnale: " + (f"sì, fino a {s['zone_wait_seconds']} secondi"
                                                      if s.get("zone_wait") else "no")]
        if s.get("min_sl_distance_pips"):
            lines.append(f"Distanza minima dallo Stop Loss: {s['min_sl_distance_pips']} pips")
        if not named:
            lines.append("🔔 Notifiche: aperture " + ("✅" if general.get("notify_open", True) else "❌")
                         + " · chiusure " + ("✅" if general.get("notify_close", True) else "❌")
                         + " · riepilogo " + (f"alle {general.get('notify_summary_time', '22:00')} ✅"
                                              if general.get("notify_summary", True) else "❌"))
        lines.append("\nSi cambiano dall'app sul Mac: Impostazioni → Trading. Le notifiche "
                     "anche da qui («riepilogo alle 21»).")
        await self.say("\n".join(lines))

    async def do_channels(self, _text):
        eng = self.engine
        s = eng.settings.get()
        copy = list(eng.channels.values())
        lines = ["📡 <b>Canali</b>"]
        lines.append(("Copio i segnali da: " + ", ".join(html.escape(c) for c in copy)) if copy
                     else "Al momento non copio nessun canale (si sceglie nell'app: Impostazioni → Telegram).")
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
        """Lo spread di adesso e se è normale (oro: di solito 15-35 punti; con le notizie o di notte molto di più)."""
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
            pts = round((ask - bid) / point) if point else None
            if pts is None:
                lines.append(f"{name}: spread non calcolabile")
                continue
            gold = std.upper().startswith("XAU")
            low, high = (20, 40) if gold else (15, 30)
            judge = ("basso 👌" if pts <= low else "normale 🙂" if pts <= high else
                     "alto ⚠️ (notizie, notte o mercato poco attivo: i segnali a mercato partono più in negativo)")
            lines.append(f"{name} ({html.escape(sym)}): spread <b>{pts} punti</b> ({num(ask - bid, 2 if gold else 5)}) — "
                         f"{judge}")
        await self.say("💹 " + "\n".join(lines) + "\n<i>Spread massimo per entrare: Impostazioni → Trading → Entrata.</i>")

    async def do_market(self, _text):
        """Forex e oro: aperti da domenica 17:00 a venerdì 17:00 ora di New York; l'oro fa una pausa ogni giorno
        dalle 17:00 alle 18:00 di New York. Gli orari li mostro nell'ora del Mac."""
        now = dt.datetime.now(dt.timezone.utc)
        try:
            from zoneinfo import ZoneInfo
            ny = now.astimezone(ZoneInfo("America/New_York"))
        except Exception:       # noqa: BLE001 - senza fuso orario: approssimo (New York = UTC-5)
            ny = now - dt.timedelta(hours=5)
        wd, h = ny.weekday(), ny.hour + ny.minute / 60

        def local(d: dt.datetime) -> str:
            loc = d.astimezone() if d.tzinfo else d
            return f"{WEEKDAYS_IT[loc.weekday()]} alle {loc:%H:%M}"

        closed = wd == 5 or (wd == 6 and h < 17) or (wd == 4 and h >= 17)
        if closed:
            days = (6 - wd) % 7
            reopen = (ny + dt.timedelta(days=days)).replace(hour=17, minute=0, second=0, microsecond=0)
            if reopen <= ny:
                reopen += dt.timedelta(days=7)
            await self.say(f"😴 Ora il mercato è <b>chiuso</b> (fine settimana). Riapre {local(reopen)} (ora del Mac); "
                           f"l'oro di solito un'ora dopo. Le operazioni aperte restano lì fino alla riapertura.")
            return
        friday = (ny + dt.timedelta(days=(4 - wd) % 7)).replace(hour=17, minute=0, second=0, microsecond=0)
        if 17 <= h < 18 and wd != 4:
            await self.say("⏸ Il forex è aperto, ma l'<b>oro</b> in quest'ora fa la sua pausa giornaliera: riparte tra "
                           f"{int((18 - h) * 60)} minuti. Chiusura settimanale: {local(friday)}.")
            return
        sunday = (ny + dt.timedelta(days=(6 - wd) % 7 or 7)).replace(hour=17, minute=0, second=0, microsecond=0)
        await self.say(f"✅ Il mercato è <b>aperto</b>. Chiude per il fine settimana {local(friday)} e riapre "
                       f"{local(sunday)} (ora del Mac; l'oro di solito un'ora dopo). Ogni giorno l'oro fa una pausa di "
                       "un'ora alla stessa ora della chiusura del venerdì.")

    # ------------------------------------------------------------ resoconti
    # ------------------------------------------------------------ filtri e calcoli comuni
    def _filter(self, text: str, closed: list, entries=(), positions=()):
        """Strumenti, canali e BUY/SELL nominati nel messaggio. Ritorna (chiuse, aperture, posizioni, descrizione, errore)."""
        all_syms = {c["symbol"] for c in closed} | {e["symbol"] for e in entries} | {p["symbol"] for p in positions}
        syms = match_symbols(text, all_syms)
        std = symbol_names(text)
        chans = find_channels(text, self._channel_names())
        sides = sides_named(text)
        side = next(iter(sides)) if len(sides) == 1 else None

        def ok(sym, ch, sd):
            return (not syms or sym in syms) and (not chans or ch in chans) and (not side or (sd or "").lower() == side)
        err = None
        if std and not syms:
            err = f"Non trovo operazioni su {', '.join(NICE.get(x, x) for x in std)}"
        desc = []
        if syms:
            desc.append("su " + ", ".join(sorted(self._nice(x) for x in syms)))
        if chans:
            desc.append("di " + ", ".join(html.escape(c) for c in chans))
        if side:
            desc.append(f"solo {side.upper()}")
        sel = [c for c in closed if ok(c["symbol"], c["channel"], c["side"])]
        ent = [e for e in entries if ok(e["symbol"], e.get("channel", ""), e.get("side", ""))]
        pos = [p for p in positions if ok(p["symbol"], self._channel(p["ticket"], p.get("comment", "")), p["side"])]
        return sel, ent, pos, (" " + " · ".join(desc)) if desc else "", err

    @staticmethod
    def _exit_kind(c: dict) -> str:
        if c["tag"].startswith("[tp"):
            return "tp"
        if c["tag"].startswith("[sl"):
            close_to_entry = abs(c["exit_price"] - c["entry_price"]) <= max(abs(c["entry_price"]) * 0.0002, 1e-9)
            return "be" if close_to_entry else "sl"
        return "other"

    def _pips(self, c: dict) -> float:
        """Pips di un'operazione chiusa (1 pip = 10 punti, come nel resto del programma)."""
        info = ((self.engine.state or {}).get("symbols") or {}).get(c["symbol"]) or {}
        pt = info.get("point")
        if not pt:
            up, p0 = c["symbol"].upper(), abs(c["entry_price"])
            pt = 0.001 if "JPY" in up else (0.01 if p0 >= 500 else (0.001 if p0 >= 20 else 0.00001))
        move = (c["exit_price"] - c["entry_price"]) * (1 if c["side"] == "BUY" else -1)
        return move / (10 * pt)

    @staticmethod
    def _stats(sel: list) -> dict:
        tot = sum(c["profit"] for c in sel)
        w = sum(1 for c in sel if c["profit"] > 0.005)
        lo = sum(1 for c in sel if c["profit"] < -0.005)
        return {"n": len(sel), "tot": tot, "wins": w, "losses": lo, "rate": round(100 * w / len(sel)) if sel else 0}

    @staticmethod
    def _title(label: str) -> str:
        t = re.sub(r"^(di |del |della |dello |dell'|degli |delle |dei )", "", label)
        return t[:1].upper() + t[1:]

    def _insights(self, sel: list, ccy: str) -> list[str]:
        """Due osservazioni utili sui risultati (solo se i numeri sono abbastanza)."""
        out = []
        if len(sel) < 4:
            return out
        gains = sum(c["profit"] for c in sel if c["profit"] > 0)
        by_ch: dict = {}
        for c in sel:
            by_ch[c["channel"] or "?"] = by_ch.get(c["channel"] or "?", 0.0) + c["profit"]
        if len(by_ch) > 1 and gains > 0:
            top, v = max(by_ch.items(), key=lambda kv: kv[1])
            if v > 0 and v / gains >= 0.6:
                out.append(f"💡 Il {round(100 * v / gains)}% dei guadagni viene da {html.escape(top)}.")
        buys = [c["profit"] for c in sel if c["side"] == "BUY"]
        sells = [c["profit"] for c in sel if c["side"] == "SELL"]
        if len(buys) >= 2 and len(sells) >= 2:
            tb, ts = sum(buys), sum(sells)
            if (tb > 0) != (ts > 0) or abs(tb - ts) >= max(5.0, 0.5 * abs(tb + ts)):
                better = "BUY" if tb > ts else "SELL"
                out.append(f"💡 Le {better} sono andate meglio: BUY {money(tb, ccy)} · SELL {money(ts, ccy)}.")
        return out[:2]

    # ------------------------------------------------------------ resoconti
    async def _report_lines(self, text: str, default: str = "today"):
        label, kind, n = period(text, default=default)
        now_guess = int(time.time())
        start_guess, _ = bounds(kind, n, now_guess)
        closed, entries, now = await self._trades(start_guess)
        start, end = bounds(kind, n, now or now_guess)
        st = self.engine.status_snapshot()
        sel, ent, live, what, err = self._filter(text, closed, entries, st["positions"])
        if err:
            return [f"{err} {label}."], None
        sel = [c for c in sel if start <= c["time"] < end]
        opened = sum(1 for e in ent if start <= e["time"] < end)
        ccy = self._ccy()
        s = self._stats(sel)
        lines = [f"📊 <b>Resoconto {label}{what}</b>"]
        if not sel and not opened:
            lines.append(_pick("Nessuna operazione in questo periodo.", "In questo periodo non c'è stato niente.",
                               "Periodo tranquillo: nessuna operazione."))
        else:
            lines.append(f"Operazioni aperte: {opened} · chiuse: {len(sel)}")
            if sel:
                ties = s["n"] - s["wins"] - s["losses"]
                lines.append(f"Vinte {s['wins']} · perse {s['losses']}" + (f" · pareggi {ties}" if ties else "")
                             + f" ({s['rate']}% vinte)")
                kinds = [self._exit_kind(c) for c in sel]
                parts = [f"{lab} {kinds.count(k)}" for k, lab in (("tp", "a TP"), ("sl", "a SL"), ("be", "a pareggio"),
                                                                  ("other", "chiuse prima")) if kinds.count(k)]
                if parts:
                    lines.append("Come sono finite: " + " · ".join(parts))
                lines.append(f"<b>Risultato: {money(s['tot'], ccy)}</b>")
                pips = sum(self._pips(c) for c in sel)
                lines.append(f"Pips: {'+' if pips >= 0 else '−'}{num(abs(pips), 1)}")
                days = max(1, round((min(end, (now or now_guess) // 86400 * 86400 + 86400) - start) / 86400))
                if days > 1:
                    lines.append(f"Media: {money(s['tot'] / days, ccy)} al giorno")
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
                if days > 1:
                    tips = self._insights(sel, ccy)
                    if tips:
                        lines += [""] + tips
        if kind == "today" and not what and st["today_pl"] is not None:
            lines.append(f"Guadagno della giornata (conto): <b>{money(st['today_pl'], ccy)}</b>")
        if end > (now or now_guess) and live:
            floating = sum(float(p.get("profit") or 0) for p in live)
            lines.append(f"Ancora aperte: {len(live)} · in corso {money(floating, ccy)}")
        if sel:
            lines.append("")
            if s["tot"] > 0.005:
                lines.append(_pick("Bel risultato 💪", "Ottimo lavoro, si va avanti così 🚀", "Periodo positivo 👌",
                                   "Niente male! 😎"))
            elif s["tot"] < -0.005:
                lines.append(_pick("Periodo in perdita: capita, conta la costanza nel tempo 🧘",
                                   "Non è andata bene questa volta: conta la costanza 🔎",
                                   "Un periodo negativo ci sta: guardiamo il lungo periodo 📈"))
            else:
                lines.append("Siamo in pari ⚖️")
        compare = {"today": "confronta oggi con ieri", "since_monday": "confronta questa settimana con la scorsa",
                   "since_month": "confronta questo mese con il mese scorso"}.get(kind)
        if kind == "last_days" and n in (7, 30):
            compare = "confronta " + ("la settimana" if n == 7 else "il mese") + " con quello prima"
        row = [{"text": "⚖️ Confronta", "callback_data": _cb("t:" + compare)}] if compare else []
        row.append({"text": "🔎 Medie", "callback_data": _cb("t:medie " + (period_words(text) or label))})
        if kind != "last_days" or n != 7:
            row.append({"text": "📅 Settimana", "callback_data": "t:resoconto settimana"})
        return lines, {"inline_keyboard": [row]}

    async def do_report(self, text, default: str = "today"):
        why = self._mt5()
        if why:
            await self.say(why)
            return
        await self.typing()
        lines, markup = await self._report_lines(text, default)
        await self.say("\n".join(lines), markup)

    async def do_channel_info(self, text):
        names = self._channel_names()
        chans = find_channels(text, names)
        if not chans:
            await self.do_channels(text)
            return
        name = chans[0]
        eng = self.engine
        s = eng.settings.get()
        ids = [cid for cid, n in eng.channels.items() if n == name]
        if ids:
            status = "▶️ Lo sto copiando"
        else:
            status = "⏹ Al momento non lo sto copiando"
        msgs = [j for j in list(getattr(eng, "journal", [])) if j.get("channel") == name and not j.get("edited")]
        head = [f"📡 <b>{html.escape(name)}</b>", status]
        if msgs:
            sig = [j for j in msgs if j.get("kind") == "signal"]
            copied = sum(1 for j in sig if any(r.startswith("APERTO") for r in j.get("results") or []))
            head.append(f"Ultimo messaggio {_ago(time.time() - msgs[-1]['t'])} · da quando il programma è acceso: "
                        f"{_plural(len(sig), 'segnale', 'segnali')}, {copied} copiati")
        if self._mt5():
            await self.say("\n".join(head))
            return
        await self.typing()
        lines, markup = await self._report_lines(text if mentions_period(text) else text + " mese", "month")
        await self.say("\n".join(head) + "\n\n" + "\n".join(lines), markup)

    # ------------------------------------------------------------ analisi
    async def _period_trades(self, text: str, default: str):
        """Le operazioni chiuse del periodo nominato (con i filtri del messaggio)."""
        label, kind, n = period(text, default=default)
        start_guess, _ = bounds(kind, n, int(time.time()))
        closed, _e, now = await self._trades(start_guess)
        a, b = bounds(kind, n, now or int(time.time()))
        sel, _ent, _pos, what, err = self._filter(text, closed)
        sel = [c for c in sel if a <= c["time"] < b]
        return sel, label + what, err, (a, b, now or int(time.time()))

    def _previous(self, kind, n, a, b, now):
        if kind == "today":
            return ("ieri",) + bounds("day_ago", 1, now)
        if kind == "day_ago":
            return ("il giorno prima",) + bounds("day_ago", n + 1, now)
        if kind == "since_monday":
            return ("settimana scorsa",) + bounds("prev_week", 0, now)
        if kind == "since_month":
            return ("mese scorso",) + bounds("prev_month", 0, now)
        if kind == "month":
            m = n - 1 or 12
            return (MONTHS_IT[m - 1],) + bounds("month", m, now)
        return ("periodo prima", a - (b - a), a)

    def _two_periods(self, text: str, now: int):
        t = clean(text)
        parts = re.split(r"\b(?:rispetto (?:a|al|alla|allo|ai|alle|agli)|contro|vs|versus|oppure|o|con|e|ed|di|del|"
                         r"della|dello|dei|delle|degli|a|ad)\b", t)
        found, marker = [], False
        for p in parts:
            p = p.strip()
            if not p:
                continue
            if re.fullmatch(r"(la |il |quella |quello |l )?(scors[oa]|precedente|prima)( settimana| mese)?", p):
                marker = True
                continue
            if mentions_period(p):
                lab, kind, n = period(p)
                if all((kind, str(n)) != (f[2], str(f[3])) for f in found):
                    found.append((self._title(lab), *bounds(kind, n, now), kind, n))
        if len(found) >= 2:
            (la, a1, b1, _k1, _n1), (lb, a2, b2, _k2, _n2) = found[0], found[1]
            return (la, a1, b1), (lb, a2, b2)
        if found:
            lab, a1, b1, kind, n = found[0]
            if kind in ("prev_week", "prev_month", "day_ago") and not marker:
                cur = {"prev_week": "since_monday", "prev_month": "since_month", "day_ago": "today"}[kind]
                ca, cb = bounds(cur, 0, now)
                name = {"since_monday": "Questa settimana", "since_month": "Questo mese", "today": "Oggi"}[cur]
                return (name, ca, cb), (lab, a1, b1)
            pl, pa, pb = self._previous(kind, n, a1, b1, now)
            return (lab, a1, b1), (self._title(pl), pa, pb)
        a1, b1 = bounds("today", 0, now)
        return ("Oggi", a1, b1), ("Ieri",) + bounds("day_ago", 1, now)

    async def do_compare(self, text):
        why = self._mt5()
        if why:
            await self.say(why)
            return
        await self.typing()
        ccy = self._ccy()
        std = symbol_names(text)
        chans = find_channels(text, self._channel_names())
        sides = sides_named(text)
        if len(std) >= 2 or len(chans) >= 2 or sides == {"buy", "sell"}:
            label, kind, n = period(text, default="month")
            start_guess, _ = bounds(kind, n, int(time.time()))
            closed, _e, now = await self._trades(start_guess)
            a, b = bounds(kind, n, now or int(time.time()))
            sel = [c for c in closed if a <= c["time"] < b]
            if len(std) >= 2:
                groups = [(NICE.get(x, x), [c for c in sel if c["symbol"] in match_symbols(x, {c["symbol"]})])
                          for x in std[:4]]
            elif len(chans) >= 2:
                groups = [(ch, [c for c in sel if c["channel"] == ch]) for ch in chans[:4]]
            else:
                groups = [("BUY", [c for c in sel if c["side"] == "BUY"]), ("SELL", [c for c in sel if c["side"] == "SELL"])]
            title = f"⚖️ <b>Confronto {label}</b>"
            periods = False
        else:
            now_guess = int(time.time())
            (la, a1, b1), (lb, a2, b2) = self._two_periods(text, now_guess)
            closed, _e, now = await self._trades(min(a1, a2))
            (la, a1, b1), (lb, a2, b2) = self._two_periods(text, now or now_guess)
            closed, _ent, _pos, what, _err = self._filter(text, closed)
            groups = [(la, [c for c in closed if a1 <= c["time"] < b1]), (lb, [c for c in closed if a2 <= c["time"] < b2])]
            title = f"⚖️ <b>Confronto{what}</b>"
            periods = True
        lines = [title]
        stats = [(name, self._stats(g)) for name, g in groups]
        for name, st in stats:
            lines.append(f"• <b>{html.escape(name)}</b>: {money(st['tot'], ccy)} · " + (
                f"{_plural(st['n'], 'operazione', 'operazioni')}, {st['rate']}% vinte" if st["n"] else "nessuna operazione"))
        if all(st["n"] == 0 for _n, st in stats):
            lines.append("\nNessuna operazione chiusa in questi periodi.")
        else:
            ranked = sorted(stats, key=lambda x: -x[1]["tot"])
            diff = ranked[0][1]["tot"] - ranked[1][1]["tot"]
            if abs(diff) < 0.005:
                lines.append("\n👉 Sono andati uguali ⚖️")
            else:
                sym = {"EUR": "€", "USD": "$", "GBP": "£"}.get(ccy, ccy)
                name = ranked[0][0].lower() if periods else ranked[0][0]
                lines.append(f"\n👉 Meglio <b>{html.escape(name)}</b>: {num(abs(diff))} {sym} in più.")
        await self.say("\n".join(lines))

    async def do_best_time(self, text):
        why = self._mt5()
        if why:
            await self.say(why)
            return
        await self.typing()
        sel, label, err, _ab = await self._period_trades(text, "quarter")
        if err:
            await self.say(err + ".")
            return
        if len(sel) < 5:
            await self.say(f"Per capirlo servono almeno 5 operazioni chiuse ({label}): per ora ne ho {len(sel)}.")
            return
        ccy = self._ccy()
        by_day: dict = {}
        by_wd: dict = {}
        by_h: dict = {}
        for c in sel:
            d = dt.datetime.fromtimestamp(c["time"], dt.timezone.utc).date()
            by_day[d] = by_day.get(d, 0.0) + c["profit"]
            e = dt.datetime.fromtimestamp(c["entry_time"], dt.timezone.utc)
            w = by_wd.setdefault(e.weekday(), [0.0, 0])
            w[0] += c["profit"]
            w[1] += 1
            hb = by_h.setdefault(e.hour // 2 * 2, [0.0, 0])
            hb[0] += c["profit"]
            hb[1] += 1
        bd = max(by_day.items(), key=lambda kv: kv[1])
        wdd = min(by_day.items(), key=lambda kv: kv[1])
        wds = sorted(by_wd.items(), key=lambda kv: -kv[1][0])
        hrs = sorted(by_h.items(), key=lambda kv: -kv[1][0])
        lines = [f"🕐 <b>Quando guadagni di più</b> ({label}, {_plural(len(sel), 'operazione', 'operazioni')})",
                 f"📅 Giorno migliore: {WEEKDAYS_IT[bd[0].weekday()]} {bd[0]:%d/%m} ({money(bd[1], ccy)})"
                 + (f" · {'peggiore' if wdd[1] < 0 else 'il meno buono'}: {WEEKDAYS_IT[wdd[0].weekday()]} "
                    f"{wdd[0]:%d/%m} ({money(wdd[1], ccy)})" if wdd[0] != bd[0] else ""),
                 f"🗓 Giorno della settimana migliore: <b>{WEEKDAYS_IT[wds[0][0]]}</b> ({money(wds[0][1][0], ccy)} su "
                 f"{wds[0][1][1]})" + (f" · {'peggiore' if wds[-1][1][0] < 0 else 'il meno buono'}: "
                                       f"{WEEKDAYS_IT[wds[-1][0]]} ({money(wds[-1][1][0], ccy)})" if len(wds) > 1 else ""),
                 f"⏰ Fascia oraria migliore: <b>{hrs[0][0]:02d}-{hrs[0][0] + 2:02d}</b> ({money(hrs[0][1][0], ccy)} su "
                 f"{hrs[0][1][1]})" + (f" · {'peggiore' if hrs[-1][1][0] < 0 else 'la meno buona'}: "
                                       f"{hrs[-1][0]:02d}-{hrs[-1][0] + 2:02d} ({money(hrs[-1][1][0], ccy)})"
                                       if len(hrs) > 1 else ""),
                 "<i>Orari del broker (quelli di MetaTrader), in base all'ora di entrata.</i>"]
        await self.say("\n".join(lines))

    async def do_averages(self, text):
        why = self._mt5()
        if why:
            await self.say(why)
            return
        await self.typing()
        sel, label, err, _ab = await self._period_trades(text, "month")
        if err or not sel:
            await self.say((err or f"Nessuna operazione chiusa {label}") + ".")
            return
        ccy = self._ccy()
        s = self._stats(sel)
        wins = [c["profit"] for c in sel if c["profit"] > 0.005]
        losses = [c["profit"] for c in sel if c["profit"] < -0.005]
        secs = [max(0, c["time"] - c["entry_time"]) for c in sel if c.get("entry_time")]
        avg_s = sum(secs) / len(secs) if secs else 0
        dur = (f"{int(avg_s // 3600)} h {int(avg_s % 3600 // 60)} min" if avg_s >= 3600 else f"{int(avg_s // 60)} min")
        lines = [f"➗ <b>Medie {label}</b> ({_plural(s['n'], 'operazione chiusa', 'operazioni chiuse')})",
                 f"Per operazione: <b>{money(s['tot'] / s['n'], ccy)}</b>",
                 (f"Vincente media: {money(sum(wins) / len(wins), ccy)}" if wins else "Nessuna vincente")
                 + (f" · perdente media: {money(sum(losses) / len(losses), ccy)}" if losses else " · nessuna perdente"),
                 f"Percentuale di vincite: {s['rate']}%"]
        if losses and wins:
            pf = sum(wins) / abs(sum(losses))
            judge = "ottimo" if pf >= 2 else ("buono" if pf >= 1.5 else ("positivo" if pf >= 1 else "in perdita"))
            lines.append(f"Profit factor: <b>{num(pf)}</b> ({judge}: guadagni totali divisi perdite totali)")
        lines.append(f"Durata media: {dur} · lotti medi: {num(sum(c['volume'] for c in sel) / s['n'])}")
        await self.say("\n".join(lines))

    async def do_projection(self, text):
        why = self._mt5()
        if why:
            await self.say(why)
            return
        await self.typing()
        base = text if mentions_period(text) and not _has(clean(text), r"\bfine (mese|anno|settimana)\b") else "mese"
        sel, label, err, (a, b, now) = await self._period_trades(base, "month")
        if err or not sel:
            await self.say((err or f"Non ho abbastanza operazioni {label} per fare una stima") + ".")
            return
        ccy = self._ccy()
        days = max(1.0, (min(b, now) - a) / 86400)
        tot = sum(c["profit"] for c in sel)
        daily = tot / days
        lines = [f"🔮 <b>Se continua così</b> (in base ai risultati {label}: {money(tot, ccy)} in {days:.0f} giorni)",
                 f"Al giorno: {money(daily, ccy)} · a settimana: {money(daily * 7, ccy)}",
                 f"Al mese: <b>{money(daily * 30, ccy)}</b> · all'anno: {money(daily * 365, ccy)}"]
        t = clean(text)
        if _has(t, r"\bfine mese\b"):
            ma, mb = bounds("since_month", 0, now)
            month_so_far = 0.0
            try:
                closed, _e, _n = await self._trades(ma)
                month_so_far = sum(c["profit"] for c in self._filter(text, closed)[0] if ma <= c["time"] < mb)
            except Exception:   # noqa: BLE001
                pass
            d = dt.datetime.fromtimestamp(now, dt.timezone.utc)
            nxt = (d.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
            left = (nxt - d).days
            lines.append(f"A fine mese: circa <b>{money(month_so_far + daily * left, ccy)}</b> "
                         f"(finora {money(month_so_far, ccy)}, mancano {left} giorni)")
        lines.append("⚠️ È solo una stima basata sul passato: il mercato cambia e non c'è nessuna garanzia.")
        await self.say("\n".join(lines))

    async def do_streak(self, text):
        why = self._mt5()
        if why:
            await self.say(why)
            return
        await self.typing()
        sel, label, err, _ab = await self._period_trades(text, "quarter")
        if err or not sel:
            await self.say((err or f"Nessuna operazione chiusa {label}") + ".")
            return
        sign = [1 if c["profit"] > 0.005 else (-1 if c["profit"] < -0.005 else 0) for c in sel]
        cur = 0
        for x in reversed(sign):
            if x == 0 or (cur and x != sign[-1]):
                break
            cur += 1
        best = worst = run = 0
        prev = 0
        for x in sign:
            run = run + 1 if x == prev and x != 0 else (1 if x != 0 else 0)
            prev = x
            if x > 0:
                best = max(best, run)
            elif x < 0:
                worst = max(worst, run)
        if sign[-1] > 0:
            now_line = f"🔥 Le ultime <b>{cur}</b> operazioni sono state tutte vinte!" if cur > 1 else "✅ L'ultima è stata vinta."
        elif sign[-1] < 0:
            now_line = f"🧊 Le ultime <b>{cur}</b> sono state perse." if cur > 1 else "❌ L'ultima è stata persa."
        else:
            now_line = "⚪️ L'ultima è finita in pari."
        await self.say(f"{now_line}\nSerie migliore {label}: {_plural(best, 'vinta', 'vinte')} di fila · "
                       f"serie peggiore: {_plural(worst, 'persa', 'perse')} di fila.")

    async def do_records(self, text):
        why = self._mt5()
        if why:
            await self.say(why)
            return
        await self.typing()
        sel, label, err, _ab = await self._period_trades(text, "year")
        if err or not sel:
            await self.say((err or f"Nessuna operazione chiusa {label}") + ".")
            return
        ccy = self._ccy()
        best = max(sel, key=lambda c: c["profit"])
        worst = min(sel, key=lambda c: c["profit"])
        by_day: dict = {}
        for c in sel:
            d = dt.datetime.fromtimestamp(c["time"], dt.timezone.utc).date()
            by_day[d] = by_day.get(d, 0.0) + c["profit"]
        bd = max(by_day.items(), key=lambda kv: kv[1])
        wd = min(by_day.items(), key=lambda kv: kv[1])
        await self.say(f"🏅 <b>I tuoi record</b> ({label})\n"
                       f"Operazione migliore: {best['side']} {html.escape(best['symbol'])} <b>{money(best['profit'], ccy)}</b>"
                       f" ({_when(best['time'])})\n"
                       f"Operazione peggiore: {worst['side']} {html.escape(worst['symbol'])} {money(worst['profit'], ccy)}"
                       f" ({_when(worst['time'])})\n"
                       f"Giorno migliore: {bd[0]:%d/%m} ({money(bd[1], ccy)}) · peggiore: {wd[0]:%d/%m} ({money(wd[1], ccy)})",
                       {"inline_keyboard": [[{"text": "📈 La migliore", "callback_data": f"g:{best['pos']}"},
                                             {"text": "📈 La peggiore", "callback_data": f"g:{worst['pos']}"}]]})

    async def do_drawdown(self, text):
        why = self._mt5()
        if why:
            await self.say(why)
            return
        await self.typing()
        sel, label, err, _ab = await self._period_trades(text, "month")
        ccy = self._ccy()
        if err or not sel:
            await self.say((err or f"Nessuna operazione chiusa {label}") + ".")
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
        rows, _ent, _pos, what, err = self._filter(text, closed)
        rows = rows[::-1]
        if err or not rows:
            await self.say((err or "Nessuna operazione chiusa") + f"{what} negli ultimi 14 giorni.")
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
        if "ritardo" in r or "oltre il primo tp" in r or "oltre i tp" in r:
            extra = (" — il segnale è arrivato quando il prezzo aveva già superato il primo TP: entrare lì voleva dire "
                     "rischiare tutto lo SL per quasi niente (MetaTrader rifiuta anche le posizioni con il TP superato)")
        elif "pausa" in r:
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

    @staticmethod
    def _ago_text(stamp: str) -> str:
        try:
            d = dt.datetime.strptime(stamp, "%d/%m/%Y %H:%M")
            return _ago((dt.datetime.now() - d).total_seconds())
        except (TypeError, ValueError):
            return ""

    # ------------------------------------------------------------ altre domande
    async def do_video(self, _text):
        """«Mandami il video della giornata»: lo prepara in sottofondo (qualche secondo) e lo manda."""
        if self._mt5():
            await self.say(self._mt5())
            return
        if getattr(self, "video_task", None) is not None and not self.video_task.done():
            await self.say("🎬 Lo sto già preparando: arriva tra poco.")
            return
        from . import video as V
        await self.say("🎬 Preparo il video della tua giornata: arriva tra qualche secondo"
                       + ("" if V.installed() else
                          " (la prima volta installo il componente video, ci vuole un minuto)") + "…")
        self.video_task = asyncio.create_task(self.engine.notifier.video_summary(force=True))

    # ------------------------------------------------------------ analisi e miglioramento fatti da qui
    async def _telegram_channel(self, text):
        """(nome, id) di un canale di Telegram nominato nel messaggio, anche se non è ancora nell'app."""
        eng = self.engine
        if not getattr(eng, "tg", None) or not getattr(eng, "tg_authorized", False):
            return None
        cache = getattr(self, "_dialogs", None)
        if cache is None or time.time() - cache[0] > 600:
            try:
                chats = await asyncio.wait_for(eng.tg_list_chats(), 30)
            except Exception:       # noqa: BLE001
                return None
            cache = (time.time(), chats)
            self._dialogs = cache
        names = [c["name"] for c in cache[1]]
        found = find_channels(text, names)
        if not found:
            return None
        c = next(c for c in cache[1] if c["name"] == found[0])
        return c["name"], int(c["id"])

    # ------------------------------------------------------------ l'app: dove si trova, come si fa, sicurezza
    NAV = [
        (r"notific|riepilog|bot", "Impostazioni → <b>Notifiche</b>."),
        (r"lott|rischi|distanza|attesa|aspetta|margine|pareggio|trailing|spread|massim|minim|tp|stop|prova",
         "Impostazioni → <b>Trading</b>."),
        (r"canal|telegram|account", "Impostazioni → <b>Telegram</b>: lì scegli il canale da copiare (interruttore «Copia»). "
                                    "Se manca un canale premi «Aggiorna elenco»."),
        (r"metatrader|mt5|ponte|bridge|ea\b", "Impostazioni → <b>MetaTrader</b>."),
        (r"grafic|foto|candel", "Nella Home: <b>doppio clic</b> su un'operazione della tabella. Oppure chiedimelo qui: "
                                "«grafico dell'ultima operazione»."),
        (r"attivita|log|messaggi", "Nella Home, nel riquadro <b>Attività</b> a sinistra."),
        (r"aggiorn|versione", "Quando esce una versione nuova, nella Home compare un riquadro con <b>«Aggiorna ora»</b>."),
        (r"pausa|riprendi", "Nella Home, in alto: pulsante <b>«Pausa»</b> (o scrivimi «pausa»)."),
        (r"conto|saldo|operazion|posizion", "Nella Home: i riquadri in alto (conto, oggi, aperte) e la tabella delle "
                                            "operazioni."),
    ]
    HOWTO = [
        (r"aggiorn", "Quando esce una versione nuova, nella Home compare «Aggiorna ora»: premilo e il programma si "
                     "riavvia da solo. Impostazioni, accesso a Telegram e dati restano come sono."),
        (r"aggiung\w* (un |il |i )?canal|nuovo canal|copiare un canal",
         "Impostazioni → Telegram: accendi l'interruttore «Copia» accanto al canale (se non lo vedi premi «Aggiorna "
         "elenco»). Le scelte si salvano subito."),
        (r"collego|colleg\w* metatrader|metatrader|ponte|bridge",
         "Impostazioni → MetaTrader → «Installa il ponte». Poi in MetaTrader apri TelegramBridge (in MetaEditor premi "
         "«Compila» la prima volta), trascinalo su un grafico e accendi Algo Trading."),
        (r"notific|bot", "Impostazioni → Notifiche: crea un bot gratis con @BotFather, incolla il codice e premi "
                         "«Collega». Da qui puoi anche dirmi «non mandarmi il riepilogo» o «riepilogo alle 21»."),
        (r"prova|demo|simulaz", "Impostazioni → Trading → «Modalità prova»: legge i segnali e scrive cosa farebbe, "
                                "senza aprire ordini veri."),
    ]

    async def do_navigation(self, text):
        t = clean(text)
        for pat, where in self.NAV:
            if _has(t, pat):
                await self.say("🧭 " + where)
                return
        await self.say("🧭 Quasi tutto si trova in <b>Impostazioni</b> (in alto a destra nella Home): Telegram (canali), "
                       "MetaTrader, Trading (lotto, rischio, TP…), Prova un messaggio e Notifiche. Dimmi cosa "
                       "cerchi e ti dico dov'è.")

    async def do_change_settings(self, text):
        s = self.engine.settings.get()
        t = clean(text)
        ccy = self._ccy()
        if _has(t, r"\b(rischi\w*)\b"):
            now = (f"rischio {num(s['risk_percent'], 1)}% del saldo" if s["lot_mode"] == "risk_percent" else
                   f"rischio {num(s['risk_money'])} {ccy}" if s["lot_mode"] == "risk_money" else
                   f"lotto fisso {num(s['fixed_lot'])} (il rischio dipende dallo Stop Loss)")
        elif _has(t, r"\b(distanza|minim\w*)\b"):
            now = f"distanza minima dallo Stop Loss {s.get('min_sl_distance_pips', 0)} pips"
        elif _has(t, r"\b(attesa|aspetta|margine)\b"):
            now = (f"aspetta il prezzo del segnale fino a {s['zone_wait_seconds']} secondi" if s.get("zone_wait")
                   else "non aspetta il prezzo del segnale")
        elif _has(t, r"\b(massim\w*)\b"):
            now = f"al massimo {s['max_open_trades']} operazioni aperte e {num(s['max_lot_per_trade'])} lotti per operazione"
        else:
            now = {"fixed": f"lotto fisso {num(s['fixed_lot'])} per posizione",
                   "risk_percent": f"rischio {num(s['risk_percent'], 1)}% del saldo per segnale",
                   "risk_money": f"rischio {num(s['risk_money'])} {ccy} per segnale"}.get(s["lot_mode"], "")
        await self.say("🔒 Per sicurezza le impostazioni di trading si cambiano solo dall'app sul Mac: così nessuno, e "
                       "nessun errore di battitura, può cambiarle da qui.\n"
                       "Dove: Impostazioni → <b>Trading</b>.\n"
                       f"Adesso: <b>{now}</b>.\n\n"
                       "Da qui invece puoi cambiare le notifiche («riepilogo alle 21», «non mandarmi le notifiche delle "
                       "chiusure») e applicare a un canale le impostazioni trovate da «Migliora impostazioni» (scrivimi "
                       "«migliora le impostazioni di» e il nome del canale: alla fine ti chiedo conferma).")

    async def do_safety(self, _text):
        s = self.engine.settings.get()
        await self.say(
            "🛡 <b>Sicurezza</b>\n"
            "• Le operazioni aperte hanno lo Stop Loss e il Take Profit del segnale direttamente su MetaTrader, cioè sul "
            "server del broker: si chiudono anche se il Mac si spegne o va via internet.\n"
            "• Se il programma è spento però non copia i segnali nuovi e non esegue i messaggi del canale (chiudete, "
            "pareggio, TP raggiunto).\n"
            f"• Protezioni attive: massimo {s['max_open_trades']} operazioni aperte, {num(s['max_lot_per_trade'])} lotti "
            f"per operazione"
            + (f", distanza minima dallo SL {s['min_sl_distance_pips']} pips" if s.get("min_sl_distance_pips") else "")
            + ", niente doppioni" + (", conto reale bloccato finché non lo permetti" if not s.get("allow_real") else "")
            + (", <b>modalità prova</b> (nessun ordine vero)" if s.get("dry_run") else "") + ".\n"
            "• Da qui posso chiudere o mettere in pausa solo dopo la tua conferma, e rispondo solo a te.\n"
            "• Il trading resta rischioso: usa lotti che puoi permetterti di perdere 🙏")

    # ------------------------------------------------------------ funzioni tolte nella 3.68
    REMOVED = ("ℹ️ Il Radar, «Migliora impostazioni», i canali insieme, la ricerca di canali nuovi e l'AI sono stati "
               "tolti nella 3.68: il programma adesso è più semplice e segue solo il canale che copi. "
               "Scrivimi «aiuto» per vedere cosa so fare.")

    async def _removed(self, _text=""):
        await self.say(self.REMOVED)

    do_radar = do_honesty = do_hunt = do_optimizer = do_combo = do_improve = _removed

    async def do_ai(self, _text: str) -> bool:
        return False

    async def do_next_signal(self, text):
        hours: dict = {}
        total = 0
        for sg in list(self.engine.db.data.get("signals", {}).values()):
            try:
                h = dt.datetime.fromisoformat(sg["time"]).hour // 2 * 2
            except (KeyError, TypeError, ValueError):
                continue
            hours[h] = hours.get(h, 0) + 1
            total += 1
        lines = ["⏳ Non posso sapere quando arriverà il prossimo segnale: dipende dai canali. Appena arriva te lo "
                 "scrivo" + (" (le notifiche sono accese ✅)." if self.engine.settings.get().get("notify_open", True)
                             else ".")]
        if total >= 5:
            top = sorted(hours.items(), key=lambda kv: -kv[1])[:2]
            parts = [f"tra le {h} e le {h + 2} ({round(100 * c / total)}%)" for h, c in top]
            lines.append(f"Di solito arrivano soprattutto {' e '.join(parts)}, ora del Mac (in base agli ultimi "
                         f"{total} segnali copiati).")
        last = [j for j in list(getattr(self.engine, "journal", [])) if j.get("kind") == "signal"][-1:]
        if last:
            lines.append(f"L'ultimo è arrivato {_ago(time.time() - last[0]['t'])} da {html.escape(last[0]['channel'])}.")
        await self.say("\n".join(lines))

    # ------------------------------------------------------------ notifiche, «ripeti», «non ho capito», non capite
    def _notify_change(self, text: str):
        t = clean(text)
        m = re.search(r"\balle (\d{1,2})(?:[:.](\d{2}))?\b", t)
        if m and _has(t, r"\b(riepilog\w*|resoconto)\b") and int(m.group(1)) < 24 and int(m.group(2) or 0) < 60:
            hhmm = f"{int(m.group(1)):02d}:{int(m.group(2) or 0):02d}"
            return {"notify_summary": True, "notify_summary_time": hhmm}, f"Ti mando il riepilogo ogni sera alle {hhmm}?"
        off = _has(t, r"\b(non|smetti\w*|spegni|disattiva|togli|basta)\b")
        keys = []
        if _has(t, r"\b(apert\w*|apertur\w*)\b"):
            keys.append(("notify_open", "le notifiche delle aperture"))
        if _has(t, r"\b(chius\w*|chiusur\w*)\b"):
            keys.append(("notify_close", "le notifiche delle chiusure"))
        if _has(t, r"\b(riepilog\w*|resoconto)\b"):
            keys.append(("notify_summary", "il riepilogo serale"))
        if not keys:
            keys = [("notify_open", ""), ("notify_close", ""), ("notify_summary", "")]
            what = "tutte le notifiche (aperture, chiusure e riepilogo)"
        else:
            what = " e ".join(d for _k, d in keys)
        return {k: not off for k, _d in keys}, (f"Smetto di mandarti {what}?" if off else f"Riattivo {what}?")

    async def do_notify_control(self, text):
        data, desc = self._notify_change(text)
        await self.ask("notify", None, desc, data=data)

    async def do_repeat(self, _text):
        last = getattr(self, "last_answer", None)
        if not last:
            await self.say("Non ho ancora detto niente da ripetere 🙂 Chiedimi pure.")
            return
        text, markup = last
        await self.say("🔁 " + text, markup)

    async def do_confused(self, _text):
        last = getattr(self, "last_answer", None)
        terms = []
        if last:
            lt = f" {norm(re.sub(r'<[^>]+>', ' ', last[0]))} "
            for aliases, title, _body in knowledge.TERMS:
                if any(f" {a} " in lt for a in aliases) and len(terms) < 4:
                    terms.append((aliases[0], title))
        if terms:
            kb = [[{"text": f"📖 {title}", "callback_data": _cb(f"t:cos e {alias}")}] for alias, title in terms]
            await self.say("Nessun problema 🙂 Dimmi quale parte non è chiara, oppure tocca una parola qui sotto e te "
                           "la spiego in parole semplici.", {"inline_keyboard": kb})
        else:
            await self.say("Scusa! 🙏 Dimmi quale parte non ti è chiara e te la spiego meglio, oppure fammi la "
                           "domanda con altre parole.")

    def _record_missed(self, text: str):
        if not text.strip():
            return
        self.missed = [(ts, q) for ts, q in getattr(self, "missed", []) if clean(q) != clean(text)][-99:]
        self.missed.append((time.time(), text.strip()[:200]))
        self._save_memory()

    async def do_missed(self, _text):
        items = list(getattr(self, "missed", []))[-20:][::-1]
        if not items:
            await self.say("Finora ho capito tutto quello che mi hai chiesto 🙂")
            return
        lines = ["📝 <b>Domande che non ho capito</b> (le più recenti prima)"]
        for ts, q in items:
            lines.append(f"• {dt.datetime.fromtimestamp(ts):%d/%m %H:%M} — «{html.escape(q)}»")
        lines.append("\nSe vuoi, copiale e mandale a chi ti aiuta con il programma: così me le insegna.")
        await self.say("\n".join(lines))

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
            res = await asyncio.to_thread(self._photo, s["notify_bot_token"], s["notify_chat_id"], png,
                                          "\n".join(lines)[:1000], markup)
            if not res.get("ok"):
                raise RuntimeError(res.get("description", "errore"))
        except Exception as e:      # noqa: BLE001
            log.warning("invio foto: %s", e)
            await self.say("Non sono riuscito a mandare la foto del grafico, riprova tra poco.")

    # ------------------------------------------------------------ screenshot di MetaTrader (anche in diretta)
    TF_NAMES = {60: "M1", 300: "M5", 900: "M15", 1800: "M30", 3600: "H1", 14400: "H4", 86400: "D1"}

    def _screen_symbol(self, text: str):
        """Il simbolo da fotografare: quello nominato, altrimenti quello dell'ultima operazione aperta, altrimenti
        il grafico dove c'è il ponte (""). None = nominato ma il broker non ce l'ha."""
        eng = self.engine
        pos, orders = eng.my_positions(), eng.my_orders()
        named = symbol_names(text)
        if named:
            mine = match_symbols(text, {p["symbol"] for p in pos} | {o["symbol"] for o in orders})
            if mine:
                return sorted(mine, key=len)[0]
            return eng.resolve_symbol(named[0])
        if pos:
            return max(pos, key=lambda p: p["ticket"])["symbol"]
        return ""

    def _screen_caption(self, sym: str, secs: int, live_until: float | None = None) -> str:
        st = self.engine.status_snapshot()
        acc = st["account"] or {}
        ccy = acc.get("currency", "EUR")
        lines = [f"📸 <b>MetaTrader</b> · {html.escape(sym or '')} {self.TF_NAMES.get(secs, '')} · "
                 f"{dt.datetime.now():%H:%M:%S}"]
        bits = [f"patrimonio {num(acc.get('equity', 0))} {ccy}"]
        if st["positions"]:
            fl = sum(float(p.get("profit") or 0) for p in st["positions"])
            bits.append(f"in corso <b>{money(fl, ccy)}</b> ({_plural(len(st['positions']), 'aperta', 'aperte')})")
        else:
            bits.append("nessuna operazione aperta")
        lines.append("💰 " + " · ".join(bits))
        if live_until:
            lines.append(f"🔴 <b>In diretta</b>: si aggiorna ogni {self.LIVE_EVERY} secondi fino alle "
                         f"{dt.datetime.fromtimestamp(live_until):%H:%M}")
        return "\n".join(lines)

    def _screen_markup(self, live: bool) -> dict:
        if live:
            return {"inline_keyboard": [[{"text": "⏹ Ferma la diretta", "callback_data": "s:stop"}]]}
        return {"inline_keyboard": [[{"text": "🔄 Aggiorna", "callback_data": "s:r"},
                                     {"text": "🔴 In diretta", "callback_data": "s:live"}],
                                    [{"text": tf, "callback_data": f"s:tf:{tf}"} for tf in ("M1", "M5", "M15", "H1", "H4")]]}

    async def do_screen(self, text):
        why = self._mt5()
        if why:
            await self.say(why)
            return
        if self._ea_version() < 210:
            await self.say("📸 Per mandarti gli screenshot di MetaTrader " + self.BRIDGE_UPDATE
                           + ("\nIntanto ti mando il grafico disegnato dal programma 👇" if self.renderer else ""))
            if self.renderer is not None:
                await self.send_chart(None, text)
            return
        sym = self._screen_symbol(text)
        if sym is None:
            await self.say(f"Non trovo {html.escape(', '.join(symbol_names(text)))} tra i simboli del tuo broker.")
            return
        tf = timeframe(text)
        if not tf and not symbol_names(text) and self.shot.get("symbol") == sym:
            tf = self.shot.get("tf", "")                  # «e a 5 minuti?» / «aggiorna»: stesso grafico
        self.shot = {"symbol": sym, "tf": tf, "message_id": None}
        await self.typing("upload_photo")
        await self.send_screen()

    async def send_screen(self, message_id=None, live_until: float | None = None) -> bool:
        """Fa lo screenshot e lo manda (o, con message_id, sostituisce quello del messaggio). True se riuscito."""
        eng = self.engine
        if eng.bridge is None or not eng.mt5_connected():
            if message_id is None:
                await self.say(self._mt5() or "MetaTrader non è collegato.")
            return False
        from .bridge import BridgeError
        try:
            png, sym, secs, err = await eng.bridge.screenshot(self.shot.get("symbol", ""), self.shot.get("tf", ""))
        except BridgeError as e:
            png, sym, secs, err = None, "", 0, str(e)
        if err or not png:
            if message_id is None:
                old = "sconosciuta" in (err or "")
                await self.say("📸 " + ("Per gli screenshot " + self.BRIDGE_UPDATE if old else
                                       f"Screenshot non riuscito: {html.escape(err or 'immagine vuota')}"))
            return False
        caption = self._screen_caption(sym, secs, live_until)[:1000]
        markup = self._screen_markup(bool(live_until))
        st = eng.settings.get()
        try:
            if message_id is None:
                res = await asyncio.to_thread(self._photo, st["notify_bot_token"], st["notify_chat_id"], png,
                                              caption, markup)
                if res.get("ok"):
                    self.shot["message_id"] = (res.get("result") or {}).get("message_id")
            else:
                res = await asyncio.to_thread(self.post_media, st["notify_bot_token"], st["notify_chat_id"],
                                              message_id, png, caption, markup)
                wait = ((res.get("parameters") or {}).get("retry_after"))
                if not res.get("ok") and wait:            # troppe modifiche: Telegram chiede di aspettare
                    await asyncio.sleep(min(30, float(wait)))
                    return True
            if not res.get("ok"):
                raise RuntimeError(res.get("description", "errore"))
        except Exception as e:      # noqa: BLE001
            log.warning("invio screenshot: %s", e)
            if message_id is None:
                await self.say("Non sono riuscito a mandare lo screenshot, riprova tra poco.")
            return False
        return True

    async def start_live(self, message_id):
        await self.stop_live(None)
        until = time.time() + self.LIVE_FOR
        if not await self.send_screen(message_id, until):
            return
        self.live = asyncio.ensure_future(self._live_loop(message_id, until))

    async def _live_loop(self, message_id, until: float):
        while time.time() + self.LIVE_EVERY < until:
            await asyncio.sleep(self.LIVE_EVERY)
            if not await self.send_screen(message_id, until):
                break
        self.live = None
        await self.send_screen(message_id)               # ultima foto, con i pulsanti normali

    async def stop_live(self, message_id):
        task, self.live = self.live, None
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        if message_id is not None:
            await self.send_screen(message_id)

    async def on_screen_button(self, arg: str, message_id):
        if not self.shot:
            self.shot = {"symbol": self._screen_symbol(""), "tf": ""}
        if arg == "live":
            await self.start_live(message_id)
        elif arg == "stop":
            await self.stop_live(message_id)
        elif arg.startswith("tf:"):
            await self.stop_live(None)
            self.shot["tf"] = arg[3:]
            await self.send_screen(message_id)
        else:
            await self.stop_live(None)
            await self.send_screen(message_id)

    # ------------------------------------------------------------ quanto rischio con le aperte
    async def _value_per_price(self, sym: str):
        """Quanto vale (nella valuta del conto) un movimento di 1,0 del prezzo con 1 lotto."""
        from .chart import fetch
        try:
            text, err, _now = await fetch(self.engine.bridge, {"action": "SPEC", "symbol": sym})
        except Exception as e:      # noqa: BLE001
            text, err = None, str(e)
        if err:
            return None
        kv = dict(line.split("=", 1) for line in (text or "").splitlines() if "=" in line)
        try:
            tv, ts = float(kv["tick_value"]), float(kv["tick_size"])
            return tv / ts if ts > 0 and tv > 0 else None
        except (KeyError, ValueError):
            return None

    async def do_at_risk(self, text):
        why = self._mt5()
        if why:
            await self.say(why)
            return
        eng = self.engine
        pos = eng.my_positions()
        syms = match_symbols(text or "", {p["symbol"] for p in pos})
        if syms:
            pos = [p for p in pos if p["symbol"] in syms]
        if not pos:
            n = len(eng.my_orders())
            await self.say("😌 Nessuna operazione aperta: in questo momento non rischi niente."
                           + (f"\nCi sono però {_plural(n, 'ordine in attesa', 'ordini in attesa')}: se si aprono, "
                              "il rischio dipende dal loro stop loss." if n else ""))
            return
        st = eng.status_snapshot()
        ccy = (st["account"] or {}).get("currency", "EUR")
        bal = float((st["account"] or {}).get("balance") or 0)
        per: dict = {}
        total, naked, lines = 0.0, 0, []
        for p in sorted(pos, key=lambda x: x["ticket"]):
            d = 1 if p["side"] == "buy" else -1
            head = f"{'🟢' if d > 0 else '🔴'} {p['side'].upper()} {html.escape(p['symbol'])} {num(p['volume'])}"
            if not p.get("sl"):
                naked += 1
                lines.append(f"{head} · ⚠️ senza stop loss: la perdita non ha un limite")
                continue
            if p["symbol"] not in per:
                v = await self._value_per_price(p["symbol"])
                if not v:                                 # ponte vecchio: lo ricavo dal profitto in corso
                    move = (float(p.get("price_current") or 0) - p["price_open"]) * d * p["volume"]
                    v = float(p.get("profit") or 0) / move if abs(move) > 1e-9 else None
                per[p["symbol"]] = v
            v = per[p["symbol"]]
            if not v:
                lines.append(f"{head} · SL {price(p['sl'])} · non riesco a calcolare quanto vale")
                continue
            at_sl = (p["sl"] - p["price_open"]) * d * p["volume"] * v
            total += at_sl
            lines.append(f"{head} · SL {price(p['sl'])} → <b>{money(at_sl, ccy)}</b>"
                         + (" 🔒 (stop già in guadagno)" if at_sl >= 0 else ""))
        if total < 0:
            pct = f" ({num(-total / bal * 100, 1)}% del saldo)" if bal > 0 else ""
            out = [f"🛡 <b>Se prendessero tutti lo stop loss: {money(total, ccy)}</b>{pct}"]
        else:
            out = [f"🔒 <b>Anche se prendessero tutti lo stop loss chiuderesti a {money(total, ccy)}</b>"]
        if naked:
            out.append(f"⚠️ {_plural(naked, 'operazione è', 'operazioni sono')} senza stop loss: lì il rischio non ha "
                       "un limite.")
        out.append("")
        out += lines
        out.append("\n<i>Calcolato dai prezzi di entrata e dagli stop attuali; non contano commissioni, swap e "
                   "eventuali scivolamenti del prezzo.</i>")
        await self.say("\n".join(out))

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

    async def ask(self, action: str, tickets, question: str, percent: float = 50, data: dict | None = None):
        nonce = uuid.uuid4().hex[:10]
        now = time.time()
        # una domanda nuova annulla quella di prima: un secondo «sì» non deve eseguire anche la vecchia
        self.pending = {k: v for k, v in self.pending.items() if now - v["t"] < CONFIRM_TTL and not v.get("asked")}
        self.pending[nonce] = {"action": action, "tickets": tickets, "t": now, "what": question, "percent": percent,
                               "data": data or {}, "asked": True}
        yes = {"close": "✅ Sì, chiudi", "half": "✅ Sì, chiudi", "breakeven": "✅ Sì, a pareggio",
               "pause": "✅ Sì, metti in pausa", "resume": "✅ Sì, riprendi", "notify": "✅ Sì", "order": "✅ Sì, fallo",
               "rule": "✅ Sì, va bene", "setup": "✅ Sì, cambia"}[action]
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

    def _paused_channels(self) -> list[tuple[int, str]]:
        s = self.engine.settings.get()
        out = []
        for k in (s.get("paused_channels") or {}):
            try:
                cid = int(k)
            except ValueError:
                continue
            out.append((cid, self.engine.channels.get(cid) or next(
                (c.get("name") for c in s.get("tg_channels", []) if c.get("id") == cid), None) or k))
        return out

    async def do_resume(self, _text):
        paused = self._paused_channels()
        kb = {"inline_keyboard": [[{"text": f"▶️ {n}"[:60], "callback_data": f"q:r:{cid}"}] for cid, n in paused[:8]]} \
            if paused else None
        if not self.engine.settings["paused"]:
            if paused:
                await self.say("La copia dei segnali è attiva ▶️, ma questi canali sono in pausa: tocca quello da "
                               "riprendere.", kb)
                return
            await self.say("La copia dei segnali è già attiva ▶️")
            return
        await self.ask("resume", None, "Riprendo la copia dei segnali?")
        if paused:
            await self.say("Questi canali restano in pausa anche dopo: tocca quello da riprendere.", kb)

    async def on_streak_button(self, arg: str, message_id):
        """Pulsanti dell'avviso «3 SL di fila»: smetti di copiare il canale, continua, riprendi."""
        from . import streak as ST
        what, _, cid = arg.partition(":")
        if not cid.lstrip("-").isdigit():
            return
        cid_i = int(cid)
        name = dict(self._paused_channels()).get(cid_i) or self.engine.channels.get(cid_i) or cid
        nm = html.escape(str(name))
        if what == "p":
            ST.pause_channel(self.engine, cid_i, "3 SL di fila")
            self.engine.ui.on_log(f"Da {self._from()}: copia del canale «{name}» in pausa", "warn")
            await self.say(f"⏸ Fatto: non apro più segnali nuovi di <b>{nm}</b>. Le operazioni già aperte continuano "
                           "a essere gestite (pareggio, chiusure…).",
                           {"inline_keyboard": [[{"text": "▶️ Riprendi a copiarlo", "callback_data": f"q:r:{cid_i}"}]]})
        elif what == "r":
            ST.resume_channel(self.engine, cid_i)
            self.engine.ui.on_log(f"Da {self._from()}: copia del canale «{name}» ripresa", "warn")
            await self.say(f"▶️ Fatto: ricomincio a copiare <b>{nm}</b>.")
        else:
            await self.say(f"👌 Ok, continuo a copiare <b>{nm}</b>.")

    async def on_button(self, data: str, message_id):
        kind, _, arg = data.partition(":")
        if kind == "t":                                   # pulsante che fa una domanda («Confronta», «Medie»…)
            await self.on_text(arg)
            return
        if kind == "i":                                   # risposta a «Intendevi…?»
            intent, _, sid = arg.partition(":")
            entry = self.suggested.pop(sid, None)
            if entry is None:
                await self.edit(message_id, "⌛️ Domanda scaduta: scrivimelo di nuovo.")
                return
            text = entry[0]
            if intent == "none" or intent not in LABELS:
                await self.edit(message_id, "👌 Ok! Prova a scrivermelo con altre parole, oppure scrivi «aiuto».")
                return
            self.learn(text, intent)
            await self.edit(message_id, f"👍 Capito: {html.escape(LABELS[intent])}. Me lo ricorderò.")
            await self._answer(intent, text, self.ctx)
            return
        if kind == "s":
            await self.on_screen_button(arg, message_id)
            return
        if kind == "u":                                   # un setup scelto dall'elenco: fa vedere cosa cambia e chiede conferma
            i, _, who = arg.partition(":")
            await self.engine.setups.ask(int(i) if i.isdigit() else 0, "hustle" if who == "hustle" else "mo")
            return
        if kind == "q":
            await self.on_streak_button(arg, message_id)
            return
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
                self._drop_group(job)
                await self.edit(message_id, "👌 Annullato, non ho fatto niente.")
                return
            await self.execute(job, message_id)

    def _drop_group(self, job: dict):
        grp = (job.get("data") or {}).get("group")
        if grp:
            self.pending = {k: v for k, v in self.pending.items() if (v.get("data") or {}).get("group") != grp}

    async def execute(self, job: dict, message_id):
        eng = self.engine
        action, tickets = job["action"], job["tickets"]
        if action == "notify":
            eng.settings.update(job.get("data") or {})
            eng.ui.on_log(f"Da {self._from()}: notifiche cambiate", "info")
            s = eng.settings.get()
            state = (f"aperture {'✅' if s.get('notify_open', True) else '❌'} · chiusure "
                     f"{'✅' if s.get('notify_close', True) else '❌'} · riepilogo "
                     + (f"alle {s.get('notify_summary_time', '22:00')} ✅" if s.get("notify_summary", True) else "❌"))
            await self.edit(message_id, f"🔔 Fatto. Notifiche: {state}")
            return
        if action == "order":
            o = (job.get("data") or {}).get("order") or {}
            if o.get("login") != eng.buddy.orders.login():
                await self.edit(message_id, "⚠️ Nel frattempo è cambiato il conto: ridimmelo.")
                return
            o = eng.buddy.orders.add(o)
            what = eng.buddy.orders.text(o)
            eng.ui.on_log(f"Da {self._from()}: ordine «{what}»", "info")
            await self.edit(message_id, f"✅ Ricevuto capo: {html.escape(what)}.\n<i>Per toglierlo scrivimi «cancella l'ordine».</i>")
            return
        if action == "setup":
            d = job.get("data") or {}
            await self.edit(message_id, eng.setups.use(d.get("id") or 0, d.get("who") or "mo"))
            return
        if action == "rule":
            await self.edit(message_id, eng.rules.confirm(job.get("data") or {}))
            return
        if action in ("pause", "resume"):
            eng.settings.update({"paused": action == "pause"})
            eng.ui.on_log(f"Da {self._from()}: " + ("copia in pausa" if action == "pause" else "copia ripresa"), "warn")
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
        eng.ui.on_log(f"Da {self._from()}: {name}", "trade")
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
