"""Lettura dei messaggi del canale con regole fisse (nessuna AI, nessun costo).

Riconosce:
  - nuovi segnali:  "BUY GOLD 2350 SL 2340 TP 2360 TP 2370", "XAUUSD SELL LIMIT @ 2380-2385 SL: 2392 TP1: 2370 ..."
  - gestione: SL a pareggio, nuovo SL, chiusura totale/parziale, cancellazione, TP raggiunto
Tutte le parole chiave sono personalizzabili dalle impostazioni.
"""
from __future__ import annotations

import functools
import re
import unicodedata

from .settings import parse_aliases, split_words

CURRENCIES = {"USD", "EUR", "GBP", "JPY", "CHF", "AUD", "NZD", "CAD", "XAU", "XAG", "BTC", "ETH", "SGD", "HKD",
              "NOK", "SEK", "ZAR", "MXN", "TRY", "PLN", "CNH", "XRP", "LTC", "SOL"}
KNOWN_SYMBOLS = {"US30", "NAS100", "US100", "US500", "SPX500", "GER40", "GER30", "DE40", "UK100", "FRA40", "JP225",
                 "AUS200", "HK50", "USOIL", "UKOIL", "WTI", "BRENT", "XAUUSD", "XAGUSD", "BTCUSD", "ETHUSD", "USTEC",
                 "NGAS", "EU50", "ESP35", "VIX", "DXY"}

NUM = r"(?<![A-Z0-9.])(\d+(?:\.\d+)?)(?![A-Z0-9])"
# tra la parola e il prezzo: «Stop Loss (SL): 3650», «Take Profit 1 (TP1): 3665», «SL]: 3650»
SEP = (r"\s*(?:\((?!\s*\d+(?:\.\d+)?\s*\))[^()\n]{0,20}\)|\[(?!\s*\d+(?:\.\d+)?\s*\])[^\[\]\n]{0,20}\])?"
       r"\s*[)\]]?\s*[:=@\-]?\s*[(\[]?\s*")


@functools.lru_cache(maxsize=512)
def _sw(raw: str) -> tuple:
    """Parole chiave di un'impostazione (lette una volta sola: prima si rileggevano a ogni messaggio)."""
    return tuple(split_words(raw))


# parole in più che il lettore conosce sempre (oltre a quelle delle impostazioni, che restano modificabili)
EXTRA = {
    "kw_buy": ("ACQUISTO", "ACQUISTARE", "COMPRO", "COMPRIAMO", "COMPRAR", "ACHAT", "ACHETER", "KAUFEN", "KAUF",
               "شراء", "شري"),
    "kw_sell": ("VENDE", "VENDITA", "VENDO", "VENDIAMO", "VENTA", "VENDA", "VENDER", "VENTE", "VENDRE", "VERKAUFEN",
                "VERKAUF", "بيع"),
    "kw_tp": ("TARGETS", "TAKE PROFITS", "OBIETTIVO", "OBIETTIVI", "OBJETIVO", "OBJETIVOS", "OBJECTIF", "OBJECTIFS",
              "ALVO", "ALVOS", "CIBLE", "ZIEL", "هدف", "الهدف", "تارجت"),
    "kw_entry": ("ENTER", "ENTRIES", "ENTRY ZONE", "ENTRY POINT", "ENTRY PRICE", "ENTRADA", "ENTRÉE", "ENTREE",
                 "EINSTIEG", "دخول"),
    "kw_sl": ("STOP-LOSS", "STOPP", "ستوب", "وقف الخسارة", "وقف"),
    "kw_cancel": ("CANCELLED", "CANCELED", "DELETED", "CANCELLATO", "CANCELLATA", "ANNULLATO", "ANNULLATA",
                  "REMOVE ORDER", "REMOVE THE ORDER", "REMOVE LIMIT", "REMOVE PENDING", "REMOVE THE PENDING",
                  "DELETE THE PENDING", "DELETE PENDING", "REMOVE ORDERS", "DELETE ORDERS"),
    "kw_close_partial": ("SECURE PROFITS", "SECURE SOME PROFIT", "SECURE SOME PROFITS", "BOOK PROFIT", "BOOK PROFITS",
                         "BOOK SOME PROFIT", "BOOK SOME PROFITS", "TAKE SOME PROFIT", "TAKE SOME PROFITS",
                         "PARTIAL CLOSE", "PARTIAL PROFIT", "PARTIAL PROFITS", "PARTIALS", "CLOSE SOME",
                         "CLOSE PARTIALLY", "CHIUDETE PARZIALE", "INCASSATE METÀ", "INCASSATE META",
                         "PRENDETE METÀ", "PRENDETE META", "CHIUDETE LA METÀ", "CHIUDETE LA META",
                         "MILK PROFIT", "MILK PROFITS", "MILK SOME PROFIT", "MILK SOME PROFITS", "MILK FEW PROFITS",
                         "MILK A FEW PROFITS", "MILK MORE PROFITS", "MILK SOME MORE PROFITS", "MILKING PROFITS",
                         "MILKING SOME PROFITS", "TAKE HALF", "TAKE HALF PROFIT", "TAKE HALF PROFITS",
                         "TAKE PARTIALLY PROFITS", "TAKE PARTIAL PROFITS", "TAKE MORE PROFITS", "TAKE SOME MORE PROFITS",
                         "TAKING SOME PROFITS", "TAKING PARTIAL PROFITS", "TAKING SOME MORE PROFITS",
                         "CLOSING SOME PROFITS", "CLOSE SOME PROFITS", "CLOSE SOME MORE PROFITS", "CLOSING PARTIAL PROFITS",
                         "CLOSE HALF PROFITS", "CLOSING HALF", "SECURE SOME MORE PROFITS"),
    "kw_close_all": ("TAKE PROFIT NOW", "TAKE PROFITS NOW", "TAKE YOUR PROFIT NOW", "CLOSE YOUR BUY", "CLOSE YOUR SELL",
                     "CLOSE BUY", "CLOSE SELL", "CLOSE THE TRADE", "CLOSE TRADE", "CHIUDETE ORA",
                     "CHIUDETE SUBITO", "EXIT", "CERRAR TODO", "CERRAR", "CIERREN", "CIERRA",
                     "FERMEZ", "FERMER TOUT", "FECHAR TUDO", "FECHEM", "SCHLIESSEN", "اغلاق", "إغلاق",
                     "CLOSE EVERYTHING", "CLOSING EVERYTHING", "CLOSED EVERYTHING", "CLOSING ALL", "CLOSED ALL",
                     "CLOSE ALL ENTRIES", "CLOSE ALL TRADES", "CLOSE ALL POSITIONS", "CLOSE ALL THE TRADES",
                     "CLOSE ALL THE ENTRIES", "OUT OF ALL TRADES", "OUT OF ALL ENTRIES", "OUT OF ALL POSITIONS",
                     "OUT OF ALL THE TRADES", "OUT OF EVERYTHING", "ALL CLOSE NOW", "CLOSE THE ENTRIES",
                     "CLOSE THE TRADES", "CLOSING THE ENTRIES", "CLOSING THE TRADE", "CLOSED THE TRADE",
                     "OUT OF THE TRADE", "OUT OF THE TRADES"),
    "kw_breakeven": ("SET BREAKEVEN", "SET BE", "BREAK-EVEN", "B/E", "SL AT ENTRY", "SL ON ENTRY", "SL ENTRY",
                     "MOVE STOP TO ENTRY", "MOVE STOPLOSS TO ENTRY", "MOVE STOP LOSS TO ENTRY", "RISK-FREE",
                     "ZERO RISK NOW", "FULLY ZERO RISK", "RISK TO ZERO", "INTO ZERO RISK", "INTO A ZERO RISK",
                     "TO ZERO RISK NOW"),
    "kw_move_sl": ("MOVER SL", "MOVER EL SL", "MOVER STOP", "DEPLACER SL", "DÉPLACER SL", "TRAIL SL", "TRAIL STOP", "RAISE SL", "LOWER SL", "UPDATE SL", "UPDATED SL", "MOVE STOPLOSS",
                   "MOVE STOP LOSS", "NEW STOP LOSS", "NEW STOPLOSS", "ADJUST SL", "ADJUSTING SL", "ADJUSTED SL",
                   "ADJUST THE SL", "ADJUST MY SL", "ADJUST YOUR SL", "ADJUST STOP LOSS", "ADJUST THE STOP LOSS",
                   "SET SL", "SET THE SL", "SET STOP LOSS", "SL ADJUSTED TO", "SL UPDATED TO", "SL MOVED TO",
                   "MOVE SL", "MOVE THE SL", "MOVE YOUR SL", "MOVED SL", "MOVED THE SL", "MOVE MY SL", "MOVING SL",
                   "MOVING THE SL", "MOVING MY SL", "ADJUSTING THE SL", "ADJUSTING MY SL", "PLACE THE SL", "PLACE SL",
                   "PLACING THE SL", "SET MY SL", "ADJUSTMENT OF SL", "ADJUSTMENT OF THE SL"),
    "kw_move_tp": ("UPDATE TP", "UPDATED TP", "CHANGE TARGET", "MOVE TARGET"),
}


def _kw(s: dict, key: str) -> tuple:
    """Parole chiave di un tipo: quelle delle impostazioni più quelle che il lettore conosce sempre."""
    return _kw_merge(s.get(key) or "", key)


@functools.lru_cache(maxsize=512)
def _kw_merge(raw: str, key: str) -> tuple:
    own = tuple(split_words(raw))
    if not own and key not in ("kw_buy", "kw_sell", "kw_sl", "kw_tp"):
        return own                      # lista svuotata apposta: quel tipo di messaggio non si legge
    seen = {w.upper() for w in own}
    return own + tuple(w for w in EXTRA.get(key, ()) if w not in seen)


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


