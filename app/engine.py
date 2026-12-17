"""Motore: collega Telegram, il lettore dei messaggi, le impostazioni e MetaTrader 5."""
from __future__ import annotations

import asyncio
import collections
import datetime as dt
import json
import logging
import re
import threading
import time
from pathlib import Path

from .bridge import Bridge, BridgeError, find_common_files_dir
from .config import DATA_DIR
from . import ai_reader
from .parser import (LEVELS_WAIT, complete_signal, describe, entry_window, find_duplicate, fingerprint, first_tp,
                     parse_message)
from .settings import SettingsStore, for_channel, picked_tps, split_words

log = logging.getLogger("engine")


# nessun limite di scostamento all'esecuzione: l'ordine non viene mai rifiutato per lo slippage
# (se succede, arriva solo un avviso in Attività)
NO_SLIPPAGE_LIMIT = 100000
# segnale arrivato con più di 15 minuti di ritardo (Mac in stop, connessione caduta): il prezzo è già andato,
# non si apre più. Messaggio vecchio modificato dal canale dopo 30 minuti: non si esegue come nuovo
LATE_SIGNAL = 15 * 60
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
            "entry": parsed.get("entry"),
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
        from .hunter import Hunter
        self.hunter = Hunter(self)          # cerca canali nuovi, li prova col Radar e propone solo quelli buoni
        self.ai = ai_reader.AIReader(self)  # Lettore AI: lavora insieme al lettore (solo se c'è una chiave)
        self._turns: dict = {}              # turno di ogni canale: i suoi messaggi si eseguono nell'ordine di arrivo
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
        self._prev_positions: dict[int, dict] = {}
        self._last_modify: dict[int, float] = {}
        self._seen: dict = {}   # impronte dei messaggi recenti (protezione dai doppi)
        self.journal: collections.deque = collections.deque(maxlen=80)   # ultimi messaggi e cosa ne è stato
        # segnali arrivati senza Stop Loss («GOLD BUY NOW»): aspettano SL e TP nel messaggio dopo del canale
        self.waiting: dict = {}
        # «GOLD BUY NOW» senza livelli con «entra subito»: posizioni già aperte con SL provvisorio che aspettano SL e
        # TP del canale (canale → segnale, lato, quando)
        self.instant: dict = {}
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
        asyncio.create_task(self._state_loop())
        asyncio.create_task(self.assistant.run())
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
                    self._track_day()
                    if (self.state or {}).get("ea_version", 210) < 210 and not getattr(self, "_old_ea_told", False):
                        self._old_ea_told = True          # una volta sola: il ponte funziona, mancano solo le novità
                        self.ui.on_log("Il ponte in MetaTrader è di una versione precedente: funziona, ma per vedere "
                                       "su Telegram il nome del conto, la leva e gli screenshot di MetaTrader "
                                       "reinstallalo (Impostazioni → MetaTrader → «Installa il ponte», poi «Compila» "
                                       "in MetaEditor).", "info")
                    await self._auto_manage()
                    try:
                        await self.notifier.tick()       # notifiche: chiusure e riepilogo serale
                    except Exception:
                        log.exception("notifiche")
                    if tick % 60 == 30:
                        self._hunt_weekly()
                self.ui.on_status(self.status_snapshot())
            except Exception:
                log.exception("errore ciclo stato")
            try:
                await self.keeper.tick(self.mt5_connected())
            except Exception:
                log.exception("controllo di MetaTrader")
            await asyncio.sleep(1)

    def _hunt_weekly(self):
        """La domenica (mercati chiusi: non disturba la copia) il cacciatore cerca canali nuovi, una volta a settimana."""
        s = self.settings.get()
        now = dt.datetime.now()
        if not s.get("hunter_auto", True) or now.weekday() != 6 or now.hour < 10 or not self.tg_authorized:
            return
        last = float(self.hunter.state.get("last_auto", 0) or 0)
        if time.time() - last < 6 * 86400 or self.hunter.running:
            return
        self.hunter.state["last_auto"] = time.time()
        self.hunter.save()
        t = asyncio.ensure_future(self.hunt(chat=False))
        self._bg = getattr(self, "_bg", set())
        self._bg.add(t)
        t.add_done_callback(self._bg.discard)

    async def hunt(self, progress=lambda text: None, chat=False):
        """Un giro del cacciatore; i risultati arrivano su Telegram (e nel registro dell'app)."""
        from .hunter import found_text, summary_text
        try:
            res = await self.hunter.run(progress)
        except Exception as e:      # noqa: BLE001
            log.exception("cacciatore")
            res = {"error": str(e)}
        if res.get("error") and not chat:
            self.ui.on_log(f"Cacciatore di canali: {res['error']}", "warn")
            return res
        self.ui.on_log(f"Cacciatore di canali: {len(res.get('found', []))} canali nuovi buoni su "
                       f"{res.get('candidates', 0)} trovati", "info")
        for c, rep in res.get("found", []):
            self.ui.on_log(f"  ✨ {c['name']} ({c['source']})", "ok")
        await self.notifier.send(summary_text(res))
        for c, rep, why in [(c, r, "") for c, r in res.get("found", [])] + list(res.get("almost", [])):
            await self.notifier.send(found_text(c, rep, why), buttons=[[
                {"text": "📡 Mettilo nel Radar", "callback_data": f"u:a:{c['id']}"},
                {"text": "🚫 Non mi interessa", "callback_data": f"u:x:{c['id']}"}]])
        return res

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
        if day.get("date") != today:
            day = {"date": today, "start_equity": acc["equity"]}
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
        # turno del canale: se un messaggio aspetta il Lettore AI, quelli dopo dello STESSO canale lo aspettano
        # (restano nell'ordine giusto); gli altri canali non aspettano niente
        prev = self._turns.get(cid)
        me = (asyncio.Event(), asyncio.Event())          # (è il suo turno di esecuzione, ha finito)
        self._turns[cid] = me
        try:
            if prev is not None:
                await prev[0].wait()
            s = self.settings_for(cid)
            r = parse_message(text, s, self.broker_symbols())
            first, note = r, None
            if self._ai_wanted(r, text, s, cid, m, edited):
                if prev is not None:
                    await prev[1].wait()                 # l'AI deve vedere anche ciò che ha fatto il messaggio prima
                r, note = await self.ai.review(r, text, s, self._ai_context(cid, m, s), self.broker_symbols())
            async with self.lock:
                me[0].set()
                await self._execute(m, cid, edited, text, s, first, r, note)
        finally:
            me[0].set()
            me[1].set()
            if self._turns.get(cid) is me:
                del self._turns[cid]

    async def _execute(self, m, cid, edited, text, s, first, r, note):
        """Esegue il messaggio già letto (dal lettore e, se serve, dal Lettore AI)."""
        channel = self.channels.get(cid, str(cid))
        self.ui.on_log(f"[{channel}] {'messaggio MODIFICATO' if edited else 'nuovo messaggio'}:\n{text}", "msg")
        self.ui.on_log(f"Lettura: {describe(first)}", "ai")
        if note:
            self.ui.on_log(f"Lettore AI: {note}", "ai")
            if r.get("ai") in ("fix", "found", "veto"):
                self.ui.on_log(f"Lettura finale: {describe(r)}", "ai")
        age = _msg_age(m)
        if age is not None:
            r["_t"] = time.time() - age            # quando il canale l'ha mandato
        skip = self._skip_reason(r, cid, m.id, age, edited)
        if skip:
            results = [skip]
        else:
            try:
                results = await self.process(r, s, cid, channel, m.id, getattr(m, "reply_to_msg_id", None), text,
                                             edited)
            except Exception as e:
                log.exception("errore elaborazione")
                results = [f"errore: {e}"]
            if r["kind"] not in ("none", "ignore"):
                self.done_msgs[(cid, m.id)] = r["kind"]
                while len(self.done_msgs) > 2000:
                    self.done_msgs.popitem(last=False)
        for x in results:
            self.ui.on_log(f"  → {x}", "trade")
        # diario degli ultimi messaggi (solo lettura: serve all'assistente per rispondere ai «perché?»)
        self.journal.append({"t": time.time(), "channel": channel, "text": text[:600], "kind": r.get("kind"),
                             "reading": describe(r) + (f" · Lettore AI: {note}" if note else ""),
                             "results": list(results), "edited": edited, "cid": cid, "msg_id": m.id})

    # ---------------------------------------------------------------- Lettore AI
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

    def _ai_wanted(self, r, text, s, cid, m, edited) -> bool:
        """Serve la seconda lettura dell'AI? Mai senza chiave, mai per i segnali completi (si aprono subito)."""
        try:
            if not self.ai.available(s):
                return False
            age = _msg_age(m)
            if age is not None and age > ai_reader.OLD_MESSAGE:
                return False                           # messaggi recuperati in ritardo: niente richieste
            if edited and (cid, m.id) in self.done_msgs:
                return False
            w = self.waiting.get(cid)
            waiting = bool(w) and time.time() - w["t"] <= LEVELS_WAIT
            return ai_reader.worth_asking(r, text, s, bool(self._channel_signals(cid)), waiting)
        except Exception as e:  # noqa: BLE001 - il Lettore AI non deve mai fermare la copia
            log.warning("lettore AI: %s", e)
            return False

    def _ai_context(self, cid, m, s) -> dict:
        """Quello che serve all'AI per capire il messaggio: operazioni aperte del canale, segnale che aspetta SL e
        TP, messaggio a cui risponde, ultimi messaggi del canale."""
        sigs = sorted(self._channel_signals(cid).values(), key=lambda x: -x["id"])[:8]
        ctx = {"channel": self.channels.get(cid, str(cid)), "trades": sigs,
               "symbols": {x["symbol"] for x in sigs if x.get("symbol")}}
        if s.get("default_symbol"):
            ctx["symbols"].add(s["default_symbol"].strip().upper())
        w = self.waiting.get(cid)
        if w and time.time() - w["t"] <= LEVELS_WAIT:
            ctx["waiting"] = {"text": w["text"], "ago": int(time.time() - w["t"])}
            if w["r"].get("symbol"):
                ctx["symbols"].add(w["r"]["symbol"])
        mine = [j for j in self.journal if j.get("cid") == cid]
        ctx["recent"] = [(dt.datetime.fromtimestamp(j["t"]).strftime("%H:%M"), j["text"]) for j in mine[-6:]]
        reply_id = getattr(m, "reply_to_msg_id", None)
        if reply_id:
            _k, sig = self.db.by_message(cid, reply_id)
            if sig:
                ctx["reply"] = sig.get("text", "")
            else:
                ctx["reply"] = next((j["text"] for j in reversed(mine) if j.get("msg_id") == reply_id), None)
        return ctx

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

    async def process(self, r, s, cid, channel, msg_id, reply_id, text, edited) -> list[str]:
        kind = r["kind"]
        if kind == "signal":
            key, existing = self.db.by_message(cid, msg_id)
            if existing and edited:
                return await self._update_from_edit(r, existing)
            if existing:
                return ["segnale già eseguito"]
            if not r["symbol"]:
                return ["simbolo non riconosciuto: aggiungilo in Impostazioni → Orari e simboli → Nomi alternativi"]
            dup = self._duplicate(fingerprint(r), s, edited)
            if dup:
                return [dup]
            inst = self.instant.get(cid)
            if inst and time.time() - inst["t"] <= LEVELS_WAIT:
                bare = r["sl"] is None and not r.get("sl_pips") and not r["tps"] and not r.get("tp_pips")
                if bare and r["side"] == inst["side"]:
                    return [f"già entrato al «{inst['side'].upper()} NOW» di prima: aspetto SL e TP del canale"]
                if not bare and r["side"] == inst["side"] and (r["sl"] is not None or r.get("sl_pips")):
                    self.instant.pop(cid, None)
                    self.waiting.pop(cid, None)
                    return await self._complete_instant(inst, r, s, msg_id, text)
            self.waiting.pop(cid, None)              # un segnale nuovo prende il posto di quello in attesa
            if r["sl"] is None and not r.get("sl_pips") and s["no_sl_mode"] == "ignore" and not s["reverse"] \
                    and s.get("instant_entry", True) and not r["tps"] and not r.get("tp_pips") \
                    and r.get("sl_invalid") is None and r.get("tp_invalid") is None \
                    and r.get("order_type", "market") == "market":
                return await self._open_instant(r, s, cid, channel, msg_id, text)
            if r["sl"] is None and not r.get("sl_pips") and s["no_sl_mode"] == "ignore" and not s["reverse"]:
                # «GOLD BUY NOW»: molti canali mandano SL e TP subito dopo, in un altro messaggio
                self.waiting[cid] = {"t": time.time(), "r": dict(r), "msg_id": msg_id, "text": text}
                return [f"segnale senza Stop Loss: aspetto {LEVELS_WAIT // 60} minuti che il canale mandi SL e TP "
                        "nel messaggio dopo (se non arrivano non apro niente)"]
            key = self.db.new(channel, cid, msg_id, text, r)
            return await self.open_signal(r, s, key)
        if kind in ("none", "ignore"):
            return []
        inst = self.instant.get(cid)
        if inst and kind == "levels" and time.time() - inst["t"] <= LEVELS_WAIT and reply_id in (None, inst["msg_id"]):
            self.instant.pop(cid, None)
            self.waiting.pop(cid, None)
            r2 = dict(r, kind="signal", side=inst["side"], symbol=r.get("symbol") or inst["symbol"])
            return await self._complete_instant(inst, r2, s, msg_id, text)
        w = self.waiting.get(cid)
        if w and kind in ("levels", "move_sl"):
            age = time.time() - w["t"]
            if age <= LEVELS_WAIT and reply_id in (None, w["msg_id"]):
                self.waiting.pop(cid, None)
                r2, why = complete_signal(w["r"], r)
                if why:
                    return [f"livelli per il segnale senza SL non validi ({why}): non apro niente"]
                key = self.db.new(channel, cid, w["msg_id"], w["text"] + "\n" + text, r2)
                return ["segnale completato con SL e TP del messaggio dopo"] + await self.open_signal(r2, s, key)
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
        dup = self._duplicate(fingerprint(r, cid, reply_id), s, edited)
        if dup:
            return [dup]
        targets = self._targets(cid, reply_id, r.get("symbol"), s, before=r.get("_t"), keys=r.get("_ai_keys"))
        pos = [t for t in targets if t[0] == "pos"]
        ords = [t for t in targets if t[0] == "ord"]
        if r.get("at_tp") and kind in ("breakeven", "partial", "close"):
            return await self._add_rule(r, s, targets, text)
        if kind == "close_at":
            return await self._close_at(r, s, pos)
        if kind == "cancel":
            if not s["follow_cancel"]:
                return ["'cancella' del canale disattivato nelle impostazioni"]
            return await self.cancel([o[1]["ticket"] for o in ords]) if ords else ["nessun ordine pendente da cancellare"]
        if not targets:
            return ["nessuna operazione aperta a cui applicare il messaggio"]
        if kind == "breakeven":
            if not s["follow_breakeven"]:
                return ["'SL a pareggio' del canale disattivato nelle impostazioni"]
            off = int(round(r["be_offset_pips"] * 10)) if r.get("be_offset_pips") else None   # «SL a +20 pips»
            return await self.breakeven([p[1]["ticket"] for p in pos], offset_points=off, channel=True, smart=True)
        if kind in ("move_sl", "move_tp"):
            what = "SL" if kind == "move_sl" else "TP"
            if not s["follow_move_sl" if kind == "move_sl" else "follow_move_tp"]:
                return [f"'nuovo {what}' del canale disattivato nelle impostazioni"]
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
            return out or [f"nuovo {what} {level:g}: nessuna posizione da cambiare"]
        if kind == "add_entry":
            return await self._add_entry(r, s, targets)
        if kind == "close":
            if not s["follow_close"]:
                return ["'chiudete' del canale disattivato nelle impostazioni"]
            out = await self.close([p[1]["ticket"] for p in pos], 100)
            if ords:
                out += await self.cancel([o[1]["ticket"] for o in ords])
            return out
        if kind == "partial":
            if not s["follow_partial"]:
                return ["'chiusura parziale' del canale disattivata nelle impostazioni"]
            if r.get("worst"):
                out = await self._close_worst(pos, r, s)
            else:
                pos_ok, out = self._in_profit(pos, r)
                if pos_ok:
                    out += await self.close([p[1]["ticket"] for p in pos_ok], r.get("percent") or s["partial_percent"])
            if r.get("also_breakeven") and s["follow_breakeven"]:
                await asyncio.sleep(1.2)
                self.state = self.bridge.read_state() if self.bridge else self.state
                out += await self.breakeven([p[1]["ticket"] for p in pos], channel=True, smart=True)
            elif r.get("also_new_sl") is not None and s["follow_move_sl"]:
                # «Close half and move SL to 2350»: anche il nuovo SL sulla parte che resta
                await asyncio.sleep(1.2)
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
            if act in ("breakeven", "partial_be"):
                if out:
                    await asyncio.sleep(1.2)
                    self.state = self.bridge.read_state() if self.bridge else self.state
                out += await self.breakeven([p[1]["ticket"] for p in pos], channel=True)
            return out or ["impostato: non fare nulla al 'TP raggiunto'"]
        return []

    # ---------------------------------------------------------------- entrata subito e istruzioni condizionate
    def _typical_levels(self, cid, symbol) -> tuple[float | None, int]:
        """Dai segnali completi più recenti dello stesso canale: distanza tipica entrata-SL (mediana) e quanti TP
        mette di solito. (None, 0) se non ce ne sono."""
        dists, counts = [], []
        for k in sorted(self.db.data["signals"], key=int, reverse=True):
            sg = self.db.data["signals"][k]
            if sg.get("chat_id") != cid or sg.get("instant"):
                continue
            if symbol and sg.get("symbol") and _base(sg["symbol"])[:6] != _base(symbol)[:6]:
                continue
            try:
                e, sl = float(sg.get("entry") or 0), float(sg.get("sl") or 0)
            except (TypeError, ValueError):
                continue
            if e and sl and abs(e - sl) / e < 0.05:
                dists.append(abs(e - sl))
                counts.append(len(sg.get("tps") or []))
            if len(dists) >= 15:
                break
        if not dists:
            return None, 0
        dists.sort()
        counts.sort()
        return dists[len(dists) // 2], counts[len(counts) // 2]

    async def _open_instant(self, r, s, cid, channel, msg_id, text) -> list[str]:
        """«GOLD BUY NOW» senza livelli: si entra subito a mercato con uno SL provvisorio (la distanza entrata-SL
        tipica degli ultimi segnali del canale, o lo «SL predefinito») e senza TP. Quando il canale manda il segnale
        completo (di solito entro un minuto o due) le posizioni prendono il SUO SL e i SUOI TP (_complete_instant)."""
        sym = self.resolve_symbol(r.get("symbol") or "") or r.get("symbol")
        pt = self._point(sym) if sym else 0.0
        if not pt and sym and self.bridge is not None and not s["dry_run"]:
            q = await self._quote(sym)                 # simbolo senza posizioni aperte: il punto lo dice MetaTrader
            pt = (q[2] if q else 0.0) or 0.0
        dist, n_tps = self._typical_levels(cid, r.get("symbol"))
        pts = int(round(dist / pt)) if dist and pt else int(s["default_sl_points"])
        pts = max(pts, 1)
        r2 = dict(r, sl=None, sl_pips=pts / 10, tps=[], tp_pips=[0.0] * max(1, n_tps), entry=None, entry2=None,
                  order_type="market", info="entrata subito al «buy/sell now», SL provvisorio")
        key = self.db.new(channel, cid, msg_id, text, dict(r2, entry=r.get("entry")))
        sig = self.db.get(key)
        sig["instant"] = True
        self.db.save()
        self.instant[cid] = {"t": time.time(), "key": key, "side": r["side"], "symbol": r.get("symbol"),
                             "msg_id": msg_id}
        out = await self.open_signal(r2, s, key)
        if sig.get("tickets") or (s["dry_run"] and not any(x.startswith("NON eseguito") for x in out)):
            head = (f"«{r['side'].upper()} NOW» senza livelli: entro subito a mercato con SL provvisorio a {pts} punti "
                    f"({'distanza tipica dei segnali del canale' if dist else 'SL predefinito'}) e senza TP; appena "
                    "il canale manda SL e TP li metto quelli giusti")
            return [head] + out
        # niente aperto (bloccato, limiti…): si aspetta il segnale completo come prima
        if self.instant.get(cid, {}).get("key") == key:
            self.instant.pop(cid, None)
        self.waiting[cid] = {"t": time.time(), "r": dict(r), "msg_id": msg_id, "text": text}
        return out + [f"aspetto {LEVELS_WAIT // 60} minuti che il canale mandi SL e TP"]

    async def _complete_instant(self, inst, r, s, msg_id, text) -> list[str]:
        """Il segnale completo dopo il «BUY NOW»: le posizioni già aperte prendono il suo SL e i suoi TP (nello stesso
        ordine di «TP da copiare»: la prima il primo TP scelto…). Se il prezzo è già oltre lo SL del canale la
        posizione si chiude (il canale sarebbe già fuori)."""
        key = inst["key"]
        sig = self.db.get(key) or {}
        tickets = [t for t in (sig.get("tickets") or []) if self._find(t)[0] == "pos"]
        sl = r.get("sl")
        tps = list(r.get("tps") or [])
        if tps:
            tps = [tps[i - 1] for i in picked_tps(s, len(tps))]
            mode = s["multi_tp_mode"]
            if mode == "first":
                tps = tps[:1]
            elif mode == "last":
                tps = tps[-1:]
            elif mode == "index":
                tps = [tps[min(max(1, s["tp_index"]) - 1, len(tps) - 1)]]
        sig.update(sl=sl, tps=list(r.get("tps") or []), entry=r.get("entry"), instant=False,
                   text=(sig.get("text", "") + "\n" + text)[:1500])
        if r.get("entry2") is not None:
            sig["entry2"] = r["entry2"]
        sig.setdefault("extra_msgs", []).append(msg_id)
        self.db.save()
        out = ["segnale completo arrivato: metto SL e TP del canale sulle posizioni aperte al «NOW»"]
        if not tickets:
            return out + ["nessuna posizione aperta al «NOW» (già chiusa?): niente da completare"]
        if sl is None and r.get("sl_pips"):
            sl = None                                  # SL in pips: resta quello provvisorio
        for i, t in enumerate(tickets):
            _k, p = self._find(t)
            tp = tps[min(i, len(tps) - 1)] if tps else None
            new_sl = sl
            if new_sl is not None:
                why = level_problem("move_sl", p, new_sl)
                if why and "parte sbagliata" in why:
                    out.append(f"#{t}: il prezzo è già oltre lo SL del canale {new_sl:g}: chiudo la posizione")
                    out += await self.close([t], 100)
                    continue
                if why:
                    out.append(f"#{t}: SL {new_sl:g} non messo ({why}), resta quello provvisorio")
                    new_sl = None
            if tp is not None and "parte sbagliata" in (level_problem("move_tp", p, tp) or ""):
                out.append(f"#{t}: TP {tp:g} già superato: chiudo la posizione in profitto")
                out += await self.close([t], 100)
                continue
            out += await self.modify([t], sl=new_sl, tp=tp)
        return out

    def _in_profit(self, pos, r) -> tuple[list, list[str]]:
        """«Take some profits», «milk profits»: si prende profitto solo dalle posizioni in guadagno. Chiudere una parte
        di una posizione in perdita non è «prendere profitto» (il programma magari è entrato peggio del canale):
        quelle restano come sono, con il loro SL. Gli altri parziali («close half») valgono per tutte."""
        if not r.get("profits"):
            return pos, []
        ok, notes = [], []
        for k_, p in pos:
            sgn = 1 if p["side"] == "buy" else -1
            if (p["price_current"] - p["price_open"]) * sgn > 0:
                ok.append((k_, p))
            else:
                notes.append(f"#{p['ticket']}: in perdita (entrata {p['price_open']:g}, prezzo {p['price_current']:g}): "
                             "«prendere profitto» qui non ha senso, la lascio com'è")
        if not ok and not notes:
            notes.append("nessuna posizione")
        return ok, notes

    async def _close_worst(self, pos, r, s) -> list[str]:
        """«Close worst entries»: si chiudono per intero le posizioni peggiori (BUY: entrate più alte; SELL: più
        basse; a parità quelle col TP più vicino), circa la metà (o quante ne dice il messaggio). Con una sola
        posizione se ne chiude una parte."""
        items = [p[1] for p in pos]
        if not items:
            return ["nessuna posizione da chiudere"]
        pct = r.get("percent") or 50
        if len(items) == 1:
            return await self.close([items[0]["ticket"]], pct)

        def order(p):
            worse = -p["price_open"] if p["side"] == "buy" else p["price_open"]
            near = abs((p.get("tp") or 0) - p["price_current"]) if p.get("tp") else float("inf")
            return (worse, near)
        items.sort(key=order)
        n = r.get("worst_n") or int(len(items) * pct / 100 + 0.5)
        n = max(1, min(n, len(items) - 1)) if not r.get("worst_n") else max(1, min(n, len(items)))
        pick = items[:n]
        out = [f"chiudo le {n} posizioni peggiori su {len(items)}: "
               + ", ".join(f"#{p['ticket']} (entrata {p['price_open']:g})" for p in pick)]
        return out + await self.close([p["ticket"] for p in pick], 100)

    async def _close_at(self, r, s, pos) -> list[str]:
        """«If it hits 4972 I'll close everything»: il canale chiude tutto se il prezzo arriva lì. Dalla parte della
        perdita diventa lo SL (solo se è più stretto di quello che c'è), dalla parte del profitto il TP (solo per le
        posizioni col TP più lontano). Lo fa MetaTrader, anche a programma chiuso."""
        if not s["follow_close"]:
            return ["'chiudete' del canale disattivato nelle impostazioni"]
        lv = r.get("new_sl")
        if lv is None or not pos:
            return ["nessuna posizione aperta a cui applicare il messaggio"]
        out = []
        for _k, p in pos:
            buy = p["side"] == "buy"
            loss_side = (lv < p["price_current"]) if buy else (lv > p["price_current"])
            if loss_side:
                if p.get("sl") and ((buy and p["sl"] >= lv) or (not buy and p["sl"] <= lv)):
                    out.append(f"#{p['ticket']}: SL {p['sl']:g} già più stretto di {lv:g}, lo lascio")
                    continue
                why = level_problem("move_sl", p, lv)
                if why:
                    out.append(f"#{p['ticket']}: chiusura a {lv:g} non messa ({why})")
                    continue
                out.append(f"#{p['ticket']}: chiude tutto a {lv:g} → SL a {lv:g}")
                out += await self.modify([p["ticket"]], sl=lv)
            else:
                if p.get("tp") and ((buy and p["tp"] <= lv) or (not buy and p["tp"] >= lv)):
                    out.append(f"#{p['ticket']}: TP {p['tp']:g} arriva prima di {lv:g}, lo lascio")
                    continue
                why = level_problem("move_tp", p, lv)
                if why:
                    out.append(f"#{p['ticket']}: chiusura a {lv:g} non messa ({why})")
                    continue
                out.append(f"#{p['ticket']}: chiude tutto a {lv:g} → TP a {lv:g}")
                out += await self.modify([p["ticket"]], tp=lv)
        return out

    async def _add_rule(self, r, s, targets, text) -> list[str]:
        """«At TP1 close worst entries», «Once we hit TP2 set breakeven»: l'istruzione si ricorda sul segnale e si
        esegue quando il prezzo arriva a quel TP (_run_rules). Se il prezzo c'è già, subito."""
        n = int(r["at_tp"])
        keys = {}
        for _k, it in targets:
            if _k != "pos":
                continue
            key = self.db.key_for(it["ticket"], it.get("comment", ""))
            if key is not None:
                keys.setdefault(key, []).append(it)
        if not keys:
            return ["nessuna posizione aperta a cui applicare il messaggio"]
        out = []
        act = {k: v for k, v in r.items() if k in ("kind", "percent", "worst", "worst_n", "also_breakeven",
                                                    "be_offset_pips", "profits")}
        for key, its in keys.items():
            sig = self.db.get(key) or {}
            tps = [float(x) for x in (sig.get("tps") or []) if isinstance(x, (int, float)) and x]
            if len(tps) < n:
                out.append(f"segnale #{key}: non ha il TP{n}, istruzione ignorata")
                continue
            lv = tps[n - 1]
            # le posizioni che si chiudono da sole al TP{n} o prima fanno già la «presa di profitto» di quel momento
            covered = any((self._tp_slot(it, sig) or 99) <= n for it in its)
            rule = {"tp_n": n, "level": lv, "r": act, "text": text[:200], "covered": covered, "t": time.time()}
            buy = its[0]["side"] == "buy"
            now = its[0]["price_current"]
            if (buy and now >= lv) or (not buy and now <= lv):
                out.append(f"il prezzo è già al TP{n} ({lv:g}): eseguo subito")
                out += await self._do_rule(key, rule, s)
                continue
            sig.setdefault("rules", []).append(rule)
            self.db.save()
            out.append(f"ricordato sul segnale #{key}: quando il prezzo arriva al TP{n} ({lv:g}) → "
                       + describe(dict(act, at_tp=None, kind=act["kind"])).replace("Gestione: ", ""))
        return out

    async def _do_rule(self, key, rule, s) -> list[str]:
        act = dict(rule["r"])
        kind = act.get("kind")
        sig = self.db.get(key) or {}
        pos = [("pos", p) for p in self.my_positions() if self.db.key_for(p["ticket"], p["comment"]) == key]
        if not pos:
            return ["nessuna posizione ancora aperta"]
        out = []
        if kind == "close":
            if not s["follow_close"]:
                return ["'chiudete' del canale disattivato nelle impostazioni"]
            return await self.close([p[1]["ticket"] for p in pos], 100)
        if kind == "partial":
            if not s["follow_partial"]:
                out.append("'chiusura parziale' del canale disattivata nelle impostazioni")
            elif rule.get("covered"):
                out.append(f"presa di profitto al TP{rule['tp_n']}: già fatta dalla posizione che si chiude a quel TP")
            elif act.get("worst"):
                out += await self._close_worst(pos, act, s)
            else:
                pos_ok, notes = self._in_profit(pos, act)
                out += notes
                if pos_ok:
                    out += await self.close([p[1]["ticket"] for p in pos_ok], act.get("percent") or s["partial_percent"])
            if not act.get("also_breakeven"):
                return out
        if s["follow_breakeven"]:
            if out:
                await asyncio.sleep(1.2)
                self.state = self.bridge.read_state() if self.bridge else self.state
            left = [p["ticket"] for p in self.my_positions() if self.db.key_for(p["ticket"], p["comment"]) == key]
            out += await self.breakeven(left, channel=True, smart=True)
        else:
            out.append("'SL a pareggio' del canale disattivato nelle impostazioni")
        return out

    async def _run_rules(self):
        """Istruzioni «al TP…» ricordate: si eseguono quando il prezzo arriva a quel TP."""
        positions = self.my_positions()
        if not positions:
            return
        by_key: dict = {}
        for p in positions:
            k = self.db.key_for(p["ticket"], p["comment"])
            if k is not None:
                by_key.setdefault(k, []).append(p)
        for key, ps in by_key.items():
            sig = self.db.get(key)
            if not sig or not sig.get("rules"):
                continue
            buy = ps[0]["side"] == "buy"
            px = ps[0]["price_current"]
            due = [x for x in sig["rules"] if (buy and px >= x["level"]) or (not buy and px <= x["level"])]
            if not due:
                continue
            sig["rules"] = [x for x in sig["rules"] if x not in due]
            self.db.save()
            s = self.settings_for(sig.get("chat_id"))
            for rule in due:
                self.ui.on_log(f"prezzo al TP{rule['tp_n']} ({rule['level']:g}) del segnale #{key}: eseguo «"
                               f"{rule['text'][:80]}»", "ok")
                for x in await self._do_rule(key, rule, s):
                    self.ui.on_log(f"  → {x}", "trade")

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
        done = int(sig.get("adds", 0))
        if done >= max(1, int(s["add_entry_max"])):
            return [f"entrate aggiunte già al massimo ({done}) per questo segnale"]
        side = sig.get("side")
        if not side or not sig.get("symbol"):
            return ["segnale di partenza non trovato: entrata non aggiunta"]
        if r.get("side") and r["side"] != side:
            return [f"il messaggio dice {r['side'].upper()} ma il segnale è {side.upper()}: entrata non aggiunta"]
        price = r["entry"]
        sl = r["sl"] if r.get("sl") is not None else sig.get("sl")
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
        s2 = dict(s, order_type_mode="as_signal", pending_expiry_min=s["pending_expiry_min"] or 240)
        sig["adds"] = done + 1
        self.db.save()
        before = set(sig.get("tickets") or [])
        out = await self.open_signal(r2, s2, key)
        sig = self.db.get(key) or sig
        # ordini delle entrate in più: si cancellano da soli quando il segnale di partenza si chiude
        new_t = [t for t in (sig.get("tickets") or []) if t not in before]
        sig["add_tickets"] = list(sig.get("add_tickets") or []) + new_t
        sig["add_entries"] = dict(sig.get("add_entries") or {}, **{str(t): price for t in new_t})   # per il pareggio
        self.db.save()
        return [f"entrata in più sul segnale #{key} ({otype} a {price:g}, valida finché il segnale è aperto)"] + out

    def _duplicate(self, fp, s, edited) -> str | None:
        """Se lo stesso messaggio è già arrivato da poco, ritorna il motivo per ignorarlo."""
        if fp is None or edited or not s["ignore_duplicates"]:
            return None
        now = time.time()
        window = max(1, int(s["duplicate_window_min"])) * 60
        self._seen = {k: t for k, t in self._seen.items() if now - t < window}
        same = find_duplicate(fp, self._seen)
        if same is not None:
            when = dt.datetime.fromtimestamp(self._seen[same]).strftime("%H:%M:%S")
            what = "segnale" if fp[0] == "signal" else "messaggio"
            return f"{what} doppio ignorato (uguale a quello delle {when})"
        self._seen[fp] = now
        return None

    def _targets(self, cid, reply_id, symbol, s, before=None, keys=None):
        """Posizioni/ordini a cui si applica un messaggio di gestione.
        before = quando il canale ha mandato il messaggio: un'istruzione arrivata in ritardo non tocca le operazioni
        aperte DOPO (erano di un segnale più nuovo).
        keys = segnali scelti dal Lettore AI («chiudete il sell», «SL a pareggio sul primo»); ["all"] = il messaggio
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
        new_tps = r["tps"]
        for i, t in enumerate(tickets):
            tp = new_tps[i] if len(new_tps) == len(tickets) else None
            if r["sl"] != sig.get("sl") or tp is not None:
                out += await self.modify([t], sl=r["sl"] if r["sl"] != sig.get("sl") else None, tp=tp)
        sig["sl"], sig["tps"] = r["sl"], r["tps"]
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
            return "copia di questo canale in pausa (per riprendere: ⚙ accanto al canale o «riprendi» dal bot)"
        now = dt.datetime.now()
        if now.weekday() not in s["days"]:
            return "giorno non attivo"
        if s["hours_enabled"]:
            a, b, hm = s["hours_start"], s["hours_end"], now.strftime("%H:%M")
            inside = (a <= hm <= b) if a <= b else (hm >= a or hm <= b)
            if not inside:
                return f"fuori orario ({a}-{b})"
        if s["direction_filter"] != "both" and side != s["direction_filter"]:
            return f"accetto solo {s['direction_filter'].upper()}"
        names = {_base(sym), _base(raw)}
        blocked = [_base(x) for x in split_words(s["blocked_symbols"])]
        if any(n.startswith(b) for n in names for b in blocked if b):
            return f"{raw} è tra i simboli bloccati"
        allowed = [_base(x) for x in split_words(s["allowed_symbols"])]
        if allowed and not any(n.startswith(a) for n in names for a in allowed if a):
            return f"{raw} non è tra i simboli ammessi"
        acc = (self.state or {}).get("account") or {}
        if acc and self.day:
            pl = acc["equity"] - self.day["start_equity"]
            if s["daily_loss_limit"] and pl <= -s["daily_loss_limit"]:
                return "perdita massima giornaliera raggiunta"
            if s["daily_profit_target"] and pl >= s["daily_profit_target"]:
                return "obiettivo di profitto giornaliero raggiunto"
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

        mode = s["multi_tp_mode"]
        if tps_in:                                    # «TP da copiare»: tutti, solo i primi 3, solo il TP2…
            tps_in = [tps_in[i - 1] for i in picked_tps(s, len(tps_in))]
        if tps_in:
            if mode == "first":
                tps_in = tps_in[:1]
            elif mode == "last":
                tps_in = tps_in[-1:]
            elif mode == "index":
                i = max(1, s["tp_index"]) - 1
                tps_in = [tps_in[min(i, len(tps_in) - 1)]]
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

        # limiti di numero posizioni e lotti
        if not s["dry_run"]:
            mine = self.my_positions() + self.my_orders()
            free = s["max_open_trades"] - len(mine)
            same = len([p for p in mine if p["symbol"] == sym])
            free = min(free, s["max_trades_per_symbol"] - same)
            if free <= 0:
                return [], "raggiunto il numero massimo di posizioni (totale o per simbolo)"
            if n > free:
                tps, n = tps[:free], free
            used = sum(p["volume"] for p in mine)
            room = s["max_total_lots"] - used
            if room <= 0:
                return [], "raggiunto il limite totale di lotti aperti"
        else:
            room = s["max_total_lots"]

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
        cap = min(s["max_lot_per_trade"], room / n if not s["dry_run"] else s["max_lot_per_trade"])
        orders = []
        for tp, w in zip(tps, weights):
            if w <= 0:
                continue        # ripartizione con 0% su questo TP (es. «100»): nessun ordine da 0 lotti (verrebbe rifiutato)
            order_tp_points = tp_points
            if isinstance(tp, tuple):                 # TP in pips: lo calcola il ponte dal prezzo di entrata
                order_tp_points, tp = tp[1], 0.0
            vol, risk = 0.0, 0.0
            if s["lot_mode"] == "fixed":
                vol = s["fixed_lot"] * w if split_mode else s["fixed_lot"]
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
        why = await self._entry_gate(r, orders[0], s)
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

    async def _entry_gate(self, r, order, s) -> str | None:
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
        turn = {"released": False}         # di questo segnale: se ha lasciato passare gli altri messaggi
        try:
            return await self._gate_loop(r, order, s, zone, sl, spread_limit, two, buy, wait, deadline, turn)
        finally:
            if turn["released"]:
                await self.lock.acquire()      # riprendo il turno prima di inviare l'ordine

    async def _gate_loop(self, r, order, s, zone, sl, spread_limit, two, buy, wait, deadline, turn):
        told = False
        tps = None if s["reverse"] else r.get("tps")
        tp1 = first_tp(buy, tps, r.get("sl"), r.get("entry"), r.get("entry2")) if s.get("skip_past_tp1", True) else None
        last_problem = "prezzo non disponibile"
        while True:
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

    async def breakeven(self, tickets, offset_points=None, channel: bool = False, smart: bool = False) -> list[str]:
        """SL a pareggio. channel=True (pareggi del canale e automatici: «SL a pareggio», «TP raggiunto», «chiudete
        metà e pareggio», dopo il TP1, dopo X punti): lo SL va ESATTAMENTE all'entrata scritta dal canale (vedi
        radar.channel_be_level), anche se il programma è entrato più su o più giù, così non si chiude «a pareggio»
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
            if smart:
                why = self._be_senseless(p, be)
                if why:
                    out.append(f"#{t}: pareggio del canale NON messo: {why}")
                    continue
            if note:
                out.append(note)
            out += await self.modify([t], sl=round(be, 8))
        return out or ["nessuna posizione da portare a pareggio"]

    def _be_senseless(self, p, be) -> str | None:
        """Il «metti a pareggio» del canale ha senso adesso per questa posizione? Il prezzo deve essere già andato in
        guadagno oltre il pareggio di almeno il 10% del rischio del segnale (distanza tra entrata e SL; senza SL: il
        10% della strada verso il TP1) e di almeno 2 volte lo spread. Se è appena sopra, lo SL a pareggio verrebbe preso
        subito dal normale movimento del prezzo e la posizione si chiuderebbe a zero invece di arrivare al TP.
        Ritorna il motivo per NON farlo, o None."""
        sgn = 1 if p["side"] == "buy" else -1
        gain = (p["price_current"] - be) * sgn
        k = self.db.key_for(p["ticket"], p.get("comment", ""))
        sig = self.db.get(k) if k is not None else None
        try:
            entry = float((sig or {}).get("entry") or p["price_open"])
            sl = float((sig or {}).get("sl") or p.get("sl") or 0)
        except (TypeError, ValueError):
            entry, sl = p["price_open"], 0.0
        risk = (entry - sl) * sgn if sl else 0.0
        if risk > 0:
            need = 0.1 * risk
        else:
            tps = [float(x) for x in ((sig or {}).get("tps") or []) if isinstance(x, (int, float)) and x]
            tp1 = next((x for x in tps if (x - be) * sgn > 0), None) or (float(p["tp"]) if p.get("tp") else None)
            need = 0.1 * abs(tp1 - be) if tp1 and (tp1 - be) * sgn > 0 else 0.0
        info = ((self.state or {}).get("symbols") or {}).get(p["symbol"]) or {}
        spread = (info.get("ask") or 0) - (info.get("bid") or 0)
        need = max(need, 2 * spread if spread > 0 else 0.0)
        if gain < need:
            return (f"il prezzo {p['price_current']:g} è solo {max(gain, 0):.5g} oltre il pareggio {be:g} (serve almeno "
                    f"{need:.5g}): lo SL lì verrebbe preso subito dal normale movimento. Lo tengo dov'è")
        return None

    def _be_level(self, p, ps, pips_pts=None) -> tuple[float | None, str]:
        """(livello del pareggio, nota per il registro). Di base esattamente l'entrata scritta dal canale (+ i pips di
        «SL a +20 pips»); se non si può (non scritta, letta male, prezzo già oltre) l'entrata del programma + il
        margine del pareggio, e la nota dice perché. None = nemmeno quella va bene (il prezzo è già oltre)."""
        from .radar import channel_be_level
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
        return self.settings_for(sig["chat_id"]) if sig else self.settings.get()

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
            await self._run_rules()
        except Exception:
            log.exception("istruzioni al TP")
        for cid, inst in list(self.instant.items()):
            if time.time() - inst["t"] > LEVELS_WAIT:
                self.instant.pop(cid, None)
                self.ui.on_log(f"[{self.channels.get(cid, cid)}] il canale non ha mandato SL e TP dopo il "
                               f"«{inst['side'].upper()} NOW»: le posizioni restano con lo SL provvisorio e senza TP", "warn")
        positions = {p["ticket"]: p for p in self.my_positions()}
        # 1) TP preso su una posizione → pareggio sulle altre dello stesso segnale
        if self._prev_positions:
            for t, old in self._prev_positions.items():
                if t in positions or not old["tp"] or not self.pos_settings(old)["be_on_tp1"]:
                    continue
                pc, tp, sl = old["price_current"], old["tp"], old["sl"]
                hit_tp = abs(pc - tp) < abs(pc - sl) if sl else True
                if not hit_tp:
                    continue
                k = self.db.key_for(t, old["comment"])
                if not k:
                    continue
                others = [p["ticket"] for p in positions.values() if self.db.key_for(p["ticket"], p["comment"]) == k]
                if others:
                    self.ui.on_log(f"TP preso su #{t}: sposto a pareggio le altre posizioni del segnale #{k}", "ok")
                    for x in await self.breakeven(others, channel=True):
                        self.ui.on_log(f"  → {x}", "trade")
        self._prev_positions = positions
        # 2) pareggio dopo X punti e trailing stop
        for t, p in positions.items():
            if time.time() - self._last_modify.get(t, 0) < 5:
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
            if not tickets:
                out += await self.cancel([o["ticket"] for o in self.my_orders()]) if self.my_orders() else []
            return out
        if action == "breakeven":
            return await self.breakeven(sel)
        return []

    def test_message(self, text: str, settings: dict) -> str:
        r = parse_message(text, settings, self.broker_symbols())
        lines = [describe(r)]
        r = self._test_ai(r, text, settings, lines)
        if r["kind"] == "signal" and r["symbol"]:
            orders, why = self.plan_signal(r, dict(settings, dry_run=True, paused=False))
            if why:
                lines.append(f"Non verrebbe eseguito: {why}")
            for o in orders:
                lines.append("Verrebbe inviato: " + _desc(o))
        return "\n".join(lines)

    def _test_ai(self, r, text, settings, lines):
        """«Prova un messaggio» con il Lettore AI acceso: cosa ne pensa l'AI (come se ci fossero operazioni aperte)."""
        if not self.ai.available(settings) or self.loop is None or not self.loop.is_running() or \
                threading.current_thread() is getattr(self, "_thread", None):
            return r
        if not ai_reader.worth_asking(r, text, settings, True, False):
            lines.append("Lettore AI: non serve per questo messaggio (segnale completo e chiaro: si apre subito, "
                         "senza aspettare l'AI)" if r["kind"] == "signal" else
                         "Lettore AI: non serve per questo messaggio (niente di operativo)")
            return r
        ctx = {"channel": "prova", "trades": [], "recent": [], "symbols": set()}
        try:
            r2, note = self.call(self.ai.review(r, text, settings, ctx, self.broker_symbols()), timeout=40)
        except Exception as e:  # noqa: BLE001
            lines.append(f"Lettore AI: non ha risposto ({e}); vale la lettura del programma")
            return r
        if not note:
            lines.append("Lettore AI: non ha risposto (" + (self.ai.pause_why or "nessuna risposta")
                         + "); vale la lettura del programma")
            return r
        lines.append(f"Lettore AI: {note}")
        if r2.get("ai") in ("fix", "found", "veto"):
            lines.append(f"Lettura finale: {describe(r2)}")
        return r2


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
