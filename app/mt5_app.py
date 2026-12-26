"""MetaTrader che si apre e si ripara da solo (Mac).

- All'avvio del programma, se MetaTrader non è già aperto, lo apre (in secondo piano, senza rubarti la finestra).
- Se MetaTrader si chiude o si blocca mentre il programma lavora, lo riapre e te lo scrive su Telegram:
  · chiuso (o andato in crash): riaperto dopo 1 minuto (così se lo stai riavviando tu non ti disturbo);
  · aperto ma il ponte non risponde più da 3 minuti: chiuso e riaperto.
  Al massimo 3 riparazioni all'ora: se non basta te lo dice e si ferma (es. hai tolto il ponte dal grafico).
Quale MetaTrader: quello in cui gira il ponte (il programma lo ricorda), anche se sul Mac ce ne sono due.
"""
from __future__ import annotations

import logging
import plistlib
import subprocess
import sys
import time
from pathlib import Path

log = logging.getLogger(__name__)
DARWIN = sys.platform == "darwin"
REOPEN_AFTER = 60          # secondi da chiuso prima di riaprirlo
FROZEN_AFTER = 180         # secondi senza risposta del ponte (con MetaTrader aperto) prima di riavviarlo
RETRY_EVERY = 240          # secondi tra due tentativi
MAX_PER_HOUR = 3


def prefix_of(bridge_dir) -> Path | None:
    """La cartella di MetaTrader sul Mac (quella con drive_c) da quella del ponte."""
    parts = Path(bridge_dir).parts
    if "drive_c" not in parts:
        return None
    return Path(*parts[:parts.index("drive_c")])


def bundle_id(app: Path) -> str:
    try:
        with open(Path(app) / "Contents/Info.plist", "rb") as f:
            return str(plistlib.load(f).get("CFBundleIdentifier", ""))
    except (OSError, ValueError, plistlib.InvalidFileException):
        return ""


def find_apps() -> list[Path]:
    """Le app di MetaTrader installate (quella di MetaQuotes e quelle dei broker)."""
    out = []
    for base in (Path("/Applications"), Path.home() / "Applications"):
        if not base.is_dir():
            continue
        for app in sorted(list(base.glob("*.app")) + list(base.glob("*/*.app"))):
            name = app.name.lower()
            if "metatrader" in name or "mt5" in name or "meta trader" in name:
                out.append(app)
    return out


def app_for(bridge_dir, apps=None) -> Path | None:
    """L'app di MetaTrader che usa questa cartella del ponte."""
    apps = find_apps() if apps is None else apps
    pre = prefix_of(bridge_dir) if bridge_dir else None
    if pre is not None:
        key = pre.name.lower()
        for app in apps:                            # MetaQuotes: net.metaquotes.wine.metatrader5 = id dell'app
            if bundle_id(app).lower() == key:
                return app
        for app in apps:                            # broker: «IC Markets MetaTrader 5» ↔ «IC Markets MetaTrader 5.app»
            if app.stem.lower() == key or key.startswith(app.stem.lower()) or app.stem.lower().startswith(key):
                return app
    return apps[0] if len(apps) == 1 else None


def _osa(script: str, timeout: float = 10) -> str:
    try:
        r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=timeout)
        return r.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def is_running(app: Path) -> bool:
    bid = bundle_id(app)
    if bid and _osa(f'application id "{bid}" is running') == "true":
        return True
    try:                                            # il MetaTrader dentro Wine: terminal64.exe
        r = subprocess.run(["pgrep", "-f", "terminal64.exe"], capture_output=True, text=True, timeout=5)
        return bool(r.stdout.strip()) and len(find_apps()) <= 1
    except (OSError, subprocess.TimeoutExpired):
        return False