def _commas(m) -> str:
    """Virgole tra le cifre: decimali («2350,5», «1,0850»), migliaia («65,000», «2,345.50») o elenco
    («TP: 2348,2352,2360»)."""
    s = m.group(0)
    parts = s.split(",")
    tail = ""
    if "." in parts[-1]:
        parts[-1], tail = parts[-1].split(".", 1)
        tail = "." + tail
    if len(parts[0]) <= 3 and parts[0] != "0" and all(len(p) == 3 for p in parts[1:]) and \
            (len(parts) > 2 or tail or len(parts[0]) >= 2 or int(parts[0]) >= 2):
        return "".join(parts) + tail                 # migliaia: 65,000 · 2,345.50
    if len(parts) == 2 and not tail and not (len(parts[0]) >= 3 and len(parts[1]) >= 3):
        return parts[0] + "." + parts[1]             # decimali: 2350,5 · 1,0850
    if all(len(p) >= 2 for p in parts):
        return ", ".join(parts) + tail               # elenco: 2348,2352,2360
    return s


_ICON_TP = re.compile(r"🎯\s*[:=]?\s*(?=\d)")
_ICON_SL = re.compile(r"(?:🛑|⛔|🚫|❌)\s*[:=]?\s*(?=\d)")
_ARROWS = re.compile(r"[➡→⇒⟶➔➜➝➞⮕↓↑⬇⬆↗↘↙↖»⏩▶►👉👈]|=>|-+>")


# «SL 📉 2338», «TP ✅ 2350»: simboli tra la parola e il prezzo
_LABEL_ICON = re.compile(r"(?<![A-Z])(SL|S/L|TP\s*\d?|T/P|TARGET\s*\d?|ENTRY|STOP\s+LOSS|TAKE\s+PROFIT\s*\d?)"
                         r"[ \t]*[^\w\s.,:@=+\-()\[\]/'’\"]+[ \t]*(?=[:@=]?\s*\d)")
_DOT_LABEL = re.compile(r"(?<![A-Z0-9/.])(TP\s*\d|TP|SL|T/P|S/L)\.(?=[ \t]+\d)")
_GLUED = re.compile(r"(?<![A-Z0-9/.])(SL|TP)(?=\d{3,}(?:\.\d+)?(?![\d.])|\d\.\d{3,}(?![\d.]))")


_DIGITS = {**{0x660 + i: str(i) for i in range(10)}, **{0x6F0 + i: str(i) for i in range(10)}, 0x66B: ".", 0x66C: ","}
_LOCAL_NAMES = {"الذهب": "XAUUSD", "ذهب": "XAUUSD", "ГОЛД": "XAUUSD", "ЗОЛОТО": "XAUUSD"}


_INVISIBLE = re.compile(r"[︎️⃣​-‏⁠﻿]")
_THOUSANDS = re.compile(r"\d+(?:,\d+)+(?:\.\d+)?")
_DASHES = re.compile(r"[–—−]")
_TILDE = re.compile(r"(?<=\d)\s*~\s*(?=\d)")
_FORMAT = re.compile(r"[*_`~|]")
_GLUED_TYPE = re.compile(r"\b(BUY|SELL)(LIMIT|STOP)\b")


_STRETCH = re.compile(r"([A-Z])\1{2,}")
_STRETCH_S = re.compile(r"(?<=[TP])SS\b")            # «PROFITSS», «PIPSS» (non «LOSS», «LESS»)


@functools.lru_cache(maxsize=4096)
def normalize(text: str) -> str:
    t = text or ""
    t = _INVISIBLE.sub("", t)                   # varianti delle emoji: «1️⃣» → 1
    t = unicodedata.normalize("NFKC", t)        # 𝗕𝗨𝗬 𝟮𝟯𝟰𝟱 → BUY 2345 · TP¹ → TP1 · spazi speciali
    t = t.translate(_DIGITS)                    # cifre arabe ٢٣٤٥ → 2345
    t = _ICON_TP.sub(" TP ", t)                 # 🎯 2350 = TP 2350
    t = _ICON_SL.sub(" SL ", t)                 # 🛑 2338 = SL 2338
    t = _ARROWS.sub(" : ", t)                   # «TP1 ➡️ 2360», «SL ↓ 2338»
    t = t.upper().replace("\u00a0", " ").replace("‘", "'")   # «I‘ll», «don‘t»: l'apostrofo storto vale come «'»
    # parole allungate per enfasi: «NOWWWW», «CHECKKK», «BREAKEVENNN», «PROFITSSSS», «SELLLL» → la parola normale
    t = _GLUED_TYPE.sub(r"\1 \2", t)            # «SELLLIMIT» prima di accorciare le lettere ripetute
    t = _STRETCH.sub(lambda m: m.group(1) * (2 if m.group(1) in "LSEOF" else 1), t)
    t = _STRETCH_S.sub("S", t)
    t = _THOUSANDS.sub(_commas, t)
    t = _DASHES.sub("-", t)
    t = _TILDE.sub(" - ", t)                    # 2345~2342
    t = _FORMAT.sub(" ", t)                     # formattazione Telegram
    t = _GLUED_TYPE.sub(r"\1 \2", t)            # BUYSTOP, SELLLIMIT
    t = _LABEL_ICON.sub(r"\1 ", t)
    t = _DOT_LABEL.sub(r"\1 :", t)               # «Tp1. 2350», «Sl. 2338»: il punto non è un decimale
    t = _GLUED.sub(r"\1 ", t)                    # «SL2338 TP2350», «SL1.0820»
    return t


# «(50 pips)», «( 90 pip )», «(+50 pips)», «(-70 pips)»: note accanto ai livelli, non prezzi
_PIP_NOTE = re.compile(r"[(\[]\s*[+\-]?\s*\d+(?:\.\d+)?\s*(?:PIPS?|PUNTI|POINTS?|PTS)\s*[)\]]", re.I)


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
    for name, sym in _LOCAL_NAMES.items():          # nomi in altre scritture («الذهب» = oro)
        if name in t:
            return aliases.get("GOLD", sym) if sym == "XAUUSD" else sym
    return None


def parse_message(text: str, s: dict, broker_symbols: list[str] | None = None) -> dict:
    """s = impostazioni (dict). Ritorna un dict con 'kind' e i dettagli.
    Con «protect_chatter» (di base acceso) i messaggi che sembrano commenti, racconti, domande, riepiloghi dei
    risultati o pubblicità non diventano mai segnali né istruzioni."""
    res = _parse(text, s, broker_symbols)
    if res["kind"] not in ("none", "ignore") and not _complete(res):
        res = _without_negated(text, res, s, broker_symbols)
    if res["kind"] not in ("none", "ignore") and s.get("protect_chatter", True):
        why = chatter_reason(text, res)
        if why:
            # righe pubblicitarie in fondo a un'istruzione vera («⭐️ Deposit $300 get FREE VIP 👉 link»): molti canali
            # le aggiungono a ogni segnale. Senza quelle righe il messaggio è ancora la stessa istruzione e non sembra
            # un commento → vale (prima questi segnali venivano scartati, anche dalla copia vera)
            core = _without_promo(text)
            if core.strip() and core != text:
                again = _parse(core, s, broker_symbols)
                same = again["kind"] == res["kind"] and (
                    res["kind"] != "signal" or (again.get("side") == res.get("side") and again.get("sl") == res.get("sl")
                                                and list(again.get("tps") or []) == list(res.get("tps") or [])))
                if same or (res["kind"] == "signal" and _structured(res)):
                    why = chatter_reason(core, res)
        if why:
            res["guarded"] = res["kind"]
            res["kind"] = "ignore"
            res["info"] = f"non è un'istruzione: {why}"
    return res


# frasi al negativo: «Don't close yet», «Non chiudete ancora», «Never move SL to entry», «no breakeven yet»
_NEG = re.compile(r"(?<![A-Z])(?!(?:DON['’]?T|DONT|DO\s+NOT|NOT)\s+(?:WANT\s+TO\s+|TO\s+)?(?:GET\s+|BE\s+)?WICK)"
                  r"(?:DON['’]?T|DONT|DO\s+NOT|DOES\s+NOT|DIDN['’]?T|DIDNT|DID\s+NOT|WON['’]?T|HAVEN['’]?T|HAVENT|HAVE\s+NOT|NOT|NEVER|"
                  r"NO(?!\s+(?:MORE\s+)?(?:RISK|LOSS(?:ES)?|WORRIES|STRESS|PROBLEMS?|DRAWDOWN)\b)|NON|MAI|AVOID|WITHOUT|SENZA|NIENTE|"
                  r"NESSUN[AO]?|STOP\s+(?=CLOSING|MOVING|TAKING))(?![A-Z])")
_CLAUSE = re.compile(r"[!?;\n]|(?<!\d)[.,]|[.,](?!\d)|\bBUT\b|\bMA\b|\bPERÒ\b", re.I)


def _complete(r: dict) -> bool:
    """Segnale completo (direzione, SL e TP): le parole «no»/«non» nel testo non lo cambiano («No risk no gain»)."""
    return r["kind"] == "signal" and (r.get("sl") is not None or r.get("sl_pips")) and bool(r.get("tps") or
                                                                                         r.get("tp_pips"))


