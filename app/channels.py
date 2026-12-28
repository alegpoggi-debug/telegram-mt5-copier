"""I due canali che si copiano: Mo (GTMoFx) e achustle VIP. Qui c'è solo quello che cambia per achustle (3.93)."""
from __future__ import annotations

import re
import unicodedata

# va davanti al messaggio, solo per achustle: per Mo non cambia una virgola
HUSTLE = ("THIS MESSAGE IS NOT FROM MO'S CHANNEL. It comes from a second channel, \"achustle VIP\", that writes in a very simple and direct way: "
          "one message with direction, entry, SL and one or more TP (prices, or distances in pips), then short updates such as \"TP1 hit\", "
          "\"move SL to entry\", \"close now\". Read it literally: do not look for the habits of Mo (zones filled little by little, last or worst "
          "entries, milking profits) unless they are really written. SL or TP given only in pips are complete: answer \"open\" with \"sl\" null "
          "and \"tps\" [] for the ones in pips, the program computes them. Never skip a signal because the stop is wide compared with the "
          "target: the program checks that by itself. The trades and the earlier messages below are only those of this channel.")


def is_hustle(name) -> bool:
    """Il canale di achustle, comunque lo scriva: «AC Hustle VIP», «ACHUSTLE 🔥», «𝗔𝗖 𝗛𝘂𝘀𝘁𝗹𝗲»."""
    return "HUSTLE" in re.sub(r"[^A-Z0-9]", "", unicodedata.normalize("NFKD", str(name or "")).upper())


def who(name) -> str:
    return "achustle" if is_hustle(name) else "Mo"


def ratio(side: str, entry: float | None, sl: float | None, tps: list, sl_pips=None, tp_pips=None, pip: float = 0.1):
    """(pips fino allo SL, pips fino al TP più lontano). None se manca qualcosa per fare il conto."""
    way = 1 if side == "buy" else -1
    down = float(sl_pips) if sl is None and sl_pips else None if sl is None or entry is None else (entry - sl) * way / pip
    ups = [(t - entry) * way / pip for t in tps if t] if tps and entry is not None else [float(x) for x in tp_pips or []] if not tps else []
    return (round(down, 2), round(max(ups), 2)) if down and ups else None
