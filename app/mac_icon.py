"""Icona dell'app sul Mac (Dock, Launchpad, Finder) aggiornata dagli aggiornamenti, senza reinstallare l'app.

Gli aggiornamenti cambiano solo il codice (in ~/Library/Application Support/…): l'icona invece sta dentro
"Telegram MT5 Copier.app". All'avvio, se l'icona del programma (app/icon.png) è diversa da quella già messa,
la copio nell'app (AppIcon.icns) e la imposto anche come icona personalizzata, come farebbe il Finder.
Succede una volta sola per ogni icona nuova. Se qualcosa non va (permessi, comandi mancanti) non succede
niente di male: l'app funziona lo stesso e ci riprova al prossimo avvio.
"""
from __future__ import annotations

import hashlib
import logging
import os
import subprocess
import sys
from pathlib import Path

from .config import DATA_DIR, ROOT

log = logging.getLogger(__name__)
STAMP = "icona_app.txt"


def _run(cmd, timeout=30):
    return subprocess.run(cmd, capture_output=True, timeout=timeout, check=False)


def _stamp_path() -> Path:
    return DATA_DIR.parent / STAMP


def refresh(bundle: str | None = None, png: Path | None = None, run=_run, platform: str | None = None,
            restart_dock: bool = True) -> str:
    """Mette l'icona nuova nell'app, se serve. Ritorna cosa ha fatto (per il registro)."""
    platform = platform or sys.platform
    bundle = bundle or os.environ.get("TGMT5_APP")
    png = png or ROOT / "app" / "icon.png"
    if platform != "darwin" or not bundle or not bundle.endswith(".app"):
        return "non serve (non è l'app per Mac)"
    app = Path(bundle)
    res = app / "Contents" / "Resources"
    if not res.is_dir() or not png.exists():
        return "non serve (app o icona non trovata)"
    digest = hashlib.sha1(png.read_bytes()).hexdigest() + "|" + str(app)
    stamp = _stamp_path()
    try:
        if stamp.read_text(encoding="utf-8").strip() == digest:
            return "già aggiornata"
    except OSError:
        pass

    done = []
    # 1) l'icona del pacchetto (quella che il Mac usa di base)
    target = res / "AppIcon.icns"
    tmp = res / "AppIcon.new.icns"
    try:
        r = run(["/usr/bin/sips", "-s", "format", "icns", str(png), "--out", str(tmp)])
        if r.returncode == 0 and tmp.exists() and tmp.stat().st_size > 0:
            os.replace(tmp, target)
            done.append("AppIcon.icns")
        else:
            log.info("icona: sips non riuscito: %s", (r.stderr or b"")[:200])
    except (OSError, subprocess.SubprocessError) as e:
        log.info("icona: %s", e)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass
    # 2) icona personalizzata (Finder, Dock e Launchpad la vedono subito)
    script = [
        "use framework \"AppKit\"",
        f"set img to current application's NSImage's alloc()'s initWithContentsOfFile:\"{png}\"",
        f"(current application's NSWorkspace's sharedWorkspace()'s setIcon:img forFile:\"{app}\" options:0) as boolean",
    ]
    try:
        r = run(["/usr/bin/osascript"] + [x for line in script for x in ("-e", line)])
        if r.returncode == 0 and b"true" in (r.stdout or b"").lower():
            done.append("icona personalizzata")
        else:
            log.info("icona: setIcon non riuscito: %s", (r.stderr or b"")[:200])
    except (OSError, subprocess.SubprocessError) as e:
        log.info("icona: %s", e)
    if not done:
        return "non riuscita (riprovo al prossimo avvio)"
    try:
        os.utime(app, None)                 # il Finder si accorge che l'app è cambiata
    except OSError:
        pass
    if restart_dock:
        try:
            run(["/usr/bin/killall", "Dock"], timeout=10)     # il Dock si ridisegna (un attimo) con l'icona nuova
        except (OSError, subprocess.SubprocessError):
            pass
    try:
        stamp.parent.mkdir(parents=True, exist_ok=True)
        stamp.write_text(digest, encoding="utf-8")
    except OSError:
        pass
    return "aggiornata: " + ", ".join(done)
