"""Il grafico dell'oro per l'assistente (buddy.py): prezzo di adesso e candele da MetaTrader, trasformati in poche righe di
fatti. I conti li fa il programma: Claude legge e ragiona, non misura a occhio.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import time

log = logging.getLogger(__name__)
KEEP = 45                    # secondi per cui le candele già lette vanno bene (il prezzo è sempre quello di adesso)
NEED = (("D1", 25 * 86400), ("H1", 9 * 86400), ("M5", 30 * 3600))


def closed(now: dt.datetime | None = None) -> str | None:
    """Mercato dell'oro chiuso: fine settimana, o la pausa di ogni giorno (17-18 ora di New York)."""
    now = now or dt.datetime.now(dt.timezone.utc)
    try:
        from zoneinfo import ZoneInfo
        ny = now.astimezone(ZoneInfo("America/New_York"))
    except Exception:       # noqa: BLE001
        ny = now - dt.timedelta(hours=5)
    wd, h = ny.weekday(), ny.hour
    if wd == 5 or wd == 6 and h < 18 or wd == 4 and h >= 17:
        return "chiuso per il fine settimana"
    return "in pausa (un'ora ogni sera)" if h == 17 else None


def usual_offset(now: dt.datetime | None = None) -> int:
    """Quasi tutti i broker stanno 7 ore avanti a New York (così la giornata finisce alla chiusura)."""
    try:
        from zoneinfo import ZoneInfo
        off = (now or dt.datetime.now(dt.timezone.utc)).astimezone(ZoneInfo("America/New_York")).utcoffset()
        return int(off.total_seconds()) + 7 * 3600
    except Exception:       # noqa: BLE001
        return 7200


def ema(v: list[float], n: int) -> float:
    k, out = 2 / (n + 1), v[0]
    for x in v[1:]:
        out += (x - out) * k
    return out


def trend(c: list[float], unit: float) -> str:
    """Com'è messo il prezzo rispetto alle sue medie. unit = ampiezza media di una candela."""
    if len(c) < 30:
        return "poche candele per dirlo"
    fast, slow = ema(c[-120:], 20), ema(c[-120:], 50)
    if abs(fast - slow) < 0.25 * unit:
        return "laterale"
    up = fast > slow
    with_it = c[-1] > fast if up else c[-1] < fast
    return ("in salita" if up else "in discesa") + ("" if with_it else ", ma adesso sta ritracciando")


def rsi(c: list[float], n: int = 14) -> float | None:
    if len(c) < n + 2:
        return None
    up = down = 0.0
    for i in range(1, len(c)):
        d = c[i] - c[i - 1]
        g, p = max(d, 0.0), max(-d, 0.0)
        if i <= n:
            up, down = up + g / n, down + p / n
        else:
            up, down = (up * (n - 1) + g) / n, (down * (n - 1) + p) / n
    return 100.0 if down == 0 else 100 - 100 / (1 + up / down)


def levels(bars: list[tuple], price: float, unit: float) -> tuple[list, list]:
    """Prezzi dove l'oro si è girato negli ultimi giorni: ([sopra…], [sotto…]) dal più vicino, con quante volte."""
    pts = []
    for i in range(2, len(bars) - 2):
        around = bars[i - 2:i] + bars[i + 1:i + 3]
        if all(bars[i][2] >= b[2] for b in around):
            pts.append(bars[i][2])
        if all(bars[i][3] <= b[3] for b in around):
            pts.append(bars[i][3])
    groups: list[list[float]] = []
    for p in sorted(pts):
        if groups and p - groups[-1][0] <= 0.4 * unit:
            groups[-1].append(p)
        else:
            groups.append([p])
    lv = [(round(sum(g) / len(g), 1), len(g)) for g in groups]
    lv = [x for x in lv if abs(x[0] - price) > 0.15 * unit]
    return ([x for x in lv if x[0] > price][:3], [x for x in reversed(lv) if x[0] < price][:3])


