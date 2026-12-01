"""Lettura dei messaggi del canale con regole fisse (nessuna AI, nessun costo).

Riconosce:
  - nuovi segnali:  "BUY GOLD 2350 SL 2340 TP 2360 TP 2370", "XAUUSD SELL LIMIT @ 2380-2385 SL: 2392 TP1: 2370 ..."
  - gestione: SL a pareggio, nuovo SL, chiusura totale/parziale, cancellazione, TP raggiunto
Tutte le parole chiave sono personalizzabili dalle impostazioni.
"""
from __future__ import annotations

import functools
import re

from .settings import parse_aliases, split_words

CURRENCIES = {"USD", "EUR", "GBP", "JPY", "CHF", "AUD", "NZD", "CAD", "XAU", "XAG", "BTC", "ETH", "SGD", "HKD",
              "NOK", "SEK", "ZAR", "MXN", "TRY", "PLN", "CNH", "XRP", "LTC", "SOL"}
KNOWN_SYMBOLS = {"US30", "NAS100", "US100", "US500", "SPX500", "GER40", "GER30", "DE40", "UK100", "FRA40", "JP225",
                 "AUS200", "HK50", "USOIL", "UKOIL", "WTI", "BRENT", "XAUUSD", "XAGUSD", "BTCUSD", "ETHUSD", "USTEC",
                 "NGAS", "EU50", "ESP35", "VIX", "DXY"}

NUM = r"(?<![A-Z0-9.])(\d+(?:\.\d+)?)(?![A-Z0-9])"
# tra la parola e il prezzo: «Stop Loss (SL): 3650», «Take Profit 1 (TP1): 3665», «SL]: 3650»
SEP = r"\s*(?:\([^()\n]{0,20}\)|\[[^\[\]\n]{0,20}\])?\s*[)\]]?\s*[:=@\-]?\s*[(\[]?\s*"


@functools.lru_cache(maxsize=512)
def _sw(raw: str) -> tuple:
    """Parole chiave di un'impostazione (lette una volta sola: prima si rileggevano a ogni messaggio)."""
    return tuple(split_words(raw))


@functools.lru_cache(maxsize=64)
def _aliases(raw: str) -> dict:
    return parse_aliases(raw)


def _kw_pattern(words, digit_after: bool = False) -> str | None:
    return _kw_cached(tuple(words), digit_after)


@functools.lru_cache(maxsize=1024)
def _kw_cached(words: tuple, digit_after: bool) -> str | None:
    words = sorted({w.upper() for w in words if w.strip()}, key=len, reverse=True)
    if not words:
        return None
    alts = "|".join(re.escape(w).replace(r"\ ", r"\s+") for w in words)
    after = r"(?![A-Z])" if digit_after else r"(?![A-Z0-9])"
    return rf"(?<![A-Z0-9])(?:{alts}){after}"


def _has(text: str, words: list[str]) -> bool:
    p = _kw_pattern(words)
    return bool(p and re.search(p, text))


def normalize(text: str) -> str:
    t = (text or "").upper()
    t = t.replace(" ", " ")
    t = re.sub(r"(\d),(\d{1,5})(?!\d)", r"\1.\2", t)      # 2350,5 -> 2350.5
    t = re.sub(r"[–—−]", "-", t)
    t = re.sub(r"[*_`~|]", " ", t)                          # formattazione Telegram
    return t


def find_symbol(t: str, aliases: dict, extra: list[str]) -> str | None:
    tokens = re.findall(r"[#$]?[A-Z][A-Z0-9]*(?:[/.\-][A-Z0-9]+)?", t)
    extra_up = {e.upper() for e in extra}
    for raw in tokens:
        tok = raw.lstrip("#$")
        compact = tok.replace("/", "").replace("-", "")
        if compact in aliases:
            return aliases[compact]
        if tok in aliases:
            return aliases[tok]
        base = compact.split(".")[0]
        if base in extra_up or base in KNOWN_SYMBOLS:
            return base
        if len(base) == 6 and base[:3] in CURRENCIES and base[3:] in CURRENCIES:
            return base
    return None


