"""Motore: collega Telegram, il lettore dei messaggi, le impostazioni e MetaTrader 5."""
from __future__ import annotations

import asyncio
import collections
import datetime as dt
import html
import json
import logging
import re
import threading
import time
from pathlib import Path

from . import radar as radar_mod
from . import risk as risk_mod
from .bridge import Bridge, BridgeError, find_common_files_dir
from .channels import HUSTLE, is_hustle, ratio, who
from .claude_reader import RECENT, RECENT_HOURS, outcome
from .config import DATA_DIR
from .parser import (LEVELS_WAIT, complete_signal, describe, entry_window, find_duplicate, fingerprint, first_tp,
                     parse_message)
from .settings import SettingsStore, for_channel, picked_tps, split_words

log = logging.getLogger("engine")


# nessun limite di scostamento all'esecuzione: l'ordine non viene mai rifiutato per lo slippage
# (se succede, arriva solo un avviso in Attività)
NO_SLIPPAGE_LIMIT = 100000
# segnale arrivato con più di 15 minuti di ritardo (Mac in stop, connessione caduta): il prezzo è già andato,
# non si apre più. Messaggio vecchio modificato dal canale dopo 30 minuti: non si esegue come nuovo
ALL_OUT = re.compile(r"\b(?:all|every)\s+(?:of\s+)?(?:(?:my|the|our|your|open|running|remaining)\s+)*(?:trades?|positions?|entries)\b|\beverything\b"
                     r"|\bclos(?:e|ed|ing)\s+(?:it\s+)?all\b", re.I)
LATE_SIGNAL = 15 * 60
CLAUDE_OLD = 10 * 60        # messaggi recuperati in ritardo (Mac in stop): li legge subito il programma
FIX_TIME = 30 * 60              # un segnale rimandato con un numero corretto vale come correzione entro questo tempo
OLD_EDIT = 30 * 60


def _msg_age(m) -> float | None:
    """Secondi passati da quando il canale ha mandato il messaggio (None se non si sa)."""
    d = getattr(m, "date", None)
    if d is None:
        return None
    try:
        return max(0.0, time.time() - d.timestamp())
    except (AttributeError, OverflowError, OSError, ValueError):
        return None

class SignalDB:
    """Ricorda da quale messaggio Telegram nasce ogni operazione."""

    def __init__(self, path: Path):
        self.path = path
        self.data = {"next_key": 1, "signals": {}}
        if path.exists():
            try:
                self.data = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(self.data, dict) or "signals" not in self.data:
                    raise ValueError("formato sconosciuto")
            except (OSError, ValueError):
                # file rovinato: lo metto da parte e riparto con numeri nuovi (con «1» i messaggi del canale
                # finirebbero sulle posizioni ancora aperte dei segnali vecchi, che hanno lo stesso numero TG#)
                try:
                    path.replace(path.with_name(path.stem + ".rovinato.json"))
                except OSError:
                    pass
                self.data = {"next_key": int(time.time()) % 10_000_000, "signals": {}}

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=1, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)

    def new(self, channel, chat_id, msg_id, text, parsed) -> int:
        key = self.data["next_key"]
        self.data["next_key"] += 1
        self.data["signals"][str(key)] = {
            "channel": channel, "chat_id": chat_id, "msg_id": msg_id, "text": text[:1500],
            "time": dt.datetime.now().isoformat(timespec="seconds"), "tickets": [],
            "side": parsed.get("side"), "symbol": parsed.get("symbol"), "sl": parsed.get("sl"), "tps": parsed.get("tps"),
            "entry": parsed.get("entry"), "entry2": parsed.get("entry2"),
        }
        # tengo solo gli ultimi 500 segnali
        if len(self.data["signals"]) > 500:
            for k in sorted(self.data["signals"], key=int)[:-500]:
                del self.data["signals"][k]
        self.save()
        return key

    def add_ticket(self, key, ticket):
        s = self.data["signals"].get(str(key))
        if s is not None and ticket and ticket not in s["tickets"]:
            s["tickets"].append(ticket)
            self.save()

    def by_message(self, chat_id, msg_id):
        for k, s in self.data["signals"].items():
            if s["chat_id"] == chat_id and s["msg_id"] == msg_id:
                return int(k), s
        return None, None

    def key_for(self, ticket, comment="") -> int | None:
        m = re.search(r"TG#(\d+)", comment or "")
        if m:
            return int(m.group(1))
        for k, s in self.data["signals"].items():
            if ticket in s["tickets"]:
                return int(k)
        return None

    def get(self, key):
        return self.data["signals"].get(str(key))