def _without_negated(text: str, res: dict, s: dict, broker_symbols) -> dict:
    """Toglie le parti di frase al negativo e rilegge il resto: «Don't close, move SL to 2350» = nuovo SL;
    «Don't close your trades yet, hold» = niente."""
    if not _NEG.search(normalize(text)):
        return res
    parts = [p for p in _CLAUSE.split(text or "") if p and p.strip()]
    keep = []
    for p in parts:
        m = _NEG.search(normalize(p))
        if not m:
            keep.append(p)
        elif m.start() > 0:          # «Move SL to 5096 as we haven't placed…»: vale la parte prima del «non»
            head = normalize(p)[:m.start()]
            if re.search(r"\d|[A-Z]{3,}\s+[A-Z]{3,}", head):
                keep.append(head)
    if len(keep) == len(parts) and all(not _NEG.search(normalize(p)) for p in parts):
        return res
    r2 = _parse("\n".join(keep), s, broker_symbols) if keep else None
    if r2 is None or r2["kind"] in ("none", "ignore"):
        out = dict(res, kind="ignore", info="frase al negativo («non chiudete», «don't move SL»): non è un'istruzione")
        out["guarded"] = res["kind"]
        return out
    return r2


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
    buy_p = _kw_pattern(_kw(s, "kw_buy"))
    sell_p = _kw_pattern(_kw(s, "kw_sell"))
    m_buy = re.search(buy_p, t) if buy_p else None
    m_sell = re.search(sell_p, t) if sell_p else None
    side = None
    if m_buy and (not m_sell or m_buy.start() < m_sell.start()):
        side = "buy"
    elif m_sell:
        side = "sell"

    work = _PIP_NOTE.sub(lambda m: " " * len(m.group(0)), t)    # «SL 2338 (70 pips)»: la nota non è un prezzo
    lim_p = _kw_pattern(_kw(s, "kw_limit"))
    stp_p = _kw_pattern(_kw(s, "kw_stop_order"))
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
        # «BUY ABOVE 2350» = buy stop, «SELL BELOW 2340» = sell stop, «BUY BELOW…» / «SELL ABOVE…» = limit
        if res["order_type"] == "market":
            mab = re.search(rf"{side_p}\s+(?:[A-Z/#]+\s+)?(ABOVE|OVER|BELOW|UNDER|SOPRA|SOTTO)\s*[:@]?\s*\d", work)
            if mab:
                up = mab.group(1) in ("ABOVE", "OVER", "SOPRA")
                res["order_type"] = "stop" if up == (side == "buy") else "limit"
        # "BUY STOP" scritto come ordine: se dopo la parola di direzione c'è "STOP" seguito da un numero
        m = re.search(rf"{side_p}\s+STOP(?!\s*LOSS)(?![A-Z])", work)
        if m:
            res["order_type"] = "stop"
            work = work[:m.start()] + " SIDE " + work[m.end():]

    # --- SL
    sl_p = _kw_pattern(_kw(s, "kw_sl"), digit_after=True)
    sl_spans = []
    if sl_p:
        for m in re.finditer(rf"{sl_p}\s*(?:\d{{1,2}}(?![\d.]))?{SEP}(?:(?:NOW|ORA|ADESSO)\s*[:@]?\s*)?"
                             rf"(?:A|AT|TO|A QUOTA)?\s*{NUM}"
                             rf"(?:[ \t]*(PIPS?|PUNTI|POINTS?|PTS)(?![A-Z]))?", work):
            if m.group(2):                       # «SL: 30 pips»: distanza dall'entrata, non un prezzo
                if res.get("sl_pips") is None and res["sl"] is None:
                    v = float(m.group(1))
                    res["sl_pips"] = v if m.group(2).startswith("PIP") else v / 10
            elif res["sl"] is None:
                res["sl"] = float(m.group(1))
            sl_spans.append(m.span())

    # --- TP (TP, TP1, TP 2: …; anche più prezzi sulla stessa riga: «TP: 2350 - 2355 - 2360», «Targets: 2350, 2355»)
    tp_p = _kw_pattern(_kw(s, "kw_tp"), digit_after=True)
    tp_spans = []
    if tp_p:
        for m in re.finditer(rf"{tp_p}\s*(?:\d{{1,2}}(?![\d.]))?{SEP}(?:(?:A|AT|TO|AL)\s+)?{NUM}[ \t]*\)?"
                             rf"((?:[ \t]*(?:[/,;&\-]|AND|E)?[ \t]*\(?[ \t]*\d+(?:\.\d+)?(?![\d.])[ \t]*\)?)*)"
                             rf"[ \t]*(PIPS?|PUNTI|POINTS?)?(?![A-Z])", work):
            if any(a <= m.start() < b for a, b in sl_spans):
                continue
            first = float(m.group(1))
            more = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", m.group(2) or "")]
            if m.group(3):                       # «TP: 100/200 PIPS»: distanze dall'entrata, non prezzi
                vals = [first] + more
                res["tp_pips"] = res.get("tp_pips", []) + [v if m.group(3).startswith("PIP") else v / 10 for v in vals]
            else:                                # «TP: 4442/4432», «TP 2348 2352 2360»: più TP (solo prezzi vicini)
                res["tps"] += [first] + [v for v in more if first and (abs(v - first) / first <= 0.2 or
                                                                       5 <= first <= 1000 and v <= 1000)]
            tp_spans.append(m.span())

    # --- entrata
    rest = work
    for a, b in sorted(sl_spans + tp_spans, reverse=True):
        rest = rest[:a] + " " * (b - a) + rest[b:]
    # spazi e righe vuote in fila (al posto di SL e TP) ridotti: con tanti TP e senza entrata la ricerca durava secondi
    rest = re.sub(r"(?:[ \t]*\n){3,}", "\n\n\n", re.sub(r"[ \t]+", " ", rest))
    entry_p = _kw_pattern(_kw(s, "kw_entry"), digit_after=True)
    rng = rf"{NUM}(?:\s*(?:-|/|TO|A|&|AND)\s*{NUM}|[ \t]+{NUM})?"

    def take(mm):
        res["entry"] = float(mm.group(1))
        e2 = float(mm.group(2) or mm.group(3)) if (mm.group(2) or mm.group(3)) else None
        # seconda cifra della fascia: solo se vicina (altrimenti è un'altra cosa)
        lim = 0.012 if mm.group(3) and not mm.group(2) else 0.05
        res["entry2"] = e2 if e2 is not None and res["entry"] and abs(e2 - res["entry"]) / res["entry"] <= lim \
            and e2 != res["entry"] else None
    m = None
    if entry_p:          # «Entry 2: 2340» è la seconda entrata: vale la prima («Entry 1: 2345» o quella del segnale)
        for mm in re.finditer(rf"({entry_p})\s*(?:ZONE|ZONA|AREA|POINT|POINTS|LEVEL|PRICE|PREZZO|PUNTO)?"
                              rf"(?:\s*[1-9](?=\s*[:=)\-]\s*\d))?{SEP}{rng}", rest):
            idx = re.match(r"\s*(?:ZONE|ZONA|AREA|POINT|POINTS|LEVEL|PRICE|PREZZO|PUNTO)?\s*([1-9])\s*[:=)\-]",
                           rest[mm.end(1):])
            if idx and idx.group(1) != "1":
                continue
            m = re.match(rng, rest[mm.start(2):])
            break
    if m:
        take(m)
    else:
        anchor = re.search(r"SIDE", rest) or (re.search(buy_p if side == "buy" else sell_p, rest) if side else None)
        if anchor:
            after = rest[anchor.end():]
            line_start = rest.rfind("\n", 0, anchor.start()) + 1
            before = rest[line_start:anchor.start()]
            m = re.search(rf"^[^\n]*?{rng}", after)               # stessa riga, dopo la direzione
            if m:
                take(m)
            else:
                mb = list(re.finditer(rng, before))               # «XAUUSD 2345 BUY»: prima della direzione
                if mb:
                    take(mb[-1])
                else:                                             # «BUY GOLD ⏎ ➡️ 2345»: la riga dopo, solo il prezzo
                    nxt = re.match(rf"[^\n]*\n(?:[ \t]*\n)*[ \t]*[:@=]*[ \t]*{rng}[ \t]*[.,;!]?[ \t]*(?:\n|$)", after)
                    if nxt:
                        take(nxt)
    if res["entry"] is not None and symbol and symbol.endswith(res["entry"].__str__().split(".")[0]):
        res["entry"] = None  # era un numero dentro il nome del simbolo
        res["entry2"] = None

    pct = _percent(t)
    frac = re.search(r"(?<![\d/.])([1-3])\s*/\s*([2-4])(?![\d/.])", t)     # «Close 1/2», «chiudete 1/3»
    if frac and int(frac.group(1)) >= int(frac.group(2)):
        frac = None
    half = re.search(r"\b(?:HALF|METÀ|META)\b", t)
    if side:
        _sanity(res, side)

    # «Still hold the sell, move SL to 3986»: è un nuovo SL, non un segnale
    if side and res["entry"] is None and not res["tps"] and not res.get("tp_pips") and not res.get("sl_pips") \
            and _move(t, _kw(s, "kw_move_sl"), res, "new_sl"):
        res["kind"] = "move_sl"
        return res

    # --- nuovo segnale?
    if side and (res["sl"] is not None or res.get("sl_pips") or res["tps"] or res.get("tp_pips")):
        res["kind"] = "signal"
        res["side"] = side
        if not symbol and s.get("default_symbol"):
            res["symbol"] = s["default_symbol"].strip().upper()
        if not res["symbol"]:
            res["info"] = "simbolo non riconosciuto"
        return res

    # --- messaggi di gestione
    words = len(re.findall(r"[A-ZÀ-Ü]{2,}", t))
    be_set = _BE_SET.search(t)
    worst = _WORST.search(t)
    if worst and re.match(r"CLOSED|.*\bHAVE\s+CLOSED", worst.group(0)) and _move(t, _kw(s, "kw_move_sl"), {}, "x"):
        worst = None                             # «as I have closed some worst entries, I'll adjust SL to 4817»
    cond = _AT_TP.search(t)
    if cond and (_PAST_ACT.search(t) and not _FUTURE.search(t)):
        cond = None                              # «Closed most profits at TP3»: racconto, non una condizione
    lvl_if = _CLOSE_IF.search(t)
    if _has(t, _kw(s, "kw_cancel")) and not _CANCEL_NOT.search(t):
        res["kind"] = "cancel"
    elif lvl_if:
        # «If it hits 4972 I'll close everything»: il canale dice cosa FARÀ se succede: adesso non c'è niente da fare
        res["kind"] = "ignore"
        res["info"] = (f"il canale dice che chiuderà se il prezzo arriva a {float(lvl_if.group(1) or lvl_if.group(2)):g}: "
                       "non è un ordine per adesso, non tocco niente")
    elif _OUT_NOW.search(t) and not worst and not cond:
        res["kind"] = "close"                    # «Out of this trade now»
    elif _BE_HIT.search(t) and not be_set and not worst and not cond:
        # «Breakeven hit»: le posizioni si sono chiuse a pareggio (informazione). «Breakeven hit, out of all trades»:
        # il canale è fuori da tutto
        if _kw_cmd(t, _kw(s, "kw_close_all")) or _OUT_ALL.search(t):
            res["kind"] = "close"
            res["info"] = "pareggio preso, il canale è fuori da tutto"
        else:
            res["kind"] = "ignore"
            res["info"] = "informazione: pareggio preso (non è un'istruzione)"
    elif cond and (_kw_cmd(t, _kw(s, "kw_close_partial")) or be_set or _kw_cmd(t, _kw(s, "kw_breakeven"))
                   or _BE_RE.search(t) or re.search(r"\bCLOS\w*\b|\bTAKE\b|\bMILK", t)):
        # «At TP1 close worst entries», «Once we hit TP2 set breakeven»: cosa farà il canale QUANDO arriva al TP. Adesso
        # non c'è niente da fare (al TP le posizioni si gestiscono con le tue impostazioni: TP, pareggio dopo il TP1)
        res["kind"] = "ignore"
        res["info"] = (f"istruzione per quando il prezzo arriva al TP{next(g for g in cond.groups() if g)}: "
                       "adesso non c'è niente da fare")
    elif worst:
        # «Close worst entries»: il canale chiude le sue entrate peggiori. Il programma lo fa solo se è acceso
        # «Esegui chiudete le entrate peggiori» e se le tue entrate sono a livelli davvero diversi (Engine)
        res["kind"] = "close_worst"
        if be_set or _kw_cmd(t, _kw(s, "kw_breakeven")) or _BE_RE.search(t):
            res["also_breakeven"] = True
    elif _LAST_ENTRIES.search(t):
        res["kind"] = "close"                    # «Closing the last 2 entries now»: fuori anche dalle ultime
    elif _kw_cmd(t, _kw(s, "kw_close_partial")) or _PARTIAL_RE.search(t) or (be_set and re.search(
            r"\bTAK(?:E|ING)\s+(?:THE\s+)?PROFITS\b(?!\s*(?:NOW\b|\d|:))", t)) or ((pct or frac or half) and (_kw_cmd(t, _kw(s, "kw_close_all")) or
                                                                         re.search(_PARTIAL_VERB, t))):
        res["kind"] = "partial"
        res["percent"] = pct if pct else (
            round(100 * int(frac.group(1)) / int(frac.group(2))) if frac else None)
        if "METÀ" in t or "META" in t or "HALF" in t:
            res["percent"] = res["percent"] or 50.0
        if _kw_cmd(t, _kw(s, "kw_breakeven")) or _BE_RE.search(t):
            res["also_breakeven"] = True
        elif _move(t, _kw(s, "kw_move_sl"), res, "new_sl"):
            res["also_new_sl"] = res.pop("new_sl")      # «Close half and move SL to 2350»
    elif _kw_cmd(t, _kw(s, "kw_breakeven")) or _BE_RE.search(t):
        res["kind"] = "breakeven"
    elif _SL_PLUS.search(t) and _kw(s, "kw_breakeven"):
        mp = _SL_PLUS.search(t)
        res["kind"] = "breakeven"                # «SL to +20 pips»: pareggio con 20 pips di guadagno bloccati
        v = float(mp.group(1))
        res["be_offset_pips"] = v / 10 if mp.group(2) and not mp.group(2).startswith("PIP") else v
    elif _SL_TO_TP.search(t) and not _FIRST_ACT.search(text or "") and not re.search(r"\bHIT\w*\s+(?:THE\s+|MY\s+)?SL\b", t):
        res["kind"] = "move_sl"              # «Move SL to TP1»: lo SL va al prezzo del TP1 del segnale
        res["sl_tp_n"] = int(_SL_TO_TP.search(t).group(1))
    elif not (side and words <= 8 and _NOW_SIDE.search(t)) and not re.search(r"\bPIPS?\b", t) and _add_entry(t, _kw(s, "kw_add_entry"), res):
        res["kind"] = "add_entry"
        res["side"] = side
    elif _move(t, _kw(s, "kw_move_sl"), res, "new_sl"):
        res["kind"] = "move_sl"
    elif _move(t, _kw(s, "kw_move_tp"), res, "new_tp"):
        res["kind"] = "move_tp"
    elif not side and res["sl"] is not None and (res["tps"] or res.get("tp_pips")) and words <= 14 \
            and not re.search(r"\bHIT\b|✅|❌|\bPIPS?\b|\bPUNTI\b", _PIP_NOTE.sub(" ", t)):
        # «SL 2338 ⏎ TP 2350 ⏎ TP 2355» senza direzione: i livelli del segnale appena mandato («GOLD BUY NOW» e poi
        # SL e TP in un secondo messaggio), oppure i nuovi livelli del segnale aperto
        res["kind"] = "levels"
    elif not side and res["sl"] is not None and not res["tps"] and words <= 6 and _only_levels(t, aliases) \
            and not re.search(r"\bHIT\b|\+|\bPIPS?\b|\bPUNTI\b", t) and (res["sl"] >= 10 or res["sl"] != int(res["sl"])):
        res["kind"] = "move_sl"                  # «SL: 4990» da solo: il nuovo Stop Loss
        res["new_sl"] = res["sl"]
    elif not side and res["tps"] and res["sl"] is None and len(res["tps"]) == 1 and words <= 6 and _only_levels(t, aliases) \
            and not _has(t, _kw(s, "kw_tp_hit")) and not re.search(r"\bHIT\b|✅|\+|\bPIPS?\b|\bPUNTI\b", t) \
            and (res["tps"][0] >= 10 or res["tps"][0] != int(res["tps"][0])):
        res["kind"] = "move_tp"                  # «TP: 3660» / «TP2 a 3690» da solo: il nuovo Take Profit
        res["new_tp"] = res["tps"][0]
        n = re.search(r"\bTP\s*(\d)\b(?!\.\d)", t)
        if n and float(n.group(1)) != res["new_tp"]:
            res["tp_n"] = int(n.group(1))
    elif _has(t, _kw(s, "kw_tp_hit")) or _TP_HIT.search(t):
        res["kind"] = "tp_hit"
        hit = re.search(r"\b(?:TP|T/P|TARGET|TAKE\s*PROFIT)\s*(\d)(?![\d.])", t)
        res["hit_n"] = int(hit.group(1)) if hit else None         # «TP2 hit» dopo «TP1 hit» non è un doppione
    elif _kw_cmd(t, _kw(s, "kw_close_all")):
        res["kind"] = "close"
        at = re.search(r"(?:\bAT\b|@|\bA\b|\bAL\b|\bAROUND\b)\s*(\d+(?:\.\d+)?)(?![\d%])", t)
        if at and float(at.group(1)) >= 10 and not re.search(r"\b(?:NOW|ORA|SUBITO|ADESSO|ASAP)\b", t) \
                and not re.search(r"\b(?:CLOSED|CLOSING|OUT\s+OF)\b", t):
            res["kind"] = "move_tp"              # «Close gold at 2350»: chiudere a quel prezzo = TP lì
            res["new_tp"] = float(at.group(1))
    elif side and words <= 8 and not _PIPS.search(t) and (symbol or s.get("default_symbol")) \
            and not re.search(r"\b(?:MINUTES?|MINS?|HOURS?|SECONDS?|SECS?|MINUT[IO]|SECOND[IO]|DAYS?|GIORN[IO])\b", t) \
            and (res["entry"] is not None or (
            symbol and words <= 5 and re.search(r"\b(?:NOW|ORA|SUBITO|MARKET|INSTANT|EXECUTION|ADESSO)\b", t)) or (
            symbol and words <= 8 and _NOW_SIDE.search(t) and "?" not in t)):
        # anche «XAUUSD BUY NOW» da solo: molti canali mandano SL e TP nel messaggio dopo
        res["kind"] = "signal"
        res["side"] = side
        res["info"] = "; ".join(x for x in (res.get("info"), "segnale senza SL e senza TP") if x)
    if res["kind"] in ("close", "close_worst") and _IF_COND.search(t):
        res["guarded"] = res["kind"]             # «Will close it if it passes 99», «If I close all now…»: condizione
        res["kind"] = "ignore"
        res["info"] = "chiusura solo se succede qualcosa (condizione non chiara): non chiudo adesso"
    if res["kind"] in ("partial", "close", "breakeven", "close_worst") and (_READY.search(t) or (
            _NOT_YET.search(t) and not re.search(r"\bNOW+\b|\bADESSO\b|\bSUBITO\b", t))):
        res["guarded"] = res["kind"]             # «Be ready to reduce risk», «I'll get ready to milk profits shortly»
        res["kind"] = "ignore"
        res["info"] = "si prepara, l'istruzione non è ancora arrivata"
    return res