def parse_message(text: str, s: dict, broker_symbols: list[str] | None = None) -> dict:
    """s = impostazioni (dict). Ritorna un dict con 'kind' e i dettagli.
    Con «protect_chatter» (di base acceso) i messaggi che sembrano commenti, racconti, domande, riepiloghi dei
    risultati o pubblicità non diventano mai segnali né istruzioni."""
    res = _parse(text, s, broker_symbols)
    if res["kind"] not in ("none", "ignore") and s.get("protect_chatter", True):
        why = chatter_reason(text, res)
        if why:
            res["guarded"] = res["kind"]
            res["kind"] = "ignore"
            res["info"] = f"non è un'istruzione: {why}"
    return res


def _parse(text: str, s: dict, broker_symbols: list[str] | None = None) -> dict:
    t = normalize(text)
    res = {"kind": "none", "side": None, "symbol": None, "order_type": "market", "entry": None, "entry2": None,
           "sl": None, "tps": [], "percent": None, "new_sl": None, "new_tp": None, "tp_n": None, "info": ""}
    if not t.strip():
        return res
    if _sw(s["kw_ignore"]) and _has(t, _sw(s["kw_ignore"])):
        res["kind"] = "ignore"
        res["info"] = "contiene una parola da ignorare"
        return res

    aliases = _aliases(s["symbol_aliases"])
    extra = list(_sw(s["allowed_symbols"])) + [b.split(".")[0] for b in (broker_symbols or [])]
    symbol = find_symbol(t, aliases, extra)
    res["symbol"] = symbol

    # --- direzione e tipo ordine
    buy_p = _kw_pattern(_sw(s["kw_buy"]))
    sell_p = _kw_pattern(_sw(s["kw_sell"]))
    m_buy = re.search(buy_p, t) if buy_p else None
    m_sell = re.search(sell_p, t) if sell_p else None
    side = None
    if m_buy and (not m_sell or m_buy.start() < m_sell.start()):
        side = "buy"
    elif m_sell:
        side = "sell"

    work = t
    lim_p = _kw_pattern(_sw(s["kw_limit"]))
    stp_p = _kw_pattern(_sw(s["kw_stop_order"]))
    if side:
        side_p = buy_p if side == "buy" else sell_p
        if lim_p and re.search(rf"{side_p}\s*{lim_p}|{lim_p}\s*{side_p}", work):
            res["order_type"] = "limit"
            work = re.sub(rf"{side_p}\s*{lim_p}|{lim_p}\s*{side_p}", " SIDE ", work, count=1)
        elif stp_p and re.search(stp_p, work):
            res["order_type"] = "stop"
            work = re.sub(stp_p, " SIDE ", work, count=1)
        elif lim_p and re.search(lim_p, work):
            res["order_type"] = "limit"
            work = re.sub(lim_p, " ", work, count=1)
        # "BUY STOP" scritto come ordine: se dopo la parola di direzione c'è "STOP" seguito da un numero
        m = re.search(rf"{side_p}\s+STOP(?!\s*LOSS)(?![A-Z])", work)
        if m:
            res["order_type"] = "stop"
            work = work[:m.start()] + " SIDE " + work[m.end():]

    # --- SL
    sl_p = _kw_pattern(_sw(s["kw_sl"]), digit_after=True)
    sl_spans = []
    if sl_p:
        for m in re.finditer(rf"{sl_p}\s*(?:\d{{1,2}}(?![\d.]))?{SEP}(?:A|AT|TO|A QUOTA)?\s*{NUM}", work):
            if res["sl"] is None:
                res["sl"] = float(m.group(1))
            sl_spans.append(m.span())

    # --- TP (TP, TP1, TP 2: …)
    tp_p = _kw_pattern(_sw(s["kw_tp"]), digit_after=True)
    tp_spans = []
    if tp_p:
        for m in re.finditer(rf"{tp_p}\s*(?:\d{{1,2}}(?![\d.]))?{SEP}(?:(?:A|AT|TO|AL)\s+)?{NUM}"
                             rf"((?:\s*/\s*\d+(?:\.\d+)?)*)\s*(PIPS?|PUNTI|POINTS?)?(?![A-Z])", work):
            if any(a <= m.start() < b for a, b in sl_spans):
                continue
            vals = [float(m.group(1))] + [float(x) for x in re.findall(r"\d+(?:\.\d+)?", m.group(2) or "")]
            if m.group(3):                       # «TP: 100/200 PIPS»: distanze dall'entrata, non prezzi
                res["tp_pips"] = res.get("tp_pips", []) + [v if m.group(3).startswith("PIP") else v / 10 for v in vals]
            else:                                # «TP: 4442/4432»: più TP separati da «/»
                res["tps"] += vals
            tp_spans.append(m.span())

    # --- entrata
    rest = work
    for a, b in sorted(sl_spans + tp_spans, reverse=True):
        rest = rest[:a] + " " * (b - a) + rest[b:]
    entry_p = _kw_pattern(_sw(s["kw_entry"]))
    rng = rf"{NUM}(?:\s*(?:-|/|TO|A)\s*{NUM})?"
    m = re.search(rf"{entry_p}\s*(?:ZONE|ZONA|AREA|POINT|POINTS|LEVEL|PRICE|PREZZO|PUNTO)?{SEP}{rng}", rest) if entry_p else None
    if not m:
        # primo numero dopo la direzione (stessa riga o subito dopo)
        anchor = re.search(r"SIDE", rest) or (re.search(buy_p if side == "buy" else sell_p, rest) if side else None)
        if anchor:
            m = re.search(rf"^[^\n]*?{rng}", rest[anchor.end():])
            if m:
                res["entry"] = float(m.group(1))
                res["entry2"] = float(m.group(2)) if m.group(2) else None
    else:
        res["entry"] = float(m.group(1))
        res["entry2"] = float(m.group(2)) if m.group(2) else None
    if res["entry"] is not None and symbol and symbol.endswith(res["entry"].__str__().split(".")[0]):
        res["entry"] = None  # era un numero dentro il nome del simbolo

    pct = re.search(r"(\d{1,3})\s*%", t)
    if side:
        _sanity(res, side)

    # «Still hold the sell, move SL to 3986»: è un nuovo SL, non un segnale
    if side and res["entry"] is None and not res["tps"] and not res.get("tp_pips") \
            and _move(t, s.get("kw_move_sl", ""), res, "new_sl"):
        res["kind"] = "move_sl"
        return res

    # --- nuovo segnale?
    if side and (res["sl"] is not None or res["tps"] or res.get("tp_pips")):
        res["kind"] = "signal"
        res["side"] = side
        if not symbol and s.get("default_symbol"):
            res["symbol"] = s["default_symbol"].strip().upper()
        if not res["symbol"]:
            res["info"] = "simbolo non riconosciuto"
        return res

    # --- messaggi di gestione
    words = len(re.findall(r"[A-ZÀ-Ü]{2,}", t))
    if _has(t, _sw(s["kw_cancel"])):
        res["kind"] = "cancel"
    elif _kw_cmd(t, _sw(s["kw_close_partial"])) or (pct and _kw_cmd(t, _sw(s["kw_close_all"]))):
        res["kind"] = "partial"
        res["percent"] = float(pct.group(1)) if pct else None
        if "METÀ" in t or "META" in t or "HALF" in t:
            res["percent"] = res["percent"] or 50.0
        if _kw_cmd(t, _sw(s["kw_breakeven"])):
            res["also_breakeven"] = True
    elif _kw_cmd(t, _sw(s["kw_breakeven"])):
        res["kind"] = "breakeven"
    elif _add_entry(t, s.get("kw_add_entry", ""), res):
        res["kind"] = "add_entry"
        res["side"] = side
    elif _move(t, s.get("kw_move_sl", ""), res, "new_sl"):
        res["kind"] = "move_sl"
    elif _move(t, s.get("kw_move_tp", ""), res, "new_tp"):
        res["kind"] = "move_tp"
    elif not side and res["sl"] is not None and not res["tps"] and words <= 6 \
            and not re.search(r"\bHIT\b|\+|\bPIPS?\b|\bPUNTI\b", t) and (res["sl"] >= 10 or res["sl"] != int(res["sl"])):
        res["kind"] = "move_sl"                  # «SL: 4990» da solo: il nuovo Stop Loss
        res["new_sl"] = res["sl"]
    elif not side and res["tps"] and res["sl"] is None and len(res["tps"]) == 1 and words <= 6 \
            and not _has(t, _sw(s["kw_tp_hit"])) and not re.search(r"\bHIT\b|✅|\+|\bPIPS?\b|\bPUNTI\b", t) \
            and (res["tps"][0] >= 10 or res["tps"][0] != int(res["tps"][0])):
        res["kind"] = "move_tp"                  # «TP: 3660» / «TP2 a 3690» da solo: il nuovo Take Profit
        res["new_tp"] = res["tps"][0]
        n = re.search(r"\bTP\s*(\d)\b(?!\.\d)", t)
        if n and float(n.group(1)) != res["new_tp"]:
            res["tp_n"] = int(n.group(1))
    elif _has(t, _sw(s["kw_tp_hit"])):
        res["kind"] = "tp_hit"
    elif _kw_cmd(t, _sw(s["kw_close_all"])):
        res["kind"] = "close"
    elif side and res["entry"] is not None:
        res["kind"] = "signal"
        res["side"] = side
        res["info"] = "; ".join(x for x in (res.get("info"), "segnale senza SL e senza TP") if x)
    return res


