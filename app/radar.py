"""Radar: come sarebbe andato un canale, senza aprire nessuna operazione.

Rilegge i messaggi del canale degli ultimi giorni (restano su Telegram) e li confronta con i prezzi
al minuto di MetaTrader (restano nello storico del broker), usando le impostazioni attuali.
Funziona quindi anche se il computer è rimasto spento: si recupera tutto all'apertura.
"""
from __future__ import annotations

import asyncio
import bisect
import datetime as dt
import json
import logging
import re
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .config import DATA_DIR
from .parser import (LEVELS_WAIT, complete_signal, describe, entry_window, find_duplicate, fingerprint, first_tp,
                     parse_message)

log = logging.getLogger(__name__)

HORIZON = 60 * 86400         # un segnale viene seguito fino alla chiusura (al massimo 60 giorni)
RADAR_DIR = DATA_DIR / "radar"
CACHE_DIR = RADAR_DIR / "prezzi"


# ============================================================================ ora del broker
def _nth_sunday(year, month, n):
    first = dt.datetime(year, month, 1, tzinfo=dt.timezone.utc)
    return first + dt.timedelta(days=(6 - first.weekday()) % 7 + 7 * (n - 1))


def us_dst(utc_ts: float) -> bool:
    d = dt.datetime.fromtimestamp(utc_ts, dt.timezone.utc)
    start = _nth_sunday(d.year, 3, 2).replace(hour=7)
    end = _nth_sunday(d.year, 11, 1).replace(hour=6)
    return start <= d < end


def server_offset(utc_ts: float, base: int) -> int:
    """Differenza ora del broker − UTC in quel momento.

    Quasi tutti i broker MetaTrader usano GMT+2 d'inverno e GMT+3 d'estate (cambio insieme agli USA):
    in quel caso l'ora legale viene applicata data per data; altrimenti la differenza è fissa.
    """
    if base in (7200, 10800):
        return 7200 + 3600 * us_dst(utc_ts)
    return base


def measured_offset(server_now: int, utc_now: float) -> int | None:
    """Differenza attuale broker − UTC misurata da MetaTrader, None se non si può (mercato chiuso)."""
    raw = server_now - utc_now
    q = round(raw / 900) * 900
    if server_now and abs(raw - q) < 180 and abs(q) <= 14 * 3600:
        return int(q)
    return None


def measure_offset(server_now: int, utc_now: float, saved: int | None) -> int:
    """Differenza attuale broker − UTC (se il mercato è chiuso usa l'ultima misurata)."""
    q = measured_offset(server_now, utc_now)
    if q is not None:
        return q
    return saved if saved is not None else 7200


# ============================================================================ risultati
@dataclass
class RSignal:
    msg_id: int
    t: int                       # ora del broker del messaggio
    symbol: str
    side: str
    otype: str
    entry: float | None
    entry2: float | None
    sl: float | None
    tps: list
    text: str
    status: str = ""             # vinto / perso / pareggio / aperto / ignorato: … / scaduto / senza prezzi
    points: float = 0.0
    money: float | None = None
    entry_t: int | None = None
    entry_p: float | None = None
    exit_t: int | None = None
    exit_p: float | None = None
    sl_now: float | None = None
    tp_first: float | None = None
    exits: list = field(default_factory=list)
    edited: bool = False         # il canale ha modificato il messaggio dopo averlo inviato
    vpp: float | None = None     # valore di 1 punto con 1 lotto, in dollari (None = non stimabile)
    vpp_acc: float | None = None  # valore esatto di 1 punto con 1 lotto nella valuta del conto (dati di MetaTrader)
    lots: float = 1.0            # quante volte il lotto scelto viene usato (una posizione per TP)
    swap_lot: float | None = None  # swap totale con 1 lotto, valuta del conto (None = non noto)
    exit_reason: str = ""        # TP, SL, Pareggio, TP + pareggio, Chiuso dal canale…
    spark: list = field(default_factory=list)   # miniatura del grafico: [[tempo, prezzo], …]
    parent: int | None = None    # entrata in più («aggiungi un'entrata a …»): il messaggio del segnale di partenza
    tp_pips: list = field(default_factory=list)   # «TP: 100/200 PIPS»: distanze dall'entrata (1 pip = 10 punti)
    sl_pips: float | None = None                  # «SL: 30 pips»: distanza dall'entrata


@dataclass
class RMessage:
    msg_id: int
    t: int
    text: str
    reading: str
    note: str = ""
    edited: bool = False
    reply_to: int | None = None  # messaggio a cui risponde (per rifare le simulazioni con gli stessi dati)


@dataclass
class Report:
    channel_id: int
    channel: str
    days: int
    generated: str
    signals: list
    messages: list
    stats: dict
    equity: list
    error: str = ""
    spreads: dict = field(default_factory=dict)      # spread usato nella stima, in punti, per simbolo
    usd_to_acc: float | None = None                  # 1 dollaro in valuta del conto
    currency: str = "USD"
    note: str = ""
    precise: bool = False                            # spread storico e dati esatti del simbolo dal ponte
    settings_sig: str = ""                           # impostazioni del Radar usate per questa analisi
    specs: dict = field(default_factory=dict)        # dati del simbolo dal broker (valore del punto, swap)
    points: dict = field(default_factory=dict)       # dimensione del punto per simbolo (da MetaTrader)
    reader: int = 0                                   # versione della lettura dei segnali usata (vedi READER)
    sim: int = 0                                      # versione del calcolo usata (vedi SIM)

    def to_json(self) -> str:
        d = asdict(self)
        return json.dumps(d, ensure_ascii=False)

    @staticmethod
    def from_json(text: str) -> "Report":
        d = json.loads(text)
        d["signals"] = [RSignal(**x) for x in d["signals"]]
        d["messages"] = [RMessage(**x) for x in d["messages"]]
        return Report(**d)


def save_report(rep: Report):
    RADAR_DIR.mkdir(parents=True, exist_ok=True)
    p = RADAR_DIR / f"canale_{rep.channel_id}.json"
    p.write_text(rep.to_json(), encoding="utf-8")
    with _REPORTS_LOCK:
        _REPORTS.pop(str(p), None)


# versione della lettura dei segnali: le analisi fatte con una lettura più vecchia vanno rifatte («Aggiorna»)
# 2 = 3.40: TP in pips, più TP con «/», errori di battitura negli SL/TP, protezione dai messaggi non istruzioni
# 4 = 3.48: frasi al negativo, SL in pips, «buy above», «SL a +20 pips», metà + nuovo SL, più lingue
# 5 = 3.59: i segnali con una riga pubblicitaria in fondo («Deposit $300 get FREE VIP 👉 link») non sono più scartati
READER = 5
# versione del calcolo: 1 = 3.58, SL e TP controllati anche nel resto del minuto dell'entrata
# 2 = 3.59: posizioni con il TP già superato rifiutate (come MetaTrader), mai oltre il primo TP, entrata nella fascia
#     nel punto giusto della candela, ora del broker non più «corretta» canale per canale, pareggio all'entrata scritta
SIM = 2

_REPORTS: dict = {}            # analisi già lette: si rileggono dal disco solo se il file cambia
_REPORTS_LOCK = threading.Lock()
_REPORTS_MAX = 8


def load_report(cid: int) -> Report | None:
    """Analisi salvata del canale (da trattare in sola lettura: per cambiarla si usa save_report)."""
    p = RADAR_DIR / f"canale_{cid}.json"
    try:
        st = p.stat()
    except OSError:
        return None
    key = (str(p), st.st_mtime_ns, st.st_size)
    with _REPORTS_LOCK:
        hit = _REPORTS.get(str(p))
        if hit and hit[0] == key:
            return hit[1]
    try:
        rep = Report.from_json(p.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError, KeyError):
        return None
    with _REPORTS_LOCK:
        _REPORTS[str(p)] = (key, rep)
        while len(_REPORTS) > _REPORTS_MAX:
            _REPORTS.pop(next(iter(_REPORTS)))
    return rep


# ============================================================================ simulazione
CONTRACT = {"XAU": 100, "XAG": 5000, "XPT": 100, "XPD": 100, "BTC": 1, "ETH": 1, "LTC": 1, "XRP": 1, "SOL": 1}
CURRENCIES = {"USD", "EUR", "GBP", "JPY", "CHF", "AUD", "NZD", "CAD", "XAU", "XAG", "XPT", "XPD", "BTC", "ETH", "LTC",
              "XRP", "SOL", "SGD", "HKD", "NOK", "SEK", "ZAR", "MXN", "TRY", "PLN", "CNH"}


def _point(bars) -> float:
    """Dimensione di un punto dedotta dai prezzi (solo se MetaTrader non l'ha fornita)."""
    best = 0
    for b in bars[-300:]:
        for v in b[1:5]:
            txt = f"{v:.6f}".rstrip("0")
            best = max(best, len(txt.split(".")[1]) if "." in txt else 0)
    return 10 ** -best if best else 1.0


def value_per_point(symbol: str, point: float, price: float) -> float | None:
    """Quanti dollari vale 1 punto con 1 lotto (contratti standard). None se non stimabile (indici, cross…)."""
    letters = re.sub(r"[^A-Z]", "", symbol.upper().split(".")[0])
    if len(letters) < 6 or letters[:3] not in CURRENCIES or letters[3:6] not in CURRENCIES:
        return None
    base, quote = letters[:3], letters[3:6]
    contract = CONTRACT.get(base, 100000)
    value_in_quote = contract * point
    if quote == "USD":
        return value_in_quote
    if base == "USD" and price:
        return value_in_quote / price
    return None