def open_app(app: Path) -> bool:
    try:
        return subprocess.run(["open", "-g", str(app)], capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def close_gently(app: Path, wait: float = 40) -> bool:
    """Chiede a MetaTrader di chiudersi e aspetta. Mai forzato: salva grafici e impostazioni."""
    if not is_running(app):
        return True
    bid = bundle_id(app)
    if bid:
        _osa(f'tell application id "{bid}" to quit', timeout=20)
    end = time.monotonic() + wait
    while time.monotonic() < end:
        time.sleep(1)
        if not is_running(app):
            time.sleep(2)
            return True
    return False


def open_login(app: Path, login: str) -> bool:
    """Apre MetaTrader su un conto (la password è quella salvata in MetaTrader)."""
    if not str(login).isdigit():
        return False
    try:
        return subprocess.run(["open", "-g", str(app), "--args", f"/login:{login}"], capture_output=True,
                              timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def quit_app(app: Path) -> None:
    """Chiude MetaTrader bloccato: prima con gentilezza, poi forzato."""
    bid = bundle_id(app)
    if bid:
        _osa(f'tell application id "{bid}" to quit', timeout=15)
    time.sleep(5)
    if not is_running(app):
        return
    try:
        r = subprocess.run(["pgrep", "-f", "terminal64.exe"], capture_output=True, text=True, timeout=5)
        pids = r.stdout.split()
        if pids and len(find_apps()) <= 1:
            subprocess.run(["kill", "-9", *pids], timeout=5)
        elif bid:
            subprocess.run(["pkill", "-9", "-f", app.name], timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        pass


class Keeper:
    """Controlla MetaTrader una volta al secondo (dal ciclo del programma). Le operazioni sul Mac (aprire, chiudere)
    sono funzioni sostituibili nei test."""

    def __init__(self, engine, now=time.time):
        self.engine = engine
        self.now = now
        self.started = now()
        self.ever_connected = False
        self.opened_at_start = False
        self.down_since = None
        self.last_try = 0.0
        self.tries: list[float] = []
        self.repairing = None               # "chiuso" / "bloccato" mentre aspetto che torni
        self.gave_up = False
        self.enabled = DARWIN
        self.ops = {"find_apps": find_apps, "is_running": is_running, "open_app": open_app, "quit_app": quit_app,
                    "app_for": app_for, "close_gently": close_gently, "open_login": open_login}

    # -------------------------------------------------------------- quale MetaTrader
    def app(self) -> Path | None:
        s = self.engine.settings.get()
        saved = s.get("mt5_app") or ""
        if saved and Path(saved).exists():
            return Path(saved)
        b = self.engine.bridge
        if b is not None:
            return self.ops["app_for"](b.dir)
        apps = self.ops["find_apps"]()
        return apps[0] if len(apps) == 1 else None

    def _remember(self):
        b = self.engine.bridge
        if b is None:
            return
        app = self.ops["app_for"](b.dir)
        if app is not None and str(app) != (self.engine.settings.get().get("mt5_app") or ""):
            self.engine.settings.update({"mt5_app": str(app)})

    # -------------------------------------------------------------- ogni secondo
    async def tick(self, connected: bool):
        import asyncio
        if not self.enabled:
            return
        if getattr(getattr(self.engine, "accounts", None), "busy", ""):
            self.down_since = None                  # sto cambiando conto: MetaTrader è chiuso apposta
            return
        s = self.engine.settings.get()
        now = self.now()
        if connected:
            if not self.ever_connected:
                self.ever_connected = True
                await asyncio.to_thread(self._remember)
            if self.repairing:
                what, self.repairing = self.repairing, None
                await self._tell(f"✅ MetaTrader è di nuovo collegato (era {what}): riprendo a lavorare normalmente.",
                                 "warn")
            self.down_since = None
            self.gave_up = False
            self.last_try = 0.0                     # tornato: la prossima volta si può riparare subito (max 3/ora)
            return
        if self.down_since is None:
            self.down_since = now
        # all'avvio: se MetaTrader non è aperto lo apro io (una volta sola)
        if not self.ever_connected:
            if not self.opened_at_start and s.get("mt5_auto_open", True) and now - self.started >= 3:
                self.opened_at_start = True
                app = await asyncio.to_thread(self.app)
                if app is not None and not await asyncio.to_thread(self.ops["is_running"], app):
                    ok = await asyncio.to_thread(self.ops["open_app"], app)
                    self.engine.ui.on_log(f"Apro MetaTrader ({app.stem})…" if ok else
                                          f"Non sono riuscito ad aprire MetaTrader ({app.stem}): aprilo tu.", "info")
            return
        # dopo: riparazione se si chiude o si blocca
        if not s.get("mt5_self_repair", True) or self.gave_up:
            return
        down = now - self.down_since
        if down < REOPEN_AFTER or now - self.last_try < RETRY_EVERY:
            return
        self.tries = [t for t in self.tries if now - t < 3600]
        if len(self.tries) >= MAX_PER_HOUR:
            self.gave_up = True
            await self._tell("⚠️ Ho provato 3 volte a far ripartire MetaTrader ma il ponte non risponde ancora. "
                             "Controlla sul Mac che MetaTrader sia aperto, con TelegramBridge sul grafico e "
                             "Algo Trading acceso. Finché non torna non copio i segnali.", "error")
            return
        app = await asyncio.to_thread(self.app)
        if app is None:
            return
        running = await asyncio.to_thread(self.ops["is_running"], app)
        if running and down < FROZEN_AFTER:
            return                                  # aperto: magari sta solo ripartendo, aspetto ancora
        self.last_try = now
        self.tries.append(now)
        if running:
            self.repairing = "bloccato"
            await asyncio.to_thread(self.ops["quit_app"], app)
            ok = await asyncio.to_thread(self.ops["open_app"], app)
            await self._tell("🔧 MetaTrader era bloccato (il ponte non rispondeva da "
                             f"{int(down // 60)} minuti): l'ho chiuso e riaperto." if ok else
                             "⚠️ MetaTrader è bloccato e non riesco a riavviarlo: fallo tu sul Mac.", "warn")
        else:
            self.repairing = "chiuso"
            ok = await asyncio.to_thread(self.ops["open_app"], app)
            await self._tell("🔧 MetaTrader si era chiuso: l'ho riaperto. Ti scrivo quando è di nuovo collegato."
                             if ok else "⚠️ MetaTrader si è chiuso e non riesco a riaprirlo: aprilo tu sul Mac.",
                             "warn")

    async def _tell(self, text: str, level: str):
        self.engine.ui.on_log(text, level)
        try:
            await self.engine.notifier.send(text)
        except Exception as e:      # noqa: BLE001
            log.info("avviso MetaTrader: %s", e)