class Gold:
    def __init__(self, engine):
        self.eng = engine
        self.bars: dict[str, list[tuple]] = {}
        self.server = 0                       # ora del broker dell'ultima lettura
        self.at = -1e9
        self.off = None                       # quanto è avanti l'ora del broker su quella universale

    async def _load(self, sym: str):
        """Le candele: prima le giornaliere (dicono anche l'ora del broker), poi le altre insieme."""
        from .chart import fetch, parse_rates

        async def get(tf, start):
            text, err, now = await fetch(self.eng.bridge, {"action": "RATES", "symbol": sym, "tf": tf, "from": int(start), "to": 0})
            return tf, parse_rates(text or "") if not err else [], now
        got = [await get("D1", time.time() - NEED[0][1])]
        now = got[0][2] or time.time()
        if got[0][1]:
            got += await asyncio.gather(*(get(tf, now - span) for tf, span in NEED[1:]))
        self.bars = {tf: b for tf, b, _n in got}
        self.server, self.at = now, time.monotonic()

    async def read(self) -> dict | None:
        """{"price", "ask", "bars"} con il prezzo di adesso, o None se il grafico non si può leggere."""
        eng = self.eng
        sym = eng.resolve_symbol("XAUUSD") if eng.bridge is not None and eng.mt5_connected() else None
        if not sym:
            return None
        if time.monotonic() - self.at > KEEP or not self.bars.get("M5"):
            try:
                await asyncio.wait_for(self._load(sym), 8)
            except Exception as e:      # noqa: BLE001 - senza grafico l'assistente risponde lo stesso
                log.warning("grafico per l'assistente: %s", e)
                return None
        q = await eng._quote(sym)
        if not q or not all(self.bars.get(tf) for tf, _s in NEED):
            return None
        return {"price": q[0], "ask": q[1], "bars": self.bars}

    def offset(self, server: float) -> int:
        """Quanto è avanti l'ora del broker (server = la sua ora adesso) su quella universale, in secondi."""
        if self.off is None or not closed():      # a mercato chiuso l'ora del broker è ferma all'ultimo prezzo
            off = round((server - time.time()) / 1800) * 1800
            self.off = off if not closed() and -5 * 3600 <= off <= 14 * 3600 else usual_offset()
        return self.off

    def _hour(self, t: float) -> str:
        """Ora di una candela, nell'ora del Mac."""
        return f"{dt.datetime.fromtimestamp(t - self.offset(self.server)):%H:%M}"

    def facts(self, d: dict, short: bool = False) -> list[str]:
        px, day, hour, m5 = d["price"], d["bars"]["D1"], d["bars"]["H1"], d["bars"]["M5"]
        today, before = day[-1], day[-2] if len(day) > 1 else None
        hi, lo = max(today[2], px), min(today[3], px)
        unit = sum(b[2] - b[3] for b in hour[-24:]) / len(hour[-24:]) or 1.0
        shut = closed()
        up, down = levels(hour, px, unit)
        where = (px - lo) / (hi - lo) if hi > lo else 0.5
        spot = "vicino al massimo di oggi" if where > 0.8 else "vicino al minimo di oggi" if where < 0.2 else "in mezzo ai prezzi di oggi"
        rows = [f"ORO ADESSO {px:.2f}" + (f" (mercato {shut}: è l'ultimo prezzo)" if shut else "") +
                f"; oggi {px - today[1]:+.1f} dollari ({(px / today[1] - 1) * 100:+.2f}%) dall'apertura {today[1]:.2f}; {spot}",
                f"andamento: sulle ultime ore {trend([b[4] for b in m5], sum(b[2] - b[3] for b in m5[-48:]) / len(m5[-48:]) or 1)}; "
                f"sugli ultimi giorni {trend([b[4] for b in hour], unit)}",
                "zone dove si è girato di recente: sopra " + (", ".join(f"{p:.1f}" + (f" ({n} volte)" if n > 1 else "") for p, n in up) or "nessuna")
                + "; sotto " + (", ".join(f"{p:.1f}" + (f" ({n} volte)" if n > 1 else "") for p, n in down) or "nessuna")]
        if short:
            return rows
        top, bot = max(m5, key=lambda b: (b[0] >= today[0], b[2])), max(m5, key=lambda b: (b[0] >= today[0], -b[3]))
        rows.append(f"oggi: massimo {hi:.2f} (verso le {self._hour(top[0])}), minimo {lo:.2f} (verso le {self._hour(bot[0])})")
        if before:
            rows.append(f"giorno di mercato prima: massimo {before[2]:.2f}, minimo {before[3]:.2f}, chiusura {before[4]:.2f}")
        week = day[-6:-1]
        if len(week) > 2:
            rows.append(f"ultimi {len(week)} giorni prima di oggi: massimo {max(b[2] for b in week):.2f}, minimo {min(b[3] for b in week):.2f}; in un giorno si "
                        f"muove in media {sum(b[2] - b[3] for b in week) / len(week):.0f} dollari, oggi {hi - lo:.0f}")
        moves = []
        for name, n in (("15 minuti", 3), ("un'ora", 12), ("4 ore", 48)):
            if len(m5) > n:
                moves.append(f"in {name} {px - m5[-n - 1][4]:+.1f}")
        rows.append("movimento, dollari: " + ", ".join(moves))
        last = m5[-12:]
        now_range = max(b[2] for b in last) - min(b[3] for b in last)
        r = rsi([b[4] for b in hour])
        rows.append(f"nell'ultima ora si è mosso di {now_range:.1f} dollari, in media un'ora ne fa {unit:.1f}: "
                    + ("molto agitato" if now_range > 1.8 * unit else "calmo" if now_range < 0.6 * unit else "normale")
                    + (f"; RSI a 1 ora {r:.0f}" if r is not None else "") + f"; spread {d['ask'] - px:.2f}")
        for name, b, n in (("ultime candele da 5 minuti", m5, 10), ("ultime candele da 1 ora", hour, 10)):
            rows.append(f"{name} (ora: apertura, massimo, minimo, chiusura): " + " | ".join(
                f"{self._hour(x[0])}: {x[1]:.1f} {x[2]:.1f} {x[3]:.1f} {x[4]:.1f}" for x in b[-n:]))
        return rows

    def distances(self, px: float) -> list[str]:
        """Per ogni trade sull'oro: quanto manca a SL e TP, in dollari."""
        by: dict = {}
        sym = self.eng.resolve_symbol("XAUUSD")
        for p in self.eng.my_positions():
            if p["symbol"] == sym:
                by.setdefault((p["side"], p.get("sl") or 0), set()).add(p.get("tp") or 0)
        out = []
        for (side, sl), tps in by.items():
            sg = 1 if side == "buy" else -1
            out.append(f"{side.upper()} aperto: " + (f"allo SL {sl:g} mancano {sg * (px - sl):.1f} dollari" if sl else "senza SL") + "".join(
                f"; al TP {t:g} mancano {sg * (t - px):.1f}" for t in sorted(tps, reverse=sg < 0) if t))
        return out