def level_ok(kind: str, buy: bool, ref: float | None, level: float | None) -> bool:
    """Nuovo SL/TP del canale sensato (come la copia vera): dalla parte giusta del prezzo e entro il 5%."""
    if not ref or level is None or level <= 0 or abs(level - ref) / ref > 0.05:
        return False
    if kind == "move_sl":
        return level < ref if buy else level > ref
    return level > ref if buy else level < ref


def _weights(n, s) -> list[float]:
    """Peso di ogni posizione rispetto al lotto scelto (come il lotto fisso del programma vero)."""
    ws = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", s.get("lot_split") or "")][:n]
    if ws and sum(ws) > 0:
        if len(ws) < n:
            rest = max(0.0, 100 - sum(ws))
            ws += [rest / (n - len(ws))] * (n - len(ws))
        tot = sum(ws)
        return [w / tot for w in ws]          # ripartizione: il lotto è il totale del segnale
    return [1.0] * n                          # senza ripartizione: ogni posizione ha il lotto intero


def _blocked(s, side, symbol, utc_ts) -> str | None:
    """Filtri delle impostazioni: direzione, simboli, giorni e orari (ora del Mac, come la copia vera)."""
    from .settings import split_words
    if s["direction_filter"] != "both" and side != s["direction_filter"]:
        return f"solo {s['direction_filter'].upper()}"
    base = re.sub(r"[^A-Z0-9]", "", symbol.upper().split(".")[0])
    if any(base.startswith(re.sub(r"[^A-Z0-9]", "", b.upper())) for b in split_words(s["blocked_symbols"]) if b):
        return "simbolo bloccato"
    allowed = [re.sub(r"[^A-Z0-9]", "", a.upper()) for a in split_words(s["allowed_symbols"]) if a]
    if allowed and not any(base.startswith(a) for a in allowed):
        return "simbolo non ammesso"
    local = dt.datetime.fromtimestamp(utc_ts)
    if local.weekday() not in s["days"]:
        return "giorno non attivo"
    if s["hours_enabled"]:
        a, b, hm = s["hours_start"], s["hours_end"], local.strftime("%H:%M")
        inside = (a <= hm <= b) if a <= b else (hm >= a or hm <= b)
        if not inside:
            return "fuori orario"
    return None


EXEC_DELAY = 1   # secondi tra il messaggio e l'ordine nella copia vera


def price_at(bars, times, t):
    """Prezzo (bid) stimato in un istante: interpolato dentro la candela al minuto che lo contiene."""
    i = bisect.bisect_right(times, t) - 1
    if i < 0 or t - times[i] >= 120:
        return None, None
    o, c = bars[i][1], bars[i][4]
    frac = min(1.0, max(0.0, (t - times[i]) / 60))
    return o + (c - o) * frac, i


def _path(bar) -> list:
    """Percorso del prezzo dentro una candela al minuto: apertura → minimo → massimo → chiusura (se sale) o apertura
    → massimo → minimo → chiusura (se scende), 20 secondi per tratto. Lo stesso per entrata, SL e TP."""
    o, h, l_, c = bar[1], bar[2], bar[3], bar[4]
    return [o, l_, h, c] if c >= o else [o, h, l_, c]


def path_at(bar, frac: float):
    """(prezzo, tratto, frazione del tratto) nel percorso della candela a frac (0-1) del minuto."""
    pth = _path(bar)
    pos = min(max(frac, 0.0), 1.0) * 3
    k = min(2, int(pos))
    f = pos - k
    return pth[k] + (pth[k + 1] - pth[k]) * f, k, f


def path_enter(bar, lo, hi):
    """(tratto, frazione, prezzo) del primo punto del percorso della candela dentro [lo, hi] (None = senza limite),
    o None se non ci entra mai."""
    pth = _path(bar)

    def inside(x):
        return (lo is None or x >= lo - 1e-9) and (hi is None or x <= hi + 1e-9)
    for k in range(3):
        a, b = pth[k], pth[k + 1]
        if inside(a):
            return k, 0.0, a
        hits = [((edge - a) / (b - a), edge) for edge in (lo, hi)
                if edge is not None and a != b and min(a, b) <= edge <= max(a, b) and inside(edge)]
        if hits:
            f, edge = min(hits)
            return k, f, edge
    return (2, 1.0, pth[3]) if inside(pth[3]) else None


def path_cross(bar, level: float):
    """(tratto, frazione) del primo punto in cui il percorso della candela tocca level ((0, 0) se già all'apertura)."""
    pth = _path(bar)
    for k in range(3):
        a, b = pth[k], pth[k + 1]
        if min(a, b) <= level <= max(a, b):
            return k, (0.0 if a == b else (level - a) / (b - a))
    return 0, 0.0