def _sanity(res: dict, side: str):
    """Livelli impossibili nel segnale (errori di battitura del canale):
    - TP piccolissimi rispetto all'entrata («TP: 100/200» con entrata 4192): sono pips, non prezzi;
    - SL dalla parte sbagliata o a più del 3% dall'entrata («Sell 4388, SL 4598»): lo SL non vale (si comporta come
      un segnale senza SL, cioè di base viene ignorato) e lo scrive;
    - TP dalla parte sbagliata o a più del 10%: tolti."""
    if res["entry"] is None:
        return
    lo = min(res["entry"], res["entry2"] if res.get("entry2") is not None else res["entry"])
    hi = max(res["entry"], res["entry2"] if res.get("entry2") is not None else res["entry"])
    ref = (lo + hi) / 2
    buy = side == "buy"
    if res["tps"] and all(v < 0.2 * ref and v <= 1000 for v in res["tps"]):
        res["tp_pips"] = res.get("tp_pips", []) + res["tps"]
        res["tps"] = []
    notes = []
    sl = res["sl"]
    if sl is not None and ((buy and sl >= lo) or (not buy and sl <= hi) or abs(sl - ref) / ref > 0.03):
        notes.append(f"SL {sl:g} non valido (errore di battitura?)")
        res["sl_invalid"] = sl
        res["sl"] = None
    good = [v for v in res["tps"] if ((v > hi) if buy else (v < lo)) and abs(v - ref) / ref <= 0.10]
    if len(good) != len(res["tps"]):
        notes.append("TP non validi tolti: " + ", ".join(f"{v:g}" for v in res["tps"] if v not in good))
        res["tps"] = good
    if notes:
        res["info"] = "; ".join(notes)


