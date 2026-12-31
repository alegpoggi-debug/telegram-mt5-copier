"""Il piccolo radar del Diario (3.97): com'è andato davvero sul grafico ogni segnale del canale, anche quelli non copiati.

Guarda solo le candele dopo il messaggio: quali TP ha toccato, se ha preso lo SL del segnale, quanto è arrivato lontano. Non decide,
non consiglia e non esegue niente. Senza spread; se una candela tocca SL e TP insieme conta lo SL. Si toglie insieme al Diario.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import time

log = logging.getLogger(__name__)
LIFE = 24 * 3600             # si guarda fino a un giorno dopo il segnale
AGAIN = 60                   # un segnale ancora in corso si riguarda ogni tanto
TRIES = 3                    # candele che MetaTrader non ha: poi si lascia perdere (fino alla prossima apertura del programma)
MOST = 25                    # segnali per volta


def levels(r: dict) -> dict | None:
    """I livelli di un segnale letto, da tenere nel diario."""
    tps = [float(x) for x in r.get("tps") or [] if isinstance(x, (int, float)) and x]
    if r.get("side") not in ("buy", "sell") or not isinstance(r.get("sl"), (int, float)):
        return None
    return {"side": r["side"], "entry": r.get("entry"), "sl": float(r["sl"]), "tps": sorted(tps, reverse=r["side"] == "sell"),
            "type": r.get("order_type") or "market", "symbol": r.get("symbol") or "XAUUSD"}


def ago(sec: float) -> str:
    m = max(1, round(sec / 60))
    return f"{m} min" if m < 60 else f"{m // 60} h" + (f" {m % 60}" if m % 60 else "")


def run(sig: dict, t: float, bars: list[tuple], step: int = 60, now: float | None = None) -> dict | None:
    """{"text", "tp" quanti presi, "sl" preso, "end" non può più cambiare}. None = le candele di quel momento non ci sono."""
    now = now or time.time()
    first = next((b for b in reversed(bars) if b[0] <= t), None)
    if first is None or t - first[0] > 1800:
        return None
    buy = sig["side"] == "buy"
    sg = 1 if buy else -1
    price, start, over = first[4], t, now >= t + LIFE
    after = [b for b in bars if first[0] < b[0] <= t + LIFE]
    if sig["type"] in ("limit", "stop") and sig.get("entry"):
        hit = next((i for i, b in enumerate(after) if b[3] <= sig["entry"] <= b[2]), None)
        if hit is None:
            return {"text": "il prezzo non è arrivato all'entrata" + ("" if over else ", per adesso"), "tp": 0, "sl": False, "end": over}
        price, start = float(sig["entry"]), after[hit][0]
        b = after[hit]                                 # nella candela dell'entrata si può già prendere lo SL, i TP si contano dopo
        after = [(b[0], price, price, b[3], b[4]) if buy else (b[0], price, b[2], price, b[4])] + after[hit + 1:]
    if sg * (price - sig["sl"]) <= 0:
        return {"text": "quando è arrivato il prezzo era già oltre lo SL", "tp": 0, "sl": False, "end": True}
    if not after:
        return {"text": "appena arrivato", "tp": 0, "sl": False, "end": over}
    tps, got, best, stop = [x for x in sig["tps"] if sg * (x - price) > 0 or sig["type"] == "market"], [], 0.0, None
    for b in after:
        hi, lo = (b[2], b[3]) if buy else (b[3], b[2])
        if sg * (lo - sig["sl"]) <= 0:
            stop = b[0] + step
            break
        best = max(best, sg * (hi - price))
        while len(got) < len(tps) and sg * (hi - tps[len(got)]) >= 0:
            got.append(b[0] + step)
        if tps and len(got) == len(tps):
            break
    out = [f"TP{i} in {ago(x - start)}" for i, x in enumerate(got, 1)]
    if stop:
        out.append("poi è tornato allo SL" if got else f"SL in {ago(stop - start)}, nessun TP preso")
    elif not (tps and len(got) == len(tps)):
        out.append(("poi né altri TP né SL" if got else "né TP né SL in un giorno") if over else "ancora in corso")
    out.append(f"massimo +{best * 10:.0f} pips")
    return {"text": " · ".join(out), "tp": len(got), "sl": bool(stop), "end": bool(stop) or bool(tps) and len(got) == len(tps) or over}


def summary(items: list[dict]) -> str:
    """Una riga per il giorno che si guarda ("" se non c'è niente da contare)."""
    seen: dict = {}
    for e in items:                                    # dal più recente: un segnale corretto dal canale si conta una volta, l'ultima versione
        if e.get("radar"):
            seen.setdefault((e.get("cid"), e["mid"]) if e.get("mid") else e["id"], e["radar"])
    v = list(seen.values())
    if not v:
        return ""
    won, lost, live = sum(r["tp"] > 0 for r in v), sum(r["sl"] and not r["tp"] for r in v), sum(not r["end"] and not r["tp"] for r in v)
    return " · ".join([f"{len(v)} segnal{'e' if len(v) == 1 else 'i'}", f"{won} al TP1", f"{lost} allo SL"] + ([f"{live} in corso"] if live else []))


class Radar:
    def __init__(self, engine):
        self.eng = engine
        self.busy = False
        self.tries: dict = {}                          # riga del diario → quante volte le candele non c'erano
        self.at: dict = {}                             # riga del diario → ultima volta che l'ho guardata

    def signal(self, e: dict) -> dict | None:
        """I livelli del segnale di una riga del diario (None se non è un segnale)."""
        if e.get("sig"):
            return e["sig"]
        if e.get("past") or e.get("kind") != "signal":
            return None
        db = self.eng.db
        k = db.by_message(e.get("cid"), e["mid"])[0] if e.get("mid") else e.get("key")      # SL arrivato nel messaggio dopo, o riga di prima della 3.97
        sig = db.get(k) if k else None
        try:
            if not sig or not e.get("mid") and abs(dt.datetime.fromisoformat(sig["time"]).timestamp() - e["t"]) > 180:
                return None
        except (KeyError, TypeError, ValueError):
            return None
        return levels(sig)

    def todo(self, items: list[dict]) -> list[dict]:
        now = time.time()
        # senza «v»: guardato dalla 3.97, che poteva sbagliare l'ora del broker. Si riguarda
        return [e for e in items if not ((e.get("radar") or {}).get("end") and e["radar"].get("v")) and self.tries.get((e["id"], e["t"]), 0) < TRIES
                and now - self.at.get((e["id"], e["t"]), 0) > AGAIN and self.signal(e)][:MOST]

    async def fill(self, items: list[dict]) -> int:
        """Guarda sul grafico i segnali di queste righe. Ritorna quanti ne ha aggiornati."""
        if self.busy or not self.eng.mt5_connected():
            return 0
        self.busy, done = True, 0
        try:
            todo = self.todo(items)
            if todo:                                   # che ore sono per il broker (se non si sa, l'ora che usano quasi tutti)
                await self.clock()
            for e in todo:
                self.at[e["id"], e["t"]] = time.time()
                try:
                    res = await self._look(self.signal(e), e["t"])
                except Exception as x:      # noqa: BLE001 - un segnale senza candele si salta
                    log.info("radar: %s", x)
                    res = None
                if res is None:
                    self.tries[e["id"], e["t"]] = self.tries.get((e["id"], e["t"]), 0) + 1
                else:
                    done += self.eng.diary.radar(e["id"], dict(res, v=1))
                await asyncio.sleep(0.1)               # MetaTrader deve restare libero per gli ordini
            if done:
                self.eng.diary.past_save()
        finally:
            self.busy = False
        return done

    async def _look(self, sig: dict, t: float) -> dict | None:
        async for bars, step, now in self._rates(sig["symbol"], t):
            res = run(sig, t, bars, step, now)
            if res:
                return res
        return None

    async def bars(self, symbol: str, t: float) -> tuple[list, int]:
        """Le candele del giorno dopo un segnale (replay.py), con l'ora vera: ([(ora, apertura, massimo, minimo, chiusura)], secondi)."""
        async for bars, step, _now in self._rates(symbol, t):
            if any(t - 1800 <= b[0] <= t for b in bars):
                return bars, step
        return [], 60

    async def clock(self):
        """Che ore sono per il broker."""
        gold = self.eng.buddy.gold
        if await gold.read():
            gold.offset(gold.server)

    async def _rates(self, symbol: str, t: float):
        from .chart import fetch, parse_rates
        from .gold import usual_offset
        sym = self.eng.resolve_symbol(symbol)
        if not sym:
            return
        off, now = self.eng.buddy.gold.off, time.time()
        # l'ora legale di quel giorno può essere diversa da quella di adesso
        off = (usual_offset() if off is None else off) + usual_offset(dt.datetime.fromtimestamp(t, dt.timezone.utc)) - usual_offset()
        for tf, step in (("M1", 60), ("M5", 300)):
            text, err, _n = await fetch(self.eng.bridge, {"action": "RATES", "symbol": sym, "tf": tf, "from": int(t + off - 1800), "to": int(min(now, t + LIFE) + off + 60)})
            if not err:
                yield [(b[0] - off, *b[1:5]) for b in parse_rates(text or "")], step, now