# parole che possono stare in un messaggio fatto solo di un livello («New SL: 2350», «TP2 a 3690»)
_LEVEL_WORDS = {"SL", "TP", "NEW", "NUOVO", "NUOVA", "STOP", "LOSS", "TAKE", "PROFIT", "TARGET", "AT", "TO", "UPDATE",
                "UPDATED", "MODIFY", "CHANGE", "SET", "PUT", "MOVE", "NOW", "ORA", "ADESSO", "PLEASE", "IL", "LO", "LA",
                "AL", "SU", "ON", "THE", "SPOSTA", "SPOSTATE", "METTI", "METTETE", "PORTA", "PORTATE", "FINAL", "ALL",
                "GOLD", "SILVER", "STOPLOSS", "TAKEPROFIT", "LEVEL", "LIVELLO", "UPDATED", "AGGIORNATO", "AND", "E",
                "PRICE", "PREZZO", "TPS", "OUR", "YOUR", "MY", "S/L", "T/P", "FOR", "PER", "TRADE", "POSITION"}


def _only_levels(t: str, aliases: dict) -> bool:
    """Il messaggio è fatto solo di un livello (e parole di contorno)? «TP 2350 is very close» no."""
    for w in re.findall(r"[A-Z][A-Z/]+", t):
        if w in _LEVEL_WORDS or w in aliases or w in KNOWN_SYMBOLS or \
                (len(w) == 6 and w[:3] in CURRENCIES and w[3:] in CURRENCIES) or re.fullmatch(r"(?:TP|SL)\d?", w):
            continue
        return False
    return True


LEVELS_WAIT = 180          # secondi: un segnale senza SL aspetta i livelli nel messaggio dopo del canale


