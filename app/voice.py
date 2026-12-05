"""Messaggi vocali per l'assistente: trasforma la voce in testo, tutto sul Mac (gratis, niente servizi esterni).

Usa Whisper (faster-whisper) con il modello «small», che capisce bene l'italiano. I componenti non sono tra
quelli di base dell'app: si installano da soli la prima volta che mandi un vocale (circa 500 MB tra componenti e
modello, una volta sola). Se l'installazione non riesce, i vocali semplicemente non vengono capiti: il resto del
programma non cambia.
Il modello resta in memoria solo mentre lo usi: dopo 10 minuti senza vocali viene liberato.
"""
from __future__ import annotations

import importlib
import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from .config import DATA_DIR

log = logging.getLogger(__name__)
MODEL = "small"
MODEL_DIR = Path(os.environ.get("TGMT5_WHISPER_DIR") or DATA_DIR / "whisper")
PACKAGES = ["faster-whisper", "av"]
IDLE_FREE = 600                 # secondi senza vocali dopo cui il modello viene tolto dalla memoria
# parole del trading: aiutano Whisper a scriverle giuste («screenshot dell'oro», «stop loss»…)
PROMPT = ("Domande sul trading: quanto ho guadagnato oggi, screenshot dell'oro, conto, operazioni aperte, stop loss, "
          "take profit, pareggio, MetaTrader, Radar, canale, resoconto, chiudi, pausa, riprendi.")

_lock = threading.Lock()
_model = None
_used = 0.0
_timer: threading.Timer | None = None


def installed() -> bool:
    try:
        importlib.import_module("faster_whisper")
        importlib.import_module("av")
        importlib.import_module("numpy")
        return True
    except ImportError:
        return False


def model_ready() -> bool:
    """Il modello è già stato scaricato (la prima volta serve qualche minuto)."""
    return any(MODEL_DIR.glob(f"**/*{MODEL}*/**/model.bin")) or any(MODEL_DIR.glob("**/model.bin"))


def install(timeout: float = 900) -> str | None:
    """Installa i componenti nel Python del programma. Ritorna None se tutto ok, altrimenti l'errore."""
    if installed():
        return None
    try:
        r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", *PACKAGES], capture_output=True, text=True,
                           timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return str(e)
    if r.returncode != 0:
        return (r.stderr or r.stdout or "pip non riuscito").strip().splitlines()[-1][:300]
    importlib.invalidate_caches()
    return None if installed() else "componenti installati ma non caricabili"


def decode(path) -> "object":
    """Audio (ogg/opus dei vocali di Telegram, mp3, m4a…) → numeri a 16 kHz mono, come li vuole Whisper."""
    import av
    import numpy as np
    out = []
    with av.open(str(path)) as c:
        rs = av.AudioResampler(format="s16", layout="mono", rate=16000)
        for fr in c.decode(audio=0):
            for f in rs.resample(fr) or []:
                out.append(f.to_ndarray().reshape(-1))
        for f in rs.resample(None) or []:
            out.append(f.to_ndarray().reshape(-1))
    if not out:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(out).astype(np.float32) / 32768.0


def _free():
    global _model, _timer
    with _lock:
        left = IDLE_FREE - (time.time() - _used)
        if _model is not None and left > 1:          # usato di recente: riprovo più tardi
            _timer = threading.Timer(left, _free)
            _timer.daemon = True
            _timer.start()
            return
        _model = None
        _timer = None
        log.info("vocali: modello tolto dalla memoria")


def _get_model():
    global _model
    if _model is None:
        from faster_whisper import WhisperModel
        MODEL_DIR.mkdir(parents=True, exist_ok=True)
        _model = WhisperModel(MODEL, device="cpu", compute_type="int8", download_root=str(MODEL_DIR),
                              cpu_threads=min(4, os.cpu_count() or 2))
    return _model


def transcribe(path) -> str:
    """Il testo del vocale (vuoto se non si sente niente). Lento solo la prima volta (scarica il modello)."""
    global _used, _timer
    audio = decode(path)
    if len(audio) < 16000 * 0.3:
        return ""
    with _lock:
        m = _get_model()
        segs, _info = m.transcribe(audio, language="it", beam_size=5, initial_prompt=PROMPT, vad_filter=False)
        text = " ".join(s.text.strip() for s in segs).strip()
        _used = time.time()
        if _timer is None:
            _timer = threading.Timer(IDLE_FREE, _free)
            _timer.daemon = True
            _timer.start()
    # Whisper a volte «inventa» frasi sul silenzio: le scarto
    if text.lower().strip(" .!?") in {"", "sottotitoli a cura di qtss",
                                      "sottotitoli creati dalla comunità amara.org", "grazie per la visione"}:
        return ""
    return text
