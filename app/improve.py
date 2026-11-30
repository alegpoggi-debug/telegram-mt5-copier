"""«Analizza e migliora» in un colpo solo: Radar del canale, poi «Migliora impostazioni», poi (con conferma) applica.

Usato sia dal pulsante ⚡ dell'app sia dall'assistente su Telegram. Non apre nessuna operazione: il Radar e il
miglioramento sono simulazioni sui messaggi e sui prezzi passati. Le impostazioni del canale cambiano solo con
«Applica» (nell'app) o con il «sì» (su Telegram).
"""
from __future__ import annotations

import datetime as dt

from . import optimizer, radar
from .settings import CHANNEL_KEYS

MIN_DAYS = 180              # «Migliora impostazioni» ha bisogno di tanti segnali: almeno 6 mesi di storia
SCANNING: set = set()       # canali che il Radar sta analizzando adesso (dall'app o da Telegram)


def days_for_improve(settings: dict) -> int:
    """Periodo dell'analisi per migliorare: quello scelto nel Radar, ma almeno 6 mesi."""
    return max(int(settings.get("radar_days") or 0), MIN_DAYS)


def ensure_radar(engine, cid: int, name: str) -> bool:
    """Mette il canale nell'elenco del Radar (se non c'è già). Il Radar osserva soltanto: non copia niente."""
    s = engine.settings.get()
    lst = list(s.get("radar_channels") or [])
    if any(int(c.get("id")) == int(cid) for c in lst if c.get("id") is not None):
        return False
    lst.append({"id": int(cid), "name": name})
    engine.settings.update({"radar_channels": lst})
    return True


async def analyze(engine, cid: int, name: str, days: int, progress=lambda text: None) -> radar.Report:
    """Radar del canale (come il pulsante «Aggiorna»). Un canale alla volta: se è già in corso lo segnala."""
    if cid in SCANNING:
        return radar.Report(cid, name, days, dt.datetime.now().strftime("%d/%m/%Y %H:%M"), [], [], {}, [],
                            error="Il Radar sta già analizzando questo canale: aspetta che finisca.")
    SCANNING.add(cid)
    try:
        return await radar.scan(engine, cid, name, days, progress=progress)
    finally:
        SCANNING.discard(cid)


def lot_and_commission(engine) -> tuple[float, float]:
    """Lotto e commissione della stima in denaro del Radar (gli stessi della pagina del Radar)."""
    p = radar.prefs()
    return float(p.get("lot", engine.settings["fixed_lot"])), float(p.get("commission", 0.0))


def start_optimizer(engine, cid: int, lot: float | None = None, commission: float | None = None, workers=None,
                    plan=None):
    """Avvia «Migliora impostazioni» in background (o ritrova quello già in corso per il canale).
    Ritorna (run, None) oppure (None, motivo per cui non si può)."""
    active = optimizer.ACTIVE.get(cid)
    if active is not None and active.alive():
        return active, None
    rep = radar.load_report(cid)
    if rep is None:
        return None, "Il canale non è ancora stato analizzato dal Radar."
    if lot is None or commission is None:
        dl, dc = lot_and_commission(engine)
        lot = dl if lot is None else lot
        commission = dc if commission is None else commission
    current = radar.effective_settings(engine.settings.get(), cid)
    payload = optimizer.prepare(rep, engine.settings.get(), cid, lot, commission)
    why = optimizer.check(payload)
    if why:
        return None, why
    meta = {"report_generated": rep.generated, "lot": lot, "settings_sig": radar.settings_sig(current)}

    def save(result):                         # anche se nessuno guarda: il risultato resta sul disco
        m = dict(meta, saved_at=dt.datetime.now().strftime("%d/%m/%Y %H:%M"))
        try:
            optimizer.save_result(cid, result, m)
        except OSError:
            pass
        run.meta = m
    run = optimizer.Run(payload, workers=workers, plan=plan, on_done=save)
    run.rep_generated = rep.generated
    run.payload_info = {"msgs": len(payload["msgs"]), "days": (payload["end"] - payload["week0"]) // 86400}
    run.start(key=cid)
    return run, None


def apply(engine, cid: int, cfg: dict) -> dict:
    """Mette la combinazione scelta come impostazioni del canale (le altre impostazioni non cambiano)."""
    all_over = dict(engine.settings.get().get("channel_overrides") or {})
    mine = dict(all_over.get(str(cid)) or {})
    for k in optimizer.KEYS:
        if k in CHANNEL_KEYS and k in cfg:
            if k == "tp_index" and cfg.get("multi_tp_mode") != "index":
                continue
            if k == "lot_split" and cfg.get("multi_tp_mode") != "split":
                continue
            mine[k] = cfg[k]
    all_over[str(cid)] = mine
    engine.settings.update({"channel_overrides": all_over})
    return mine