class Engine:
    """Gira in un thread separato con il proprio event loop. `ui` ha on_log(text, level) e on_status(dict)."""

    def __init__(self, ui):
        self.ui = ui
        self.settings = SettingsStore(DATA_DIR / "settings.json")
        from .notifier import Notifier
        self.notifier = Notifier(self)
        from .assistant import Assistant
        self.assistant = Assistant(self)    # il bot risponde quando gli scrivi
        from .mt5_app import Keeper
        self.keeper = Keeper(self)          # apre MetaTrader all'avvio e lo riapre se si chiude o si blocca
        from .streak import Watcher
        self.streak = Watcher(self)         # avviso con il motivo dopo 3 Stop Loss di fila sullo stesso canale
        self._turns: dict = {}              # turno di ogni canale: i suoi messaggi si eseguono nell'ordine di arrivo
        from .claude_reader import ClaudeReader
        self.claude = ClaudeReader(self.ui.on_log, self._claude_problem)   # legge i messaggi con l'abbonamento Claude
        from .diary import Diary
        self.diary = Diary(DATA_DIR / "diario_claude.json")      # temporaneo: messaggi, voti e regole per Claude
        from .risk import RiskBrain
        self.risk = RiskBrain(self)                              # sperimentale: Claude gestisce il rischio
        from .rules import Rules
        self._low: dict = {}                    # segnali di achustle saltati per il rapporto: (canale, messaggio) → quando
        self.rules = Rules(self)                                 # le regole del capo scritte a parole
        self.claude.rules = lambda: self.diary.rules_text() + (
            risk_mod.RULES if risk_mod.mode(self.settings.get()) != "off" else "") + self.rules.prompt()
        from .buddy import Buddy
        self.buddy = Buddy(self)                                  # Claude sul bot: racconta, risponde, tiene gli ordini del capo
        self._btask = None
        from .iphone import Phone
        self.iphone = Phone(self)                                 # l'app per iPhone (spenta finché non la accendi)
        from .replay import Replay
        self.radar = radar_mod.Radar(self)                      # nel Diario: com'è andato sul grafico ogni segnale
        self.replay = Replay(self)                                # «Rivedi i messaggi di prima»: solo una prova
        self._claude_lab = None             # un Claude a parte per le prove: non sporca la conversazione vera
        self.db = SignalDB(DATA_DIR / "signals.json")
        self.bridge: Bridge | None = None
        self.tg = None
        self.tg_creds = None
        self.tg_authorized = False
        self.channels: dict[int, str] = {}
        self.recent_ids: dict[int, collections.deque] = {}
        self.loop: asyncio.AbstractEventLoop | None = None
        self.lock: asyncio.Lock | None = None
        self.state: dict | None = None
        self.day = None
        self._login = None                  # conto collegato (solo per accorgersi quando cambia)
        self._prev_positions: dict[int, dict] = {}
        self._last_modify: dict[int, float] = {}
        self._gates: dict[int, dict] = {}   # segnali che aspettano il prezzo: un «chiudete», una modifica o la pausa li ferma
        self._closed_here: dict[int, float] = {}   # posizioni chiuse dal programma (non è un TP preso)
        self._be_again: dict[int, dict] = {}       # pareggi automatici rifiutati da MetaTrader: si riprovano
        self._settle = 0.0                  # MetaTrader appena rientrato nel conto: le posizioni non si guardano ancora
        self._tasks: set = set()            # compiti in sottofondo (Python li perde se nessuno li tiene)
        self._ntask = None
        self.past: dict[int, list] = {}     # ultimi messaggi del canale prima dell'avvio: solo contesto per Claude
        self._seen: dict = {}   # impronte dei messaggi recenti (protezione dai doppi)
        self.journal: collections.deque = collections.deque(maxlen=80)   # ultimi messaggi e cosa ne è stato
        # segnali arrivati senza Stop Loss («GOLD BUY NOW»): aspettano SL e TP nel messaggio dopo del canale
        self.waiting: dict = {}
        # cosa è stato fatto di ogni messaggio (canale, id) → tipo: se il canale lo modifica dopo, un'istruzione già
        # eseguita («chiudete metà») non si ripete
        self.done_msgs: collections.OrderedDict = collections.OrderedDict()
        self._phone = None
        self._handlers_added = False

    # ================================================================ avvio
    def start(self):
        ready = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(ready,), daemon=True)
        self._thread.start()
        ready.wait(5)

    def _run(self, ready):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        self.lock = asyncio.Lock()
        ready.set()
        try:
            self.loop.run_until_complete(self._main())
        except Exception as e:
            log.exception("motore fermo")
            self.ui.on_log(f"Errore grave del motore: {e}", "error")

    def call(self, coro, timeout=60):
        """Esegue una coroutine nel thread del motore e aspetta il risultato (per l'interfaccia)."""
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout)

    async def _main(self):
        self.setup_bridge()
        if self.settings.real_locked:
            self.ui.on_log("I pulsanti Demo / Reale non ci sono più. Avevi scelto Demo, quindi per sicurezza ho spento "
                           "«Consenti conto reale»: sul reale non apro niente finché non lo riaccendi (Impostazioni → "
                           "Trading → Modalità).", "warn")
        if self.settings.merged_from:
            self.ui.on_log(f"Le impostazioni che avevi messo solo per «{self.settings.merged_from}» adesso sono quelle "
                           "generali (Impostazioni → Il mio piano → Altre impostazioni): il programma si comporta come prima.", "ok")
        if self.settings["iphone"]:
            await asyncio.to_thread(self.iphone.start)
        self._tasks = {asyncio.create_task(c) for c in (self._state_loop(), self._claude_loop(), self.assistant.run())}
        try:
            await self.start_telegram()
        except Exception as e:
            log.exception("avvio Telegram")
            self.ui.on_log(f"Telegram non si è collegato ({e}). Impostazioni → Telegram → Accedi di nuovo.", "error")
        await asyncio.Event().wait()

    # ================================================================ MT5
    def setup_bridge(self, path_override: str | None = None) -> Path | None:
        d = path_override or self.settings["mt5_dir"]
        path = Path(d).expanduser() if d else find_common_files_dir()
        if path is None or not path.exists():
            self.bridge = None
            self.ui.on_log("MetaTrader 5 non trovato. Installa/avvia MT5, poi Impostazioni → MetaTrader → Trova.", "warn")
            return None
        self.bridge = Bridge(path)
        self.ui.on_log("MetaTrader trovato.", "info")
        return path

    def _follow_bridge(self):
        """Ponte non attivo dove guardo: se un altro MetaTrader sul Mac ha il ponte acceso (per esempio quello del
        broker appena installato), passo a quello."""
        p = find_common_files_dir()
        if p is None:
            return
        if self.bridge is None or Path(p) / "TGBridge" != self.bridge.dir:
            new = Bridge(p)
            if new.is_connected():
                self.bridge = new
                self.keeper.ever_connected = False       # ricorda questo MetaTrader: se si chiude riapre questo
                self.ui.on_log(f"MetaTrader: trovato il ponte attivo in un'altra installazione ({p})", "ok")

    def mt5_connected(self) -> bool:
        return bool(self.bridge and self.bridge.is_connected())

    async def _telegram_watchdog(self):
        """Se la connessione a Telegram cade, la ripristina e scrive il motivo nell'attività."""
        if self.tg is None or not self.tg_authorized or self.tg.is_connected():
            return
        reason = getattr(self.tg, "_updates_error", None)
        self.ui.on_log("Telegram si è scollegato" + (f" ({type(reason).__name__}: {reason})" if reason else "") +
                       ". Provo a ricollegarmi…", "warn")
        if reason and ("Duplicated" in type(reason).__name__ or "database is locked" in str(reason)):
            self.ui.on_log("Motivo: lo stesso accesso a Telegram è usato da due programmi insieme. "
                           "Tieni aperta solo questa app (chiudi altre copie e la vecchia versione).", "error")
        try:
            await self.tg.connect()
            self.tg_authorized = await self.tg.is_user_authorized()
        except Exception as e:
            self.ui.on_log(f"Ricollegamento a Telegram non riuscito: {e}", "error")
            return
        if self.tg_authorized:
            self.ui.on_log("Telegram ricollegato ✔", "ok")
        else:
            self.ui.on_log("Telegram ha annullato l'accesso: rifai «Accedi a Telegram» (Impostazioni → Telegram).", "error")

    async def _claude_loop(self):
        """Tiene Claude acceso e pronto (lo avvia all'apertura e lo riavvia se si chiude); se lo spegni lo chiude."""
        while True:
            try:
                c = self.claude
                if c.mode(self.settings.get()) == "off":
                    c._drop()
                elif c.stale():
                    await asyncio.to_thread(c.warm)
            except Exception:       # noqa: BLE001
                log.exception("Claude")
            await asyncio.sleep(5)

    async def _state_loop(self):
        tick = 0
        while True:
            tick += 1
            if tick % 10 == 0:
                try:
                    await self._telegram_watchdog()
                except Exception:
                    log.exception("controllo Telegram")
            if tick % 10 == 5 and not self.mt5_connected() and not self.settings["mt5_dir"]:
                try:
                    self._follow_bridge()
                except Exception:
                    log.exception("ricerca del ponte")
            try:
                self.state = self.bridge.read_state() if self.bridge else None
                if self.mt5_connected():
                    self._account_changed()
                    self._track_day()
                    if (self.state or {}).get("ea_version", 210) < 210 and not getattr(self, "_old_ea_told", False):
                        self._old_ea_told = True          # una volta sola: il ponte funziona, mancano solo le novità
                        self.ui.on_log("Il ponte in MetaTrader è di una versione precedente: funziona, ma per vedere "
                                       "su Telegram il nome del conto, la leva e gli screenshot di MetaTrader "
                                       "reinstallalo (Impostazioni → MetaTrader → «Installa il ponte», poi «Compila» "
                                       "in MetaEditor).", "info")
                    if time.monotonic() >= self._settle:
                        await self._auto_manage()
                        # notifiche in sottofondo: se Telegram è lento il pareggio automatico non deve aspettare
                        if self._ntask is None or self._ntask.done():
                            self._ntask = asyncio.create_task(self._notify_tick())
                        if self._btask is None or self._btask.done():
                            self._btask = asyncio.create_task(self._buddy_tick())
                        self.risk.tick()
                self.ui.on_status(self.status_snapshot())
            except Exception:
                log.exception("errore ciclo stato")
            try:
                await self.keeper.tick(self.mt5_connected())
            except Exception:
                log.exception("controllo di MetaTrader")
            await asyncio.sleep(1)

    async def _notify_tick(self):
        try:
            await self.notifier.tick()       # chiusure e riepilogo serale
        except Exception:
            log.exception("notifiche")

    async def _buddy_tick(self):
        try:
            await self.buddy.tick()          # ordini del capo («se arrivo a +50 chiudi tutto»)
        except Exception:
            log.exception("assistente")
        try:
            await self.rules.tick()          # regole che partono da sole («il venerdì alle 21:30 chiudi tutto»)
        except Exception:
            log.exception("regole")

    def _tell(self, how: str, *a, **k):
        """Racconta una cosa al capo: se l'assistente ha un problema la copia non se ne accorge."""
        try:
            getattr(self.buddy, how)(*a, **k)
        except Exception:       # noqa: BLE001
            log.exception("assistente")

    def _account_changed(self) -> bool:
        """In MetaTrader è stato collegato un altro conto: le operazioni di quello di prima non si sono «chiuse»."""
        login = str(((self.state or {}).get("account") or {}).get("login") or "")
        if login in ("", "0"):
            # MetaTrader riavviato, non ancora entrato nel conto: le posizioni non si vedono, ma non si sono chiuse
            self._settle = time.monotonic() + 5
            return False
        old, self._login = self._login, login
        if old is None or old == login:
            return False
        self._prev_positions = {}
        self.notifier._prev = None
        return True

    def _track_day(self):
        acc = (self.state or {}).get("account")
        if not acc:
            return
        p = DATA_DIR / "day.json"
        today = dt.date.today().isoformat()
        day = {}
        if p.exists():
            try:
                day = json.loads(p.read_text())
            except ValueError:
                day = {}
        login = str(acc.get("login") or "")
        if login in ("", "0"):
            return                                        # MetaTrader sta ancora entrando nel conto
        if day.get("date") != today:
            day = {"date": today, "start_equity": acc["equity"], "login": login, "all": {login: acc["equity"]}}
            p.write_text(json.dumps(day))
        elif day.get("login") != login:                   # ogni conto ha il suo inizio di giornata
            every = day.get("all") or {}
            if "login" not in day:                        # file di una versione precedente: era questo conto
                every[login] = day["start_equity"]
            every.setdefault(login, acc["equity"])
            day.update(login=login, all=every, start_equity=every[login])
            p.write_text(json.dumps(day))
        self.day = day

    def my_positions(self):
        m = int(self.settings["magic"])
        return [p for p in (self.state or {}).get("positions", []) if p["magic"] == m]

    def my_orders(self):
        m = int(self.settings["magic"])
        return [o for o in (self.state or {}).get("orders", []) if o["magic"] == m]

    def status_snapshot(self) -> dict:
        s = self.settings.get()
        acc = (self.state or {}).get("account")
        today_pl = None
        if acc and self.day:
            today_pl = acc["equity"] - self.day["start_equity"]
        return {
            "telegram": bool(self.tg and self.tg.is_connected() and self.tg_authorized and self.channels),
            "telegram_authorized": self.tg_authorized,
            "channels": list(self.channels.values()),
            "mt5": self.mt5_connected(),
            "mt5_found": self.bridge is not None,
            "claude": self.claude.status(s),
            "dry_run": s["dry_run"], "paused": s["paused"], "allow_real": s["allow_real"],
            "account": acc, "today_pl": today_pl,
            "positions": self.my_positions(), "orders": self.my_orders(),
        }

    # ================================================================ Telegram
    async def start_telegram(self):
        from telethon import TelegramClient, events

        s = self.settings.get()
        api_id, api_hash = str(s["tg_api_id"]).strip(), str(s["tg_api_hash"]).strip()
        if not api_id or not api_hash:
            self.ui.on_log("Telegram non configurato: Impostazioni → Telegram.", "warn")
            return False
        creds = (api_id, api_hash)
        if self.tg is None or self.tg_creds != creds:
            if self.tg is not None:
                await self.tg.disconnect()
            try:
                self.tg = TelegramClient(str(DATA_DIR / "telegram"), int(api_id), api_hash)
            except ValueError:
                self.ui.on_log("api_id di Telegram non valido (deve essere un numero).", "error")
                return False
            self.tg_creds = creds
            self._handlers_added = False
        if not self.tg.is_connected():
            try:
                await self.tg.connect()
            except Exception as e:
                self.ui.on_log(f"Connessione a Telegram non riuscita: {e}", "error")
                return False
        self.tg_authorized = await self.tg.is_user_authorized()
        if not self.tg_authorized:
            self.ui.on_log("Telegram: accesso non ancora fatto. Impostazioni → Telegram → Accedi.", "warn")
            return False
        await self._load_channels()
        if not self._handlers_added:
            self.tg.add_event_handler(self._on_new, events.NewMessage())
            self.tg.add_event_handler(self._on_edit, events.MessageEdited())
            self._handlers_added = True
        return True

    async def _load_channels(self):
        self.channels = {}
        for c in self.settings["tg_channels"]:
            self.channels[int(c["id"])] = c["name"]
            self.recent_ids.setdefault(int(c["id"]), collections.deque(maxlen=50))
        if not self.channels:
            self.ui.on_log("Nessun canale scelto: Impostazioni → Telegram → seleziona i canali.", "warn")
        for name in self.channels.values():
            self.ui.on_log(f"In ascolto sul canale: {name}", "ok")
        self._past_task = asyncio.ensure_future(self._load_past())

    async def _load_past(self):
        """Gli ultimi messaggi già scritti nel canale: Claude parte sapendo di cosa si sta parlando. Non si eseguono."""
        for cid in list(self.channels):
            try:
                got = []
                async for m in self.tg.iter_messages(cid, limit=40):
                    text, d = (getattr(m, "message", None) or "").strip(), getattr(m, "date", None)
                    if text and d is not None:
                        got.append({"id": m.id, "t": d.timestamp(), "text": text[:600]})
                self.past[cid] = got[::-1]
            except Exception as e:      # noqa: BLE001 - è solo contesto: senza si copia lo stesso
                log.warning("messaggi precedenti non letti: %s", e)

    async def tg_send_code(self, phone: str):
        await self.start_telegram()
        self._phone = phone.strip().replace(" ", "")
        await self.tg.send_code_request(self._phone)

    async def tg_sign_in(self, code: str) -> str:
        from telethon.errors import SessionPasswordNeededError
        try:
            await self.tg.sign_in(self._phone, code.strip())
        except SessionPasswordNeededError:
            return "password"
        return await self._after_login()

    async def tg_password(self, pw: str) -> str:
        await self.tg.sign_in(password=pw)
        return await self._after_login()

    async def _after_login(self) -> str:
        me = await self.tg.get_me()
        await self.start_telegram()
        return f"{me.first_name or ''} {('@' + me.username) if me.username else ''}".strip()

    async def tg_me(self) -> str | None:
        if not (self.tg and self.tg_authorized):
            return None
        me = await self.tg.get_me()
        return f"{me.first_name or ''} {('@' + me.username) if me.username else ''}".strip()

    async def tg_list_chats(self) -> list[dict]:
        out = []
        async for d in self.tg.iter_dialogs():
            if d.is_channel or d.is_group:
                out.append({"id": d.id, "name": d.name or str(d.id)})
        return out

    async def tg_close(self):
        """Scollega Telegram (alla chiusura del programma): va fatto nel ciclo del motore, non dalla finestra."""
        if self.tg is not None:
            await self.tg.disconnect()

    async def tg_logout(self):
        if self.tg:
            await self.tg.log_out()
        self.tg_authorized = False
        self.channels = {}

    async def reload_channels(self):
        if self.tg_authorized:
            await self._load_channels()

    # ================================================================ messaggi
    async def _on_new(self, event):
        if event.chat_id in self.channels:
            await self._handle(event.message, event.chat_id, edited=False)

    async def _on_edit(self, event):
        if event.chat_id in self.channels and self.settings["follow_edits"]:
            await self._handle(event.message, event.chat_id, edited=True)

    def broker_symbols(self):
        return self.bridge.read_symbols() if self.bridge else []

    async def _handle(self, m, cid, edited: bool):
        text = (m.message or "").strip()
        if not text:
            return
        if not edited:
            ids = self.recent_ids.setdefault(cid, collections.deque(maxlen=50))
            if m.id in ids:
                return
            ids.append(m.id)
        # turno del canale: i messaggi dello STESSO canale si eseguono uno alla volta
        # (restano nell'ordine giusto); gli altri canali non aspettano niente
        prev = self._turns.get(cid)
        me = (asyncio.Event(), asyncio.Event())          # (è il suo turno di esecuzione, ha finito)
        self._turns[cid] = me
        try:
            if prev is not None:
                await prev[0].wait()
            s = self.settings_for(cid)
            r = parse_message(text, s, self.broker_symbols())
            first, note = r, ""
            age = _msg_age(m)
            if self.claude.mode(s) != "off" and (age is None or age <= CLAUDE_OLD):
                # Claude deve vedere cosa ha fatto il messaggio prima; se quello sta aspettando il prezzo (ha lasciato
                # il turno agli altri) non si resta fermi
                until = time.monotonic() + 2
                while prev is not None and not prev[1].is_set() and self.lock.locked() and time.monotonic() < until:
                    await asyncio.sleep(0.03)
                ctx = self._claude_context(cid, m, edited)
                if time.time() >= self.claude.pause_until:          # Claude non collegato: niente attese inutili
                    ctx["price"] = await self._price_now()
                r, note = await asyncio.to_thread(self.claude.read, text, s, ctx, first)
            async with self.lock:
                me[0].set()
                await self._execute(m, cid, edited, text, s, first, r, note)
        finally:
            me[0].set()
            me[1].set()
            if self._turns.get(cid) is me:
                del self._turns[cid]

    async def _execute(self, m, cid, edited, text, s, first, r, note):
        """Esegue il messaggio già letto."""
        channel = self.channels.get(cid, str(cid))
        self.ui.on_log(f"[{channel}] {'messaggio MODIFICATO' if edited else 'nuovo messaggio'}:\n{text}", "msg")
        if note and self.claude.mode(s) == "on" and "ha letto il programma" not in note:
            self.ui.on_log(f"Claude: {describe(r)} ({note})", "ai")
        else:
            self.ui.on_log(f"Lettura: {describe(first)}", "ai")
            if note:
                self.ui.on_log(f"Claude: {note}", "warn" if "ha letto il programma" in note else "ai")
        before = self._diary_trades(cid)
        age = _msg_age(m)
        if age is not None:
            r["_t"] = time.time() - age            # quando il canale l'ha mandato
        skip = self._skip_reason(r, cid, m.id, age, edited)
        try:
            self.rules.moves.ended(r, cid)
        except Exception:       # noqa: BLE001
            log.exception("regole sul trade")
        if skip:
            results = [skip]
        else:
            reply = getattr(m, "reply_to_msg_id", None)
            todo, instead = [], False                  # regole del capo su questo messaggio (moves.py)
            if (age is None or age < LATE_SIGNAL) and not (r["kind"] in ("levels", "move_sl", "move_tp") and cid in self.waiting):
                try:
                    r, todo, instead = await self.rules.moves.before(r, text, cid, reply, s)
                except Exception:       # noqa: BLE001 - si segue Mo come sempre
                    log.exception("regole sul trade")
            try:
                results = [] if instead else await self.process(r, s, cid, channel, m.id, reply, text, edited)
                if todo:
                    if results:
                        await self.rules.moves.fresh()
                    results += await self.rules.moves.after(todo, cid, m.id, s)
                rest = [dict(r, kind="breakeven", also_breakeven=False)] if r.get("also_breakeven") else \
                    [dict(r, kind="move_sl", new_sl=r["also_new_sl"], also_new_sl=None)] if r.get("also_new_sl") is not None else []
                if instead and rest:                   # «close half and set breakeven»: la regola ha chiuso, il resto lo dice Mo
                    await self.rules.moves.fresh()
                    results += await self.process(rest[0], s, cid, channel, m.id, reply, text, edited)
            except Exception as e:
                log.exception("errore elaborazione")
                results = [f"errore: {e}"]
            self._forget_failed(r, cid, getattr(m, "reply_to_msg_id", None), results)
            if r["kind"] not in ("none", "ignore"):
                self.done_msgs[(cid, m.id)] = r["kind"]
                while len(self.done_msgs) > 2000:
                    self.done_msgs.popitem(last=False)
        for x in results:
            self.ui.on_log(f"  → {x}", "trade")
        self._tell("channel_did", r, text, results, describe(r), who(channel))
        # diario degli ultimi messaggi (solo lettura: serve all'assistente per rispondere ai «perché?»)
        self.journal.append({"t": time.time(), "channel": channel, "text": text[:600], "kind": r.get("kind"),
                             "reading": describe(r) + (f" · Claude: {note}" if note else ""),
                             "results": list(results), "edited": edited, "cid": cid, "msg_id": m.id})
        try:
            key = self.db.by_message(cid, m.id)[0] or (before[0][0] if before else None)
            self.diary.add(text=text, m=r.get("m"), kind=r.get("kind"), read=describe(r), why=note, did=[str(x)[:300] for x in results][:12],
                           trades=[x[1] for x in before], key=key, edited=edited, chan=who(channel), cid=cid, mid=m.id,
                           sig=radar_mod.levels(r) if r.get("kind") == "signal" else None)
        except Exception:       # noqa: BLE001 - il diario non deve mai fermare la copia
            log.exception("diario")

    # ---------------------------------------------------------------- Claude
    def _claude_problem(self, why: str):
        """Claude non legge più (accesso, limiti, non installato): lo dice nel registro e sul telefono, una volta."""
        self.ui.on_log(f"⚠ {why}. Intanto i messaggi li legge il programma.", "warn")
        if self.loop is not None and self.loop.is_running():
            asyncio.run_coroutine_threadsafe(self.notifier.send(
                f"⚠️ <b>Claude non sta leggendo i messaggi</b>\n{html.escape(why)}.\nIntanto li legge il programma."), self.loop)

    async def _price_now(self) -> float | None:
        """Il prezzo dell'oro adesso, per Claude: senza operazioni aperte non saprebbe se un segnale ha senso."""
        sym = self.resolve_symbol("XAUUSD") if self.bridge is not None and self.mt5_connected() else None
        if not sym:
            return None
        try:
            res = await self.bridge.send({"action": "QUOTE", "symbol": sym}, timeout=1.5)
            return float(res.get("price") or 0) or None if res.get("ok") == "1" else None
        except (BridgeError, ValueError):
            return None

    def _claude_context(self, cid, m, edited) -> dict:
        """Quello che serve a Claude per capire: operazioni aperte del canale, segnale che aspetta SL e TP, messaggio a
        cui risponde. Mai conto, nome, server, saldo o password."""
        ctx: dict = {"trades": [], "edited": edited, "risk": self.risk.context(self.settings_for(cid))}
        if is_hustle(self.channels.get(cid)):
            ctx["style"] = HUSTLE
        mine = max(self._channel_signals(cid), default=None)
        ctx["owner"] = risk_mod.choices(self.settings_for(cid), self.db.get(mine) if mine else None)
        for k, t in sorted(self._channel_signals(cid).items(), key=lambda x: -x[0])[:4]:
            px = next((p.get("price_current") for p in self.my_positions()
                       if self.db.key_for(p["ticket"], p.get("comment", "")) == k), None)
            each = [{"lots": p["volume"], "open": p["price_open"], "tp": p.get("tp"), "gain": p.get("profit", 0.0)}
                    for p in self.my_positions() if self.db.key_for(p["ticket"], p.get("comment", "")) == k]
            sig = self.db.get(k) or {}
            try:
                age = int((dt.datetime.now() - dt.datetime.fromisoformat(sig["time"])).total_seconds() / 60)
            except (KeyError, TypeError, ValueError):
                age = None
            took = sig.get("profit_taken")
            ctx["trades"].append(dict(t, price=px, each=each, age=age, tp_seen=int(sig.get("tp_seen") or 0),
                                      took=int((time.time() - took) / 60) if took else None))
        # gli ultimi messaggi del canale: senza, «take profits» è solo una frase
        now = time.time()
        seen = [j for j in list(self.journal) if j.get("cid") == cid]
        ids, told = {j.get("msg_id") for j in seen}, {e.get("text"): e for e in list(self.diary.entries)}
        old = []
        for p in self.past.get(cid) or []:              # di prima dell'avvio: cosa ne è stato lo dice il diario
            if p["id"] in ids or p["id"] >= m.id:
                continue
            e = told.get(p["text"]) or {}
            old.append({"t": p["t"], "text": p["text"], "kind": e.get("kind"),
                        "what": outcome(e["did"]) if e.get("did") else "nothing done"})
        old += [{"t": j["t"], "text": j["text"], "kind": j.get("kind"), "what": outcome(j.get("results"))} for j in seen]
        ctx["recent"] = [{"ago": int((now - x["t"]) / 60), "text": x["text"], "kind": x["kind"], "what": x["what"]}
                         for x in old if now - x["t"] < RECENT_HOURS * 3600][-RECENT:]
        ctx["gates"], ctx["over"] = [], []
        open_keys = set(self._channel_signals(cid))
        for k, sig in sorted(((int(k), v) for k, v in self.db.data["signals"].items()), reverse=True)[:12]:
            if sig.get("chat_id") != cid or k in open_keys:
                continue
            try:
                age = int((dt.datetime.now() - dt.datetime.fromisoformat(sig["time"])).total_seconds() / 60)
            except (KeyError, TypeError, ValueError):
                continue
            row = {"side": sig.get("side"), "entry": sig.get("entry"), "sl": sig.get("sl"), "tps": sig.get("tps") or [],
                   "age": age, "tp_seen": int(sig.get("tp_seen") or 0)}
            if k in self._gates:                        # letto, ma aspetta che il prezzo torni nella zona
                ctx["gates"].append(row)
            elif sig.get("tickets") and age < RECENT_HOURS * 60 and len(ctx["over"]) < 3:
                ctx["over"].append(row)
        w = self.waiting.get(cid)
        if w and time.time() - w["t"] <= LEVELS_WAIT:
            ctx["waiting"] = {"text": w["text"], "ago": int(time.time() - w["t"])}
        ctx["chat"] = [f"{'owner' if w == 'capo' else 'assistant'}: {self.buddy._scrub(t)[:200]}" for w, t in list(self.buddy.turns)[-6:]]
        rid = getattr(m, "reply_to_msg_id", None)
        if rid:
            _k, sig = self.db.by_message(cid, rid)
            ctx["reply"] = (sig or {}).get("text") or next(
                (j["text"] for j in reversed(self.journal) if j.get("cid") == cid and j.get("msg_id") == rid), None)
        return ctx

    def _diary_trades(self, cid) -> list[tuple]:
        """Per il diario: le operazioni aperte in quel momento, dalla più recente (segnale, descrizione)."""
        out = []
        for k, t in sorted(self._channel_signals(cid).items(), key=lambda x: -x[0])[:4]:
            ps = [p for p in self.my_positions() if self.db.key_for(p["ticket"], p.get("comment", "")) == k]
            if ps:
                out.append((k, f"{str(t['side']).upper()} " + ", ".join(f"{p['volume']:g} da {p['price_open']:g} "
                                                                       f"({p.get('profit', 0):+.2f})" for p in ps[:8])
                            + f", SL {t['sl'] or '—'}, prezzo {ps[0].get('price_current') or 0:g}"))
        return out

    async def diary_results(self, days: int = 3) -> dict:
        """Com'è finito ogni segnale: numero → «+12.40 (chiuso)» / «+3.10 finora, 1 posizione aperta»."""
        deals, _now = await self.assistant._deals(days)
        tot: dict = {}
        for d in self.assistant._ours(deals):
            k = self.db.key_for(d["pos"], d.get("comment", ""))
            if k is not None:
                tot[k] = tot.get(k, 0.0) + d["profit"]
        alive: dict = {}
        for p in self.my_positions():
            k = self.db.key_for(p["ticket"], p.get("comment", ""))
            alive.setdefault(k, []).append(p.get("profit", 0.0))
        out = {}
        for k in set(tot) | set(alive):
            n = len(alive.get(k, []))
            v = tot.get(k, 0.0) + sum(alive.get(k, []))
            out[str(k)] = f"{v:+.2f} " + (f"finora ({n} {'aperta' if n == 1 else 'aperte'})" if n else "(chiuso)")
        return out

    def _channel_signals(self, cid) -> dict:
        """Segnali del canale con posizioni o ordini ancora aperti: numero del segnale → dati per l'AI."""
        out = {}
        items = [("pos", p) for p in self.my_positions()] + [("ord", o) for o in self.my_orders()]
        for kind, it in items:
            k = self.db.key_for(it["ticket"], it.get("comment", ""))
            sig = self.db.get(k) if k else None
            if not sig or sig.get("chat_id") != cid:
                continue
            t = out.get(k)
            if t is None:
                try:
                    opened = dt.datetime.fromisoformat(sig["time"]).strftime("%d/%m %H:%M")
                except (KeyError, TypeError, ValueError):
                    opened = "?"
                t = out[k] = {"id": k, "symbol": sig.get("symbol") or it["symbol"], "side": sig.get("side"),
                              "entry": sig.get("entry"), "sl": None, "tps": list(sig.get("tps") or []),
                              "opened": opened, "positions": 0, "pending": 0, "text": sig.get("text", "")}
            t["positions" if kind == "pos" else "pending"] += 1
            if t["sl"] is None and it.get("sl"):
                t["sl"] = it["sl"]                     # SL di adesso (il canale può averlo già spostato)
            if t["entry"] is None:
                t["entry"] = it.get("price_open") or it.get("price")
        return out

    def _skip_reason(self, r, cid, msg_id, age, edited) -> str | None:
        """Messaggi da non eseguire: segnali arrivati molto in ritardo, istruzioni già eseguite che il canale ha
        solo corretto, messaggi vecchi modificati dopo tanto tempo."""
        kind = r["kind"]
        if kind in ("none", "ignore"):
            return None
        if not edited:
            if age is not None and age > LATE_SIGNAL and kind in ("signal", "add_entry"):
                return (f"segnale arrivato con {age / 60:.0f} minuti di ritardo (Mac in stop o connessione caduta?): "
                        "il prezzo nel frattempo è cambiato, non lo apro")
            return None
        if kind != "signal" and self.done_msgs.get((cid, msg_id)) == kind:
            return "messaggio modificato dal canale: l'istruzione era già stata eseguita, non la ripeto"
        if age is not None and age > OLD_EDIT and not (kind == "signal" and self.db.by_message(cid, msg_id)[0]):
            return (f"messaggio di {age / 60:.0f} minuti fa modificato dal canale: non lo eseguo come se fosse "
                    "nuovo")
        return None

    async def _open_planned(self, r, s, key) -> list[str]:
        """Apre un segnale nuovo; con «Claude gestisce il rischio» prima si decidono TP, lotti e pareggio."""
        s, mine, stop = self.buddy.orders.on_signal(r, s)                 # «il prossimo con metà lotto», «solo buy fino a…»
        if stop:
            return [f"NON eseguito: {stop}"]
        try:
            s, more, stop = await self.rules.on_signal(r, s, key, bool(mine))      # le regole del capo («high risk → metà lotto»)
        except Exception:       # noqa: BLE001 - nel dubbio non si apre: una regola potrebbe dire di no
            log.exception("regole")
            stop, more = "non sono riuscito a controllare le tue regole", []
        if stop:
            return mine + [f"NON eseguito: {stop}"]
        mine += more
        s, told, stop = await self.risk.apply(r, s, key)
        stop = stop or await self._ratio_stop(r, s, (self.db.get(key) or {}).get("channel"))      # con i TP scelti alla fine
        if stop:
            return mine + [f"NON eseguito: {stop}"]
        return mine + told + await self.open_signal(r, s, key) + await self._place_scale_ins(key, s)

    async def process(self, r, s, cid, channel, msg_id, reply_id, text, edited) -> list[str]:
        kind = r["kind"]
        if kind == "signal":
            key, existing = self.db.by_message(cid, msg_id)
            if existing and edited and key in self._gates and (low := await self._ratio_stop(r, s, channel)):
                self._gates[key].update(stop=low, r=None)
                return [f"il canale ha corretto il segnale che aspettava il prezzo: non lo apro più, {low}"]
            if existing and edited and key in self._gates:
                self._gates[key].update(stop="il canale ha corretto il segnale", r=r)
                existing.update({k: r.get(k) for k in ("side", "symbol", "sl", "tps", "entry", "entry2")})
                self.db.save()
                return ["il segnale sta aspettando il prezzo: uso i valori corretti dal canale"]
            if existing and edited:
                return await self._update_from_edit(r, existing)
            if existing:
                return ["segnale già eseguito"]
            if not r["symbol"]:
                return ["simbolo non riconosciuto: aggiungilo in Impostazioni → Simboli → Nomi alternativi"]
            same = None if edited else self._same_open(r, cid)
            if same and s["ignore_duplicates"] and r.get("rep") == "mistake":
                return [f"doppio ignorato: è lo stesso segnale del trade #{same} ancora aperto, sembra mandato per errore"]
            if r.get("rep") == "fix" and not edited:
                old = self._to_fix(r, cid)
                if old:
                    self._seen[fingerprint(r)] = time.time()
                    return [f"il canale ha corretto il segnale #{old}: aggiorno quello, non ne apro un altro"] \
                        + await self._update_from_edit(r, self.db.get(old))
            dup = self._duplicate(fingerprint(r), s, edited, r.get("rep"))
            if dup:
                return [dup]
            self.waiting.pop(cid, None)              # un segnale nuovo prende il posto di quello in attesa
            if r["sl"] is None and not r.get("sl_pips") and s["no_sl_mode"] == "ignore" and not s["reverse"]:
                # «GOLD BUY NOW»: molti canali mandano SL e TP subito dopo, in un altro messaggio
                self.waiting[cid] = {"t": time.time(), "r": dict(r), "msg_id": msg_id, "text": text}
                return [f"segnale senza Stop Loss: aspetto {LEVELS_WAIT // 60} minuti che il canale mandi SL e TP "
                        "nel messaggio dopo (se non arrivano non apro niente)"]
            low = await self._ratio_stop(r, s, channel)
            if low:
                again, self._low[(cid, msg_id)] = (cid, msg_id) in self._low, time.time()
                if not r.get("tps") and not r.get("tp_pips") and not edited:      # il TP può arrivare nel messaggio dopo
                    self.waiting[cid] = {"t": time.time(), "r": dict(r), "msg_id": msg_id, "text": text, "tp": True}
                    return [f"segnale senza Take Profit: per il rapporto aspetto {LEVELS_WAIT // 60} minuti che il canale lo mandi"]
                return [f"messaggio modificato, ancora no: {low}" if again else f"NON eseguito: {low}"]
            if edited and time.time() - self._low.get((cid, msg_id), time.time()) > LEVELS_WAIT:
                return ["segnale corretto dal canale troppo tardi: non lo apro"]
            key = self.db.new(channel, cid, msg_id, text, r)
            # da qui «CLOSE ALL», «SET BREAKEVEN»… parlano del segnale nuovo: non sono il doppione di quelli di prima
            self._seen = {k: t for k, t in self._seen.items() if k[0] == "signal" or k[1] != cid}
            return await self._open_planned(r, s, key)
        if kind in ("none", "ignore"):
            return []
        if not (kind in ("levels", "move_sl", "move_tp") and cid in self.waiting):        # quelli completano un segnale, non lo cambiano
            try:
                r, stop = await self.rules.on_order(r, text, channel, cid)
            except Exception:       # noqa: BLE001 - qui si segue Mo: sono messaggi che proteggono i trade aperti
                log.exception("regole")
                stop = None
            if stop:
                return [f"NON eseguito: {stop}"]
        w = self.waiting.get(cid)
        if w and w.get("tp") and kind in ("levels", "move_tp") and time.time() - w["t"] <= LEVELS_WAIT and reply_id in (None, w["msg_id"]):
            # achustle: aveva già lo SL, mancava solo il TP
            self.waiting.pop(cid, None)
            r2 = dict(w["r"], tps=list(r.get("tps") or []) or [r["new_tp"]] if r.get("tps") or r.get("new_tp") else [],
                      tp_pips=r.get("tp_pips"), sl=r["sl"] if r.get("sl") is not None else w["r"].get("sl"))
            low = await self._ratio_stop(r2, s, channel)
            if low:
                return [f"NON eseguito: {low}"]
            key = self.db.new(channel, cid, w["msg_id"], w["text"] + "\n" + text, r2)
            return ["segnale completato con il TP del messaggio dopo"] + await self._open_planned(r2, s, key)
        if w and not w.get("tp") and kind in ("levels", "move_sl"):
            age = time.time() - w["t"]
            if age <= LEVELS_WAIT and reply_id in (None, w["msg_id"]):
                self.waiting.pop(cid, None)
                r2, why = complete_signal(w["r"], r)
                if why:
                    return [f"livelli per il segnale senza SL non validi ({why}): non apro niente"]
                low = await self._ratio_stop(r2, s, channel)
                if low:
                    return [f"NON eseguito: {low}"]
                key = self.db.new(channel, cid, w["msg_id"], w["text"] + "\n" + text, r2)
                return ["segnale completato con SL e TP del messaggio dopo"] + await self._open_planned(
                    dict(r2, plan=r.get("plan"), own=w["r"]["own"] + r["own"] if isinstance(w["r"].get("own"), list)
                         and isinstance(r.get("own"), list) else None), s, key)
            if kind == "levels" and age <= 1800:
                return ["livelli arrivati troppo tardi per il segnale senza SL: non apro e non tocco altre operazioni"]
        if kind == "levels":
            # livelli senza segnale in attesa: nuovo SL (e nuovo TP, se è uno solo) del segnale aperto
            out = await self.process(dict(r, kind="move_sl", new_sl=r["sl"]), s, cid, channel, msg_id, reply_id,
                                     text, edited)
            if len(r.get("tps") or []) == 1:
                out += await self.process(dict(r, kind="move_tp", new_tp=r["tps"][0], tp_n=None), s, cid, channel,
                                          msg_id, reply_id, text, edited)
            return out
        # «prendete profitto» ripetuto: lo ferma _take con i minuti scelti nelle impostazioni
        again = kind == "partial" and not r.get("percent") and s["follow_partial"]
        dup = None if again else self._duplicate(fingerprint(r, cid, reply_id), s, edited, r.get("rep"))
        if dup:
            return [dup]
        if kind == "close" and ALL_OUT.search(text) and not re.search(r"\b(?:buys?|sells?|longs?|shorts?)\b", text, re.I):
            r = dict(r, _ai_keys=["all"])                # «I'm out of all trades»: tutti i segnali aperti del canale, non solo l'ultimo
        targets = self._targets(cid, reply_id, r.get("symbol"), s, before=r.get("_t"), keys=r.get("_ai_keys"))
        pos = [t for t in targets if t[0] == "pos"]
        ords = [t for t in targets if t[0] == "ord"]
        keys = [k for k in (self.db.key_for(it["ticket"], it.get("comment", "")) for _k, it in targets) if k]
        s = risk_mod.with_plan(s, self.db.get(max(keys)) if keys else None)      # trade gestito da Claude: vale il suo piano
        if r.get("take") and s.get("_pick"):
            s = dict(s, _take=r["take"])
        halted = []
        if kind in ("close", "cancel") and s["follow_close" if kind == "close" else "follow_cancel"]:
            for k, g in self._gates.items():             # segnali non ancora aperti, che aspettano il prezzo
                if g["cid"] == cid and not g["stop"] and reply_id in (None, g["msg_id"]):
                    g["stop"] = "il canale ha scritto di " + ("chiudere" if kind == "close" else "cancellare")
                    halted.append(f"segnale #{k}, che aspettava il prezzo: non lo apro più")
        if halted and not targets:
            return halted
        if kind == "close_worst":
            out = await self._close_top(pos, s, why="il canale scrive di chiudere le entrate peggiori",
                                         levels=int(s.get("take_levels", 1))) \
                if s.get("follow_close_worst") else ["«chiudete le entrate peggiori» del canale: spento nelle "
                                                     "impostazioni (Gestione del rischio), non chiudo niente"]
            if r.get("also_breakeven") and pos:
                if s["follow_breakeven"]:
                    await asyncio.sleep(1.2 if any(x.startswith("OK") for x in out) else 0)
                    self.state = self.bridge.read_state() if self.bridge else self.state
                    left = [p[1]["ticket"] for p in pos if self._find(p[1]["ticket"])[0] == "pos"]
                    out += await self.breakeven(left, channel=True)
                else:
                    out.append("'SL a pareggio' del canale disattivato nelle impostazioni")
            return out
        if kind == "cancel":
            if not s["follow_cancel"]:
                return ["'cancella' del canale disattivato nelle impostazioni"]
            return halted + (await self.cancel([o[1]["ticket"] for o in ords]) if ords else
                             ["nessun ordine pendente da cancellare"])
        if not targets:
            return ["nessuna operazione aperta a cui applicare il messaggio"]
        if kind == "breakeven":
            if not s["follow_breakeven"]:
                return ["'SL a pareggio' del canale disattivato nelle impostazioni"]
            off = int(round(r["be_offset_pips"] * 10)) if r.get("be_offset_pips") else None   # «SL a +20 pips»
            return await self.breakeven([p[1]["ticket"] for p in pos], offset_points=off, channel=True)
        if kind in ("move_sl", "move_tp"):
            what = "SL" if kind == "move_sl" else "TP"
            if not s["follow_move_sl" if kind == "move_sl" else "follow_move_tp"]:
                out = [f"'nuovo {what}' del canale disattivato nelle impostazioni"]
                keys = [k for k in (self.db.key_for(it["ticket"], it.get("comment", "")) for _k, it in pos) if k]
                if kind == "move_sl" and r.get("also_add") and s["follow_add_entry"] and keys:
                    out += await self._add_now(max(keys), s)          # l'entrata sì, con lo SL di adesso
                return out
            level = r["new_sl"] if kind == "move_sl" else r["new_tp"]
            if kind == "move_sl" and level is None and r.get("sl_tp_n"):
                # «Move SL to TP1»: il prezzo del TP1 del segnale a cui appartengono le posizioni
                out, groups = [], {}
                for k_, it in targets:
                    key = self.db.key_for(it["ticket"], it.get("comment", ""))
                    tps = ((self.db.get(key) or {}).get("tps") or []) if key is not None else []
                    n = r["sl_tp_n"]
                    if len(tps) >= n:
                        groups.setdefault(float(tps[n - 1]), []).append((k_, it))
                    else:
                        out.append(f"#{it['ticket']}: «SL al TP{n}» ignorato (il segnale non ha il TP{n})")
                for lv, its in groups.items():
                    out += await self.process(dict(r, new_sl=lv, sl_tp_n=None), s, cid, channel, msg_id, reply_id,
                                              text, edited)
                return out or ["«SL al TP» ignorato: nessun segnale con quel TP"]
            items, out = targets, []
            if kind == "move_tp":
                # una posizione per ogni TP: ogni posizione tiene il SUO TP (mai tutti uguali al primo)
                items, out = self._tp_targets(targets, r.get("tp_n"), level)
            tickets = []
            for _k, it in items:
                why = level_problem(kind, it, level)
                if why:
                    out.append(f"#{it['ticket']}: nuovo {what} {level:g} ignorato ({why})")
                else:
                    tickets.append(it["ticket"])
            if tickets:
                if kind == "move_tp":
                    self._remember_tp(tickets, level)
                out += await self.modify(tickets, **({"sl": level} if kind == "move_sl" else {"tp": level}))
                if kind == "move_sl" and r.get("also_add") and s["follow_add_entry"]:
                    # «Move SL to 4260 and place last entries at bottom of zone now»: con il nuovo SL
                    keys = [k for k in (self.db.key_for(it["ticket"], it.get("comment", "")) for _k, it in items) if k]
                    if keys:
                        out += await self._add_now(max(keys), s, sl=level)
            return out or [f"nuovo {what} {level:g}: nessuna posizione da cambiare"]
        if kind == "add_entry":
            return await self._add_entry(r, s, targets)
        if kind == "close":
            if not s["follow_close"]:
                return ["'chiudete' del canale disattivato nelle impostazioni"]
            out = halted + await self.close([p[1]["ticket"] for p in pos], 100)
            if ords:
                out += await self.cancel([o[1]["ticket"] for o in ords])
            return out
        if kind == "partial":
            # due ordini nello stesso messaggio: ognuno segue il SUO interruttore
            if not s["follow_partial"]:
                out = ["'prendete profitto' del canale spento nelle impostazioni: non chiudo niente"]
            else:
                out = await self._take(pos, s, r.get("percent"))      # percent: il canale dice quanto
            if r.get("also_breakeven") and not s["follow_breakeven"]:
                out.append("'SL a pareggio' del canale disattivato nelle impostazioni")
            if r.get("also_breakeven") and s["follow_breakeven"]:
                await asyncio.sleep(1.2 if any(x.startswith("OK") for x in out) else 0)
                self.state = self.bridge.read_state() if self.bridge else self.state
                out += await self.breakeven([p[1]["ticket"] for p in pos], channel=True)
            elif r.get("also_new_sl") is not None and s["follow_move_sl"]:
                # «Close half and move SL to 2350»: anche il nuovo SL sulla parte che resta
                await asyncio.sleep(1.2 if any(x.startswith("OK") for x in out) else 0)
                self.state = self.bridge.read_state() if self.bridge else self.state
                lv, ok = r["also_new_sl"], []
                for _k, it in pos:
                    _kind, cur = self._find(it["ticket"])
                    why = level_problem("move_sl", cur or it, lv)
                    if why:
                        out.append(f"#{it['ticket']}: nuovo SL {lv:g} ignorato ({why})")
                    elif cur:
                        ok.append(it["ticket"])
                if ok:
                    out += await self.modify(ok, sl=lv)
            return out
        if kind == "tp_hit":
            act = s["tp_hit_action"]
            out = []
            if act in ("partial", "partial_be"):
                out += await self.close([p[1]["ticket"] for p in pos], s["tp_hit_partial_percent"])
            if act in ("breakeven", "partial_be") and s["follow_breakeven"]:       # il pareggio si sceglie in un posto solo
                if out:
                    await asyncio.sleep(1.2)
                    self.state = self.bridge.read_state() if self.bridge else self.state
                out += await self.breakeven([p[1]["ticket"] for p in pos], channel=True)
            return out or ["'TP raggiunto': niente da fare con le tue impostazioni"]
        return []

    # ---------------------------------------------------------------- gestione del rischio (3.68)
    async def _place_scale_ins(self, key, s) -> list[str]:
        """«Entrate in più se il prezzo scende verso lo SL»: dopo l'entrata del segnale, ordini in attesa (LIMIT) tra
        l'entrata e il livello a «scale_in_sl_points» punti dallo SL, divisi in parti uguali. Ogni entrata in più ha
        gli stessi TP delle posizioni aperte del segnale (una posizione per TP, come la prima), lo stesso SL e il lotto
        in % della prima. Si cancellano da sole quando il prezzo arriva al TP1 o il segnale si chiude."""
        if not s.get("scale_in") or s["reverse"]:
            return []
        sig = self.db.get(key) or {}
        if not sig.get("tickets") or sig.get("scale_done"):
            return []
        mine = []
        for _i in range(8):                       # le posizioni appena aperte compaiono nello stato tra un attimo
            mine = [p for p in self.my_positions() if p["ticket"] in (sig.get("tickets") or [])]
            if len(mine) >= len(sig.get("tickets") or []) or self.bridge is None:
                break
            await asyncio.sleep(0.4)
            self.state = self.bridge.read_state()
        if not mine:
            return []
        sl = sig.get("sl")
        if sl is None:
            sl = mine[0].get("sl") or None
        if not sl:
            return ["entrate in più: il segnale non ha uno Stop Loss, non le metto"]
        side = mine[0]["side"]
        buy = side == "buy"
        sym = mine[0]["symbol"]
        pt = self._point(sym) or 0.01
        top = max(p["price_open"] for p in mine) if buy else min(p["price_open"] for p in mine)
        last = sl + (1 if buy else -1) * float(s.get("scale_in_sl_points") or 0) * pt
        if (buy and last >= top) or (not buy and last <= top):
            return [f"entrate in più: il livello a {s.get('scale_in_sl_points')} punti dallo SL è già oltre l'entrata, "
                    "non le metto"]
        n = max(1, min(5, int(s.get("scale_in_count") or 1)))
        levels = [round(top - (top - last) * i / n, 8) for i in range(1, n + 1)]
        tps = sorted({float(p["tp"]) for p in mine if p.get("tp")}, reverse=not buy)
        pct = max(10, min(200, int(s.get("scale_in_lot_pct") or 100))) / 100
        s2 = dict(s, order_type_mode="as_signal", pending_expiry_min=0, multi_tp_mode="split", tp_pick=[], max_tps=0,
                  lot_split="", _pick=None, _lots=None, fixed_lot=round(s["fixed_lot"] * pct, 4), risk_money=s["risk_money"] * pct,
                  risk_percent=s["risk_percent"] * pct)
        sig["scale_done"] = True
        sig["scale_own"] = [p["ticket"] for p in mine]
        self.db.save()
        out = [f"entrate in più (gestione del rischio): {n} ordini in attesa a "
               + ", ".join(f"{x:g}" for x in levels) + f", SL {sl:g}, lotto {round(pct * 100)}% della prima"]
        placed: list = []                         # ordini di questo giro
        for lv in levels:
            r2 = {"kind": "signal", "side": side, "symbol": sig.get("symbol") or sym, "order_type": "limit",
                  "entry": lv, "entry2": None, "sl": sl, "tps": tps, "percent": None, "new_sl": None,
                  "info": "entrata in più"}
            before = set(sig.get("tickets") or [])
            # gli ordini appena mandati non sono ancora nello stato di MetaTrader: li conto io nei limiti
            seen = {x["ticket"] for x in self.my_positions() + self.my_orders()}
            unseen = [t for t in placed if t not in seen]
            lim = dict(s2, max_open_trades=max(0, s2["max_open_trades"] - len(unseen)))
            out += await self.open_signal(r2, lim, key)
            sig = self.db.get(key) or sig
            new_t = [t for t in (sig.get("tickets") or []) if t not in before]
            placed += new_t
            sig["add_tickets"] = list(sig.get("add_tickets") or []) + new_t
            sig["scale_tickets"] = list(sig.get("scale_tickets") or []) + new_t
            sig["add_entries"] = dict(sig.get("add_entries") or {}, **{str(t): lv for t in new_t})
            self.db.save()
        return out

    async def _add_now(self, key, s, sl=None, legs=None) -> list[str]:
        """Il canale scrive che sta aggiungendo entrate («placed my last entries here»), senza prezzo, SL e TP: UNA
        posizione in più per segnale, subito, con lo SL del segnale (o quello nuovo del messaggio), il TP scelto (1 o 2)
        e un lotto più piccolo. Solo se il prezzo è più conveniente della prima entrata (verso lo SL) e almeno a
        10 pips dallo SL. Il programma non lo fa mai da solo. legs = (TP, lotto) di una regola del capo: una posizione per TP."""
        name = "entrata in più"
        if s["reverse"]:
            return [f"{name}: con i segnali al contrario non la metto"]
        sig = self.db.get(key) or {}
        if sig.get("zone_added") and not legs:
            return [f"{name}: per questo segnale c'è già, non ne aggiungo altre"]
        own = [t for t in (sig.get("tickets") or []) if t not in (sig.get("add_tickets") or [])]
        mine = [p for p in self.my_positions() if p["ticket"] in own]
        was = sig.get("even") if legs and not mine else None      # dopo il TP1 e il pareggio (moves.late)
        if not mine and not was:
            return [f"{name}: nessuna posizione aperta su questo segnale"]
        side, sym = (was or mine[0])["side"], (was or mine[0])["symbol"]
        sgn = 1 if side == "buy" else -1
        pt = self._point(sym) or 0.01
        sl = sl or next((p["sl"] for p in mine if p.get("sl")), None) or sig.get("sl")      # quello di adesso
        if not sl:
            return [f"{name}: il segnale non ha uno Stop Loss, non la metto"]
        q = await self._quote(sym) if self.bridge is not None else None
        info = ((self.state or {}).get("symbols") or {}).get(sym) or {}
        price = (q[1] if side == "buy" else q[0]) if q else \
            (info.get("ask" if side == "buy" else "bid") or (mine[0].get("price_current") if mine else None))
        if not price:
            return [f"{name}: prezzo attuale non disponibile, non la metto"]
        if sgn * (price - sl) < 100 * pt:
            return [f"{name}: prezzo {price:g} oltre o attaccato allo Stop Loss {sl:g}, non la metto"]
        best = min([p["price_open"] for p in mine] or [was["open"]], key=lambda x: sgn * x)
        base = sig.get("sl") or sl
        if sgn * (best - price) < max(abs(best - base) * 0.15, 10 * pt):
            return [f"{name}: a {price:g} non è più conveniente della prima ({best:g}), non la metto"]
        tps = sorted({float(x) for x in (sig.get("tps") or []) if isinstance(x, (int, float)) and x}, reverse=side == "sell")
        if not tps:
            return [f"{name}: il segnale non ha un TP, non la metto"]
        n = min(len(tps), max(1, int(s.get("zone_add_tp") or 1)))
        pct = max(10, min(100, int(s.get("zone_add_lot_pct") or 50)))
        big = max([p["volume"] for p in mine] or [was["lots"]])
        lot = max(0.01, int(big * pct + 1e-6) / 100)
        s2 = dict(s, order_type_mode="as_signal", pending_expiry_min=0, multi_tp_mode="split", tp_pick=[], max_tps=0,
                  lot_split="", lot_mode="fixed", fixed_lot=lot, sl_adjust_points=0, _pick=None,
                  min_sl_distance_pips=min(int(s.get("min_sl_distance_pips") or 0), 9))   # il canale aggiunge vicino allo SL
        price = round(price, 2 if pt >= 0.01 - 1e-9 else 5)
        r2 = {"kind": "signal", "side": side, "symbol": sig.get("symbol") or sym, "order_type": "market", "entry": price,
              "entry2": None, "sl": sl, "tps": [tps[n - 1]], "percent": None, "new_sl": None, "info": "entrata in più"}
        before = set(sig.get("tickets") or [])
        out = [f"{name} chiesta dal canale: {lot:g} lotti a {price:g}, SL {sl:g}, TP{n} {tps[n - 1]:g}"]
        if legs:
            ns = [min(len(tps), x) for x in legs[0]]
            lot = legs[1] or big
            r2["tps"], s2["fixed_lot"] = [tps[x - 1] for x in ns], lot
            out = [f"entrate in più della tua regola: {len(ns)} da {lot:g} lotti a {price:g}, SL {sl:g}, " + ", ".join(f"TP{x} {tps[x - 1]:g}" for x in ns)]
        out += await self.open_signal(r2, s2, key)
        sig = self.db.get(key) or sig
        new_t = [t for t in (sig.get("tickets") or []) if t not in before]
        if new_t:
            sig["zone_added"] = True
            if was:                                    # il trade ricomincia: TP e pareggio valgono di nuovo per le entrate nuove
                keep = {f"{x['id']}:{int(x.get('t') or 0)}" for x in self.rules.rows if x.get("do") == "add"}
                sig.update(ruled=[x for x in sig.get("ruled") or [] if x in keep], be_touched=False, tp_seen=0, dip=0.0, top_closed=False)
                sig.pop("even", None)
            sig["add_tickets"] = list(sig.get("add_tickets") or []) + new_t
            sig["add_entries"] = dict(sig.get("add_entries") or {}, **{str(t): price for t in new_t})
            self.db.save()
        return out

    def _level_groups(self, items) -> list[list]:
        """Posizioni dello stesso segnale divise per livello di entrata, dalla peggiore alla migliore (BUY: dalla
        più alta). Livelli «diversi» = distanti almeno il 15% della distanza entrata-SL (e 2 volte lo spread)."""
        if not items:
            return []
        buy = items[0]["side"] == "buy"
        items = sorted(items, key=lambda p: -p["price_open"] if buy else p["price_open"])
        sl = next((p["sl"] for p in items if p.get("sl")), None)
        ref = abs(items[0]["price_open"] - sl) if sl else items[0]["price_open"] * 0.002
        info = ((self.state or {}).get("symbols") or {}).get(items[0]["symbol"]) or {}
        spread = max(0.0, (info.get("ask") or 0) - (info.get("bid") or 0))
        tol = max(0.15 * ref, 2 * spread)
        groups = [[items[0]]]
        for p in items[1:]:
            if abs(p["price_open"] - groups[-1][0]["price_open"]) <= tol:
                groups[-1].append(p)
            else:
                groups.append([p])
        return groups

    async def _close_top(self, pos, s, why: str, levels: int = 1) -> list[str]:
        """Chiude le entrate più alte (BUY) / più basse (SELL) e tiene le migliori, segnale per segnale. Solo se le
        entrate sono a livelli davvero diversi: con un'entrata sola (anche con più posizioni, una per TP) niente."""
        by_key: dict = {}
        for _k, p in pos:
            by_key.setdefault(self.db.key_for(p["ticket"], p.get("comment", "")), []).append(p)
        out = []
        for key, items in by_key.items():
            groups = self._level_groups(items)
            if len(groups) < 2:
                out.append(f"segnale #{key}: le entrate sono tutte allo stesso livello, non chiudo niente")
                continue
            top = [p for g in groups[:min(max(1, levels), len(groups) - 1)] for p in g]
            out.append(f"segnale #{key}: {why}: chiudo le entrate più {'alte' if top[0]['side'] == 'buy' else 'basse'} ("
                       + ", ".join(f"#{p['ticket']} a {p['price_open']:g}" for p in top) + ") e tengo le altre")
            out += await self.close([p["ticket"] for p in top], 100)
        return out or ["nessuna posizione aperta a cui applicare il messaggio"]

    async def _take(self, pos, s, percent=None) -> list[str]:
        """«Prendete profitto», «chiudete metà»: quanto e cosa chiudere, segnale per segnale. Il canale lo ordina e si fa,
        anche in perdita.
        - entrate a livelli diversi: dal livello peggiore; quanti livelli lo dicono le impostazioni (take_levels) o, se il
          canale scrive una percentuale, finché si arriva a quella quantità di lotti;
        - un livello solo: una parte di ogni posizione (la percentuale del canale o take_percent). Le posizioni da 0,01
          non si dividono: se ne chiudono alcune intere, cominciando dal TP scelto (take_tp_first)."""
        by_key: dict = {}
        for _k, p in pos:
            by_key.setdefault(self.db.key_for(p["ticket"], p.get("comment", "")), []).append(p)
        out = []
        wait = max(0, int(s.get("take_again_min", 10)))
        for key, items in by_key.items():
            sig = self.db.get(key) or {}
            ago = time.time() - float(sig.get("profit_taken") or 0)
            if percent is None and ago < wait * 60:
                out.append(f"segnale #{key}: profitto già preso {max(1, int(ago / 60))} minuti fa, non chiudo un altro pezzo "
                           f"(si può ripetere dopo {wait} minuti)")
                continue
            n0 = len(out)
            out += await self._take_one(key, items, s, percent)
            if any(x.startswith("OK") for x in out[n0:]):
                sig["profit_taken"] = time.time()
                self.db.save()
        return out or ["nessuna posizione aperta"]

    async def _take_one(self, key, items, s, percent) -> list[str]:
        """Le chiusure di _take su un segnale."""
        percent = s.get("_take") if percent is None else percent      # quanto, l'ha deciso Claude (risk.py)
        groups = self._level_groups(items)
        if len(groups) > 1 and percent is None:
            n = min(len(groups), max(1, int(s.get("take_levels", 1))))
            chosen = [p for g in groups[:n] for p in g]
            return [f"segnale #{key}: chiudo " + ("il livello peggiore" if n == 1 else f"i {n} livelli peggiori")
                    + f" ({', '.join(format(g[0]['price_open'], 'g') for g in groups[:n])}) su {len(groups)}"] \
                + await self.close([p["ticket"] for p in chosen], 100)
        pct = float(percent if percent is not None else s.get("take_percent", 30))
        total = sum(self._cents(p) for p in items)
        if pct >= 100:
            return await self.close([p["ticket"] for p in items], 100)
        if total < 2:
            return [f"segnale #{key}: resta una sola posizione da 0,01 lotti e non si può dividere, la lascio al suo TP"]
        want = min(total - 1, max(1, int(total * pct / 100 + 0.5)))
        parts, left = [], want
        for g in groups:                              # dal livello peggiore, finché si arriva alla quantità
            have = sum(self._cents(p) for p in g)
            parts += self._share(g, min(left, have), s)
            left -= min(left, have)
        out = [f"segnale #{key}: chiudo {want / 100:g} lotti su {total / 100:g} ({pct:g}%)"
               + (", dal livello peggiore" if len(groups) > 1 else "")]
        for p, c in parts:
            whole = c >= self._cents(p)
            if whole:
                self._closed_here[p["ticket"]] = time.time()
            out.append(await self._send({"action": "CLOSE", "ticket": p["ticket"], "volume": 0 if whole else c / 100,
                                         "deviation": NO_SLIPPAGE_LIMIT},
                                        f"presa di profitto {p['symbol']} #{p['ticket']}: chiudo {c / 100:g} lotti su "
                                        f"{p['volume']:g}"))
        return out

    @staticmethod
    def _cents(p) -> int:
        return int(round(p["volume"] * 100))              # lotti in centesimi: 0,03 → 3

    def _share(self, items, want: int, s) -> list[tuple]:
        """Divide «want» centesimi di lotto tra posizioni dello stesso livello: in proporzione, e quello che avanza uno
        alla volta cominciando dal TP scelto."""
        total = sum(self._cents(p) for p in items)
        if want <= 0 or not total:
            return []
        far = s.get("take_tp_first", "far") != "near"

        def dist(p):
            return abs(p["tp"] - p["price_open"]) if p.get("tp") else float("inf")      # senza TP = il più lontano
        items = sorted(items, key=dist, reverse=far)
        part = {p["ticket"]: self._cents(p) * want // total for p in items}
        left = want - sum(part.values())
        while left > 0:
            for p in items:
                if left > 0 and part[p["ticket"]] < self._cents(p):
                    part[p["ticket"]] += 1
                    left -= 1
        return [(p, part[p["ticket"]]) for p in items if part[p["ticket"]]]

    async def _auto_be(self, key, tickets):
        """Pareggio automatico (dopo un TP). Se MetaTrader rifiuta o non risponde si riprova ogni 5 secondi per 2
        minuti: prima bastava un rifiuto e le posizioni restavano con lo SL vecchio."""
        again = self._be_again.pop(key, None)
        out = await self.breakeven(tickets, channel=True)
        for x in out:
            if again is None or x.startswith("OK"):
                self.ui.on_log(f"  → {x}", "trade")
        if any(x.startswith("OK") for x in out):
            self._tell("event", "Il prezzo ha toccato il TP scelto dal capo nelle impostazioni: il programma ha messo da solo lo SL a "
                       "pareggio sulle posizioni rimaste", "⚖️ SL a pareggio dopo il TP")
        if any(x.startswith(("RIFIUTATO", "ERRORE", "NON eseguito")) or "pareggio non messo" in x for x in out):
            n = (again or {}).get("n", 0) + 1
            if n <= 24:
                self._be_again[key] = {"t": time.monotonic(), "n": n, "tickets": list(tickets)}
            else:
                self.ui.on_log(f"⚠ Segnale #{key}: non sono riuscito a mettere il pareggio, controllalo tu", "warn")

    async def _manage_levels(self):
        """Gestione del rischio automatica: al TP1 si cancellano le entrate in più non prese; con «chiudi le entrate
        più alte» si chiudono quando il prezzo torna lì («back») o al TP1 («tp1»), una volta per segnale."""
        positions = self.my_positions()
        orders = self.my_orders()
        by_key: dict = {}
        for p in positions:
            k = self.db.key_for(p["ticket"], p["comment"])
            if k is not None:
                by_key.setdefault(k, []).append(p)
        for key, items in by_key.items():
            sig = self.db.get(key)
            if not sig:
                continue
            s = risk_mod.with_plan(self.settings_for(sig.get("chat_id")), sig)
            buy = items[0]["side"] == "buy"
            px = items[0]["price_current"]
            tps = [float(x) for x in (sig.get("tps") or []) if isinstance(x, (int, float)) and x]
            tp1 = (min(tps) if buy else max(tps)) if tps else None
            at_tp1 = tp1 is not None and ((buy and px >= tp1) or (not buy and px <= tp1))
            seen = sum(1 for x in tps if ((px >= x) if buy else (px <= x)))
            if seen > int(sig.get("tp_seen") or 0):         # TP già toccati: serve a Claude per capire il momento
                sig["tp_seen"] = seen
                self.db.save()
            again = self._be_again.get(key)
            if again and not s.get("be_on_tp1"):
                self._be_again.pop(key)
            elif again and time.monotonic() - again["t"] >= 5:
                await self._auto_be(key, again["tickets"])
            await self._be_at_tp(key, sig, items, tps, s)
            waiting = [o for o in orders if o["ticket"] in (sig.get("scale_tickets") or [])]
            # al TP1, oppure una delle prime posizioni si è già chiusa (TP toccato solo per un attimo, o chiusa da te)
            still = {p["ticket"] for p in items}
            gone = any(t not in still for t in (sig.get("scale_own") or []))
            if waiting and (at_tp1 or gone):
                self.ui.on_log(f"Segnale #{key} {'al TP1' if at_tp1 else 'già in parte chiuso'}: cancello le entrate "
                               "in più non prese", "ok")
                for x in await self.cancel([o["ticket"] for o in waiting]):
                    self.ui.on_log(f"  → {x}", "trade")
            mode = s.get("close_top_mode", "off")
            if mode == "off" or sig.get("top_closed"):
                continue
            groups = self._level_groups(items)
            if len(groups) < 2:
                continue
            top = groups[0][0]["price_open"]
            back = (buy and px >= top) or (not buy and px <= top)
            if (mode == "back" and back) or (mode == "tp1" and at_tp1):
                sig["top_closed"] = True
                self.db.save()
                why = "il prezzo è tornato alle entrate più alte" if mode == "back" else "prezzo al TP1"
                out = await self._close_top([("pos", p) for p in items], s, why)
                for x in out:
                    self.ui.on_log(f"  → {x}", "trade")
                if any(x.startswith("OK") for x in out):
                    self._tell("event", f"Il programma ha chiuso da solo le entrate peggiori, come nelle impostazioni del capo: {why}",
                               f"✂️ Chiuse le entrate peggiori: {why}")

    async def _be_at_tp(self, key, sig, items, tps, s):
        """«Pareggio dopo il TP1 / TP2»: quando il prezzo tocca quel TP del canale, anche se nessuna tua posizione ha
        proprio quel TP. Una volta per segnale; mai per posizioni aperte quando il prezzo era già oltre."""
        if not s.get("be_on_tp1") or sig.get("be_touched") or not tps:
            return
        buy = items[0]["side"] == "buy"
        lv = self._be_tp_level(tps, buy, s)
        px = items[0]["price_current"]
        if (px < lv) if buy else (px > lv):
            return
        if any((p["price_open"] >= lv) if buy else (p["price_open"] <= lv) for p in items):
            return
        rest = [p["ticket"] for p in items if not p.get("tp") or ((p["tp"] > px) if buy else (p["tp"] < px))]
        if not rest:
            return
        sig["be_touched"] = True
        self.db.save()
        n = min(len(tps), max(1, int(s.get("be_tp_n") or 1)))
        self.ui.on_log(f"Segnale #{key}: prezzo al TP{n} ({lv:g}), sposto a pareggio le posizioni aperte", "ok")
        await self._auto_be(key, rest)

    @staticmethod
    def _be_tp_level(tps, buy: bool, s) -> float:
        lv = sorted({float(x) for x in tps}, reverse=not buy)
        return lv[min(len(lv), max(1, int(s.get("be_tp_n") or 1))) - 1]

    async def _add_entry(self, r, s, targets) -> list[str]:
        """«Aggiungi un'entrata a 3633»: una posizione in più sullo stesso segnale (stesso SL e stessi TP, se il
        messaggio non ne dà altri), al prezzo indicato: subito se il prezzo è già lì, altrimenti con un ordine
        pendente che scade (come i pendenti dei segnali, al massimo 4 ore se non hai scelto una scadenza)."""
        if not s["follow_add_entry"]:
            return ["'aggiungi un'entrata' del canale disattivato nelle impostazioni"]
        keys = [self.db.key_for(it["ticket"], it["comment"]) for _k, it in targets]
        keys = [k for k in keys if k is not None]
        if not keys:
            return ["nessun segnale aperto a cui aggiungere l'entrata"]
        key = max(keys)
        sig = self.db.get(key) or {}
        if r.get("entry") is None:            # «placed my last entries here»: niente prezzo, SL e TP → quelli del segnale
            if r.get("side") and sig.get("side") and r["side"] != sig["side"]:
                return [f"il messaggio dice {r['side'].upper()} ma il segnale è {sig['side'].upper()}: entrata non aggiunta"]
            return await self._add_now(key, s)
        done = int(sig.get("adds", 0))
        if done >= max(1, int(s["add_entry_max"])):
            return [f"entrate aggiunte già al massimo ({done}) per questo segnale"]
        side = sig.get("side")
        if not side or not sig.get("symbol"):
            return ["segnale di partenza non trovato: entrata non aggiunta"]
        if r.get("side") and r["side"] != side:
            return [f"il messaggio dice {r['side'].upper()} ma il segnale è {side.upper()}: entrata non aggiunta"]
        price = r["entry"]
        sgn = 1 if side == "buy" else -1
        # lo SL di adesso (il canale può averlo spostato); se è già oltre l'entrata nuova (pareggio) quello del segnale
        now_sl = next((it["sl"] for _k, it in targets if it.get("sl") and sgn * (price - it["sl"]) > 0
                       and self.db.key_for(it["ticket"], it["comment"]) == key), None)
        sl = r["sl"] if r.get("sl") is not None else (now_sl or sig.get("sl"))
        tps = list(r.get("tps") or sig.get("tps") or [])
        if sl is not None and ((side == "buy" and price <= sl) or (side == "sell" and price >= sl)):
            return [f"entrata {price:g} oltre lo Stop Loss {sl:g}: non aggiunta"]
        sym = self.resolve_symbol(sig["symbol"]) or sig["symbol"]
        q = await self._quote(sym) if self.bridge is not None else None
        ref = None
        if q:
            ref = q[1] if side == "buy" else q[0]
        else:
            info = ((self.state or {}).get("symbols") or {}).get(sym) or {}
            ref = (info.get("ask") if side == "buy" else info.get("bid")) or \
                next((it.get("price_current") for _k, it in targets if it.get("price_current")), None)
        if not ref:
            return ["prezzo attuale non disponibile: entrata in più non aggiunta"]
        if abs(price - ref) / ref > 0.05:
            return [f"entrata {price:g} troppo lontana dal prezzo attuale {ref:g} (errore di battitura?): non aggiunta"]
        otype = "market"
        if ref:
            pt = (q[2] if q else None) or self._point(sym) or 0.01
            tol = max(int(s["zone_margin_points"]), 50) * pt
            if side == "buy":
                otype = "limit" if price < ref - tol else ("stop" if price > ref + tol else "market")
            else:
                otype = "limit" if price > ref + tol else ("stop" if price < ref - tol else "market")
        r2 = {"kind": "signal", "side": side, "symbol": sig["symbol"], "order_type": otype, "entry": price,
              "entry2": None, "sl": sl, "tps": tps, "percent": None, "new_sl": None, "info": "entrata in più"}
        s2 = dict(s, order_type_mode="as_signal", pending_expiry_min=s["pending_expiry_min"] or 240, _pick=None)
        own = [it for _k, it in targets if self.db.key_for(it["ticket"], it["comment"]) == key]
        nums = sorted({float(x) for x in tps if isinstance(x, (int, float)) and x}, reverse=side == "sell")
        if nums and own and not s["reverse"]:         # piccola e con un TP solo, come quella senza prezzo (_add_now)
            r2["tps"] = [nums[min(len(nums), max(1, int(s.get("zone_add_tp") or 1))) - 1]]
            pct = max(10, min(100, int(s.get("zone_add_lot_pct") or 50)))
            s2.update(lot_mode="fixed", lot_split="", tp_pick=[], max_tps=0, multi_tp_mode="split",
                      fixed_lot=max(0.01, int(max(it["volume"] for it in own) * pct + 1e-6) / 100))
        sig["adds"] = done + 1
        self.db.save()
        before = set(sig.get("tickets") or [])
        out = await self.open_signal(r2, s2, key)
        sig = self.db.get(key) or sig
        # ordini delle entrate in più: si cancellano da soli quando il segnale di partenza si chiude
        new_t = [t for t in (sig.get("tickets") or []) if t not in before]
        if not new_t and not any(x.startswith("ERRORE") for x in out):
            sig["adds"] = done                       # rifiutata: se il canale la ripete si può riprovare
        sig["add_tickets"] = list(sig.get("add_tickets") or []) + new_t
        sig["add_entries"] = dict(sig.get("add_entries") or {}, **{str(t): price for t in new_t})   # per il pareggio
        self.db.save()
        return [f"entrata in più sul segnale #{key} ({otype} a {price:g}, valida finché il segnale è aperto)"] + out

    async def _ratio_stop(self, r, s, channel) -> str | None:
        """Solo achustle VIP: il motivo per non entrare se il TP è troppo vicino rispetto allo SL. None = si può entrare.
        Conta il prezzo di entrata scritto (a metà, se è una fascia; quello di adesso, se non c'è) e il TP più lontano
        tra quelli che si copiano. SL e TP non si toccano mai per far tornare il conto."""
        least = float(s.get("hustle_min_rr") or 0)
        if least <= 0 or s["reverse"] or not is_hustle(channel):
            return None
        both = [x for x in (r.get("entry"), r.get("entry2")) if x]
        entry = sum(both) / len(both) if both else None
        sym = self.resolve_symbol(r.get("symbol") or "")
        if entry is None and sym and (r.get("sl") is not None or r.get("tps")):
            q = await self._quote(sym) if self.bridge is not None else None
            entry = (q[1] if r["side"] == "buy" else q[0]) if q else None
        got = ratio(r["side"], entry, r.get("sl"), chosen_tps(s, list(r.get("tps") or [])), r.get("sl_pips"),
                    chosen_tps(s, list(r.get("tp_pips") or [])), 10 * ((self._point(sym) if sym else 0) or 0.01))
        if got is None:
            return "non posso calcolare il rapporto tra SL e TP (manca " + (
                "lo SL" if r.get("sl") is None and not r.get("sl_pips") else
                "il TP" if not r.get("tps") and not r.get("tp_pips") else "il prezzo") + "): da achustle senza non entro"
        down, up = got
        if down > 0 and up / down >= least - 1e-6:
            return None
        if down <= 0 or up <= 0:
            return "SL o TP dalla parte sbagliata del prezzo: da achustle non entro"
        low = f"{int(up / down * 100 + 1e-6) / 100:.2f}".replace(".", ",")
        return f"SL {down:.0f} pips, TP {up:.0f} pips: rapporto 1:{low}, per achustle il minimo è 1:{least:g}".replace(f"1:{least:g}", "1:" + f"{least:g}".replace(".", ","))

    def _same_open(self, r, cid) -> int | None:
        """Il segnale del canale, ancora aperto, con gli stessi valori di questo."""
        fp = fingerprint(r)
        for k in sorted(self._channel_signals(cid), reverse=True):
            if find_duplicate(fp, [fingerprint(dict(self.db.get(k) or {}, kind="signal"))]) is not None:
                return k
        return None

    def _to_fix(self, r, cid) -> int | None:
        """Il segnale che il canale sta correggendo con un messaggio nuovo: l'ultimo, ancora aperto, stessa direzione,
        mandato da poco e con la stessa entrata o lo stesso SL. Altrimenti è un segnale diverso."""
        for k in sorted(self._channel_signals(cid), reverse=True)[:1]:
            sig = self.db.get(k) or {}
            try:
                age = (dt.datetime.now() - dt.datetime.fromisoformat(sig["time"])).total_seconds()
            except (KeyError, TypeError, ValueError):
                return None
            near = any(r.get(x) is not None and r.get(x) == sig.get(x) for x in ("entry", "sl"))
            if age <= FIX_TIME and near and r.get("sl") is not None and (r.get("side"), r.get("symbol")) == (
                    sig.get("side"), sig.get("symbol")):
                return k
        return None

    def _duplicate(self, fp, s, edited, rep=None) -> str | None:
        """Se lo stesso messaggio è già arrivato da poco, ritorna il motivo per ignorarlo. rep = cosa ne pensa Claude dal
        contesto: "wanted" = il canale lo ripete apposta («ne apro un altro»), allora si esegue."""
        if fp is None or edited or not s["ignore_duplicates"]:
            return None
        now = time.time()
        window = max(1, int(s["duplicate_window_min"])) * 60
        self._seen = {k: t for k, t in self._seen.items() if now - t < window}
        same = find_duplicate(fp, self._seen)
        if same is not None and rep == "wanted":
            self.ui.on_log("Uguale a uno di prima, ma il canale lo ripete apposta: lo eseguo", "ai")
        elif same is not None:
            when = dt.datetime.fromtimestamp(self._seen[same]).strftime("%H:%M:%S")
            what = "segnale" if fp[0] == "signal" else "messaggio"
            return f"{what} doppio ignorato (uguale a quello delle {when})"
        self._seen[fp if same is None else same] = now
        return None

    def _forget_failed(self, r, cid, reply_id, results):
        """Il messaggio non è riuscito (MetaTrader ha rifiutato, pareggio impossibile in quel momento…): se il canale lo
        ripete non è un doppione, si riprova. Mai se MetaTrader non ha risposto a un'apertura o a una chiusura a metà:
        potrebbe averla eseguita."""
        if any("doppio ignorato" in x for x in results):
            return
        kind = r["kind"]
        done = any(x.startswith(("OK", "APERTO", "[PROVA")) for x in results)
        refused = any(x.startswith(("RIFIUTATO", "NON eseguito")) or "pareggio non messo" in x for x in results)
        lost = any(x.startswith("ERRORE") for x in results)
        if kind in ("close", "breakeven", "move_sl", "levels", "cancel"):
            again = refused or lost or not done
        elif kind == "signal":
            again = refused and not done and not lost
        else:
            again = not done and not lost
        if again:
            self._seen.pop(fingerprint(r) if kind == "signal" else fingerprint(r, cid, reply_id), None)

    def _targets(self, cid, reply_id, symbol, s, before=None, keys=None):
        """Posizioni/ordini a cui si applica un messaggio di gestione.
        before = quando il canale ha mandato il messaggio: un'istruzione arrivata in ritardo non tocca le operazioni
        aperte DOPO (erano di un segnale più nuovo).
        keys = segnali scelti («chiudete il sell», «SL a pareggio sul primo»); ["all"] = il messaggio
        dice proprio «tutte»."""
        items = [("pos", p) for p in self.my_positions()] + [("ord", o) for o in self.my_orders()]
        keyed = []
        for kind, it in items:
            k = self.db.key_for(it["ticket"], it["comment"])
            sig = self.db.get(k) if k else None
            if sig and sig["chat_id"] == cid:
                if before and _opened_after(sig, before + 120):
                    continue
                keyed.append((kind, it, k, sig))
        if reply_id:
            k, _ = self.db.by_message(cid, reply_id)
            if k:
                return [(a, b) for a, b, kk, _ in keyed if kk == k]
        if keys and keys != ["all"]:
            chosen = [x for x in keyed if x[2] in keys]
            if chosen:
                return [(a, b) for a, b, _, _ in chosen]
        if symbol:
            keyed = [x for x in keyed if _base(x[1]["symbol"]).startswith(_base(symbol)[:6])] or keyed
        if keys == ["all"]:
            return [(a, b) for a, b, _, _ in keyed]
        if s["updates_target"] == "last_signal" and keyed:
            last = max(x[2] for x in keyed)
            keyed = [x for x in keyed if x[2] == last]
        return [(a, b) for a, b, _, _ in keyed]

    def _tp_slot(self, it, sig) -> int | None:
        """Quale TP del segnale (1 = TP1, 2 = TP2…) ha questa posizione o ordine; None se non si sa."""
        if not sig:
            return None
        tps = [float(x) for x in (sig.get("tps") or []) if isinstance(x, (int, float)) and x]
        tp = float(it.get("tp") or 0)
        if tp and tps:
            pt = self._point(it["symbol"])
            buy = it.get("side") == "buy" or "BUY" in str(it.get("type", "")).upper()
            adj = float(self.pos_settings(it).get("tp_adjust_points") or 0) * pt
            tol = pt * 0.6 if pt else abs(tp) * 1e-7
            for i, x in enumerate(tps, 1):
                if abs(tp - (x - adj if buy else x + adj)) <= tol:
                    return i
        # TP non riconoscibile: l'ordine di apertura (le posizioni di un segnale si aprono TP1, TP2, TP3…)
        own = [t for t in (sig.get("tickets") or []) if t not in (sig.get("add_tickets") or [])]
        if it["ticket"] in own and len(own) > 1:
            return own.index(it["ticket"]) + 1
        return None

    def _tp_targets(self, targets, tp_n, level):
        """A quali posizioni va un «nuovo TP» del canale. Con «una posizione per ogni TP» ognuna ha il suo TP:
        - «TP2 a …»: solo la posizione del TP2 (nessuna se non c'è più: per esempio è già chiusa al TP);
        - un TP senza numero («TP 2005», «nuovo TP 2010», livelli rimandati dal canale): se le posizioni del segnale
          hanno TP diversi NON li rende tutti uguali. Se è uno dei TP che ci sono già (il canale li ripete) non cambia
          niente; se è un TP nuovo cambia solo l'ultimo TP. Con una sola posizione (o TP tutti uguali) come sempre.
        Ritorna (posizioni, note per il registro)."""
        if level is None:
            return targets, []
        groups: dict = {}
        for k_, it in targets:
            groups.setdefault(self.db.key_for(it["ticket"], it.get("comment", "")), []).append((k_, it))
        items, notes = [], []
        for key, grp in groups.items():
            sig = self.db.get(key) if key is not None else None
            if tp_n:
                slots = {it["ticket"]: self._tp_slot(it, sig) for _k, it in grp}
                hit = [x for x in grp if slots[x[1]["ticket"]] == tp_n]
                if not hit and len(grp) == 1 and slots[grp[0][1]["ticket"]] is None:
                    hit = grp                       # una sola posizione di cui non si sa il TP: come prima
                if not hit:
                    notes.append(f"nuovo TP{tp_n} {level:g}: nessuna posizione aperta ha il TP{tp_n}, non cambio "
                                 "gli altri TP")
                items += hit
                continue
            tps_now = {round(float(it.get("tp") or 0), 6) for _k, it in grp if it.get("tp")}
            if len(grp) <= 1 or len(tps_now) <= 1:
                items += grp
                continue
            pt = self._point(grp[0][1]["symbol"])
            tol = pt / 2 if pt else abs(level) * 1e-7
            known = list(tps_now) + [float(x) for x in ((sig or {}).get("tps") or []) if isinstance(x, (int, float))]
            if any(abs(level - x) <= tol for x in known):
                notes.append(f"TP {level:g}: è già uno dei TP del segnale, lascio a ogni posizione il suo TP")
                continue
            buy = grp[0][1].get("side") == "buy" or "BUY" in str(grp[0][1].get("type", "")).upper()
            last = (max if buy else min)([x for x in grp if x[1].get("tp")], key=lambda x: float(x[1]["tp"]))
            notes.append(f"nuovo TP {level:g} senza numero: lo metto solo sull'ultimo TP (#{last[1]['ticket']}), "
                         "le altre posizioni tengono il loro TP")
            items.append(last)
        return items, notes

    def _remember_tp(self, tickets, level):
        """Il segnale ricorda il TP spostato, così un «TP2 a …» dopo trova ancora la posizione giusta."""
        changed = False
        for t in tickets:
            kind, it = self._find(int(t))
            key = self.db.key_for(t, (it or {}).get("comment", "")) if it else None
            sig = self.db.get(key) if key is not None else None
            n = self._tp_slot(it, sig) if sig else None
            tps = list(sig.get("tps") or []) if sig else []
            if n and n <= len(tps):
                tps[n - 1] = level
                sig["tps"] = tps
                changed = True
        if changed:
            self.db.save()

    async def _update_from_edit(self, r, sig) -> list[str]:
        tickets = [t for t in sig["tickets"] if self._find(t)[1]]
        if not tickets:
            return ["messaggio modificato: nessuna operazione aperta collegata"]
        out = []
        s = risk_mod.with_plan(self.settings_for(sig.get("chat_id")), sig)
        old_tps, new_tps = chosen_tps(s, list(sig.get("tps") or [])), chosen_tps(s, list(r["tps"]))
        # tutte le posizioni del segnale, anche quelle già chiuse: ognuna tiene il SUO TP (le entrate in più il loro)
        own = [t for t in sig["tickets"] if t not in (sig.get("add_tickets") or [])]
        new_sl = r["sl"] if r["sl"] is not None and r["sl"] != sig.get("sl") else None
        for t in tickets:
            i = own.index(t) if t in own and len(new_tps) == len(own) else None
            tp = new_tps[i] if i is not None and (i >= len(old_tps) or new_tps[i] != old_tps[i]) else None
            if new_sl is not None or tp is not None:
                out += await self.modify([t], sl=new_sl, tp=tp)
        sig["sl"], sig["tps"] = r["sl"] if r["sl"] is not None else sig.get("sl"), r["tps"] or sig.get("tps")
        self.db.save()
        return out or ["messaggio modificato: SL/TP invariati"]

    # ================================================================ apertura
    def resolve_symbol(self, raw: str) -> str | None:
        if not raw:
            return None
        broker = self.broker_symbols()
        up = _base(raw)
        if not broker:
            return raw.upper()
        exact = [b for b in broker if _base(b) == up]
        if exact:
            return sorted(exact, key=len)[0]
        pref = sorted([b for b in broker if _base(b).startswith(up)], key=len)
        if pref:
            return pref[0]
        alts = {"XAUUSD": ["GOLD"], "XAGUSD": ["SILVER"], "US30": ["DJ30", "WS30", "DOW", "USA30", "DJI"],
                "NAS100": ["USTEC", "NDX", "US100", "USTECH", "NQ100"], "US500": ["SPX500", "SP500", "USA500"],
                "GER40": ["DE40", "DAX40", "GER30", "DE30"], "USOIL": ["WTI", "XTIUSD", "CRUDE"],
                "UKOIL": ["BRENT", "XBRUSD"], "BTCUSD": ["BITCOIN", "BTCUSDT"]}
        for alt in alts.get(up, []):
            hit = sorted([b for b in broker if _base(b).startswith(alt)], key=len)
            if hit:
                return hit[0]
        return None

    def _blocked_reason(self, s, side, sym, raw) -> str | None:
        if s["paused"]:
            return "programma IN PAUSA"
        if s.get("channel_paused"):
            return "copia di questo canale in pausa (per riprendere scrivi «riprendi» al bot)"
        if s["direction_filter"] != "both" and side != s["direction_filter"]:
            return f"accetto solo {s['direction_filter'].upper()}"
        names = {_base(sym), _base(raw)}
        blocked = [_base(x) for x in split_words(s["blocked_symbols"])]
        if any(n.startswith(b) for n in names for b in blocked if b):
            return f"{raw} è tra i simboli bloccati"
        allowed = [_base(x) for x in split_words(s["allowed_symbols"])]
        if allowed and not any(n.startswith(a) for n in names for a in allowed if a):
            return f"{raw} non è tra i simboli ammessi"
        return None

    def _ready(self, s, opening: bool) -> str | None:
        if s["dry_run"]:
            return None
        if not self.mt5_connected():
            return "MetaTrader non collegato (EA TelegramBridge non attivo o Algo Trading spento)"
        acc = (self.state or {}).get("account") or {}
        if opening and acc.get("trade_mode") == 2 and not s["allow_real"]:
            return "conto REALE: aperture bloccate (Impostazioni → Volume e rischio → Permetti conto reale)"
        return None

    def plan_signal(self, r, s) -> tuple[list[dict], str | None]:
        """Calcola gli ordini da inviare per un segnale. Ritorna (ordini, motivo_blocco)."""
        side = r["side"]
        if s["reverse"]:
            side = "sell" if side == "buy" else "buy"
        raw = r["symbol"] or ""
        sym = self.resolve_symbol(raw)
        if not sym:
            return [], f"simbolo '{raw}' non trovato sul broker: aggiungi un nome alternativo nelle impostazioni"
        why = self._blocked_reason(s, side, sym, raw)
        if why:
            return [], why

        sl = r["sl"]
        sl_points = 0
        if s["reverse"]:
            sl, tps_in = None, []  # con segnali invertiti SL/TP del canale non hanno senso: uso quelli predefiniti
        else:
            tps_in = list(r["tps"])
        if sl is None and r.get("sl_pips") and not s["reverse"]:
            # «SL: 30 pips»: distanza dall'entrata (1 pip = 10 punti), calcolata sul prezzo vero dal ponte
            sl_points = int(round(r["sl_pips"] * 10))
        elif sl is None:
            if s["no_sl_mode"] == "ignore" and not s["reverse"]:
                return [], "segnale senza Stop Loss (impostazione: ignora)"
            if s["no_sl_mode"] == "default" or s["reverse"]:
                sl_points = s["default_sl_points"]
        tp_points = 0
        # «TP: 100/200 PIPS»: distanze dall'entrata (1 pip = 10 punti), calcolate sul prezzo vero dal ponte
        if not tps_in and r.get("tp_pips") and not s["reverse"]:
            tps_in = [("pts", int(round(p * 10))) for p in r["tp_pips"]]
        if not tps_in and (s["no_tp_mode"] == "default" or s["reverse"]):
            tp_points = s["default_tp_points"]

        tps_in = chosen_tps(s, tps_in)                # «TP da copiare»: tutti, solo i primi 3, solo il TP2…
        tps = tps_in or [0.0]
        n = len(tps)

        otype = r["order_type"]
        if s["order_type_mode"] == "market":
            otype = "market"
        elif s["order_type_mode"] == "limit" and r["entry"] is not None:
            otype = "limit"
        if otype in ("limit", "stop") and r["entry"] is None:
            otype = "market"
        if s["reverse"] and otype != "market":
            otype = "market"

        # limite scelto nella finestra: posizioni aperte insieme
        if not s["dry_run"]:
            free = s["max_open_trades"] - len(self.my_positions() + self.my_orders())
            if free <= 0:
                return [], "già aperte tutte le posizioni che hai scelto come massimo"
            if n > free:
                tps, n = tps[:free], free

        # ripartizione
        weights = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", s["lot_split"] or "")][:n]
        if weights and sum(weights) > 0:
            if len(weights) < n:
                rest = max(0.0, 100 - sum(weights))
                weights += [rest / (n - len(weights))] * (n - len(weights))
            tot = sum(weights) or 1
            weights = [w / tot for w in weights]
            split_mode = True
        else:
            weights = [1 / n] * n
            split_mode = False

        acc = (self.state or {}).get("account") or {}
        cap = s["max_lot_per_trade"]
        orders = []
        for i, (tp, w) in enumerate(zip(tps, weights)):
            if w <= 0:
                continue        # ripartizione con 0% su questo TP (es. «100»): nessun ordine da 0 lotti (verrebbe rifiutato)
            order_tp_points = tp_points
            if isinstance(tp, tuple):                 # TP in pips: lo calcola il ponte dal prezzo di entrata
                order_tp_points, tp = tp[1], 0.0
            vol, risk = 0.0, 0.0
            if s["lot_mode"] == "fixed":
                vol = s["fixed_lot"] * w if split_mode else s["fixed_lot"]
                if s.get("_lots"):                       # i lotti di ogni TP li ha decisi Claude (risk.py)
                    vol = s["_lots"][min(i, len(s["_lots"]) - 1)]
                vol = round(min(vol, cap), 4)
            elif s["lot_mode"] == "risk_percent":
                risk = round(acc.get("balance", 0) * s["risk_percent"] / 100 * w, 2)
            else:
                risk = round(s["risk_money"] * w, 2)
            orders.append({
                "action": "OPEN", "symbol": sym, "side": side.upper(), "otype": otype.upper(),
                "price": r["entry"] if otype != "market" else 0, "entry_ref": r["entry"] or 0,
                "sl": sl or 0, "tp": tp or 0, "volume": vol, "risk_money": risk, "max_lot": round(cap, 4),
                "sl_points": sl_points, "tp_points": order_tp_points if not tp else 0,
                "sl_adj": s["sl_adjust_points"], "tp_adj": s["tp_adjust_points"],
                "max_dist": s["max_entry_distance_points"] if otype == "market" else 0,
                "expiry_min": s["pending_expiry_min"] if otype != "market" else 0,
                "magic": s["magic"], "deviation": NO_SLIPPAGE_LIMIT,
            })
        if s["lot_mode"] == "risk_percent" and not s["dry_run"] and not acc.get("balance"):
            return [], "saldo non disponibile per calcolare il rischio"
        return orders, None

    async def open_signal(self, r, s, key) -> list[str]:
        orders, why = self.plan_signal(r, s)
        if why:
            return [f"NON eseguito: {why}"]
        err = self._ready(s, opening=True)
        if err:
            return [f"NON eseguito: {err}"]
        out = []
        if not s["dry_run"] and orders and orders[0]["otype"] in ("LIMIT", "STOP"):
            note = await self._pending_passed(orders, s)
            if note:
                out.append(note)
        sig = (self.db.get(key) if key else None) or {}
        gate = {"cid": sig.get("chat_id"), "msg_id": sig.get("msg_id"), "stop": None, "r": None, "waited": False}
        if key:
            self._gates[key] = gate
        try:
            why = await self._entry_gate(r, orders[0], s, gate)
        finally:
            self._gates.pop(key, None)
        if gate["r"] is not None:                    # il canale l'ha corretto mentre aspettava: si riparte da quello
            return out + [gate["stop"]] + await self.open_signal(gate["r"], s, key)
        if why or gate["stop"]:
            return out + [f"NON eseguito: {gate['stop'] or why}"]
        if gate["waited"]:                           # nel frattempo può essere cambiato qualcosa: pausa, conto, limiti
            cur = self.settings.get()
            s = dict(s, paused=cur["paused"], dry_run=cur["dry_run"], allow_real=cur["allow_real"])
            still, why = self.plan_signal(r, s)
            why = why or self._ready(s, opening=True)
            if why:
                return out + [f"NON eseguito: {why}"]
            orders = orders[:len(still)]
        orders, why = await self.risk.trim(orders, key, s)
        if why:
            return out + [f"NON eseguito: {why}"]
        # prezzo un attimo prima dell'invio: serve solo per avvisare se l'esecuzione è peggiore (non annulla nulla)
        expected = None
        if not s["dry_run"] and orders and orders[0]["otype"] == "MARKET":
            q = await self._quote(orders[0]["symbol"])
            if q:
                expected = (q[1] if orders[0]["side"] == "BUY" else q[0], q[2])
                # posizioni il cui TP è già stato superato: MetaTrader le rifiuterebbe («Invalid stops»)
                bid, ask, qpt = q

                def tp_eff(o):                  # il TP come lo manda l'EA (con «Take Profit anticipato»)
                    adj = float(o.get("tp_adj") or 0) * qpt
                    return o["tp"] - adj if o["side"] == "BUY" else o["tp"] + adj
                passed = [o for o in orders if o.get("tp") and ((o["side"] == "BUY" and tp_eff(o) <= bid) or
                                                                (o["side"] == "SELL" and tp_eff(o) >= ask))]
                if passed:
                    orders = [o for o in orders if o not in passed]
                    tps = ", ".join(f"{o['tp']:g}" for o in passed)
                    if not orders:
                        return out + [f"NON eseguito: prezzo già oltre i TP ({tps}): MetaTrader rifiuterebbe l'ordine"]
                    out.append(f"TP {tps} già superato: quella posizione non si apre (MetaTrader la rifiuterebbe)")
        sent = []
        for o in orders:
            o["comment"] = f"TG#{key}" if key else "TG#manuale"
            desc = _desc(o)
            if s["dry_run"]:
                out.append(f"[PROVA - non inviato] {desc}")
                continue
            try:
                res = await self.bridge.send(o)
            except BridgeError as e:
                out.append(f"ERRORE {desc}: {e}")
                continue
            sent.append((o, res))
            if res.get("ok") == "1":
                t = int(res.get("ticket") or 0)
                if key:
                    self.db.add_ticket(key, t)
                    if o["otype"] != "MARKET" and o.get("expiry_min"):
                        self._remember_expiry(key, t, o["expiry_min"])
                out.append(f"APERTO {desc} → ticket {t}, lotti {res.get('volume')}, prezzo {res.get('price')}")
                self._slippage_alert(o, expected, res.get("price"), s)
            else:
                out.append(f"RIFIUTATO {desc}: {res.get('msg')} (codice {res.get('retcode')})")
        if sent:
            try:
                await self.notifier.on_open(key, [o for o, _r in sent], [r for _o, r in sent], s)
            except Exception:
                log.exception("notifica di apertura")
        return out

    async def _pending_passed(self, orders, s) -> str | None:
        """Ordine pendente il cui prezzo è già stato superato («buy above 2350» col prezzo già a 2352, «buy limit 2340»
        col prezzo già a 2338): MetaTrader lo rifiuterebbe. Se il prezzo è ancora tra lo SL e il primo TP si entra a
        mercato (la condizione del canale è già avverata), altrimenti si lascia com'è."""
        o = orders[0]
        q = await self._quote(o["symbol"])
        if not q:
            return None
        bid, ask, _pt = q
        buy = o["side"] == "BUY"
        px = ask if buy else bid
        p = o["price"]
        passed = (px >= p) if (buy and o["otype"] == "STOP") or (not buy and o["otype"] == "LIMIT") else (px <= p)
        if not passed:
            return None
        sl, tp = o.get("sl") or 0, min((x["tp"] for x in orders if x.get("tp")), default=0, key=lambda v: abs(v - px))
        inside = (not sl or (bid > sl if buy else ask < sl)) and (not tp or (ask < tp if buy else bid > tp))
        if not inside:
            return None
        for x in orders:
            x.update(otype="MARKET", price=0, expiry_min=0, max_dist=s["max_entry_distance_points"])
        return f"prezzo {px:g} già oltre {p:g} ({o['otype'].lower()}): entro a mercato"

    def _slippage_alert(self, order, expected, filled, s):
        """Avviso (solo notifica) se l'operazione è stata aperta a un prezzo peggiore di quello di un attimo prima."""
        try:
            fill = float(filled or 0)
        except ValueError:
            return
        if not expected or not fill or not expected[1]:
            return
        price, pt = expected
        worse = (fill - price) if order["side"] == "BUY" else (price - fill)
        pts = round(worse / pt)
        if pts > max(0, int(s["slippage_points"])):
            self.ui.on_log(f"⚠ ATTENZIONE: {order['side']} {order['symbol']} aperto a {fill:g} invece di circa "
                           f"{price:g}: {pts} punti peggio del previsto (slippage). L'operazione resta aperta.", "warn")

    async def _quote(self, symbol):
        """Prezzo attuale da MetaTrader: (bid, ask, point) oppure None."""
        try:
            res = await self.bridge.send({"action": "QUOTE", "symbol": symbol}, timeout=5)
        except BridgeError:
            return None
        if res.get("ok") != "1":
            return None
        m = re.search(r"ask:([\d.]+)\s+point:([\d.eE-]+)", res.get("msg", ""))
        if not m:
            return None
        return float(res.get("price") or 0), float(m.group(1)), float(m.group(2))

    async def _entry_gate(self, r, order, s, gate=None) -> str | None:
        """Prezzo del segnale, Stop Loss e spread. None = si può entrare, altrimenti il motivo per non entrare.

        - «Aspetta il prezzo del segnale»: dalla parte in cui si guadagna di meno il prezzo deve essere entro il
          margine dalla fascia (o dal prezzo) del segnale; dalla parte in cui si guadagna di più si entra subito;
        - mai oltre lo Stop Loss, e mai a «distanza minima dallo SL» o meno;
        - mai oltre il primo TP («Non entrare se il prezzo ha già superato il primo TP»): il segnale è in ritardo;
        - spread massimo.
        Se qualcosa non va aspetta fino al tempo scelto, controllando ogni mezzo secondo; poi lascia perdere.
        """
        if order["otype"] != "MARKET" or s["reverse"]:
            zone = sl = None
        else:
            zone = s["zone_wait"] and r.get("entry") is not None
            sl = r.get("sl")
        spread_limit = s["max_spread_points"]
        late_check = order["otype"] == "MARKET" and not s["reverse"] and s.get("skip_past_tp1", True) and \
            first_tp(order["side"] == "BUY", r.get("tps"), r.get("sl"), r.get("entry"), r.get("entry2")) is not None
        if order["otype"] != "MARKET" or not (zone or sl or spread_limit or late_check):
            return None
        if self.bridge is None or not self.mt5_connected():
            return None if s["dry_run"] else "MetaTrader non collegato"
        two = r.get("entry2") is not None
        buy = order["side"] == "BUY"
        wait = max(0, int(s["zone_wait_seconds"]))
        deadline = time.monotonic() + wait
        turn = {"released": False, "gate": gate if gate is not None else {}}         # di questo segnale: se ha lasciato passare gli altri messaggi
        try:
            return await self._gate_loop(r, order, s, zone, sl, spread_limit, two, buy, wait, deadline, turn)
        finally:
            if turn["released"]:
                turn["gate"]["waited"] = True
                await self.lock.acquire()      # riprendo il turno prima di inviare l'ordine

    async def _gate_loop(self, r, order, s, zone, sl, spread_limit, two, buy, wait, deadline, turn):
        told = False
        tps = None if s["reverse"] else r.get("tps")
        tp1 = first_tp(buy, tps, r.get("sl"), r.get("entry"), r.get("entry2")) if s.get("skip_past_tp1", True) else None
        last_problem = "prezzo non disponibile"
        while True:
            if turn["gate"].get("stop"):
                return turn["gate"]["stop"]
            q = await self._quote(order["symbol"])
            if not q and not (zone or spread_limit):
                # solo il controllo dello SL e il prezzo non si legge: entra come prima, non perdo il segnale
                self.ui.on_log("  → prezzo non disponibile: distanza dallo Stop Loss non controllata", "warn")
                return None
            if q:
                bid, ask, pt = q
                price = ask if buy else bid
                lo, hi = entry_window(buy, r.get("entry"), r.get("entry2"), sl, s, pt, zone=bool(zone), tps=tps)
                problems = []
                if lo is not None and price < lo or hi is not None and price > hi:
                    near_sl = sl and ((buy and lo is not None and price < lo) or (not buy and hi is not None and price > hi))
                    late = tp1 is not None and ((buy and price >= tp1 - pt / 2) or (not buy and price <= tp1 + pt / 2))
                    if near_sl:
                        dist = (price - sl) / (10 * pt) if buy else (sl - price) / (10 * pt)
                        problems.append(f"prezzo {price:g} oltre lo Stop Loss {sl:g}" if dist <= 0 else
                                        f"prezzo {price:g} a {dist:.0f} pips dallo Stop Loss "
                                        f"(minimo {s['min_sl_distance_pips']})")
                    elif late:
                        problems.append(f"prezzo {price:g} già oltre il primo TP {tp1:g}: segnale in ritardo")
                    elif two:
                        e1, e2 = sorted((r["entry"], r["entry2"]))
                        problems.append(f"prezzo {price:g} fuori dalla fascia {e1:g}–{e2:g}")
                    else:
                        problems.append(f"prezzo {price:g} lontano da quello del segnale ({r['entry']:g})")
                if spread_limit and pt and (ask - bid) > spread_limit * pt + pt / 2:
                    problems.append(f"spread {round((ask - bid) / pt)} punti (massimo {spread_limit})")
                if not problems:
                    if zone:
                        a, b = sorted((r["entry"], r["entry2"] if two else r["entry"]))
                        better = (buy and price < a) or (not buy and price > b)
                        margin = s["zone_margin_points"] * pt
                        if better and not (a - margin <= price <= b + margin):
                            self.ui.on_log(f"  → prezzo {price:g} migliore di quello del segnale: entro subito", "trade")
                        elif told:
                            self.ui.on_log(f"  → prezzo {price:g} " + ("nella fascia" if two else
                                                                       "vicino a quello del segnale") + ": entro", "trade")
                    elif told:
                        self.ui.on_log(f"  → prezzo {price:g}: entro", "trade")
                    return None
                last_problem = " e ".join(problems)
                if not told and wait:
                    self.ui.on_log(f"  → {last_problem}: aspetto fino a {wait} secondi", "trade")
                    told = True
                    # mentre aspetta, gli altri messaggi dei canali continuano a essere letti ed eseguiti
                    if self.lock is not None and self.lock.locked() and not turn["released"]:
                        self.lock.release()
                        turn["released"] = True
            if time.monotonic() >= deadline:
                return f"{last_problem}" + (f" anche dopo {wait} secondi: segnale lasciato perdere" if wait else "")
            await asyncio.sleep(0.5)

    # ================================================================ gestione
    def _find(self, ticket):
        for p in self.my_positions():
            if p["ticket"] == ticket:
                return "pos", p
        for o in self.my_orders():
            if o["ticket"] == ticket:
                return "ord", o
        return None, None

    def _point(self, symbol) -> float:
        info = (self.state or {}).get("symbols", {}).get(symbol)
        return info["point"] if info else 0.0

    async def _send(self, cmd, desc) -> str:
        s = self.settings.get()
        if s["dry_run"]:
            return f"[PROVA - non inviato] {desc}"
        err = self._ready(s, opening=False)
        if err:
            return f"NON eseguito {desc}: {err}"
        try:
            res = await self.bridge.send(cmd)
        except BridgeError as e:
            return f"ERRORE {desc}: {e}"
        if res.get("ok") == "1":
            return f"OK {desc}"
        return f"RIFIUTATO {desc}: {res.get('msg')} (codice {res.get('retcode')})"

    async def modify(self, tickets, sl=None, tp=None) -> list[str]:
        out = []
        for t in tickets:
            kind, it = self._find(int(t))
            if not it:
                out.append(f"ticket {t} non trovato")
                continue
            if sl is None and tp is None:
                continue
            self._last_modify[int(t)] = time.time()
            out.append(await self._send({"action": "MODIFY", "ticket": t, "sl": -1 if sl is None else sl,
                                         "tp": -1 if tp is None else tp},
                                        f"modifica {it['symbol']} #{t} SL {sl if sl is not None else '='} TP {tp if tp is not None else '='}"))
        return out

    async def breakeven(self, tickets, offset_points=None, channel: bool = False) -> list[str]:
        """SL a pareggio. channel=True (pareggi del canale e automatici: «SL a pareggio», «TP raggiunto», «chiudete
        metà e pareggio», dopo il TP1, dopo X punti): lo SL va ESATTAMENTE all'entrata scritta dal canale (vedi
        channel_be_level), anche se il programma è entrato più su o più giù, così non si chiude «a pareggio»
        quando il canale non l'ha fatto. Uno SL rimasto al pareggio del programma passa a quello del canale.
        offset_points: «SL a +20 pips» (dall'entrata del canale). Il bottone «pareggio»: entrata del programma."""
        out = []
        for t in tickets:
            kind, p = self._find(int(t))
            if kind != "pos":
                continue
            ps = self.pos_settings(p)
            pt = self._point(p["symbol"])
            sgn = 1 if p["side"] == "buy" else -1
            if channel:
                be, note = self._be_level(p, ps, offset_points)
            else:
                off = ps["be_offset_points"] if offset_points is None else offset_points
                be, note = p["price_open"] + sgn * off * pt, ""
            if be is None:
                out.append(note)
                continue
            prog_be = p["price_open"] + sgn * ps["be_offset_points"] * pt
            on_channel = note.startswith(f"#{t}: SL all'entrata del canale")
            back = on_channel and bool(p["sl"]) and abs(p["sl"] - prog_be) < pt / 2 and abs(p["sl"] - be) >= pt / 2
            if p["sl"] and not back and ((sgn > 0 and p["sl"] >= be) or (sgn < 0 and p["sl"] <= be)):
                out.append(f"#{t} già a pareggio o meglio (SL {p['sl']:g})")
                continue
            if note:
                out.append(note)
            out += await self.modify([t], sl=round(be, 8))
        return out or ["nessuna posizione da portare a pareggio"]

    def _be_level(self, p, ps, pips_pts=None) -> tuple[float | None, str]:
        """(livello del pareggio, nota per il registro). Di base esattamente l'entrata scritta dal canale (+ i pips di
        «SL a +20 pips»); se non si può (non scritta, letta male, prezzo già oltre) l'entrata del programma + il
        margine del pareggio, e la nota dice perché. None = nemmeno quella va bene (il prezzo è già oltre)."""
        t = p["ticket"]
        pt = self._point(p["symbol"])
        sgn = 1 if p["side"] == "buy" else -1
        prog = p["price_open"] + sgn * (ps["be_offset_points"] if pips_pts is None else pips_pts) * pt
        written, sl0 = self._written_entry(p)
        base, why = channel_be_level(p["side"], p["price_open"], written, sl0, ps)
        if base is not None:
            lv = base + sgn * (pips_pts or 0) * pt
            problem = level_problem("move_sl", p, lv)
            if problem is None:
                return lv, (f"#{t}: SL all'entrata del canale {lv:g} (il programma era entrato a "
                            f"{p['price_open']:g})")
            why = f"all'entrata del canale {lv:g} lo SL è {problem}"
        problem = level_problem("move_sl", p, prog)
        if problem is not None:
            return None, f"#{t}: pareggio non messo: {why}; all'entrata del programma {prog:g} lo SL è {problem}"
        if ps.get("be_price", "channel") == "channel":
            return prog, f"#{t}: pareggio all'entrata del programma {prog:g} ({why})"
        return prog, ""

    def _written_entry(self, p) -> tuple[float | None, float | None]:
        """(entrata scritta dal canale per questa posizione, SL del segnale): l'entrata del segnale o, per le entrate
        aggiunte dopo («aggiungi un'entrata a 3633»), quella del messaggio. None se non si sa."""
        k = self.db.key_for(p["ticket"], p.get("comment", ""))
        sig = self.db.get(k) if k is not None else None
        if not sig:
            return None, None
        add = (sig.get("add_entries") or {}).get(str(p["ticket"]))
        if add is None and p["ticket"] in (sig.get("add_tickets") or []):
            return None, None                   # entrata aggiunta di cui non si sa il prezzo: quella del programma
        written = add if add is not None else sig.get("entry")
        if written is None and add is None and sig.get("text"):
            try:            # segnale salvato senza entrata (letto in due messaggi, o dall'AI): la si rilegge dal testo
                r = parse_message(sig["text"], self.settings_for(sig.get("chat_id")), None)
                if r.get("kind") == "signal" and r.get("side") == sig.get("side"):
                    written = r.get("entry")
            except Exception:       # noqa: BLE001 - senza entrata scritta vale quella del programma
                written = None
        try:
            sl = float(sig["sl"]) if sig.get("sl") is not None else None
            return (float(written) if written else None), sl
        except (TypeError, ValueError):
            return None, None

    async def close(self, tickets, percent) -> list[str]:
        out = []
        for t in tickets:
            kind, p = self._find(int(t))
            if kind != "pos":
                out.append(f"posizione {t} non trovata")
                continue
            self._closed_here[int(t)] = time.time()
            vol = 0 if percent >= 100 else round(p["volume"] * percent / 100, 4)
            out.append(await self._send({"action": "CLOSE", "ticket": t, "volume": vol,
                                         "deviation": NO_SLIPPAGE_LIMIT},
                                        f"chiusura {percent:g}% {p['symbol']} #{t}"))
        return out or ["nessuna posizione"]

    async def cancel(self, tickets) -> list[str]:
        out = []
        for t in tickets:
            out.append(await self._send({"action": "CANCEL", "ticket": t}, f"cancella ordine #{t}"))
        return out or ["nessun ordine"]

    def settings_for(self, cid) -> dict:
        """Impostazioni generali con le personalizzazioni del canale."""
        return for_channel(self.settings.get(), cid)

    def pos_settings(self, p) -> dict:
        """Impostazioni del canale da cui è nata una posizione (generali se non si sa)."""
        k = self.db.key_for(p["ticket"], p.get("comment", ""))
        sig = self.db.get(k) if k else None
        return risk_mod.with_plan(self.settings_for(sig["chat_id"]), sig) if sig else self.settings.get()

    async def _cancel_orphan_adds(self):
        """Ordini pendenti delle entrate in più il cui segnale di partenza si è chiuso (TP, SL, «chiudete»):
        si cancellano subito, così non si aprono operazioni «a sorpresa» su un segnale finito."""
        orders = self.my_orders()
        if not orders:
            return
        positions = self.my_positions()
        for o in orders:
            k = self.db.key_for(o["ticket"], o["comment"])
            sig = self.db.get(k) if k else None
            adds = set((sig or {}).get("add_tickets") or [])
            if not sig or o["ticket"] not in adds:
                continue
            alive = [p for p in positions if self.db.key_for(p["ticket"], p["comment"]) == k]
            alive += [x for x in orders if x["ticket"] not in adds and self.db.key_for(x["ticket"], x["comment"]) == k]
            if alive:
                continue
            self.ui.on_log(f"Segnale #{k} chiuso: cancello l'ordine dell'entrata in più #{o['ticket']}", "ok")
            for x in await self.cancel([o["ticket"]]):
                self.ui.on_log(f"  → {x}", "trade")

    def _remember_expiry(self, key, ticket, minutes):
        """Scadenza di un ordine pendente, ricordata anche qui: se un «nuovo SL» del canale lo modifica, il ponte
        2.10 di MetaTrader gli toglie la scadenza (l'ordine resterebbe aperto per sempre)."""
        sig = self.db.get(key)
        if sig is None or not ticket:
            return
        sig.setdefault("expiry", {})[str(ticket)] = time.time() + float(minutes) * 60
        self.db.save()

    async def _expire_pending(self):
        """Ordini pendenti oltre la loro scadenza (con 30 secondi di margine): li cancella."""
        now = time.time()
        for o in self.my_orders():
            k = self.db.key_for(o["ticket"], o["comment"])
            exp = ((self.db.get(k) or {}).get("expiry") or {}).get(str(o["ticket"])) if k else None
            if not exp or now < exp + 30 or now - self._last_modify.get(-o["ticket"], 0) < 60:
                continue
            self._last_modify[-o["ticket"]] = now          # un tentativo al minuto, non a ogni secondo
            self.ui.on_log(f"Ordine pendente #{o['ticket']} scaduto: lo cancello", "ok")
            for x in await self.cancel([o["ticket"]]):
                self.ui.on_log(f"  → {x}", "trade")

    async def _auto_manage(self):
        try:
            await self._cancel_orphan_adds()
        except Exception:
            log.exception("entrate in più")
        try:
            await self._expire_pending()
        except Exception:
            log.exception("scadenza ordini")
        try:
            await self._manage_levels()
        except Exception:
            log.exception("gestione del rischio")
        positions = {p["ticket"]: p for p in self.my_positions()}
        # 1) TP preso su una posizione → pareggio sulle altre dello stesso segnale
        if self._prev_positions:
            for t, old in self._prev_positions.items():
                if t in positions or not old["tp"] or not self.pos_settings(old)["be_on_tp1"]:
                    continue
                if t in self._closed_here:
                    continue                          # l'ha chiusa il programma («prendete profitto»…): non è un TP
                pc, tp, sl = old["price_current"], old["tp"], old["sl"]
                # vicino al TP più che allo SL e all'entrata (chiusa da te a metà strada: non è un TP)
                hit_tp = abs(pc - tp) < abs(pc - sl) if sl else True
                hit_tp = hit_tp and abs(pc - tp) < abs(pc - old["price_open"])
                if not hit_tp:
                    continue
                k = self.db.key_for(t, old["comment"])
                if not k:
                    continue
                sig = self.db.get(k) or {}
                if sig.get("be_touched"):
                    continue                          # pareggio già messo quando il prezzo ha toccato il TP
                ps = self.pos_settings(old)
                lvs = [float(x) for x in (sig.get("tps") or []) if isinstance(x, (int, float)) and x]
                if int(ps.get("be_tp_n") or 1) > 1 and lvs:       # «dopo il TP2»: il TP1 non basta
                    buy = old["side"] == "buy"
                    lv = self._be_tp_level(lvs, buy, ps)
                    tol = (abs(float(ps.get("tp_adjust_points") or 0)) + 1) * (self._point(old["symbol"]) or 0.01)
                    if (tp < lv - tol) if buy else (tp > lv + tol):
                        continue
                others = [p["ticket"] for p in positions.values() if self.db.key_for(p["ticket"], p["comment"]) == k]
                if others:
                    self.ui.on_log(f"TP preso su #{t}: sposto a pareggio le altre posizioni del segnale #{k}", "ok")
                    await self._auto_be(k, others)
        prev, self._prev_positions = self._prev_positions, positions
        try:
            await self.rules.moves.watch(prev or {})          # regole del capo sul prezzo («quando torna all'entrata…»)
        except Exception:
            log.exception("regole sui trade aperti")
        # 2) pareggio dopo X punti e trailing stop
        for t, p in positions.items():
            if time.time() - self._last_modify.get(t, 0) < 5 or time.time() - self._closed_here.get(t, 0) < 5:
                continue
            s = self.pos_settings(p)
            pt = self._point(p["symbol"])
            if not pt:
                continue
            buy = p["side"] == "buy"
            gain = ((p["price_current"] - p["price_open"]) if buy else (p["price_open"] - p["price_current"])) / pt
            if s["be_after_points"] and gain >= s["be_after_points"]:
                be, note = self._be_level(p, s)
                if be is not None and (not p["sl"] or (buy and p["sl"] < be - pt / 2) or
                                       (not buy and p["sl"] > be + pt / 2)):
                    self.ui.on_log(f"#{t} {p['symbol']}: +{gain:.0f} punti, sposto SL a pareggio"
                                   + (f" ({note.split(': ', 1)[1]})" if note else ""), "ok")
                    for x in await self.modify([t], sl=round(be, 8)):
                        self.ui.on_log(f"  → {x}", "trade")
                    continue
            if s["trailing_points"] and gain > s["trailing_points"]:
                step = max(1, s["trailing_step_points"]) * pt
                new = p["price_current"] - s["trailing_points"] * pt if buy else p["price_current"] + s["trailing_points"] * pt
                better = (not p["sl"]) or (buy and new > p["sl"] + step) or (not buy and new < p["sl"] - step)
                if better:
                    self.ui.on_log(f"#{t} {p['symbol']}: trailing stop → SL {new:.5g}", "ok")
                    for x in await self.modify([t], sl=round(new, 8)):
                        self.ui.on_log(f"  → {x}", "trade")

    # ================================================================ pulsanti
    async def button(self, action: str, tickets: list[int] | None = None, percent: float = 100) -> list[str]:
        allp = [p["ticket"] for p in self.my_positions()]
        sel = tickets if tickets else allp
        if action == "close":
            out = await self.close(sel, percent)
            if not tickets and percent >= 100:      # «Chiudi 50%» non cancella gli ordini in attesa
                out += await self.cancel([o["ticket"] for o in self.my_orders()]) if self.my_orders() else []
            return out
        if action == "breakeven":
            return await self.breakeven(sel)
        return []

    def lab(self):
        """Il Claude delle prove («Prova un messaggio», «Prova adesso»): acceso quando serve, si chiude da solo."""
        from .claude_reader import ClaudeReader
        if self._claude_lab is None:
            c = ClaudeReader()
            c.find, c.make, c.rules = self.claude.find, self.claude.make, self.claude.rules
            self._claude_lab = c
            t = threading.Timer(180, self._close_lab)
            t.daemon = True
            t.start()
        return self._claude_lab

    def _close_lab(self):
        c, self._claude_lab = self._claude_lab, None
        if c is not None:
            c.close()

    def test_reading(self, text: str, settings: dict, cid=None) -> tuple[dict, str]:
        """Come verrebbe letto un messaggio, con Claude se è acceso (non esegue niente). Se non è un segnale Claude lo legge
        come se ci fosse un trade aperto (4.09): con niente di aperto, giustamente, ignorava tutto."""
        from .replay import example
        r = parse_message(text, settings, self.broker_symbols())
        if self.claude.mode(settings) == "off":
            return r, ""
        ctx = example(self, text, r, settings, cid, self.channels.get(cid) or "")[1]
        return self.lab().read(text, dict(settings, claude_timeout=40), ctx, r)

    def test_message(self, text: str, settings: dict, read=None, cid=None) -> str:
        from .replay import example
        r, note = read or self.test_reading(text, settings, cid)
        lines = [describe(r)] + ([f"Claude: {note}"] if note else [])
        if r["kind"] != "signal":
            tape, _ctx, what = example(self, text, parse_message(text, settings, self.broker_symbols()), settings, cid, self.channels.get(cid) or "")
            if tape is not None:
                did = re.sub(r"^Avrebbe (?:fatto: )?", "", tape.apply(r, text, time.time()))
                lines += [f"Cosa farebbe: {did[:1].upper() + did[1:]}", f"Trade d'esempio (finto): {what}"]
        if r["kind"] == "signal" and r["symbol"]:
            orders, why = self.plan_signal(r, dict(settings, dry_run=True, paused=False))
            if why:
                lines.append(f"Non verrebbe eseguito: {why}")
            for o in orders:
                lines.append("Verrebbe inviato: " + _desc(o))
            if float(settings.get("hustle_min_rr") or 0) > 0 and any(is_hustle(x) for x in self.channels.values()):
                low = self.call(self._ratio_stop(r, settings, "achustle"), timeout=10) if self.loop is not None and self.loop.is_running() else None
                lines.append("Se l'avesse scritto achustle: " + (f"non entrerei. {low[:1].upper() + low[1:]}" if low else
                                                                 "entrerei, il rapporto tra SL e TP va bene"))
        return "\n".join(lines)


def chosen_tps(s, tps: list) -> list:
    """I TP del segnale da copiare, con le scelte dell'utente («TP da copiare», solo il primo, solo l'ultimo…)."""
    if s.get("_pick"):                              # i TP scelti da Claude (risk.py)
        return [tps[i - 1] for i in s["_pick"] if i <= len(tps)] or tps[-1:]
    if tps:
        tps = [tps[i - 1] for i in picked_tps(s, len(tps))]
    mode = s["multi_tp_mode"]
    if mode == "first":
        return tps[:1]
    if mode == "last":
        return tps[-1:]
    if mode == "index" and tps:
        return [tps[min(max(1, s["tp_index"]) - 1, len(tps) - 1)]]
    return tps


def channel_be_level(side: str, fill: float, written: float | None, sl: float | None, s: dict):
    """Pareggio come il canale: (prezzo, "") = l'entrata SCRITTA nel segnale, esattamente quella, anche se il
    programma è entrato più su o più giù (per esempio nel margine); (None, motivo) = si usa l'entrata del programma.
    L'entrata scritta vale se c'è, sta dalla parte giusta dello SL del segnale e non è più lontana dall'entrata del
    programma di quanto lo è lo SL (altrimenti è un errore di lettura). Con i segnali invertiti: il programma."""
    if s.get("be_price", "channel") != "channel":
        return None, "impostazione «al prezzo del programma»"
    if s.get("reverse"):
        return None, "segnali invertiti"
    if not written or not fill:
        return None, "il canale non ha scritto il prezzo di entrata"
    buy = side == "buy"
    if sl is not None and ((buy and written <= sl) or (not buy and written >= sl)):
        return None, f"entrata del canale {written:g} oltre lo SL {sl:g} (letta male?)"
    room = abs(fill - sl) if sl is not None else fill * 0.01
    if abs(written - fill) > room:
        return None, f"entrata del canale {written:g} troppo lontana da quella del programma (letta male?)"
    return written, ""


def level_problem(kind: str, it: dict, level: float) -> str | None:
    """Un nuovo SL/TP del canale ha senso per questa posizione (o ordine)? Ritorna il motivo se no.
    SL dalla parte giusta del prezzo (altrimenti chiuderebbe subito o verrebbe rifiutato) e non più lontano del 5%
    (protegge dagli errori di battitura, es. «SL 499» invece di «4990»)."""
    if "price_current" in it:
        side, ref = it["side"], it["price_current"]
    else:
        side, ref = ("buy" if "BUY" in str(it.get("type", "")).upper() else "sell"), it.get("price")
    if not ref or level is None or level <= 0:
        return "prezzo non disponibile" if not ref else "livello non valido"
    if abs(level - ref) / ref > 0.05:
        return f"troppo lontano dal prezzo {ref:g}: errore di battitura?"
    if kind == "move_sl" and ((side == "buy" and level >= ref) or (side == "sell" and level <= ref)):
        return f"dalla parte sbagliata del prezzo {ref:g}: chiuderebbe subito"
    if kind == "move_tp" and ((side == "buy" and level <= ref) or (side == "sell" and level >= ref)):
        return f"dalla parte sbagliata del prezzo {ref:g}"
    return None


def _opened_after(sig: dict, ts: float) -> bool:
    try:
        return dt.datetime.fromisoformat(sig["time"]).timestamp() > ts
    except (KeyError, TypeError, ValueError):
        return False


def _base(sym: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (sym or "").upper().split(".")[0])


def _desc(o: dict) -> str:
    vol = f"lotti {o['volume']:g}" if o["volume"] else f"rischio {o['risk_money']:g}"
    entry = "a mercato" if o["otype"] == "MARKET" else f"a {o['price']:g}"
    sl = f"{o['sl']:g}" if o["sl"] else (f"{o['sl_points']} punti" if o["sl_points"] else "nessuno")
    tp = f"{o['tp']:g}" if o["tp"] else (f"{o['tp_points']} punti" if o["tp_points"] else "nessuno")
    return f"{o['side']} {o['otype']} {o['symbol']} {vol} {entry}, SL {sl}, TP {tp}"