def complete_signal(sig: dict, lv: dict) -> tuple[dict, str | None]:
    """Segnale senza SL («GOLD BUY NOW 2345») + messaggio dopo con i livelli («SL 2338 TP 2350 TP 2355»):
    il segnale completo, oppure il motivo per cui i livelli non valgono."""
    r = dict(sig)
    r["sl"] = lv.get("sl") if lv.get("kind") == "levels" else lv.get("new_sl")
    if not r.get("tps") and not r.get("tp_pips"):
        r["tps"] = list(lv.get("tps") or [])
        if lv.get("tp_pips"):
            r["tp_pips"] = list(lv["tp_pips"])
    r["info"] = ""
    r.pop("sl_invalid", None)
    if r["sl"] is None:
        return r, "manca lo Stop Loss"
    if r.get("entry") is not None:
        _sanity(r, r["side"])
        if r["sl"] is None:
            return r, r.get("info") or "Stop Loss dalla parte sbagliata"
    elif r.get("tps"):
        # senza prezzo di entrata: SL e TP devono stare dalle due parti
        buy = r["side"] == "buy"
        if any((tp <= r["sl"]) if buy else (tp >= r["sl"]) for tp in r["tps"]):
            return r, "SL e TP dalla stessa parte"
    r["completed"] = True
    return r, None


def _one_digit_fix(v: float, ref: float) -> float | None:
    """«4122» scritto al posto di «4422»: cambiando UNA cifra il numero torna vicino agli altri livelli? (None se no)"""
    whole, dot, dec = f"{v:.10g}".partition(".")
    if not whole.isdigit() or len(whole) != len(str(int(ref))):
        return None
    best = None
    for i in range(len(whole)):
        for d in "0123456789":
            if d == whole[i] or (i == 0 and d == "0"):
                continue
            c = float(whole[:i] + d + whole[i + 1:] + (dot + dec if dec else ""))
            if abs(c - ref) / ref <= 0.015 and (best is None or abs(c - ref) < abs(best - ref)):
                best = c
    return best


def _consistent(res: dict, side: str) -> bool:
    """SL da una parte dell'entrata e TP dall'altra, come deve essere."""
    es = [x for x in (res["entry"], res.get("entry2")) if x]
    if not es:
        return True
    lo, hi = min(es), max(es)
    if side == "buy":
        return (res["sl"] is None or res["sl"] < hi) and all(tp > lo for tp in res["tps"])
    return (res["sl"] is None or res["sl"] > lo) and all(tp < hi for tp in res["tps"])