def _nights(t1, t2, swap3):
    """Notti di swap tra due istanti (ora del broker). swap3: giorno del triplo (0=domenica … 6=sabato)."""
    n = 0
    d = (int(t1) // 86400 + 1) * 86400          # prima mezzanotte dopo l'entrata
    while d <= t2:
        day_before = dt.datetime.fromtimestamp(d - 1, dt.timezone.utc)
        mql_wd = (day_before.weekday() + 1) % 7   # lunedì=1 … domenica=0
        if 1 <= mql_wd <= 5:
            n += 3 if mql_wd == swap3 else 1
        d += 86400
    return n


BLK = 32                    # candele per blocco: i blocchi in cui non può succedere niente si saltano in un colpo
_BLOCKS: dict = {}
_TIMES: dict = {}


def _blocks(bars, pt, spread):
    """Minimo e massimo di ogni blocco di candele (anche con lo spread, per i SELL). Calcolati una volta per serie di
    candele: con «Migliora impostazioni» la stessa serie serve per migliaia di simulazioni."""
    key = (id(bars), len(bars), pt, spread)
    hit = _BLOCKS.get(key)
    if hit is not None and hit[0] is bars and hit[2] is bars[-1]:
        return hit[1]
    lo_, hi_, slo, shi = [], [], [], []
    for i0 in range(0, len(bars) - BLK + 1, BLK):
        a = b_ = sa = sb = None
        for x in bars[i0:i0 + BLK]:
            mn, mx = min(x[1:5]), max(x[1:5])
            spx = x[5] * pt if len(x) > 5 and x[5] > 0 else spread
            if a is None:
                a, b_, sa, sb = mn, mx, mn + spx, mx + spx
            else:
                a, b_, sa, sb = min(a, mn), max(b_, mx), min(sa, mn + spx), max(sb, mx + spx)
        lo_.append(a)
        hi_.append(b_)
        slo.append(sa)
        shi.append(sb)
    if len(_BLOCKS) >= 8:
        _BLOCKS.clear()
    _BLOCKS[key] = (bars, (lo_, hi_, slo, shi), bars[-1])
    return _BLOCKS[key][1]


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


def tp_targets(subs, tp_n, level, buy, signal_tps, pt):
    """Le posizioni (ancora aperte) a cui va un «nuovo TP» del canale, come Engine._tp_targets:
    - «TP2 a …»: solo la posizione del TP2 (nessuna se non c'è);
    - un TP senza numero: se le posizioni hanno TP diversi non li rende tutti uguali: se è uno dei TP che ci sono già
      (il canale li ripete) non cambia niente, altrimenti cambia solo l'ultimo TP."""
    live = [x for x in subs if x["open"] > 0]
    if tp_n:
        hit = [x for x in live if x.get("slot") == tp_n]
        if not hit and len(live) == 1 and live[0].get("slot") is None:
            return live
        return hit
    tps_now = {round(x["tp"], 6) for x in live if x["tp"] is not None}
    if len(live) <= 1 or len(tps_now) <= 1:
        return live
    tol = (pt or 0.0) / 2 + abs(level) * 1e-9
    if any(abs(level - t) <= tol for t in list(tps_now) + [float(v) for v in (signal_tps or []) if v]):
        return []
    with_tp = [x for x in live if x["tp"] is not None]
    return [(max if buy else min)(with_tp, key=lambda x: x["tp"])] if with_tp else []


def simulate_signal(sig: RSignal, bars: list, events: list, s: dict, spread: float = 0.0, point: float | None = None,
                    spec: dict | None = None, max_positions: int | None = None, times: list | None = None):
    """Simula un segnale sulle candele M1 (prezzi bid, come in MetaTrader).

    spread: spread di riserva (se le candele non hanno quello storico). Dentro ogni minuto il prezzo
    segue il percorso apertura → minimo → massimo → chiusura (o massimo prima del minimo se la candela
    è ribassista), come il Tester di MetaTrader: così si sa se arriva prima lo SL o il TP.
    """
    if not bars:
        sig.status = "senza prezzi"
        return
    if times is None:                       # tempi delle candele (passati già pronti quando i segnali sono tanti)
        times = [b[0] for b in bars]
    pt = point or _point(bars)
    side = 1 if sig.side == "buy" else -1
    buy = side > 0

    def sp(j):
        b = bars[j]
        return b[5] * pt if len(b) > 5 and b[5] > 0 else spread

    t_exec = sig.t + EXEC_DELAY
    waited = False          # entrata dopo un'attesa (prezzo o ordine pendente): i messaggi di prima non la riguardano
    # ---- entrata
    # candela dell'entrata e punto del suo percorso: il resto di quel minuto conta già per SL e TP (prima si
    # guardava solo dal minuto dopo: due copie dello stesso canale a pochi secondi davano risultati diversi)
    entry_part = None
    if sig.otype == "market":
        bid, i = price_at(bars, times, t_exec)
        if bid is None:                         # messaggio in un momento senza prezzi (es. mercato chiuso)
            i = bisect.bisect_left(times, sig.t)
            if i >= len(bars) or bars[i][0] - sig.t > 3 * 3600:
                sig.status = "senza prezzi"
                return
            bid, entry_t = bars[i][1], bars[i][0]
            entry_part = (i, 0, 0.0)
        else:
            entry_t = t_exec
            fe = (t_exec - times[i]) / 60
            if fe < 1:
                bid, k0, f0 = path_at(bars[i], fe)
                entry_part = (i, k0, f0)
        first_check = i + 1
        price = bid + sp(i) if buy else bid
        # prezzi accettati (come la copia vera): margine dal prezzo del segnale dalla parte sfavorevole,
        # subito dalla parte favorevole, mai oltre lo SL né troppo vicino allo SL; spread non oltre il massimo
        wlo = whi = None
        tp1 = None
        if not s["reverse"]:
            zone = s["zone_wait"] and sig.entry is not None
            wlo, whi = entry_window(buy, sig.entry, sig.entry2, sig.sl, s, pt, zone=zone, tps=sig.tps)
            if s.get("skip_past_tp1", True):
                tp1 = first_tp(buy, sig.tps, sig.sl, sig.entry, sig.entry2)
        lim = s.get("max_spread_points") or 0

        def spread_ok(k):
            return not lim or sp(k) <= lim * pt + pt / 2
        bad_price = (wlo is not None and price < wlo) or (whi is not None and price > whi)
        if bad_price or not spread_ok(i):
            deadline = sig.t + max(0, s["zone_wait_seconds"])
            found = None
            for j in range(i + 1, len(bars)):
                if bars[j][0] > deadline:
                    break
                if not spread_ok(j):
                    continue
                add = sp(j) if buy else 0.0
                if (whi is None or bars[j][3] + add <= whi) and (wlo is None or bars[j][2] + add >= wlo):
                    # il punto della candela in cui il prezzo rientra nei prezzi accettati (come la copia vera, che
                    # controlla ogni mezzo secondo): SL e TP contano da lì, non da prima dell'entrata
                    hit = path_enter(bars[j], None if wlo is None else wlo - add, None if whi is None else whi - add)
                    if hit is None:
                        continue
                    found = (j, hit[2] + add, hit[0], hit[1])
                    break
            if not found:
                near_sl = sig.sl and ((buy and wlo is not None and price < wlo) or
                                      (not buy and whi is not None and price > whi))
                late = tp1 is not None and ((buy and price >= tp1 - pt / 2) or (not buy and price <= tp1 + pt / 2))
                if not bad_price:
                    sig.status = "ignorato: spread troppo alto"
                elif late and not near_sl:
                    sig.status = "ignorato: prezzo già oltre il primo TP (segnale in ritardo)"
                elif near_sl:
                    sig.status = "ignorato: troppo vicino allo Stop Loss"
                elif sig.entry2 is not None:
                    sig.status = "ignorato: prezzo fuori dalla fascia"
                else:
                    sig.status = "ignorato: prezzo lontano da quello del segnale"
                return
            jf, price, k0, f0 = found
            first_check, entry_t = jf + 1, bars[jf][0] + int(20 * (k0 + f0))
            entry_part = (jf, k0, f0)           # il resto di quella candela, dal punto dell'entrata
            waited = True
        entry_p = price
    else:
        e = sig.entry
        expiry = s["pending_expiry_min"] * 60 if s["pending_expiry_min"] else None   # 0 = mai (come la copia)
        waited = True
        # «cancella» o «chiudete» prima dell'esecuzione: l'ordine pendente viene cancellato (come la copia vera)
        cancels = sorted(t for t, k, _p in events if k in ("cancel", "close"))
        found = None
        for j in range(bisect.bisect_left(times, sig.t), len(bars)):
            t, o, h, l_ = bars[j][:4]
            if (expiry is not None and t - sig.t > expiry) or any(ct <= t for ct in cancels) or t - sig.t > HORIZON:
                break
            add = sp(j) if buy else 0.0                 # i BUY si eseguono all'ask
            hh, ll, oo = h + add, l_ + add, o + add
            if sig.otype == "limit":
                hit = ll <= e if buy else hh >= e
                fill = min(oo, e) if buy else max(oo, e)
            else:
                hit = hh >= e if buy else ll <= e
                fill = max(oo, e) if buy else min(oo, e)
            if hit:
                found = (j, fill)
                break
        if found is None:
            sig.status = "ordine mai eseguito"
            return
        first_check = found[0] + 1
        entry_t, entry_p = bars[found[0]][0], found[1]
        jf = found[0]
        open_fill = abs(found[1] - (bars[jf][1] + (sp(jf) if buy else 0.0))) < 1e-9
        entry_part = (jf, 0, 0.0) if open_fill else (jf,) + path_cross(bars[jf], e - (sp(jf) if buy else 0.0))
    sig.entry_t, sig.entry_p = entry_t, entry_p

    # ---- SL / TP come farebbe il programma
    sl = None if s["reverse"] else sig.sl
    if sl is None and sig.sl_pips and not s["reverse"]:
        sl = entry_p - side * sig.sl_pips * 10 * pt
    if sl is None:
        if s["no_sl_mode"] == "default" or s["reverse"]:
            sl = entry_p - side * s["default_sl_points"] * pt
        elif s["no_sl_mode"] == "ignore":
            sig.status = "ignorato: senza Stop Loss"
            sig.entry_t = sig.entry_p = None
            return
    tps = [] if s["reverse"] else list(sig.tps)
    if not tps and sig.tp_pips and not s["reverse"]:
        tps = [entry_p + side * p_ * 10 * pt for p_ in sig.tp_pips]
    slots = list(range(1, len(tps) + 1))       # quale TP del segnale è ogni posizione (TP1, TP2…)
    mode = s["multi_tp_mode"]
    if tps:                                     # come la copia: «TP da copiare» (tutti, i primi 3, solo il TP2…)
        from .settings import picked_tps
        keep = picked_tps(s, len(tps))
        tps, slots = [tps[i - 1] for i in keep], [slots[i - 1] for i in keep]
    if tps:
        if mode == "first":
            tps, slots = tps[:1], slots[:1]
        elif mode == "last":
            tps, slots = tps[-1:], slots[-1:]
        elif mode == "index":
            i_ = min(max(1, s["tp_index"]) - 1, len(tps) - 1)
            tps, slots = [tps[i_]], [slots[i_]]
    if not tps:
        tps = [entry_p + side * s["default_tp_points"] * pt] if (s["no_tp_mode"] == "default" or s["reverse"]) else [None]
        slots = [None]
    if max_positions is not None:
        tps, slots = tps[:max(1, max_positions)], slots[:max(1, max_positions)]   # come la copia: TP in eccesso tagliati
    if sl is not None and s["sl_adjust_points"]:
        sl -= side * s["sl_adjust_points"] * pt
    tps = [tp - side * s["tp_adjust_points"] * pt if (tp is not None and s["tp_adjust_points"]) else tp for tp in tps]
    weights = _weights(len(tps), s)
    # come la copia vera: un TP con 0% nella ripartizione (es. «100») non apre nessuna posizione
    pairs = [(tp, w, n_) for tp, w, n_ in zip(tps, weights, slots) if w > 0]
    # come MetaTrader («Invalid stops»): con lo SL o il TP già superati al momento dell'entrata la posizione viene
    # rifiutata. Prima il Radar la apriva e la chiudeva subito «al TP» (e metteva le altre a pareggio): i canali che
    # mandano i segnali in ritardo sembravano senza perdite
    jb = entry_part[0] if entry_part is not None else max(0, first_check - 1)
    bid_e = entry_p - sp(jb) if buy else entry_p
    ask_e = entry_p if buy else entry_p + sp(jb)
    if sl is not None and ((buy and sl >= bid_e) or (not buy and sl <= ask_e)):
        sig.status = "ignorato: prezzo già oltre lo Stop Loss"
        sig.entry_t = sig.entry_p = None
        return
    pairs = [(tp, w, n_) for tp, w, n_ in pairs if tp is None or (tp > bid_e if buy else tp < ask_e)]
    if not pairs:
        sig.status = "ignorato: prezzo già oltre il TP (MetaTrader rifiuta l'ordine)"
        sig.entry_t = sig.entry_p = None
        return
    tps, weights = [p[0] for p in pairs], [p[1] for p in pairs]
    subs = [{"tp": tp, "sl": sl, "w": w, "open": w, "pnl": 0.0, "exit": None, "slot": n_} for tp, w, n_ in pairs]
    sig.lots = sum(weights)
    sig.n_pos = len(subs)
    sig.tp_first = next((tp for tp in tps if tp is not None), None)
    be_price = entry_p + side * s["be_offset_points"] * pt

    # swap per notte con 1 lotto (valuta del conto)
    swap_night = None
    rate = spec.get("swap_long" if buy else "swap_short") if spec else None
    if spec and spec.get("vpp_acc") and rate is not None:
        if spec.get("swap_mode") == 1:
            swap_night = rate * spec["vpp_acc"]
        elif spec.get("swap_mode") == 4:
            swap_night = rate
        elif spec.get("swap_mode") == 0:
            swap_night = 0.0
    swap_total = 0.0
    alive = len(subs)                   # posizioni ancora aperte (si aggiorna solo quando una si chiude del tutto)

    def close(sub, frac_w, exit_price, t, reason="sl"):
        nonlocal swap_total, alive
        sub["reason"] = reason
        sub["pnl"] += (exit_price - entry_p) * side / pt * frac_w
        sub["open"] -= frac_w
        sig.exits.append((int(t), round(exit_price, 6)))
        if swap_night is not None:
            swap_total += swap_night * frac_w * _nights(entry_t, t, spec.get("swap3", 3))
        if sub["open"] <= 1e-9:
            sub["open"] = 0.0
            sub["exit"] = (t, exit_price)
            alive -= 1

    def to_be(level=None):
        lv = be_price if level is None else level
        for sub in subs:
            if sub["open"] <= 0:
                continue
            # anche uno SL rimasto al pareggio della copia passa a quello del canale (come Engine.breakeven)
            back = sub["sl"] is not None and lv != be_price and abs(sub["sl"] - be_price) < pt / 2
            if back or sub["sl"] is None or (buy and sub["sl"] < lv) or (not buy and sub["sl"] > lv):
                sub["sl"] = sub["be_lv"] = lv

    ch_base, _ch_why = channel_be_level(sig.side, entry_p, sig.entry, sig.sl, s)

    def be_level(pips_pts=None):
        """Pareggio come la copia vera (Engine.breakeven): esattamente l'entrata scritta dal canale (+ i pips di
        «SL a +20 pips») o, se non si può, l'entrata della copia + il margine del pareggio."""
        if ch_base is None:
            return entry_p + side * (s["be_offset_points"] if pips_pts is None else pips_pts) * pt
        return ch_base + side * (pips_pts or 0) * pt

    def channel_be(ref):
        """«SL a pareggio» del canale; se il prezzo è già oltre l'entrata del canale, l'entrata della copia; se è oltre
        anche quella, MetaTrader rifiuterebbe lo SL: niente."""
        lv = be_level()
        if level_ok("move_sl", buy, ref, lv):
            to_be(lv)
        elif lv != be_price and level_ok("move_sl", buy, ref, be_price):
            to_be(None)

    def sl_reason(sub):
        if sub.get("trailed"):
            return "trail"
        return "be" if sub["sl"] is not None and (abs(sub["sl"] - be_price) < pt / 2 or (
            sub.get("be_lv") is not None and abs(sub["sl"] - sub["be_lv"]) < pt / 2)) else "sl"

    def on_tp(j):
        """Dopo ogni TP preso: pareggio sulle altre posizioni (se scelto)."""
        if s["be_on_tp1"]:
            to_be(be_level())

    def walk(j, part=None):
        """Percorso del prezzo dentro la candela j: SL e TP nell'ordine in cui vengono toccati.
        part = (tratto, frazione): solo il resto della candela dopo l'entrata."""
        t, o, h, l_, c = bars[j][:5]
        spj = 0.0 if buy else sp(j)
        # scorciatoia (stesso identico risultato): se nessuno SL/TP sta dentro il minimo-massimo della candela,
        # in questo minuto non succede niente. È il caso di quasi tutte le candele: simulazioni molto più veloci.
        lo, hi = min(o, h, l_, c), max(o, h, l_, c)
        for sub in subs:
            if sub["open"] <= 0:
                continue
            s_l, t_p = sub["sl"], sub["tp"]
            if buy:
                if (s_l is not None and lo <= s_l) or (t_p is not None and hi >= t_p):
                    break
            elif (s_l is not None and hi >= s_l - spj) or (t_p is not None and lo <= t_p - spj):
                break
        else:
            return
        if buy:
            spj = sp(j)

        def trig(sub, kind):            # livello in prezzo bid: i SELL chiudono all'ask (bid + spread)
            lv = sub[kind]
            return None if lv is None else (lv if buy else lv - spj)
        for sub in subs:                # salto in apertura oltre SL o TP
            if sub["open"] <= 0 or part is not None:
                continue
            slb, tpb = trig(sub, "sl"), trig(sub, "tp")
            px = o if buy else o + spj
            if slb is not None and ((buy and o <= slb) or (not buy and o >= slb)):
                close(sub, sub["open"], px, t, sl_reason(sub))
            elif tpb is not None and ((buy and o >= tpb) or (not buy and o <= tpb)):
                close(sub, sub["open"], px, t, "tp")
                on_tp(j)
        path = [o, l_, h, c] if c >= o else [o, h, l_, c]
        for seg in range(0 if part is None else part[0], 3):
            a, b = path[seg], path[seg + 1]
            f_in = 0.0                          # dove comincia il tratto (dopo l'entrata, nel minuto dell'entrata)
            if part is not None and seg == part[0]:
                f_in = part[1]
                a = a + (b - a) * f_in
            start = 0.0
            while True:
                best = None
                for sub in subs:
                    if sub["open"] <= 0:
                        continue
                    for kind in ("sl", "tp"):
                        lv = trig(sub, kind)
                        if lv is None:
                            continue
                        falling = (kind == "sl") == buy      # SL dei BUY e TP dei SELL scattano con il prezzo in discesa
                        crossed = (b <= lv < a) if falling else (a < lv <= b)
                        if not crossed:
                            continue
                        f = (a - lv) / (a - b) if a != b else 0.0
                        if f + 1e-12 >= start and (best is None or f < best[0] - 1e-12 or
                                                   (abs(f - best[0]) <= 1e-12 and kind == "sl")):
                            best = (f, sub, kind)
                if best is None:
                    break
                f, sub, kind = best
                close(sub, sub["open"], sub[kind], t + int(20 * (seg + f_in + (1 - f_in) * f)),
                      "tp" if kind == "tp" else sl_reason(sub))
                if kind == "tp":
                    on_tp(j)
                start = f

    if entry_part is not None:          # resto del minuto dell'entrata
        walk(entry_part[0], entry_part[1:])
    ev = sorted(e for e in events if e[0] >= sig.t and e[1] != "cancel")
    if waited:
        # messaggi arrivati mentre l'operazione non era ancora aperta: non la riguardano
        # (solo «nuovo SL» vale anche per l'ordine pendente, come nella copia vera)
        for et, kind, prm in ev:
            if et < entry_t and kind == "move_sl" and sig.otype != "market" and level_ok(kind, buy, sig.entry, prm):
                for sub in subs:
                    sub["sl"] = prm
            elif et < entry_t and kind == "move_tp" and sig.otype != "market" and level_ok(kind, buy, sig.entry, prm[0]):
                for sub in tp_targets(subs, prm[1], prm[0], buy, sig.tps, pt):
                    sub["tp"] = prm[0]
        ev = [e for e in ev if e[0] >= entry_t]
    k = 0
    be_auto_done = False
    be_pts, trail = s["be_after_points"], s.get("trailing_points")
    end_t = sig.t + HORIZON
    last_j = None
    # blocchi di candele «tranquilli» (nessuno SL/TP/pareggio/trailing raggiungibile, nessun messaggio del canale):
    # si saltano interi, con lo stesso identico risultato
    blk = _blocks(bars, pt, spread) if times is not None and len(bars) >= 4 * BLK else None
    eps = pt * 1e-3
    skip_to = 0
    for j in range(first_check, len(bars)):
        if j < skip_to:
            continue
        t = bars[j][0]
        if t > end_t:
            break
        if blk is not None and not j % BLK and j // BLK < len(blk[0]) and alive > 0:
            jb = j + BLK - 1
            tb = bars[jb][0]
            if tb <= end_t and (k >= len(ev) or ev[k][0] >= tb):
                bi = j // BLK
                quiet = True
                if buy:
                    lo_b, hi_b = blk[0][bi], blk[1][bi]
                    for sub in subs:
                        if sub["open"] > 0 and ((sub["sl"] is not None and lo_b <= sub["sl"] + eps) or
                                                (sub["tp"] is not None and hi_b >= sub["tp"] - eps)):
                            quiet = False
                            break
                    if quiet and be_pts and not be_auto_done and hi_b - entry_p >= be_pts * pt - eps:
                        quiet = False
                    if quiet and trail and hi_b - entry_p > trail * pt - eps:
                        quiet = False
                else:
                    lo_b, hi_b = blk[2][bi], blk[3][bi]          # già con lo spread (i SELL chiudono all'ask)
                    for sub in subs:
                        if sub["open"] > 0 and ((sub["sl"] is not None and hi_b >= sub["sl"] - eps) or
                                                (sub["tp"] is not None and lo_b <= sub["tp"] + eps)):
                            quiet = False
                            break
                    if quiet and be_pts and not be_auto_done and entry_p - lo_b >= be_pts * pt - eps:
                        quiet = False
                    if quiet and trail and entry_p - lo_b > trail * pt - eps:
                        quiet = False
                if quiet:
                    skip_to = j + BLK
                    last_j = jb
                    continue
        last_j = j
        while k < len(ev) and ev[k][0] < t:      # messaggi del canale arrivati prima di questa candela
            et, kind, prm = ev[k]
            k += 1
            pb, pj = price_at(bars, times, et + EXEC_DELAY)
            if pb is None:
                pb, pj = bars[j][1], j
            exit_px = pb if buy else pb + sp(pj)  # chiusura a mercato nel momento del messaggio
            if kind == "breakeven" and prm:              # «SL a +20 pips»: pareggio con un guadagno bloccato
                lv = be_level(prm * 10)
                if not level_ok("move_sl", buy, pb if buy else pb + sp(pj), lv):
                    lv = entry_p + side * prm * 10 * pt
                if level_ok("move_sl", buy, pb if buy else pb + sp(pj), lv):
                    for sub in subs:
                        if sub["open"] > 0 and (sub["sl"] is None or (lv - sub["sl"]) * side > 0):
                            sub["sl"] = lv
            elif kind == "breakeven":
                channel_be(pb if buy else pb + sp(pj))
            elif kind == "move_sl":
                if level_ok(kind, buy, pb if buy else pb + sp(pj), prm):
                    for sub in subs:
                        if sub["open"] > 0:
                            sub["sl"] = prm
            elif kind == "move_tp":
                level, tp_n = prm
                if level_ok(kind, buy, pb if buy else pb + sp(pj), level):
                    for sub in tp_targets(subs, tp_n, level, buy, sig.tps, pt):
                        sub["tp"] = level
            elif kind == "close":
                for sub in subs:
                    if sub["open"] > 0:
                        close(sub, sub["open"], exit_px, et + EXEC_DELAY, "channel")
            elif kind == "partial":
                pct, also_be = prm
                for sub in subs:
                    if sub["open"] > 0:
                        close(sub, sub["open"] * pct / 100, exit_px, et + EXEC_DELAY, "partial")
                if also_be:
                    channel_be(pb if buy else pb + sp(pj))
        walk(j)
        if be_pts and not be_auto_done and alive > 0:
            b = bars[j]
            fav = (b[2] - entry_p) if buy else (entry_p - (b[3] + sp(j)))
            if fav >= be_pts * pt:
                lv = be_level()
                ref = entry_p + side * be_pts * pt          # il prezzo quando scatta
                to_be(lv if level_ok("move_sl", buy, ref, lv) else None)
                be_auto_done = True
        if trail and alive > 0:
            # trailing stop come nella copia vera: oltre X punti di guadagno lo SL segue il prezzo a X punti di
            # distanza (si sposta solo di almeno «passo» punti). Con le candele: vale dalla candela successiva.
            b = bars[j]
            best_px = b[2] if buy else b[3] + sp(j)
            if (best_px - entry_p) * side > s["trailing_points"] * pt:
                new = best_px - side * s["trailing_points"] * pt
                step = max(1, s.get("trailing_step_points", 10)) * pt
                for sub in subs:
                    if sub["open"] > 0 and (sub["sl"] is None or (new - sub["sl"]) * side > step):
                        sub["sl"] = new
                        sub["trailed"] = True
        if alive <= 0:
            break

    still_open = any(sub["open"] > 0 for sub in subs)
    total = sum(sub["pnl"] for sub in subs)
    if still_open and last_j is not None:
        last = bars[last_j]
        now_p = last[4] if buy else last[4] + sp(last_j)
        total += sum((now_p - entry_p) * side / pt * sub["open"] for sub in subs if sub["open"] > 0)
        if swap_night is not None:
            swap_total += swap_night * sum(sub["open"] for sub in subs) * _nights(entry_t, last[0], spec.get("swap3", 3))
    sig.points = round(total, 1)
    sig.swap_lot = round(swap_total, 4) if swap_night is not None else None
    sig.sl_now = next((sub["sl"] for sub in subs if sub["sl"] is not None), None)
    if still_open:
        sig.status = "aperto"
        sig.exit_t, sig.exit_p = (bars[last_j][0], bars[last_j][4]) if last_j is not None else (None, None)
    else:
        sig.exit_t = max(sub["exit"][0] for sub in subs if sub["exit"])
        tot_w = sum(sub["w"] for sub in subs) or 1
        sig.exit_p = sum(sub["exit"][1] * sub["w"] for sub in subs if sub["exit"]) / tot_w
        sig.status = "vinto" if sig.points > 0.5 else ("perso" if sig.points < -0.5 else "pareggio")
    reasons = {sub.get("reason") for sub in subs if sub["exit"]}
    if still_open:
        sig.exit_reason = "Aperto"
    elif reasons == {"tp"}:
        sig.exit_reason = "TP"
    elif reasons <= {"tp", "be"} and "tp" in reasons:
        sig.exit_reason = "TP + pareggio"
    elif reasons == {"be"}:
        sig.exit_reason = "Pareggio"
    elif reasons <= {"channel", "partial"}:
        sig.exit_reason = "Chiuso dal canale"
    elif "trail" in reasons and reasons <= {"tp", "trail", "be", "partial"}:
        sig.exit_reason = "TP + trailing stop" if "tp" in reasons else "Trailing stop"
    elif reasons == {"sl"}:
        sig.exit_reason = "SL"
    elif "tp" in reasons and "sl" in reasons:
        sig.exit_reason = "TP + SL"
    else:
        sig.exit_reason = "Chiuso"
    sig.vpp = value_per_point(sig.symbol, pt, entry_p)
    sig.vpp_acc = spec.get("vpp_acc") if spec else None


def calibrate_offset(messages, s, resolve, rates_for, parsed: list | None = None) -> int:
    """Correzione dell'ora del broker (in secondi) confrontando i prezzi d'entrata dei segnali con i prezzi reali.

    Se un broker usa un fuso orario diverso dal solito, i segnali finirebbero sulle candele sbagliate:
    si prova a spostare di ±1/±2 ore e si sceglie lo spostamento che fa combaciare i prezzi.
    """
    samples = []
    times_of: dict = {}          # tempi delle candele: una volta per simbolo (prima: per ogni segnale, ~30 s in un anno)
    if parsed is None or len(parsed) != len(messages):
        parsed = [(parse_message(m["text"], s, None), None) for m in messages]
    for m, (r, _d) in zip(messages, parsed):
        if r["kind"] != "signal" or r["entry"] is None or r["order_type"] != "market" or not r["symbol"]:
            continue
        sym = resolve(r["symbol"])
        bars = rates_for(sym) if sym else []
        if bars:
            entry = r["entry"] if r.get("entry2") is None else (r["entry"] + r["entry2"]) / 2
            if sym not in times_of:
                times_of[sym] = [b[0] for b in bars]
            samples.append((m["t"], entry, bars, times_of[sym]))
    if len(samples) < 3:
        return 0
    scores = {}
    for delta in (0, -3600, 3600, -7200, 7200):
        errs = []
        for t, entry, bars, times in samples:
            p, _i = price_at(bars, times, t + delta)
            if p is not None:
                errs.append(abs(p - entry) / max(abs(entry), 1e-9))
        if len(errs) >= max(3, len(samples) // 2):
            errs.sort()
            scores[delta] = errs[len(errs) // 2]
    if 0 not in scores or not scores:
        return 0
    best = min(scores, key=scores.get)
    return best if best != 0 and scores[best] < scores[0] * 0.5 else 0


def parse_all(messages: list[dict], s: dict) -> list:
    """Lettura di tutti i messaggi, fatta una volta sola: dipende solo dalle parole chiave e dai simboli,
    non dalle impostazioni di gestione (così «Migliora impostazioni» non rilegge il canale a ogni prova)."""
    out = []
    for m in messages:
        r = parse_message(m["text"], s, None)
        out.append((r, describe(r)))
    return out


def analyze(messages: list[dict], s: dict, resolve, rates_for, spreads: dict | None = None,
            points: dict | None = None, specs: dict | None = None, parsed: list | None = None,
            sparks: bool = True) -> tuple[list, list, dict, list]:
    """messages: [{id, t (ora broker), utc, text, reply_to, edited}] in ordine di tempo.
    resolve(raw) → simbolo del broker o None.   rates_for(symbol) → candele M1 [(t,o,h,l,c)].
    spreads / points: per simbolo, in prezzo (dati letti da MetaTrader).
    parsed: messaggi già letti con parse_all (stesse parole chiave). sparks=False: senza miniature dei grafici.
    """
    spreads, points, specs = spreads or {}, points or {}, specs or {}
    signals: list[RSignal] = []
    rmsgs: list[RMessage] = []
    events: dict[int, list] = {}
    by_msg: dict[int, RSignal] = {}
    adds: dict[int, int] = {}            # entrate in più per segnale
    seen: dict = {}
    window = max(1, int(s["duplicate_window_min"])) * 60
    dups = 0
    waiting = None                       # come la copia vera: segnale senza SL che aspetta i livelli (segnale, tempo)

    def duplicate(fp, t) -> bool:
        """Stessa regola della copia vera: vale la prima volta, poi i doppi entro la finestra si ignorano."""
        nonlocal dups
        if not s["ignore_duplicates"] or fp is None:
            return False
        for key in [x for x, tt in seen.items() if t - tt >= window]:
            del seen[key]
        if find_duplicate(fp, seen) is not None:
            dups += 1
            return True
        seen[fp] = t
        return False

    if parsed is None or len(parsed) != len(messages):
        parsed = parse_all(messages, s)
    for m, (r, desc) in zip(messages, parsed):
        rm = RMessage(m["id"], m["t"], m["text"][:500], desc, edited=bool(m.get("edited")),
                      reply_to=m.get("reply_to"))
        rmsgs.append(rm)
        kind = r["kind"]
        if kind in ("none", "ignore"):
            continue
        if kind == "signal":
            if not r["symbol"]:
                rm.note = "simbolo non riconosciuto"
                continue
            if duplicate(fingerprint(r), m["t"]):
                rm.note = "doppio: ignorato"
                continue
            sym = resolve(r["symbol"])
            side = r["side"]
            if s["reverse"]:
                side = "sell" if side == "buy" else "buy"
            otype = r["order_type"]
            if s["order_type_mode"] == "market" or s["reverse"]:
                otype = "market"
            elif s["order_type_mode"] == "limit" and r["entry"] is not None:
                otype = "limit"
            if otype in ("limit", "stop") and r["entry"] is None:
                otype = "market"
            sig = RSignal(m["id"], m["t"], sym or r["symbol"], side, otype, r["entry"], r.get("entry2"),
                          r["sl"], list(r["tps"]), m["text"][:500], edited=bool(m.get("edited")),
                          tp_pips=list(r.get("tp_pips") or []), sl_pips=r.get("sl_pips"))
            if not sym:
                sig.status = "ignorato: simbolo non trovato sul broker"
            else:
                why = _blocked(s, side, sym, m["utc"])
                if why:
                    sig.status = f"ignorato: {why}"
            signals.append(sig)
            by_msg[m["id"]] = sig
            rm.note = "segnale"
            waiting = None
            if r["sl"] is None and not r.get("sl_pips") and s["no_sl_mode"] == "ignore" and not s["reverse"] \
                    and not sig.status:
                waiting = (sig, m["t"], r)
                rm.note = "segnale senza SL: aspetta i livelli"
            continue
        if waiting is not None and kind in ("levels", "move_sl"):
            wsig, wt, wr = waiting
            if m["t"] - wt <= LEVELS_WAIT and m.get("reply_to") in (None, wsig.msg_id):
                waiting = None
                r2, why = complete_signal(wr, r)
                if why:
                    rm.note = f"livelli non validi ({why})"
                    continue
                # si apre quando arrivano i livelli, con SL e TP del secondo messaggio
                wsig.t, wsig.sl = m["t"], r2["sl"]
                wsig.tps, wsig.tp_pips = list(r2.get("tps") or []), list(r2.get("tp_pips") or [])
                rm.note = "livelli del segnale"
                continue
            if kind == "levels" and m["t"] - wt <= 1800:
                rm.note = "livelli arrivati troppo tardi"
                continue
        # gestione: stessa regola dei doppi della copia vera (stesso canale, stessa risposta)
        if duplicate(fingerprint(r, 0, m.get("reply_to")), m["t"]):
            rm.note = "doppio: ignorato"
            continue
        follow = {"breakeven": "follow_breakeven", "move_sl": "follow_move_sl", "close": "follow_close",
                  "partial": "follow_partial", "cancel": "follow_cancel", "move_tp": "follow_move_tp",
                  "add_entry": "follow_add_entry"}
        if kind in follow and not s.get(follow[kind], kind != "add_entry"):
            rm.note = "non seguito (impostazioni)"
            continue
        if m.get("reply_to") in by_msg:
            targets = [by_msg[m["reply_to"]]]
        else:
            prev = [x for x in signals if x.t <= m["t"] and not x.status.startswith("ignorato") and x.parent is None]
            if r.get("symbol"):
                prev = [x for x in prev if x.symbol.upper().startswith(r["symbol"].upper()[:6])] or prev
            targets = prev[-1:] if s["updates_target"] == "last_signal" else prev
        if not targets:
            rm.note = "nessun segnale a cui applicarlo"
            continue
        if kind == "add_entry":
            par = targets[-1]
            if adds.get(par.msg_id, 0) >= max(1, int(s.get("add_entry_max", 1))):
                rm.note = "entrate aggiunte già al massimo"
                continue
            if r.get("side") and r["side"] != par.side:
                rm.note = "entrata in più: direzione diversa dal segnale"
                continue
            sl_c = r["sl"] if r.get("sl") is not None else par.sl
            if sl_c is not None and ((par.side == "buy" and r["entry"] <= sl_c) or (par.side == "sell" and r["entry"] >= sl_c)):
                rm.note = "entrata in più oltre lo Stop Loss"
                continue
            adds[par.msg_id] = adds.get(par.msg_id, 0) + 1
            child = RSignal(m["id"], m["t"], par.symbol, par.side, "market", r["entry"], None, sl_c,
                            list(r.get("tps") or par.tps), m["text"][:500], edited=bool(m.get("edited")),
                            parent=par.msg_id)
            signals.append(child)
            rm.note = "entrata in più"
            continue
        evs = []
        if r.get("at_tp") or kind == "close_at":
            rm.note = "istruzione al TP / a un prezzo (il Radar non la simula)"
            continue
        if kind == "breakeven":
            evs.append(("breakeven", r.get("be_offset_pips")))
        elif kind == "move_tp" and r.get("new_tp") is not None:
            evs.append(("move_tp", (r["new_tp"], r.get("tp_n"))))
        elif kind == "move_sl" and r.get("new_sl") is not None:
            evs.append(("move_sl", r["new_sl"]))
        elif kind == "move_sl" and r.get("sl_tp_n"):            # «Move SL to TP1»: il TP1 di ogni segnale
            n = r["sl_tp_n"]
            for tgt in targets:
                if len(tgt.tps) >= n:
                    events.setdefault(tgt.msg_id, []).append((m["t"], "move_sl", tgt.tps[n - 1]))
            rm.note = "gestione"
            continue
        elif kind == "levels":                   # livelli senza segnale in attesa: aggiornano quello aperto
            if s.get("follow_move_sl", True):
                evs.append(("move_sl", r["sl"]))
            if len(r.get("tps") or []) == 1 and s.get("follow_move_tp", True):
                evs.append(("move_tp", (r["tps"][0], None)))
        elif kind == "close":
            evs.append(("close", None))
        elif kind == "partial":
            evs.append(("partial", (r.get("percent") or s["partial_percent"],
                                    bool(r.get("also_breakeven")) and s["follow_breakeven"])))
            if r.get("also_new_sl") is not None and s.get("follow_move_sl", True):
                evs.append(("move_sl", r["also_new_sl"]))    # «Close half and move SL to 2350»
        elif kind == "cancel":
            evs.append(("cancel", None))
        elif kind == "tp_hit":
            act = s["tp_hit_action"]
            if act in ("partial", "partial_be"):
                evs.append(("partial", (s["tp_hit_partial_percent"], act == "partial_be")))
            elif act == "breakeven":
                evs.append(("breakeven", None))
        for tgt in targets:
            for kk, prm in evs:
                events.setdefault(tgt.msg_id, []).append((m["t"], kk, prm))
        rm.note = "gestione" if evs else "nessuna azione"

    times_of: dict = {}

    def bars_times(sym):
        """Candele e loro tempi, calcolati una sola volta per simbolo (un anno = centinaia di migliaia di candele)."""
        if sym not in times_of:
            b = rates_for(sym)
            hit = _TIMES.get(id(b)) if b else None
            if hit is not None and hit[0] is b and len(hit[1]) == len(b) and hit[2] is b[-1]:
                times_of[sym] = hit[:2]              # stessa serie della simulazione di prima («Migliora»)
            else:
                times_of[sym] = (b, [x[0] for x in b] if b else [])
                if b:
                    if len(_TIMES) >= 8:
                        _TIMES.clear()
                    _TIMES[id(b)] = times_of[sym] + (b[-1],)
        return times_of[sym]

    # entrate in più: ordine pendente che scade come quelli dei segnali (al massimo 4 ore se non c'è una scadenza)
    s_add = dict(s, pending_expiry_min=s["pending_expiry_min"] or 240)

    def sim(sig, max_positions=None):
        bars, times = bars_times(sig.symbol)
        evs = events.get(sig.parent if sig.parent is not None else sig.msg_id, [])
        if sig.parent is not None:
            par = by_msg.get(sig.parent)
            if par is not None and par.exit_t and par.status in ("vinto", "perso", "pareggio"):
                # come la copia vera: chiuso il segnale di partenza, l'ordine dell'entrata in più si cancella
                evs = evs + [(par.exit_t, "cancel", None)]
        simulate_signal(sig, bars, evs,
                        s_add if sig.parent is not None else s, spread=spreads.get(sig.symbol, 0.0),
                        point=points.get(sig.symbol), spec=specs.get(sig.symbol), max_positions=max_positions,
                        times=times)

    for sig in signals:
        if not sig.status and sig.parent is None:
            sim(sig)
    # entrate in più (come la copia vera): solo se il segnale di partenza è ancora aperto in quel momento;
    # subito se il prezzo è già lì, altrimenti ordine pendente al prezzo indicato
    executed = ("vinto", "perso", "pareggio", "aperto")
    for ch in [x for x in signals if x.parent is not None and not x.status]:
        par = by_msg.get(ch.parent)
        if par is None or par.status not in executed or par.entry_t is None or par.entry_t > ch.t or \
                (par.exit_t is not None and par.exit_t <= ch.t):
            ch.status = "ignorato: il segnale di partenza non era aperto"
            continue
        bars, times = bars_times(ch.symbol)
        bid, j = price_at(bars, times, ch.t + EXEC_DELAY)
        if bid is None:
            ch.status = "senza prezzi"
            continue
        pt = points.get(ch.symbol) or _point(bars)
        b = bars[j]
        spr = b[5] * pt if len(b) > 5 and b[5] > 0 else spreads.get(ch.symbol, 0.0)
        buy = ch.side == "buy"
        ref = bid + spr if buy else bid
        if abs(ch.entry - ref) / ref > 0.05:
            ch.status = "ignorato: entrata troppo lontana dal prezzo"
            continue
        tol = max(int(s["zone_margin_points"]), 50) * pt
        if buy:
            ch.otype = "limit" if ch.entry < ref - tol else ("stop" if ch.entry > ref + tol else "market")
        else:
            ch.otype = "limit" if ch.entry > ref + tol else ("stop" if ch.entry < ref - tol else "market")
        sim(ch)

    # limiti di posizioni aperte delle impostazioni (totali e per simbolo), in ordine di tempo come la copia vera
    limited = 0
    accepted = []          # (inizio, fine, simbolo, posizioni)
    for sig in sorted(signals, key=lambda x: x.t):
        if sig.status not in ("vinto", "perso", "pareggio", "aperto"):
            continue
        n = getattr(sig, "n_pos", 1)
        start = sig.t
        active = [a for a in accepted if a[1] is None or a[1] > start]
        free = min(s["max_open_trades"] - sum(a[3] for a in active),
                   s["max_trades_per_symbol"] - sum(a[3] for a in active if a[2] == sig.symbol))
        if free <= 0:
            for f in ("entry_t", "entry_p", "exit_t", "exit_p", "vpp", "vpp_acc", "swap_lot"):
                setattr(sig, f, None)
            sig.points, sig.exits = 0.0, []
            sig.status = "ignorato: troppe posizioni aperte"
            limited += 1
            continue
        if free < n:
            sig.status, sig.exits = "", []
            sim(sig, max_positions=free)
            n = free
        accepted.append((start, None if sig.status == "aperto" else sig.exit_t, sig.symbol, n))
    for sig in signals:
        if sparks and sig.status in ("vinto", "perso", "pareggio", "aperto") and sig.entry_t:
            bars, times = bars_times(sig.symbol)
            sig.spark = make_spark(bars, sig, times=times)
    stats, equity = summarize(signals, rmsgs, dups)
    stats["limited"] = limited
    return signals, rmsgs, stats, equity


def make_spark(bars, sig, max_points=90, times=None):
    """Prezzi attorno all'operazione (prima, durante e dopo), ridotti per una miniatura del grafico."""
    if not bars:
        return []
    if times is None:
        times = [b[0] for b in bars]
    end = sig.exit_t or bars[-1][0]
    pad = max(15 * 60, int((end - sig.entry_t) * 0.35))
    i0 = max(0, bisect.bisect_left(times, sig.entry_t - pad))
    i1 = min(len(bars), bisect.bisect_right(times, end + pad))
    chunk = bars[i0:i1]
    if not chunk:
        return []
    step = max(1, -(-len(chunk) // max_points))
    out = []
    for k in range(0, len(chunk), step):
        part = chunk[k:k + step]
        out.append([part[-1][0], round(part[-1][4], 6), round(max(b[2] for b in part), 6), round(min(b[3] for b in part), 6)])
    return out


# ============================================================================ impostazioni usate dal Radar
# Il Radar non ha impostazioni proprie (a parte lotto e commissione per la stima in denaro):
# usa le impostazioni generali con le personalizzazioni del canale, come la copia vera.
SIM_KEYS = ["multi_tp_mode", "tp_index", "max_tps", "tp_pick", "lot_split", "no_sl_mode", "default_sl_points", "no_tp_mode",
            "default_tp_points", "sl_adjust_points", "tp_adjust_points", "reverse", "direction_filter",
            "order_type_mode", "pending_expiry_min", "ignore_duplicates", "duplicate_window_min", "skip_past_tp1",
            "follow_breakeven", "be_price", "follow_move_sl", "follow_close", "follow_partial", "follow_cancel",
            "follow_move_tp", "follow_add_entry", "add_entry_max", "protect_chatter",
            "partial_percent", "be_on_tp1", "be_after_points", "be_offset_points", "trailing_points",
            "trailing_step_points", "tp_hit_action",
            "tp_hit_partial_percent", "max_spread_points", "zone_wait", "zone_wait_seconds", "zone_margin_points", "min_sl_distance_pips",
            "updates_target",
            "max_open_trades", "max_trades_per_symbol", "hours_enabled", "hours_start", "hours_end", "days",
            "blocked_symbols", "allowed_symbols", "symbol_aliases"]


def effective_settings(general: dict, cid=None) -> dict:
    """Impostazioni generali con le personalizzazioni del canale (come la copia vera)."""
    from .settings import for_channel
    return for_channel(general, cid) if cid is not None else dict(general)


def settings_sig(s: dict) -> str:
    d = {k: s.get(k) for k in SIM_KEYS}
    if not d.get("trailing_points"):
        # trailing spento: firma uguale a quella delle analisi fatte prima che il Radar simulasse il trailing
        d.pop("trailing_points", None)
        d.pop("trailing_step_points", None)
    if not d.get("max_tps"):
        d.pop("max_tps", None)      # «tutti i TP» (come prima): le analisi già fatte restano valide
    if not d.get("tp_pick"):
        d.pop("tp_pick", None)
    return json.dumps(d, sort_keys=True, default=str)


def money_of(x, lot, usd_to_acc=None, commission=0.0):
    """Risultato in denaro di un segnale (valuta del conto) con il lotto scelto: prezzo, swap e commissioni."""
    if getattr(x, "vpp_acc", None) is not None:
        v = x.vpp_acc
    elif x.vpp is not None:
        v = x.vpp * (usd_to_acc or 1.0)
    else:
        return None
    lots = getattr(x, "lots", 1.0) or 1.0
    swap = getattr(x, "swap_lot", None) or 0.0
    return x.points * v * lot + swap * lot - commission * lot * lots


def summarize(signals, rmsgs, dups, lot: float | None = None, usd_to_acc: float | None = None,
              commission: float = 0.0):
    """Statistiche. Con `lot` (e valori per punto noti) calcola anche denaro, curva e calo massimo in denaro."""
    done = [x for x in signals if x.status in ("vinto", "perso", "pareggio", "aperto")]
    closed = [x for x in done if x.status != "aperto"]
    wins = [x for x in closed if x.status == "vinto"]
    losses = [x for x in closed if x.status == "perso"]
    money_ok = lot is not None and bool(done) and all(money_of(x, lot, usd_to_acc) is not None for x in done)

    def value(x):
        if money_ok:
            return money_of(x, lot, usd_to_acc, commission)
        return x.points
    equity, cum, peak, dd = [], 0.0, 0.0, 0.0
    streak = worst = 0
    for x in sorted(done, key=lambda z: z.exit_t or z.t):
        cum += value(x)
        peak = max(peak, cum)
        dd = max(dd, peak - cum)
        equity.append((x.exit_t or x.t, round(cum, 2)))
        streak = streak + 1 if x.status == "perso" else 0
        worst = max(worst, streak)
    symbols = {x.symbol for x in done}
    stats = {
        "messages": len(rmsgs),
        "signals": len(signals),
        "executed": len(done),
        "ignored": len([x for x in signals if x.status.startswith("ignorato") or x.status == "ordine mai eseguito"]),
        "no_data": len([x for x in signals if x.status == "senza prezzi"]),
        "open": len(done) - len(closed),
        "wins": len(wins),
        "losses": len(losses),
        "winrate": round(100 * len(wins) / len(closed), 1) if closed else None,
        "points": round(sum(x.points for x in done), 1),
        "single_symbol": len(symbols) <= 1,
        "avg_win": round(sum(x.points for x in wins) / len(wins), 1) if wins else None,
        "avg_loss": round(sum(x.points for x in losses) / len(losses), 1) if losses else None,
        "max_drawdown": round(dd, 2),
        "worst_streak": worst,
        "duplicates": dups,
        "edited": len([x for x in rmsgs if x.edited]),
        "in_money": bool(money_ok),
        "money": round(cum, 2) if money_ok else None,
    }
    return stats, equity


# ============================================================================ raccolta dati (asincrona)
def parse_bars(text: str) -> list[tuple]:
    """Candele dal ponte o dal disco: (tempo, apertura, massimo, minimo, chiusura[, spread in punti])."""
    out = []
    for line in text.splitlines():
        p = line.strip().split("|")
        if len(p) >= 5:
            try:
                b = (int(p[0]), float(p[1]), float(p[2]), float(p[3]), float(p[4]))
                if len(p) >= 6 and p[5] != "":
                    b = b + (int(float(p[5])),)
                out.append(b)
            except ValueError:
                continue
    out.sort(key=lambda b: b[0])
    return out


def _cache_path(symbol: str, day_start: int) -> Path:
    return CACHE_DIR / re.sub(r"[^A-Za-z0-9._-]", "_", symbol) / f"{day_start}.txt"


_PREFS: list = [None, {}]


def prefs() -> dict:
    """Preferenze del Radar (lotto della stima). Rilette dal disco solo se il file cambia."""
    p = RADAR_DIR / "preferenze.json"
    try:
        st = p.stat()
        key = (str(p), st.st_mtime_ns, st.st_size)
        if _PREFS[0] != key:
            _PREFS[1] = json.loads(p.read_text(encoding="utf-8"))
            _PREFS[0] = key
        return dict(_PREFS[1])
    except (OSError, ValueError):
        return {}


def save_prefs(**kw):
    p = prefs()
    p.update(kw)
    RADAR_DIR.mkdir(parents=True, exist_ok=True)
    (RADAR_DIR / "preferenze.json").write_text(json.dumps(p), encoding="utf-8")


def _edit_utc(m) -> float | None:
    """Quando il canale ha modificato il messaggio (UTC), se l'ha modificato."""
    d = getattr(m, "edit_date", None)
    try:
        return d.timestamp() if d else None
    except (AttributeError, ValueError, OSError):
        return None


async def read_history(engine, cid: int, days: int) -> tuple[list, list]:
    """Messaggi del canale degli ultimi `days` giorni: (messaggi con testo dal più vecchio, [(id, ora)] di tutti i
    messaggi, anche foto e servizio: i buchi sono messaggi cancellati)."""
    since = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)
    raw = []
    all_ids = []

    async def read():
        async for m in engine.tg.iter_messages(cid, limit=200000):     # fino a un anno anche per canali molto attivi
            if m.date < since:
                break
            all_ids.append((m.id, m.date.timestamp()))
            if (m.message or "").strip():
                raw.append(m)
    try:
        await read()
    except ValueError:
        await engine.tg.get_dialogs()       # il canale non era ancora in memoria
        raw.clear()
        all_ids.clear()
        await read()
    raw.reverse()
    return raw, all_ids


PRICE_JOBS = 4      # giorni di prezzi chiesti a MetaTrader insieme (l'EA li sbriga tutti nello stesso giro)


async def scan(engine, cid: int, name: str, days: int, progress=lambda text: None, history=None) -> Report:
    """Analizza un canale degli ultimi `days` giorni. Non apre nessuna operazione. history = messaggi già scaricati
    con read_history (il cacciatore scarica il canale dopo mentre analizza questo)."""
    from .chart import fetch
    s = effective_settings(engine.settings.get(), cid)
    generated = dt.datetime.now().strftime("%d/%m/%Y %H:%M")

    def fail(msg):
        return Report(cid, name, days, generated, [], [], {}, [], error=msg)

    if engine.tg is None or not engine.tg_authorized:
        return fail("Telegram non è collegato: Impostazioni → Telegram → Accedi.")
    if engine.bridge is None or not engine.mt5_connected():
        return fail("MetaTrader non è collegato: servono i suoi prezzi storici. Aprilo con TelegramBridge sul grafico.")

    # 1) messaggi del canale (restano su Telegram anche se il computer era spento)
    progress("Leggo i messaggi del canale…")
    if history is not None:
        raw, all_ids = history
    else:
        raw, all_ids = await read_history(engine, cid, days)

    # 2) simboli usati, spread e dimensione del punto letti da MetaTrader
    symbols = []
    for m in raw:
        r = parse_message(m.message, s, None)
        if r["kind"] == "signal" and r["symbol"]:
            sym = engine.resolve_symbol(r["symbol"])
            if sym and sym not in symbols:
                symbols.append(sym)
    spreads, points, spread_pts, specs = {}, {}, {}, {}
    precise = True
    for sym in symbols:
        text, err, _now = await fetch(engine.bridge, {"action": "SPEC", "symbol": sym})
        if err:
            precise = False                  # ponte non aggiornato: si usa il metodo base
        else:
            kv = dict(line.split("=", 1) for line in (text or "").splitlines() if "=" in line)
            try:
                pt = float(kv["point"])
                tv, ts = float(kv["tick_value"]), float(kv["tick_size"])
                specs[sym] = {"vpp_acc": tv * pt / ts if ts > 0 else None, "swap_long": float(kv["swap_long"]),
                              "swap_short": float(kv["swap_short"]), "swap_mode": int(kv["swap_mode"]),
                              "swap3": int(kv["swap3"]), "currency": kv.get("account_currency", "").strip()}
                points[sym] = pt
            except (KeyError, ValueError):
                precise = False
        q = await engine._quote(sym)
        if q:
            bid, ask, pt = q
            if pt > 0:
                points.setdefault(sym, pt)
                sp = max(0.0, ask - bid)
                if sp > 200 * pt:          # spread anomalo (mercato chiuso): non lo uso
                    sp = 0.0
                spreads[sym] = sp
                spread_pts[sym] = round(sp / pt)

    # 3) ora del broker
    off_file = RADAR_DIR / "ora_broker.json"
    saved, saved_ok = None, False
    try:
        d = json.loads(off_file.read_text())
        saved, saved_ok = d["offset"], bool(d.get("measured", True))
    except (OSError, ValueError, KeyError):
        pass
    measured = None
    if symbols:
        _t, _e, server_now = await fetch(engine.bridge, {"action": "RATES", "symbol": symbols[0], "tf": "M1",
                                                         "from": int(time.time()) - 2 * 86400, "to": 0})
        measured = measured_offset(server_now, time.time())
    if measured is not None:
        base, trusted = measured, True
        RADAR_DIR.mkdir(parents=True, exist_ok=True)
        off_file.write_text(json.dumps({"offset": measured, "measured": True}))
    else:
        base, trusted = (saved, saved_ok) if saved is not None else (7200, False)
    msgs = []
    for m in raw:
        utc = m.date.timestamp()
        msgs.append({"id": m.id, "utc": utc, "t": int(utc + server_offset(utc, base)), "text": m.message,
                     "reply_to": getattr(m, "reply_to_msg_id", None), "edited": bool(getattr(m, "edit_date", None)),
                     "edit_utc": _edit_utc(m)})

    # 4) prezzi al minuto, salvati sul disco (la seconda volta è molto più veloce)
    now_server = int(time.time() + server_offset(time.time(), base))
    today_server = now_server // 86400 * 86400
    need: dict[str, set] = {}
    parsed = parse_all(msgs, s)          # una volta sola: serve qui, alla verifica dell'ora e alla simulazione
    for mm, (r, _desc) in zip(msgs, parsed):
        if r["kind"] == "signal" and r["symbol"]:
            sym = engine.resolve_symbol(r["symbol"])
            if sym:
                first = (mm["t"] - 3 * 3600) // 86400 * 86400       # margine per la verifica dell'ora
                last = min(mm["t"] + HORIZON, now_server) // 86400 * 86400
                for d in range(first, last + 1, 86400):
                    need.setdefault(sym, set()).add(d)
    total = sum(len(v) for v in need.values())
    bars_by_sym: dict[str, list] = {}
    done_n = 0
    jobs = asyncio.Semaphore(PRICE_JOBS)

    async def download(sym, d):
        """Un giorno di candele da MetaTrader (e salvato sul disco)."""
        nonlocal precise, done_n
        async with jobs:
            day_bars = []
            if precise:
                text, err, _now = await fetch(engine.bridge, {"action": "RATESX", "symbol": sym, "tf": "M1",
                                                              "from": d, "to": d + 86399})
                day_bars = parse_bars(text or "") if not err else []
                if err and "Installa il ponte" in err:
                    precise = False
            if not precise:
                text, err, _now = await fetch(engine.bridge, {"action": "RATES", "symbol": sym, "tf": "M1",
                                                              "from": d, "to": d + 86399})
                day_bars = parse_bars(text or "")
            weekend = dt.datetime.fromtimestamp(d, dt.timezone.utc).weekday() >= 5
            if d < today_server and (day_bars or weekend):
                path = _cache_path(sym, d)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("\n".join("|".join(str(v) for v in b) for b in day_bars))
            done_n += 1
            progress(f"Scarico i prezzi di {sym}: {done_n}/{total} giorni…")
            return day_bars

    for sym, day_set in need.items():
        bars = []
        missing = []
        for d in sorted(day_set):
            if d > today_server:
                done_n += 1
                continue
            path = _cache_path(sym, d)
            if path.exists() and d < today_server:
                cached = parse_bars(path.read_text())
                # con il ponte aggiornato le candele salvate senza spread storico vengono riscaricate
                if not (precise and cached and len(cached[0]) < 6):
                    bars += cached
                    done_n += 1
                    continue
            missing.append(d)
        if missing:
            progress(f"Scarico i prezzi di {sym}: {done_n}/{total} giorni…")
            # i giorni che mancano: alcuni insieme (l'EA risponde a tutti nello stesso giro, la copia non rallenta)
            for day_bars in await asyncio.gather(*(download(sym, d) for d in missing)):
                bars += day_bars
        bars.sort(key=lambda b: b[0])
        dedup = []
        for b in bars:
            if not dedup or b[0] != dedup[-1][0]:
                dedup.append(b)
        bars_by_sym[sym] = dedup

    # 5) verifica dell'ora del broker sui prezzi reali
    def rates_for(sym):
        return bars_by_sym.get(sym, [])
    # ora del broker misurata da MetaTrader: giusta per tutti i canali, non si «corregge» per un canale (un canale
    # che pubblica i segnali con un'ora di ritardo verrebbe spostato indietro e sembrerebbe entrare prima del
    # movimento). Solo se l'ora non si è mai potuta misurare la si stima dai prezzi dei segnali
    shift = 0 if trusted else calibrate_offset(msgs, s, engine.resolve_symbol, rates_for, parsed)
    note = ""
    if shift:
        for mm in msgs:
            mm["t"] += shift
        note = f"ora del broker corretta di {shift // 3600:+d} h confrontando i prezzi dei segnali"

    # 6) simulazione
    progress("Calcolo i risultati…")
    signals, rmsgs, stats, equity = analyze(msgs, s, engine.resolve_symbol, rates_for, spreads, points, specs,
                                            parsed=parsed)
    acc = (engine.state or {}).get("account") or {}
    currency = acc.get("currency") or "USD"
    usd_to_acc = 1.0 if currency == "USD" else None
    if currency in ("EUR", "GBP", "AUD", "NZD"):
        fx = engine.resolve_symbol(currency + "USD")
        q = await engine._quote(fx) if fx else None
        if q and q[0] > 0:
            usd_to_acc = 1.0 / ((q[0] + q[1]) / 2)
    elif currency in ("CHF", "JPY", "CAD"):
        fx = engine.resolve_symbol("USD" + currency)
        q = await engine._quote(fx) if fx else None
        if q and q[0] > 0:
            usd_to_acc = (q[0] + q[1]) / 2
    if specs and all(sp.get("vpp_acc") for sp in specs.values()):
        currency = next(iter(specs.values())).get("currency") or currency
    rep = Report(cid, name, days, generated, signals, rmsgs, stats, equity, spreads=spread_pts,
                 usd_to_acc=usd_to_acc, currency=currency if (usd_to_acc or specs) else "USD", note=note,
                 precise=precise and bool(specs), settings_sig=settings_sig(s), specs=specs, points=points,
                 reader=READER, sim=SIM)
    save_report(rep)
    return rep