# parole chiave troppo comuni per valere da sole (es. «I'll BE glad», «nothing comes CLOSE»): valgono solo
# usate come comando
_WEAK = {"BE", "CLOSE", "CHIUDI", "STOP"}
_BE_CTX = re.compile(r"(?:\b(?:SL|STOP(?:\s*LOSS)?|STOPLOSS|S/L)(?:\s+(?:TO|A|IN|ON|AT|AL|SU|@))?"
                     r"|\b(?:MOVE|MOVED|SET|PUT|BRING|SPOSTA|SPOSTATE|METTI|METTETE|PORTA|PORTATE)\s+(?:\w+\s+){0,2}?"
                     r"(?:TO|A|IN|ON|AT|AL|SU)?)\s*$")
_CLOSE_OBJ = re.compile(r"^\s*(?:ALL|EVERYTHING|TUTTO|TUTTE|TUTTI|IT|NOW|SUBITO|ORA|ADESSO|TRADES?|POSITIONS?|"
                        r"TRANSACTIONS?|ORDERS?|POSIZION[EI]|OPERAZION[EI]|ORDIN[EI]|LA|LE|IL|THE|YOUR|VOSTRE|BUY|SELL)\b")


def _kw_cmd(t: str, words) -> bool:
    """Come _has, ma le parole troppo comuni valgono solo come comando: «SL to BE», «CLOSE ALL», «Close the…»."""
    strong = [w for w in words if w.strip().upper() not in _WEAK]
    if strong and _has(t, strong):
        return True
    for w in words:
        w = w.strip().upper()
        if w not in _WEAK:
            continue
        for m in re.finditer(_kw_pattern([w]) or r"(?!x)x", t):
            before, after = t[:m.start()], t[m.end():]
            if w == "BE":
                if _BE_CTX.search(before) or re.match(r"\s*(NOW|ADESSO|ORA|SUBITO)\b", after):
                    return True
            elif w == "STOP":
                continue
            else:                                   # CLOSE / CHIUDI: all'inizio del messaggio o con un oggetto
                if not re.search(r"[A-Z0-9]", before) or _CLOSE_OBJ.match(after):
                    return True
    return False