def _fix_typos(res: dict, side: str):
    """Errori di battitura del canale nei livelli: entrata, SL e TP sono tutti vicini; un numero lontano che mette il
    segnale al contrario (TP sotto l'entrata di un buy…) e che con UNA cifra cambiata torna in mezzo agli altri viene
    corretto, solo se così il segnale torna giusto. Si fidano i numeri della maggioranza.
    «Buy 4419.4-4416, SL 4413, TP 4122/4124/4126» → TP 4422/4424/4426; «Sell 4115-4119, SL 4124, TP 4412/4410/4408/
    4406/4404» → entrata 4415-4419 e SL 4424 (i TP sono di più)."""
    if _consistent(res, side):
        return
    keys = [("entry", None), ("entry2", None), ("sl", None)] + [("tps", i) for i in range(len(res["tps"]))]
    vals = [(k, i, (res[k] if i is None else res[k][i])) for k, i in keys]
    vals = [(k, i, v) for k, i, v in vals if v]
    if len(vals) < 3:
        return
    groups: list = []
    for k, i, v in sorted(vals, key=lambda x: x[2]):
        if groups and abs(v - groups[-1][-1][2]) / v <= 0.03:
            groups[-1].append((k, i, v))
        else:
            groups.append([(k, i, v)])
    if len(groups) < 2:
        return
    main = max(groups, key=lambda g: (len(g), any(k == "entry" for k, _i, _v in g)))
    ref = sorted(v for _k, _i, v in main)[len(main) // 2]
    trial = dict(res, tps=list(res["tps"]))
    fixed, keys_fixed = [], set()
    for g in groups:
        if g is main:
            continue
        for k, i, v in g:
            c = _one_digit_fix(v, ref)
            if c is None:
                return                                   # un numero lontano che non si spiega: non tocco niente
            if i is None:
                trial[k] = c
            else:
                trial[k][i] = c
            fixed.append(f"{v:g} → {c:g}")
            keys_fixed.add(k)
    if fixed and keys_fixed != {"sl"} and _consistent(trial, side):     # solo lo SL sbagliato: lo si scarta (come prima)
        res.update(trial)
        res["info"] = "; ".join(x for x in (res.get("info"), "corretto errore di battitura: " + ", ".join(fixed)) if x)


def _sanity(res: dict, side: str):
    """Livelli impossibili nel segnale (errori di battitura del canale):
    - TP piccolissimi rispetto all'entrata («TP: 100/200» con entrata 4192): sono pips, non prezzi;
    - SL dalla parte sbagliata o a più del 3% dall'entrata («Sell 4388, SL 4598»): lo SL non vale (si comporta come
      un segnale senza SL, cioè di base viene ignorato) e lo scrive;
    - TP dalla parte sbagliata o a più del 10%: tolti."""
    if res["entry"] is None:
        return
    _fix_typos(res, side)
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


# «TP2 HIT», «TP 3 reached ✅», «Target 1 done», «TP1 preso»: un TP raggiunto (non un'istruzione da copiare)
_TP_HIT = re.compile(r"\b(?:TP|T/P|TARGET|TAKE\s*PROFIT)\s*\d?(?:\s*[:@]?\s*\d+(?:\.\d+)?)?\s*"
                     r"(?:IS\s+|WAS\s+|GOT\s+|HAS\s+BEEN\s+)?"
                     r"(?:HIT|HITTED|REACHED|DONE|SMASHED|ACHIEVED|COMPLETED|SECURED|PRESO|RAGGIUNTO|COLPITO|FATTO)\b"
                     r"|\b(?:TP|TARGET)\s*\d?\s*✅")
# «Move SL to TP1», «SL to TP 2», «Sposta lo SL al TP1»
_SL_TO_TP = re.compile(r"\b(?:SL|S/L|STOP\s*LOSS|STOPLOSS|STOP)\b[^\n0-9]{0,12}?(?:TO|AT|ON|A|AL|SU|IN|@|:)\s*"
                       r"(?:THE\s+|IL\s+)?(?:TP|TARGET)\s*(\d)\b(?!\s*[:@]?\s*\d{2})")
# «Move SL to +20 pips», «SL a +15 pips»: pareggio più un margine
_SL_PLUS = re.compile(r"\b(?:SL|S/L|STOP\s*LOSS|STOPLOSS|STOP)\b[^\n0-9+]{0,12}?(?:TO|AT|ON|A|AL|SU|@|:)\s*\+\s*"
                      r"(\d+(?:\.\d+)?)\s*(PIPS?|PUNTI|POINTS?|PTS)?(?![A-Z0-9])")
# «SL: entry», «Put SL at entry», «SL @ BE», «stop to entry price»: pareggio
_BE_RE = re.compile(r"\b(?:SL|S/L|STOP\s*LOSS|STOPLOSS|STOP)\s*(?:(?:MOVED|IS|SET|NOW|SPOSTATO|MESSO|ORA)\s+)?"
                    r"(?:TO|AT|@|:|ON|A|IN|AL|SU|=)?\s*(?:THE\s+)?"
                    r"(?:ENTRY|ENTRATA|OPEN\s+PRICE|ENTRY\s+PRICE|OPENING\s+PRICE|BREAK\s*-?\s*EVEN|PAREGGIO|COST)\b")

# «Breakeven hit», «hit breakeven», «One entry hit breakeven», «stopped out at breakeven»: è successo, non è un ordine
_BE_HIT = re.compile(r"\b(?:BREAK\s*-?\s*EVEN|BE)\s+(?:WAS\s+|GOT\s+|IS\s+|HAS\s+BEEN\s+|JUST\s+|ALREADY\s+)?"
                     r"(?:HIT|HITTED|TOUCHED|TRIGGERED|TAKEN)\b"
                     r"|\bHIT(?:S|TING)?\s+(?:THE\s+|MY\s+|OUR\s+|YOUR\s+)?BREAK\s*-?\s*EVEN\b"
                     r"|\b(?:CLOSED|STOPPED(?:\s+OUT)?|WICKED\s+(?:ME\s+|US\s+)?OUT|OUT)\s+(?:AT|ON|IN|BY)\s+(?:THE\s+|MY\s+)?"
                     r"BREAK\s*-?\s*EVEN\b"
                     r"|\bBREAK\s*-?\s*EVEN\s+(?:WILL|IS\s+ABOUT\s+TO|WAS\s+ABOUT\s+TO|ABOUT\s+TO|GONNA|MIGHT|COULD|MAY|ALMOST)\s+"
                     r"(?:\w+\s+)?HIT\w*|\bCLOSE\s+TO\s+(?:MY\s+|THE\s+)?BREAK\s*-?\s*EVEN\b|\bAND\s+THEN\s+BREAK\s*-?\s*EVEN\b")
# «Set breakeven», «I'll set breakeven now», «Breakeven set»: un pareggio da fare davvero
_BE_SET = re.compile(r"\b(?:SET|SETTING|PUT|MOVE|MOVING)\s+(?:THE\s+|MY\s+|YOUR\s+|A\s+|SL\s+(?:TO|AT|ON)\s+)?"
                     r"(?:BREAK\s*-?\s*EVEN|BE)\b|\bBREAK\s*-?\s*EVEN\s+(?:IS\s+)?SET\b")
_OUT_ALL = re.compile(r"\bOUT\s+OF\s+(?:ALL|EVERYTHING|THE\s+(?:TRADES?|ENTRIES|POSITIONS?))\b"
                      r"|\bALL\s+(?:TRADES|ENTRIES|POSITIONS)\s+(?:ARE\s+)?CLOSED\b")
# «Close worst entries», «close my top 2 entries», «close first entries and hold only the best»: via le entrate peggiori
_WORST = re.compile(r"\bCLOS\w*\s+(?:\w+\s+){0,3}?(?:THE\s+|YOUR\s+|MY\s+|OUR\s+|ALL\s+)?"
                    r"(?:WORST|WORSE|TOP|FIRST|BAD|HIGHEST|UPPER|EARLY|EARLIEST)\s*(?:\d\s*)?(?:/\s*\w+\s+)?"
                    r"(?:ENTR\w*|ENTIRES|TRADES?|POSITIONS?|ONES)\b"
                    r"|\b(?:TAK\w*|MILK\w*)\s+(?:SOME\s+|MORE\s+)?(?:PROFITS?\s+FROM\s+)?(?:THE\s+|MY\s+|YOUR\s+)?"
                    r"(?:WORST|TOP)\s+(?:ENTR(?:Y|IES)|TRADES?)?"
                    r"|\bREDUCE\s+(?:THE\s+|YOUR\s+|MY\s+|SOME\s+)?RISK\b(?!\s+TO\s+ZERO)"
                    r"|\bHOLD\s+ONLY\s+(?:THE\s+|YOUR\s+|MY\s+)?(?:BEST|BOTTOM|LOWEST)\b")
# «Closing the last 2 entries now», «I'm closing my last position now too»: fuori da tutto
_LAST_ENTRIES = re.compile(r"\bCLOS\w*\s+(?:THE\s+|MY\s+|YOUR\s+|OUR\s+)?(?:LAST|REMAINING)\s+(?:\d\s+|FEW\s+|COUPLE\s+)?"
                           r"(?:ENTR(?:Y|IES)|TRADES?|POSITIONS?|RUNNERS?)\b(?![^\n]{0,40}\b(?:YESTERDAY|LAST\s+WEEK)\b)")
# «At TP1 close worst entries», «Once we hit TP2 set breakeven», «When TP3 hits I'll take half profits»
_AT_TP = re.compile(r"\b(?:ONCE|WHEN|IF|AS\s+SOON\s+AS)\s+(?:WE\s+|IT\s+|PRICE\s+|GOLD\s+)?"
                    r"(?:HIT\w*|REACH\w*|GET\s+TO|GETS\s+TO|TOUCH\w*|PASS\w*)?\s*(?:THE\s+)?"
                    r"(?:TP|TAKE\s*PROFIT|TARGET)\s*(\d)\b(?!\s*(?:IS|WAS)\b)"
                    r"|^\W*AT\s+(?:TP|TAKE\s*PROFIT|TARGET)\s*(\d)\b(?!\s*(?:ALMOST|ALREADY|NOW|HIT|DONE|CHECK|SMASH))"
                    r"|(?:,|\bAND\b|\bOK\b)\s*AT\s+(?:TP|TAKE\s*PROFIT|TARGET)\s*(\d)\b(?=[^\n]{0,20}\b(?:I['’]?LL|WE\s+WILL|WILL)\b)"
                    r"|\b(?:I['’]?LL|I\s+WILL|WE\s+WILL|WE['’]?LL)\s+(?:\w+\s+){1,5}?AT\s+(?:TP|TAKE\s*PROFIT|TARGET)\s*(\d)\b"
                    r"(?!\s*(?:ALREADY|HIT|DONE))", re.M)
_READY = re.compile(r"\b(?:BE|GET|GETTING|STAY)\s+READY+\b|\bREADY+\s+TO\b|\bPREPAR\w*|\bTHEN\s+WE\s+(?:START|WILL|CAN)\b"
                    r"|\bAS\s+SOON\s+AS\b")
_NOT_YET = re.compile(r"\b(?:CLOS|TAK|MILK|SET|REDUC|SECUR)\w*\b[^\n.!]{0,40}\b(?:SHORTLY|SOON|LATER)\b")
# «Closed another half profits», «Taking half profits now», «Keep taking profits», «I'll close more profits now»
_PARTIAL_RE = re.compile(r"\b(?:TAKE|TAKING|TAKEN|TOOK|CLOSE|CLOSED|CLOSING|MILK|MILKED|MILKING|SECURE|SECURED|SECURING|"
                         r"BOOK|BOOKED|BOOKING)\s+(?:\w+\s+){0,2}?"
                         r"(?:SOME|HALF|MORE|FEW|PARTIAL\w*|ANOTHER\s+HALF)\s+(?:MORE\s+)?PROFI\w*"
                         r"|\bKEEP\s+(?:ON\s+)?(?:TAKING|MILKING|CLOSING|SECURING)\s+(?:SOME\s+|MORE\s+|PARTIAL\w*\s+)?PROFI")
_IF_COND = re.compile(r"\b(?:IF|WHEN|ONCE|AS\s+SOON\s+AS)\s+(?:IT|PRICE|GOLD|WE|THIS|THE|I|BOTH|ALL)\b")
_OUT_NOW = re.compile(r"\bOUT\s+OF\s+(?:THIS|THE|ALL|ALL\s+THE|ALL\s+MY)\s+(?:TRADES?|ENTRIES|POSITIONS?)\s+NOW+\b")
_NOW_SIDE = re.compile(r"\b(?:BUY|SELL)\s+NOW+\b")             # «Gold re-entry buy now at lower price»
_PAST_ACT = re.compile(r"\b(?:CLOSED|TOOK|MILKED|SECURED|BOOKED|TAKEN)\b")
_FUTURE = re.compile(r"\b(?:I['’]?LL|I\s+WILL|WE\s+WILL|WE['’]?LL|WILL|LETS|LET['’]?S|ONCE|WHEN)\b")
# «If it hits 4972 I'll close everything», «If it hits 3782 I'll cut loss and close»
_CLOSE_IF = re.compile(r"\bIF\s+(?:IT|PRICE|GOLD|WE)\s+(?:HITS?|REACH\w*|GOES\s+(?:TO|BELOW|ABOVE)|BREAKS?|TOUCH\w*)\s+"
                       r"(?:THE\s+)?(\d{3,6}(?:\.\d+)?)\b[\s\S]{0,30}?\b(?:CLOS\w*|CUT\s+(?:THE\s+)?LOSS|EXIT|OUT)\b"
                       r"|\b(?:CLOS\w*|CUT\s+(?:THE\s+)?LOSS|EXIT)\b[^\n]{0,30}?\bIF\s+(?:IT|PRICE|GOLD|WE)\s+"
                       r"(?:HITS?|REACH\w*|GOES\s+(?:TO|BELOW|ABOVE)|BREAKS?|TOUCH\w*|CLOSES\s+(?:BELOW|ABOVE|UNDER|OVER))\s+"
                       r"(?:THE\s+)?(\d{3,6}(?:\.\d+)?)\b")
# «delete the link», «I'll delete the message»: non è «cancellate l'ordine»
_CANCEL_NOT = re.compile(r"\b(?:DELETE\s+IT|DELETED\s+HERE|LINKS?|LIONK|MESSAGES?|POSTS?|SLOTS?|EBOOKS?|VIDEOS?|COMMENTS?|ACCOUNTS?|PHOTOS?|CHAT|NEWS|"
                         r"SCREENSHOTS?|FORM|PAGES?|THINGS|STUFF|ANYTHING|LOSSES|LOST\s+TRADES?|ON\s+X)\b|\bNAVY\b")

# parole chiave troppo comuni per valere da sole (es. «I'll BE glad», «nothing comes CLOSE»): valgono solo
# usate come comando
_PCT_VERB = (r"(?:TAK(?:E|ING)|TOOK|SECUR(?:E|ED|ING)|BOOK(?:ING)?|CLOS(?:E|ED|ING)|EXIT|LOCK|MILK|PARTIALS?|PREND\w*|"
             r"INCASS\w*|CHIUD\w*|PARZIAL\w*)")
# la parte da chiudere: «take 80% profits», «close 50%», «take profits 50%». NON «take profits now, 90% win rate»
_PCT_RE = re.compile(rf"\b{_PCT_VERB}\s+(?:(?!PROF)[A-Z']+\s+){{0,3}}?(\d{{1,3}})\s*%"
                     rf"|\bPROF\w*\s+(?:AT\s+|OF\s+|AL\s+)?(\d{{1,3}})\s*%\s*(?=$|[\n.!,;&]|NOW\b|AND\b)"
                     r"|(?<![\d+])(\d{1,3})\s*%\s*(?:OF\s+|DI\s+|DEL\w*\s+|YOUR\s+|THE\s+)*"
                     r"(?:PROF\w*(?!\s+(?:TODAY|THIS|IN|LAST))|PARTIAL\w*|POSI\w*|LOTS?\b|LOTTI|VOLUME)")


def _percent(t: str) -> float | None:
    """La percentuale da chiudere scritta dal canale (1-100), non un numero qualsiasi («+150% this week»)."""
    for m in _PCT_RE.finditer(t):
        v = float(next(g for g in m.groups() if g))
        if 1 <= v <= 100 and not re.match(r"\s*(?:WIN|RISK|SURE|SAFE|FREE|IN\s+CONTROL)", t[m.end():]):
            return v
    return None


_PARTIAL_VERB = r"\b(?:TAKE|SECURE|BOOK|PRENDETE|PRENDI|INCASSATE|INCASSA|CHIUDI|CHIUDETE|CLOSE|CLOSING|EXIT)\b"
_WEAK = {"BE", "CLOSE", "CHIUDI", "STOP", "EXIT"}
_BE_CTX = re.compile(r"(?:\b(?:SL|STOP(?:\s*LOSS)?|STOPLOSS|S/L)(?:\s+(?:TO|A|IN|ON|AT|AL|SU|@))?"
                     r"|\b(?:MOVE|MOVED|SET|PUT|BRING|SPOSTA|SPOSTATE|METTI|METTETE|PORTA|PORTATE)\s+(?:\w+\s+){0,2}?"
                     r"(?:TO|A|IN|ON|AT|AL|SU)?)\s*$")
# cose che si chiudono: «Close the sell», «Close your gold trades», «Chiudete le posizioni» (non «Close the door»)
_OBJ_NOUN = (r"(?:TRADES?|POSITIONS?|TRANSACTIONS?|ORDERS?|POSIZION[EI]|OPERAZION[EI]|ORDIN[EI]|BUYS?|SELLS?|LONGS?|"
             r"SHORTS?|ENTR(?:Y|IES)|GOLD|SILVER|XAU\w*|XAG\w*|BTC\w*|ETH\w*|US30|NAS\w*|US100|US500|GER\w*|OIL|"
             r"(?:USD|EUR|GBP|JPY|CHF|AUD|NZD|CAD)/?(?:USD|EUR|GBP|JPY|CHF|AUD|NZD|CAD)|TP\d?|SIGNALS?|SEGNAL[EI])")
_CLOSE_OBJ = re.compile(r"^\s*(?:ALL|EVERYTHING|TUTTO|TUTTE|TUTTI|IT|NOW|SUBITO|ORA|ADESSO|HERE|MANUALLY|MANUALMENTE|"
                        r"IN\s+PROFIT|WITH\s+PROFIT|ON\s+PROFIT|IN\s+PROFITTO|AT\s+MARKET|ASAP|HALF|METÀ|META|"
                        r"(?:(?:THE|YOUR|OUR|LA|LE|IL|I|GLI|VOSTRE|VOSTRI|LE\s+VOSTRE)\s+)?(?:(?!(?:TO|AT|FROM|NEAR|A|AL|DA|VICINO|INTO|IN|ON)\b)[A-Z]+\s+)?" + _OBJ_NOUN + r")\b"
                        r"|^\s*(?:\d{1,3}\s*%|[1-3]\s*/\s*[2-4](?!\d))")


@functools.lru_cache(maxsize=256)
def _strong_weak(words: tuple) -> tuple:
    """Parole chiave divise una volta sola: (schema delle parole forti, [(parola debole, schema)])."""
    strong = tuple(w for w in words if w.strip().upper() not in _WEAK)
    weak = []
    for w in words:
        w = w.strip().upper()
        if w in _WEAK and all(w != x for x, _p in weak):
            weak.append((w, re.compile(_kw_pattern([w]))))
    p = _kw_pattern(strong) if strong else None
    return (re.compile(p) if p else None), tuple(weak)


def _kw_cmd(t: str, words) -> bool:
    """Come _has, ma le parole troppo comuni valgono solo come comando: «SL to BE», «CLOSE ALL», «Close the…»."""
    strong, weak = _strong_weak(tuple(words))
    if strong is not None and strong.search(t):
        return True
    for w, pat in weak:
        for m in pat.finditer(t):
            before, after = t[:m.start()], t[m.end():]
            if w == "BE":
                if _BE_CTX.search(before) or (re.match(r"\s*(NOW|ADESSO|ORA|SUBITO)\b", after)
                                              and not re.search(r"\b(?:TO|WILL|CAN|MUST|SHOULD|IT|IS|ARE|WOULD|COULD|"
                                                                r"MAY|MIGHT|GONNA|NOT|ALWAYS|JUST)\s*$", before)):
                    return True
            elif w == "STOP":
                continue
            else:       # CLOSE / CHIUDI / EXIT: con un oggetto («Close all», «Exit gold»), oppure da solo
                if _CLOSE_OBJ.match(after):          # all'inizio del messaggio («Close!», «Close 50%»)
                    return True
                if not re.search(r"[A-Z0-9]", before) and re.match(r"\s*(?:$|[^\w\s]|EARLY\b|PLEASE\b|GUYS\b)", after):
                    return True
    return False


def _move(t: str, kw, res: dict, key: str) -> bool:
    """«MOVE SL TO 3640», «NUOVO TP2 A 3660», «STOP LEVEL UPDATED TO 3536»: il nuovo livello (e il TP numero)."""
    pat = _kw_pattern(_sw(kw) if isinstance(kw, str) else kw)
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


def _add_entry(t: str, kw, res: dict) -> bool:
    """«ADD ENTRY AT 3633», «AGGIUNGETE UN'ENTRATA A 3633», «RE-ENTRY 3633»: il prezzo della nuova entrata."""
    pat = _kw_pattern(_sw(kw) if isinstance(kw, str) else kw)
    if not pat:
        return False
    m = re.search(rf"({pat})(?:[^0-9\n]{{0,30}}?)(?:A|AT|@|:|SU|ON|TO|AL)?\s*{NUM}", t)
    if not m:
        return False
    res["entry"] = float(m.group(2))
    return True


# ============================================================================ protezione dai messaggi che non sono istruzioni
_FIRST_ACT = re.compile(
    r"(?<![A-Za-z])(?:I|i)(?:['’‘](?:ve|m|d|ll))?\s+(?:\w+\s+){0,2}?(?:close[ds]?|closing|moved|added|adding|set|took|made|"
    r"bought|sold|entered|opened|got|hit|secured|booked|kept|missed|lost|won|did|put|placed|followed|followed|caught)\b"
    r"|(?<![A-Za-z])(?:we|We|WE)(?:['’‘]ve)?\s+(?:\w+\s+){0,1}?(?:closed|made|took|hit|secured|booked|caught|won|"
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
# un ordine dato adesso: «Set breakeven now», «Close worst entries», «I'll set breakeven now», «I'm closing all now»
_LIVE = re.compile(
    r"(?:^|[.!\n,;&:]|\bguys\b|\bteam\b|\bvip\b|\bok\b)\s*(?:and\s+|then\s+)?(?:please\s+|guys\s+|team\s+|vip\s+|"
    r"now\s+|lets\s+|let['’]s\s+|so\s+|just\s+|also\s+)?(?:set|setting|take|taking|close|closing|move|moving|adjust|"
    r"adjusting|milk|milking|secure|reduce|make\s+sure|put|book|hold\s+only|cut)\b"
    r"|\b(?:I['’‘]?ll|I\s+will|let['’‘]?s|lets)\s+(?:\w+\s+){0,2}?(?:set|adjust|move|place)\s+(?:the\s+|my\s+|our\s+)?"
    r"(?:sl|stop\s*loss)\s+(?:to|at)\s+\d"
    r"|\b(?:I['’‘]?ll|I\s+will|I['’‘]?m|I\s+am|let\s+me|we['’‘]?re|we\s+are|we['’‘]?ll|we\s+will)\s+(?:\w+\s+){0,3}?"
    r"(?:set\w*|tak\w*|clos\w*|mov\w*|adjust\w*|milk\w*|secur\w*|reduc\w*|cut\w*|hold\w*)\b[^\n]{0,60}\bnow\w*"
    r"|\bI(?:['’‘]?ve|\s+have)\s+(?:just\s+|already\s+|also\s+|fully\s+)?set\s+(?:my\s+|the\s+)?(?:breakeven|break\s+even|be)\b"
    r"|\bset\s+(?:\w+\s+)?(?:breakeven|break\s+even|be)\b[^\n]{0,50}\bnow\w*"
    r"|\bI(?:['’‘]?ve|\s+have)?\s+(?:just\s+|already\s+|also\s+|fully\s+)?closed\s+(?:all|everything|the\s+trade)\b"
    r"[^\n]{0,40}\bnow\w*"
    r"|\bI\s+(?:gonna|am\s+gonna)\s+clos\w*\b"
    r"|\b(?:I['’‘]?ll|I\s+will|we\s+will|we['’‘]?ll)\s+(?:\w+\s+){0,2}?set\w*\s+(?:\w+\s+){0,2}?(?:breakeven|break\s+even|be)\b"
    r"(?![^\n]{0,30}\b(?:then|once|when|if|after|later|soon|shortly)\b)"
    r"|\b(?:breakeven|break\s+even)\s+(?:is\s+)?set\b|\bzero\s+risk\s+now\b"
    r"|\b(?:once|when|at)\s+(?:we\s+hit\s+)?(?:tp|takeprofit|take\s+profit)\s*\d\b[^\n]{0,40}\b(?:I['’‘]?ll|we\s+will|set|close|take)\b",
    re.I | re.M)
_QUESTION = re.compile(r"\s*(?:did|do|does|are|is|who|what|how|can|should|could|would|have|has|anyone|any\s+one)\b", re.I)
# «PM me "blues or closed all"», «Who is still in or closed all?», «If you have closed all entries…»
_ASK_ME = re.compile(r"\b(?:PM|DM|MESSAGE|MSG|TEXT|SPAM+|WRITE|SEND|TELL|CONTACT)\s+(?:ME|US)\b|\bSEND\s+(?:A|ME\s+A)\s+MESSAGE\b"
                     r"|\bSTILL\s+IN\s+OR\b|\bOR\s+CLOSED\b|\bWHO['’‘]?S?\s+(?:IS\s+)?STILL\s+IN\b|\bNEED\s+TO\s+KNOW\b"
                     r"|\bIF\s+(?:YOU|U)\s+(?:HAVE|HAD|ALREADY|DID|FOLLOWED|CLOSED|TOOK|ARE\s+(?:OUT|CLOSED|STILL))\b", re.I)
# un ordine scritto come ordine (all'inizio della frase): «Close all now», «Set breakeven», «TEAM VIP close worst entries»
_LIVE_CMD = re.compile(r"(?:^|[.!\n])\s*(?:(?:TEAM\s+)?VIP\s+|GUYS\s+|TEAM\s+|PLEASE\s+)?(?:SET|TAKE|CLOSE|MOVE|ADJUST|MILK|"
                       r"SECURE|REDUCE|MAKE\s+SURE)\b", re.I | re.M)
_TESTIMONIAL = re.compile(r"@[A-Za-z]|\b(?:thanks?|thank\s+you|thx|bless\w*|mo+|bro|brother|sir|legend\w*|wizard|amazing|teacher|"
                          r"mentor|king|master|god|grateful|appreciate\w*)\b", re.I)
_PAST = re.compile(r"\b(?:yesterday|ieri|last\s+(?:week|night|month|trade|signal)|previous\s+(?:trade|signal)|"
                   r"earlier\s+today|this\s+morning'?s?|settimana\s+scorsa|la\s+scorsa|stamattina|"
                   r"today'?s\s+(?:signals?|trades?)|segnale\s+di\s+(?:ieri|stamattina))\b", re.I)
_MAYBE = re.compile(r"\b(?:analysis|analisi|if\s+(?:it|price|gold|the)|if\s+breaks?|se\s+(?:rompe|supera|scende|sale)|"
                    r"may|might|could|possible|possibil\w*|expect\w*|aspett\w*|outlook|bias|idea|scenario|"
                    r"wait\s+for|waiting\s+for|watch(?:ing)?\s+for|prepar\w*|soon|presto|forming|potential\w*)\b", re.I)
_LESSON = re.compile(r"\b(?:important\w*|always|sempre|explained|spiegat\w*|strateg\w*|tips?|lessons?|lezion\w*|"
                     r"educat\w*|learn\w*|impara\w*|remember|ricorda\w*|rules?|regol\w*|management|tutorial|"
                     r"video|course|corso|how\s+to|show\s+you)\b", re.I)
_MONEY = re.compile(r"[$€£]\s*\d|\d\s*(?:[$€£]|USD\b|EUR\b|GBP\b|DOLLAR\w*|EURO\b|K\b)", re.I)
_PIPS = re.compile(r"[+\-−]\s*\d+(?:[.,]\d+)?\s*(?:PIPS?|PUNTI|POINTS?)\b", re.I)


# righe di pubblicità: link, «VIP», «deposit», «join», sconti, codici promozionali…
_PROMO_LINE = re.compile(
    r"https?://|t\.me/|www\.|\.(?:com|co|io|net|org|me)/|\b(?:vip|join|joining|deposit\w*|subscri\w*|member\w*|"
    r"iscri\w*|abbonament\w*|promo\w*|discount|sconto|offer\w*|bonus|(?<!risk[\s-])free|gratis|broker|regist\w*|"
    r"sign\s*up|referral|invit\w*|contact\w*|contatt\w*|whatsapp|coupon|code|codice)\b", re.I)


def _without_promo(text: str) -> str:
    """Il messaggio senza le righe pubblicitarie."""
    return "\n".join(line for line in (text or "").splitlines() if not _PROMO_LINE.search(line))


def _structured(r: dict) -> bool:
    return (r.get("sl") is not None or bool(r.get("sl_pips"))) and bool(r.get("tps") or r.get("tp_pips"))


def chatter_reason(text: str, r: dict) -> str | None:
    """Perché un messaggio NON è un'istruzione (racconto, commento, domanda, risultati, pubblicità), o None."""
    raw = text or ""
    words = re.findall(r"[A-Za-zÀ-ÿ']{2,}", raw)
    kind = r.get("kind")
    structured = (r.get("sl") is not None or bool(r.get("sl_pips"))) and bool(r.get("tps") or r.get("tp_pips"))
    if re.search(r"https?://|t\.me/|www\.", raw, re.I) and not structured:
        return "contiene un link (pubblicità)"
    # «I'll set breakeven now», «I'm closing everything now», «TP2 check, SET BREAKEVEN NOW TEAM VIP!!»: chi gestisce
    # il canale dice cosa fa adesso (un ordine), non un racconto. Non vale per i messaggi di chi ringrazia («@canale»,
    # «thanks Mo», «bro»): quelli sono testimonianze
    question = bool(re.search(r"\?[^\w?]*$", raw.strip()) or _QUESTION.match(raw))
    live = kind != "signal" and bool(_LIVE.search(raw)) \
        and not _TESTIMONIAL.search(raw) and not question
    if kind != "signal" and _ASK_ME.search(raw):
        return "chiede ai lettori di scrivergli o di rispondere (non è un'istruzione)"
    if kind != "signal" and _TESTIMONIAL.search(raw) and not _LIVE_CMD.search(raw):
        return "è il messaggio di un iscritto (ringraziamenti, @menzioni)"
    if _FIRST_ACT.search(raw) and not live:
        return "racconta cosa ha fatto qualcuno («ho aggiunto…», «I closed…»)"
    raw_np = _PIP_NOTE.sub(" ", raw)               # «SL 2338 (-70 pips)»: nota del segnale, non un risultato
    pips = _PIPS.findall(raw_np)
    if kind == "signal" and pips and (not structured or len(pips) >= 2 or _SOCIAL.search(raw)):
        return "è un riepilogo dei risultati"
    if re.search(r"\b(?:results?|risultat\w*|report|recap|riepilogo)\b", raw, re.I) and not structured:
        return "è un riepilogo dei risultati"
    if structured and (re.search(r"\b(?:hit|smashed|reached|preso|raggiunto)\b\s*(?:✅|💰|🔥|\+)", raw, re.I)
                       or "✅✅" in raw):
        return "è il risultato di un segnale passato"
    if _PAST.search(raw) and (pips or re.search(r"\bhit\b|✅|\bprofit|\bpreso\b|\bwon\b|\bvint", raw, re.I)):
        return "parla di operazioni passate (riepilogo)"
    if kind == "signal" and not structured and _MAYBE.search(raw):
        return "è un'analisi o un'ipotesi, non un ordine"
    if kind != "signal" and _LESSON.search(raw) and not (
            live and not _LESSON.search(re.sub(r"(?i)\b(?:proper\s+)?risk\s+management\b", "", raw))):
        return "è un consiglio generale, non un'istruzione"
    score = 0
    if "?" in raw and not live:
        score += 2 if kind != "signal" or not structured else 1
    social = {m.group(0).lower() for m in _SOCIAL.finditer(raw)}
    if not live:
        score += min(2, len(social))
    if _MONEY.search(raw):
        score += 1
    if len(words) > 35:
        score += 1 if structured else 2
    if re.search(r"(?<![A-Za-z])(?:I|i)(?:['’‘](?:ve|m|d|ll))?\s|\b(?:my|mine|mio|mia|miei|mie)\b", raw) and not live:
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
    if k == "levels":
        return ("levels", cid, reply_id, rd(r.get("sl")), tuple(rd(t) for t in r.get("tps") or []))
    if k in ("breakeven", "move_sl", "close", "partial", "cancel", "tp_hit"):
        return (k, cid, reply_id, rd(r.get("percent")), rd(r.get("new_sl")), (r.get("symbol") or "").upper(),
                bool(r.get("also_breakeven")), r.get("hit_n"))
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


def first_tp(buy, tps, sl=None, entry=None, entry2=None):
    """Il primo TP del segnale (il più vicino dalla parte del guadagno), o None. Solo TP sensati: dalla parte giusta
    dello SL e dell'entrata scritta (un TP dalla parte sbagliata è un errore di battitura del canale)."""
    vals = [float(x) for x in (tps or []) if x]
    if sl is not None:
        vals = [x for x in vals if (x > sl if buy else x < sl)]
    ref = [x for x in (entry, entry2) if x is not None]
    if ref:
        vals = [x for x in vals if (x > min(ref) if buy else x < max(ref))]
    if not vals:
        return None
    return min(vals) if buy else max(vals)


def entry_window(buy, entry, entry2, sl, s, pt, zone=True, tps=None):
    """Prezzi a cui si può entrare a mercato: (minimo, massimo); None = nessun limite da quella parte.

    - prezzo del segnale (se «Aspetta il prezzo del segnale» è acceso): dalla parte in cui si guadagna di meno
      il prezzo deve stare entro il margine; dalla parte in cui si guadagna di più si entra subito;
    - Stop Loss: mai oltre lo SL e mai a «distanza minima dallo SL» o meno (1 pip = 10 punti);
    - primo TP (se «Non entrare oltre il primo TP» è acceso): mai oltre, il segnale è in ritardo (MetaTrader
      rifiuterebbe anche la posizione di quel TP).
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
    tp1 = first_tp(buy, tps, sl, entry, entry2) if s.get("skip_past_tp1", True) else None
    if tp1 is not None:
        if buy:
            hi = tp1 - pt / 2 if hi is None else min(hi, tp1 - pt / 2)
        else:
            lo = tp1 + pt / 2 if lo is None else max(lo, tp1 + pt / 2)
    return lo, hi


def describe(r: dict) -> str:
    k = r["kind"]
    if k == "signal":
        tps = ", ".join(f"{x:g}" for x in r["tps"]) or (
            ", ".join(f"+{x:g} pips" for x in r["tp_pips"]) if r.get("tp_pips") else "nessuno")
        entry = "mercato" if r["entry"] is None else f"{r['entry']:g}" + (f"-{r['entry2']:g}" if r.get("entry2") else "")
        sl = f"{r['sl']:g}" if r["sl"] is not None else (f"{r['sl_pips']:g} pips" if r.get("sl_pips") else "nessuno")
        extra = f" ({r['info']})" if r.get("info") else ""
        return (f"SEGNALE {r['side'].upper()} {r['order_type'].upper()} {r['symbol'] or '?'} — "
                f"entrata {entry}, SL {sl}, TP {tps}{extra}")
    return {
        "breakeven": "Gestione: SL a pareggio",
        "move_sl": (f"Gestione: nuovo SL a {r.get('new_sl'):g}"
                    + (" + entrata in più" if r.get("also_add") else "") if r.get("new_sl") is not None else
                    f"Gestione: SL al TP{r['sl_tp_n']}" if r.get("sl_tp_n") else "Gestione: nuovo SL"),
        "move_tp": (f"Gestione: nuovo TP{r.get('tp_n') or ''} a {r.get('new_tp'):g}" if r.get("new_tp") is not None
                    else "Gestione: nuovo TP"),
        "add_entry": (f"Gestione: entrata in più a {r.get('entry'):g}" if r.get("entry") is not None
                      else "Gestione: entrata in più"),
        "close": "Gestione: chiudere le posizioni",
        "close_worst": "Gestione: chiudere le entrate peggiori (le più alte nei BUY, le più basse nei SELL)"
                       + (" + SL a pareggio" if r.get("also_breakeven") else ""),
        "partial": f"Gestione: chiusura parziale {format(r['percent'], 'g') + '%' if r.get('percent') else ''}"
                   + (" + SL a pareggio" if r.get("also_breakeven") else ""),
        "cancel": "Gestione: cancellare gli ordini pendenti",
        "tp_hit": "Info: TP raggiunto",
        "levels": "Livelli: SL " + (f"{r['sl']:g}" if r.get("sl") is not None else "—") + ", TP "
                  + (", ".join(f"{x:g}" for x in r.get("tps") or []) or
                     ", ".join(f"+{x:g} pips" for x in r.get("tp_pips") or []) or "—")
                  + " (completano il segnale appena arrivato o aggiornano quello aperto)",
        "ignore": f"Ignorato ({r.get('info')})",
        "none": "Nessuna azione (messaggio non riconosciuto come segnale o gestione)",
    }.get(k, k)
