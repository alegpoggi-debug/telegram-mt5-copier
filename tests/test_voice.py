"""Messaggi vocali: dalla voce al testo, e dal testo alla richiesta giusta.
Con il modello già scaricato (TGMT5_WHISPER_DIR) prova la trascrizione vera su frasi italiane registrate;
altrimenti prova solo la lettura dell'audio.
python -m tests.test_voice
"""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("TGMT5_DATA", tempfile.mkdtemp())
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import voice  # noqa: E402
from app.brain import analyze  # noqa: E402

PASSED = []
VOCI = Path(__file__).resolve().parent / "voci"
FRASI = {1: "report", 2: "screen", 3: "account", 4: "close", 5: "account", 6: "positions"}


def check(cond, name, detail=""):
    if not cond:
        raise AssertionError(f"FALLITO: {name} {detail}")
    PASSED.append(name)
    print("  ✓", name)


def main():
    check(voice.installed(), "componenti per i vocali presenti")
    a = voice.decode(VOCI / "1.ogg")
    check(a.dtype.name == "float32" and 16000 * 1 < len(a) < 16000 * 5 and 0 < abs(a).max() <= 1.0,
          "vocale di Telegram (ogg/opus) letto a 16 kHz", (a.dtype, len(a)))
    if not voice.model_ready():
        print("  (modello non scaricato: salto la trascrizione vera)")
    else:
        for i, want in FRASI.items():
            text = voice.transcribe(VOCI / f"{i}.ogg")
            got = analyze(text)["intent"]
            check(got == want, f"vocale {i}: «{text}» → {got}", want)
        silent = Path(tempfile.mkdtemp()) / "zitto.ogg"
        import av
        import numpy as np
        with av.open(str(silent), "w") as c:
            st = c.add_stream("libopus", rate=48000, layout="mono")
            fr = av.AudioFrame.from_ndarray(np.zeros((1, 48000 * 2), dtype=np.int16), format="s16", layout="mono")
            fr.sample_rate = 48000
            for p in st.encode(fr):
                c.mux(p)
            for p in st.encode(None):
                c.mux(p)
        check(voice.transcribe(silent) == "", "vocale muto: nessun testo inventato")
    print(f"TUTTI I {len(PASSED)} TEST DEI VOCALI SUPERATI")


if __name__ == "__main__":
    main()