def _move(t: str, kw: str, res: dict, key: str) -> bool:
    """«MOVE SL TO 3640», «NUOVO TP2 A 3660», «STOP LEVEL UPDATED TO 3536»: il nuovo livello (e il TP numero)."""
    pat = _kw_pattern(_sw(kw))
    if not pat:
        return False
    m = re.search(rf"({pat})\s*(\d)?(?:\s*(?:\(|\[)[^)\]\n]{{0,12}}(?:\)|\]))?\s*(?:A|AT|TO|AL|SU|ON|@)?\s*[:=@\-]?\s*{NUM}", t)
    if not m:
        return False
    res[key] = float(m.group(3))
    idx = m.group(2) or (re.search(r"TP\s*(\d)\b", m.group(1)) or [None, None])[1]
    if key == "new_tp" and idx:
        res["tp_n"] = int(idx)
    return True


def _add_entry(t: str, kw: str, res: dict) -> bool:
    """«ADD ENTRY AT 3633», «AGGIUNGETE UN'ENTRATA A 3633», «RE-ENTRY 3633»: il prezzo della nuova entrata."""
    pat = _kw_pattern(_sw(kw))
    if not pat:
        return False
    m = re.search(rf"({pat})(?:[^0-9\n]{{0,30}}?)(?:A|AT|@|:|SU|ON|TO|AL)?\s*{NUM}", t)
    if not m:
        return False
    res["entry"] = float(m.group(2))
    return True


# ============================================================================ protezione dai messaggi che non sono istruzioni
_FIRST_ACT = re.compile(
    r"(?<![A-Za-z])(?:I|i)(?:['’](?:ve|m|d|ll))?\s+(?:\w+\s+){0,2}?(?:close[ds]?|closing|moved|added|adding|set|took|made|"
    r"bought|sold|entered|opened|got|hit|secured|booked|kept|missed|lost|won|did|put|placed|followed|followed|caught)\b"
    r"|(?<![A-Za-z])(?:we|We|WE)(?:['’]ve)?\s+(?:\w+\s+){0,1}?(?:closed|made|took|hit|secured|booked|caught|won|"
    r"are\s+(?:closing|ending|finishing))\b"
    r"|\b(?:ho|abbiamo|avevo|avevamo|hai|avete)\s+(?:\w+\s+){0,2}?(?:chiuso|spostato|aggiunto|messo|preso|fatto|comprato|"
    r"venduto|aperto|incassato|guadagnato|perso|vinto|portato|centrato|seguito)\b", re.I)
_SOCIAL = re.compile(
    r"\b(?:thank|thanks|thx|grazie|bro|brother|sir|king|master|god|bless|love|loving|glad|happy|amazing|awesome|"
    r"wonderful|vip|join|joining|subscri\w*|member\w*|iscri\w*|abbonament\w*|group|gruppo|community|deposit\w*|"
    r"withdr\w*|iphone|family|congrat\w*|complimenti|bravo|dear|hello|welcome|report|results?|risultat\w*|weekly|"
    r"recap|riepilogo|summary|announcement|notice|update|alert|promo\w*|discount|sconto|offer|offerta|winners?|"
    r"success\w*|friend\w*|amic\w*|signals?\s+(?:are|is|were)|bellissim\w*|fantastic\w*|team|guys|bos+\w*|"
    r"legend\w*|bo+m+\w*|lol|haha\w*)\b", re.I)
_MONEY = re.compile(r"[$€£]\s*\d|\d\s*(?:[$€£]|USD\b|EUR\b|GBP\b|DOLLAR\w*|EURO\b|K\b)", re.I)
_PIPS = re.compile(r"[+\-−]\s*\d+(?:[.,]\d+)?\s*(?:PIPS?|PUNTI|POINTS?)\b", re.I)


def chatter_reason(text: str, r: dict) -> str | None:
    """Perché un messaggio NON è un'istruzione (racconto, commento, domanda, risultati, pubblicità), o None."""
    raw = text or ""
    words = re.findall(r"[A-Za-zÀ-ÿ']{2,}", raw)
    kind = r.get("kind")
    structured = r.get("sl") is not None and bool(r.get("tps"))      # segnale completo: entrata, SL e TP
    if re.search(r"https?://|t\.me/|www\.", raw, re.I) and not structured:
        return "contiene un link (pubblicità)"
    if _FIRST_ACT.search(raw):
        return "racconta cosa ha fatto qualcuno («ho aggiunto…», «I closed…»)"
    pips = _PIPS.findall(raw)
    if kind == "signal" and pips and (not structured or len(pips) >= 2 or _SOCIAL.search(raw)):
        return "è un riepilogo dei risultati"
    if re.search(r"\b(?:results?|risultat\w*|report|recap|riepilogo)\b", raw, re.I) and not structured:
        return "è un riepilogo dei risultati"
    score = 0
    if "?" in raw:
        score += 2 if kind != "signal" or not structured else 1
    social = {m.group(0).lower() for m in _SOCIAL.finditer(raw)}
    score += min(2, len(social))
    if _MONEY.search(raw):
        score += 1
    if len(words) > 35:
        score += 1 if structured else 2
    if re.search(r"(?<![A-Za-z])(?:I|i)(?:['’](?:ve|m|d|ll))?\s|\b(?:my|mine|mio|mia|miei|mie)\b", raw):
        score += 1
    limit = 3 if structured else 2
    if kind == "signal" and r.get("sl") is None and not r.get("tps"):
        limit = 1                               # segnale senza SL e senza TP: basta un indizio per scartarlo
    if score >= limit:
        return "sembra un commento o un messaggio pubblicitario"
    return None


def fingerprint(r: dict, cid=None, reply_id=None):
    """Impronta di un messaggio: due messaggi con la stessa impronta sono "lo stesso messaggio".

    Segnali: stesso simbolo, direzione, tipo, entrata, SL e TP (anche se scritti in modo diverso).
    Gestione: stesso tipo e parametri, nello stesso canale e in risposta allo stesso messaggio.
    """
    def rd(v):
        return None if v is None else round(float(v), 5)
    k = r.get("kind")
    if k == "signal":
        return ("signal", (r.get("symbol") or "").upper(), r.get("side"), r.get("order_type"), rd(r.get("entry")),
                rd(r.get("entry2")), rd(r.get("sl")), tuple(rd(t) for t in r.get("tps") or []))
    if k in ("breakeven", "move_sl", "close", "partial", "cancel", "tp_hit"):
        return (k, cid, reply_id, rd(r.get("percent")), rd(r.get("new_sl")), (r.get("symbol") or "").upper(),
                bool(r.get("also_breakeven")))
    return None


def _levels(fp):
    """Valori del segnale senza badare a come è scritto: fascia in qualsiasi ordine, TP in qualsiasi ordine."""
    _k, sym, side, _otype, e1, e2, sl, tps = fp
    entry = tuple(sorted(x for x in (e1, e2) if x is not None))
    if len(entry) == 2 and entry[0] == entry[1]:
        entry = entry[:1]
    return sym, side, entry, sl, tuple(sorted(tps))


def _same_signal(a, b) -> bool:
    """Doppio = stesso segnale con gli STESSI valori (simbolo, direzione, entrata, SL e TP), anche se scritto in
    modo diverso (testo in più, maiuscole, TP in altro ordine, fascia al contrario, LIMIT/NOW con lo stesso prezzo).
    Se cambia l'entrata, lo SL o anche un solo TP è un segnale diverso."""
    return _levels(a) == _levels(b)


def find_duplicate(fp, seen):
    """Impronta già vista uguale (o, per i segnali, lo stesso segnale riscritto): ritorna quella, altrimenti None."""
    if fp in seen:
        return fp
    if fp and fp[0] == "signal":
        for old in seen:
            if old and old[0] == "signal" and _same_signal(fp, old):
                return old
    return None


def entry_window(buy, entry, entry2, sl, s, pt, zone=True):
    """Prezzi a cui si può entrare a mercato: (minimo, massimo); None = nessun limite da quella parte.

    - prezzo del segnale (se «Aspetta il prezzo del segnale» è acceso): dalla parte in cui si guadagna di meno
      il prezzo deve stare entro il margine; dalla parte in cui si guadagna di più si entra subito;
    - Stop Loss: mai oltre lo SL e mai a «distanza minima dallo SL» o meno (1 pip = 10 punti).
    """
    lo = hi = None
    if zone and entry is not None:
        a, b = sorted((entry, entry2 if entry2 is not None else entry))
        m = s["zone_margin_points"] * pt
        if buy:
            hi = b + m
        else:
            lo = a - m
    if sl is not None and sl > 0:
        d = max(0, s.get("min_sl_distance_pips", 0)) * 10 * pt
        # «a questa distanza o meno» non entra: il limite è escluso (mezzo punto oltre)
        if buy:
            lo = sl + d + pt / 2
        else:
            hi = sl - d - pt / 2
    return lo, hi


def describe(r: dict) -> str:
    k = r["kind"]
    if k == "signal":
        tps = ", ".join(f"{x:g}" for x in r["tps"]) or (
            ", ".join(f"+{x:g} pips" for x in r["tp_pips"]) if r.get("tp_pips") else "nessuno")
        entry = "mercato" if r["entry"] is None else f"{r['entry']:g}" + (f"-{r['entry2']:g}" if r.get("entry2") else "")
        sl = "nessuno" if r["sl"] is None else f"{r['sl']:g}"
        extra = f" ({r['info']})" if r.get("info") else ""
        return (f"SEGNALE {r['side'].upper()} {r['order_type'].upper()} {r['symbol'] or '?'} — "
                f"entrata {entry}, SL {sl}, TP {tps}{extra}")
    return {
        "breakeven": "Gestione: SL a pareggio",
        "move_sl": f"Gestione: nuovo SL a {r.get('new_sl'):g}" if r.get("new_sl") is not None else "Gestione: nuovo SL",
        "move_tp": (f"Gestione: nuovo TP{r.get('tp_n') or ''} a {r.get('new_tp'):g}" if r.get("new_tp") is not None
                    else "Gestione: nuovo TP"),
        "add_entry": (f"Gestione: entrata in più a {r.get('entry'):g}" if r.get("entry") is not None
                      else "Gestione: entrata in più"),
        "close": "Gestione: chiudere le posizioni",
        "partial": f"Gestione: chiusura parziale {r.get('percent') or ''}{'%' if r.get('percent') else ''}"
                   + (" + SL a pareggio" if r.get("also_breakeven") else ""),
        "cancel": "Gestione: cancellare gli ordini pendenti",
        "tp_hit": "Info: TP raggiunto",
        "ignore": f"Ignorato ({r.get('info')})",
        "none": "Nessuna azione (messaggio non riconosciuto come segnale o gestione)",
    }.get(k, k)
