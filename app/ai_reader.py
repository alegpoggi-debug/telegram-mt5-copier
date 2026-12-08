"""Lettore AI: un'intelligenza artificiale (Google Gemini, gratis, oppure ChatGPT) che lavora INSIEME al lettore del
programma.

- Il lettore del programma legge sempre per primo (è istantaneo). L'AI viene chiamata solo quando serve: istruzioni di
  gestione («mettete a pareggio», «chiudete metà», «spostate lo SL…»), messaggi dubbi e segnali incompleti. I segnali
  completi e chiari non aspettano l'AI, così non si perde neanche un secondo.
- L'AI dice se il messaggio è davvero un'istruzione o solo un commento, cosa fare e su quale operazione aperta.
- Ogni prezzo che l'AI usa deve essere scritto nel messaggio: un numero inventato non vale mai.
- Se l'AI non risponde, sbaglia, ha finito le richieste gratuite o la chiave non va, il programma continua da solo con
  il suo lettore, senza fermarsi; l'AI riprende da sola appena torna disponibile.
- Senza chiave non si collega a niente e il programma legge da solo, come sempre.
"""
from __future__ import annotations

import asyncio
import collections
import datetime as dt
import http.client
import json
import logging
import os
import re
import socket
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from .parser import _aliases, _sanity, _sw, describe, find_symbol, normalize

log = logging.getLogger(__name__)

GEMINI = "https://generativelanguage.googleapis.com/v1beta"
OPENAI = "https://api.openai.com/v1"
PROVIDERS = {"gemini": "Google Gemini", "openai": "ChatGPT (OpenAI)"}
TIMEOUT = 8.0           # secondi per la risposta di un modello di cui non si sa ancora quanto è veloce
BUDGET = 14.0           # al massimo per un messaggio, anche provando un altro modello
MAX_WAIT = 12.0         # anche per un modello lento non si aspetta di più (le operazioni non devono aspettare)
FAST = 5.0              # modelli che rispondono entro 5 s: nell'ordine migliore; quelli più lenti dopo, i più veloci prima
BOT_TIMEOUT = 40.0      # nel bot di Telegram si può aspettare di più: risposte ragionate su tutti i dati
BOT_BUDGET = 75.0
FAIL_PAUSE = 300        # dopo 2 errori di rete di fila: 5 minuti di pausa (i messaggi non aspettano)
OLD_MESSAGE = 30 * 60   # messaggi arrivati molto in ritardo (Mac in stop): non si chiede all'AI

KINDS = ("signal", "levels", "breakeven", "move_sl", "move_tp", "close", "partial", "cancel", "add_entry", "tp_hit",
         "none")
MANAGE = ("levels", "breakeven", "move_sl", "move_tp", "close", "partial", "cancel", "add_entry")
KW_IGNORE = "contiene una parola da ignorare"

# dal 1° dicembre 2026 i modelli 2.5 non sono più dati alle chiavi nuove: prima i nomi che puntano sempre all'ultimo
GEMINI_DEFAULT = ["gemini-flash-latest", "gemini-flash-lite-latest", "gemini-3.5-flash-lite", "gemini-2.5-flash",
                  "gemini-2.5-flash-lite"]
OPENAI_DEFAULT = ["gpt-4.1-mini", "gpt-5-mini", "gpt-4o-mini"]
_GEMINI_BAD = ("image", "tts", "audio", "live", "embedding", "aqa", "learnlm", "thinking", "native", "robotics",
               "computer", "vision", "veo", "imagen", "lyria", "research", "pro", "nano", "-8b")

SYSTEM = """You read messages from a Telegram trading-signals channel for an automatic copier connected to MetaTrader 5.
Decide whether the NEW MESSAGE is an order the copier must execute now, and extract it exactly.
Messages can be in any language (English, Italian, Spanish, Arabic, ...), informal, with emojis and typos.

Answer with ONE JSON object only, with these keys:
{"is_instruction": true|false, "type": "...", "reason": "...", "side": null, "symbol": null, "order_type": "market",
 "entry": null, "entry2": null, "sl": null, "sl_pips": null, "tps": [], "tp_pips": [],
 "new_sl": null, "sl_to_tp": null, "be_offset_pips": null, "new_tp": null, "tp_number": null,
 "percent": null, "also_breakeven": false, "also_new_sl": null, "targets": []}

type:
- "signal": a NEW trade to open now: buy/sell + at least a stop loss or a take profit (or "buy/sell now" with a symbol).
- "levels": only SL/TP prices with no buy/sell, sent to complete the signal just sent (or new SL/TP for the open trade).
- "breakeven": move the stop loss to the entry price ("SL to entry", "breakeven", "risk free", "BE"). If it says
  "SL to +N pips" put N in be_offset_pips.
- "move_sl": move the stop loss to a price (new_sl) or to the price of a TP of the signal (sl_to_tp = that TP number).
- "move_tp": change a take profit (new_tp; tp_number when it names TP1, TP2...). "Close at 2350" (a price still to be
  reached) is move_tp with new_tp 2350.
- "close": close the trade(s) completely now (it also deletes pending orders).
- "partial": close a part now. percent: 50 for half, 33 for a third, 25 for a quarter, or the written %; null if not
  said. also_breakeven true if it also says SL to entry; also_new_sl = the price if it also moves SL to a price.
- "cancel": delete pending orders that have not been triggered yet.
- "add_entry": add one more entry at a price (entry) to the open signal.
- "tp_hit": it only announces that a TP was reached, with no order.
- "none": anything else.

NOT instructions (is_instruction false, type "none"): results and recaps ("TP1 hit +50 pips", "we closed in profit"),
stories of what someone did ("I closed my trade", "ho chiuso"), questions, greetings, comments, motivation, ads, links,
VIP offers, market analysis, ideas or conditions ("if it breaks 2350 we may buy", "wait for confirmation"), lessons and
general advice ("always move SL to entry after TP1"), negated or postponed orders ("don't close yet", "hold", "not
now"), messages about past or other trades, anything that is not addressed to the members as an order to do now.
Short informal orders to the members ARE instructions: "close now", "SL to entry", "secure profits", "take half",
"chiudete", "mettete a pareggio", "cerrar", ...

Rules:
- Copy prices ONLY from the NEW MESSAGE, exactly as written. Never calculate or invent a price, never take prices from
  other messages or from the open trades. A value that is not written is null.
- sl_pips / tp_pips / be_offset_pips only when the message gives a distance in pips or points instead of a price.
- symbol: as written in the new message ("GOLD", "XAUUSD", "EURUSD", "US30"...); null if not written.
- order_type of a signal: "limit" or "stop" only if written (buy limit, sell stop, buy above = stop, buy below = limit,
  sell above = limit, sell below = stop), otherwise "market". entry/entry2: entry price or range ("2345-2342").
- targets: the "id" of the OPEN TRADES the instruction is for, only when the message clearly points to them (symbol,
  buy/sell, entry price, "the first one", "the last signal", the message it replies to). ["all"] only when the message
  explicitly says all trades/positions. [] when it does not say which trades.
- reason: one short sentence IN ITALIAN that explains the decision."""


# ============================================================================ rete
def _ssl_ctx():
    try:
        import certifi  # se disponibile, certificati aggiornati
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:  # noqa: BLE001
        return ssl.create_default_context()


class NetError(Exception):
    """Nessuna risposta dal servizio (internet assente, servizio lento, certificati)."""


def _json(raw: bytes):
    try:
        return json.loads((raw or b"").decode("utf-8", "replace") or "{}")
    except ValueError:
        return {}


def _esc(v: str) -> str:
    return v.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r")


def _curl(url, headers, data, timeout):
    """Mac senza certificati per Python: la stessa richiesta con curl di sistema (la chiave passa da stdin)."""
    cfg = [f'url = "{_esc(url)}"', "silent", "show-error", "ipv4", f"connect-timeout = {int(CONNECT_TIMEOUT)}",
           f"max-time = {int(timeout) + 1}",
           'write-out = "\\n%{http_code}"']
    cfg += [f'header = "{_esc(k)}: {_esc(v)}"' for k, v in headers.items()]
    if data is not None:
        cfg.append(f'data-binary = "{_esc(data.decode("utf-8"))}"')
    try:
        res = subprocess.run(["/usr/bin/curl", "-K", "-"], input="\n".join(cfg).encode("utf-8"), capture_output=True,
                             timeout=timeout + 3, check=False)
    except (OSError, subprocess.SubprocessError) as e:
        raise NetError(str(e)) from e
    body, _sep, code = res.stdout.rpartition(b"\n")
    if res.returncode != 0 or not code.strip().isdigit() or int(code) == 0:
        raise NetError((res.stderr or b"").decode("utf-8", "replace").strip() or "curl non riuscito")
    return int(code), _json(body)


# ---------------------------------------------------------------- collegamento veloce ai server dell'AI
# Se a casa la rete «nuova» (IPv6) non funziona bene, Python resta appeso fino alla fine dell'attesa prima di provare
# quella normale (IPv4): l'AI sembrava «lentissima» (sempre un po' più dell'attesa massima). Qui si prova prima IPv4,
# ogni indirizzo al massimo pochi secondi, e gli indirizzi si ricordano per qualche minuto.
CONNECT_TIMEOUT = 4.0
_DNS: dict = {}


def _addresses(host: str, port: int) -> list:
    now = time.time()
    hit = _DNS.get((host, port))
    if hit and hit[0] > now:
        return hit[1]
    infos = socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)
    infos = sorted(infos, key=lambda i: 0 if i[0] == socket.AF_INET else 1)
    _DNS[(host, port)] = (now + 600, infos)
    return infos


def _fast_connect(address, timeout=None, source_address=None, *_a, **_k):
    host, port = address[0], address[1]
    total = timeout if isinstance(timeout, (int, float)) else None
    err = None
    for fam, kind, proto, _cn, sa in _addresses(host, port):
        sock = None
        try:
            sock = socket.socket(fam, kind, proto)
            sock.settimeout(min(CONNECT_TIMEOUT, total) if total else CONNECT_TIMEOUT)
            if source_address:
                sock.bind(source_address)
            sock.connect(sa)
            sock.settimeout(total)
            return sock
        except OSError as e:
            err = e
            if sock is not None:
                sock.close()
    _DNS.pop((host, port), None)
    raise err or OSError(f"nessun indirizzo per {host}")


class _HTTPSConn(http.client.HTTPSConnection):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self._create_connection = _fast_connect


class _HTTPConn(http.client.HTTPConnection):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self._create_connection = _fast_connect


class _HTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_HTTPSConn, req, context=self._context)


class _HTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_HTTPConn, req)


def net_check(host: str) -> str:
    """Quanto ci mette il Mac a raggiungere il server dell'AI (indirizzi, IPv4, IPv6): per capire se la lentezza è
    della rete di casa o del servizio."""
    out = []
    t0 = time.perf_counter()
    try:
        infos = socket.getaddrinfo(host, 443, 0, socket.SOCK_STREAM)
    except OSError as e:
        return f"indirizzo del server non trovato ({e})"
    out.append(f"indirizzi {time.perf_counter() - t0:.1f} s")
    for fam, label in ((socket.AF_INET, "IPv4"), (getattr(socket, "AF_INET6", -1), "IPv6")):
        addrs = [i for i in infos if i[0] == fam]
        if not addrs:
            out.append(f"{label} assente")
            continue
        t1 = time.perf_counter()
        sock = None
        try:
            sock = socket.socket(fam, socket.SOCK_STREAM)
            sock.settimeout(CONNECT_TIMEOUT)
            sock.connect(addrs[0][4])
            tls = _ssl_ctx().wrap_socket(sock, server_hostname=host)
            tls.close()
            sock = None
            out.append(f"{label} {time.perf_counter() - t1:.1f} s")
        except OSError as e:
            out.append(f"{label} non funziona ({type(e).__name__})")
        finally:
            if sock is not None:
                sock.close()
    return " · ".join(out)


def _http(url: str, headers: dict, body, timeout: float):
    """(codice HTTP, risposta JSON). Solleva NetError se il servizio non risponde."""
    data = None if body is None else json.dumps(body).encode("utf-8")
    h = {"Content-Type": "application/json", "User-Agent": "telegram-mt5-copier", **headers}
    req = urllib.request.Request(url, data=data, headers=h, method="GET" if data is None else "POST")
    opener = urllib.request.build_opener(_HTTPSHandler(context=_ssl_ctx()), _HTTPHandler())
    try:
        with opener.open(req, timeout=timeout) as r:
            return r.status, _json(r.read())
    except urllib.error.HTTPError as e:
        return e.code, _json(e.read())
    except (ssl.SSLError, urllib.error.URLError) as e:
        reason = getattr(e, "reason", e)
        if isinstance(reason, ssl.SSLError) or isinstance(e, ssl.SSLError):
            if sys.platform == "darwin" and os.path.exists("/usr/bin/curl"):
                return _curl(url, h, data, timeout)
        raise NetError(str(reason)) from e
    except (socket.timeout, TimeoutError, OSError, ValueError) as e:
        raise NetError(str(e) or "tempo scaduto") from e


def _gemini_reset() -> float:
    """Le richieste gratuite di Gemini ripartono a mezzanotte in California (le 9 di mattina in Italia)."""
    try:
        from zoneinfo import ZoneInfo
        now = dt.datetime.now(ZoneInfo("America/Los_Angeles"))
    except Exception:  # noqa: BLE001 - senza fusi orari: ora del Pacifico circa
        now = dt.datetime.now(dt.timezone(dt.timedelta(hours=-8)))
    nxt = (now + dt.timedelta(days=1)).replace(hour=0, minute=2, second=0, microsecond=0)
    return nxt.timestamp()


def gemini_rank(names) -> list[str]:
    """Modelli Gemini adatti (veloci, con richieste gratuite), dal migliore: i più nuovi prima (Google toglie i
    vecchi alle chiavi nuove), a parità di versione stabili prima delle anteprime e «flash» prima di «flash-lite»;
    in fondo i nomi «-latest»."""
    good = []
    for n in names:
        n = str(n).split("/")[-1]
        low = n.lower()
        if not low.startswith("gemini") or "flash" not in low or any(b in low for b in _GEMINI_BAD):
            continue
        ver = re.search(r"gemini-(\d+(?:\.\d+)?)", low)
        v = float(ver.group(1)) if ver else 0.5
        prev = 1 if ("preview" in low or "exp" in low) else 0
        dated = 1 if re.search(r"-\d{2,}$|-\d{2}-\d{4}$", low) else 0
        good.append(((-v, prev, "lite" in low, dated, len(low)), n))
    return [n for _k, n in sorted(good)]


def openai_rank(ids) -> list[str]:
    """Modelli ChatGPT adatti (veloci ed economici), dal migliore."""
    have = {str(i) for i in ids}
    pref = ["gpt-4.1-mini", "gpt-5-mini", "gpt-4o-mini", "gpt-5.1-mini", "gpt-4.1-nano", "gpt-5-nano"]
    out = [m for m in pref if m in have]
    out += sorted((m for m in have if re.fullmatch(r"gpt-\d+(?:\.\d+)?o?-mini", m) and m not in out), reverse=True)
    return out


# ============================================================================ controllo della risposta
_NUM = re.compile(r"(?<![\d.])\d+(?:\.\d+)?(?![\d.])")
_PIP_AFTER = re.compile(r"\s*(?:PIPS?|PUNTI|POINTS?|PTS)\b")
_HALF = re.compile(r"\b(?:HALF|METÀ|META|MITAD|MOITIÉ|MOITIE|HÄLFTE|METADE|1\s*/\s*2|50\s*/\s*50)\b")
_THIRD = re.compile(r"\b(?:THIRD|TERZO|TERZI|TERCIO|TIERS|1\s*/\s*3|2\s*/\s*3)\b")
_QUARTER = re.compile(r"\b(?:QUARTER|QUARTO|QUARTI|CUARTO|QUART|1\s*/\s*4|3\s*/\s*4)\b")


def _numbers(text: str) -> tuple[set, set]:
    """Numeri scritti nel messaggio: (prezzi, distanze in pips/punti)."""
    t = normalize(text)
    prices, pips = set(), set()
    for m in _NUM.finditer(t):
        v = float(m.group(0))
        (pips if _PIP_AFTER.match(t, m.end()) else prices).add(v)
    return prices, pips


def _num(v):
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, str):
        v = v.strip().replace(",", ".")
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and f > 0 else None      # niente NaN, zero o negativi


def _written(v, pool) -> float | None:
    """Il valore dell'AI vale solo se è scritto nel messaggio."""
    f = _num(v)
    if f is None:
        return None
    return f if any(abs(f - n) <= 1e-6 * max(1.0, n) for n in pool) else None


def _percent(v, t: str, prices: set) -> float | None:
    f = _num(v)
    if f is None or f > 100:
        return None
    if _written(f, prices):
        return f
    if round(f) == 50 and _HALF.search(t):
        return 50.0
    if round(f) in (33, 34, 66, 67) and _THIRD.search(t):
        return float(round(f))
    if round(f) in (25, 75) and _QUARTER.search(t):
        return float(round(f))
    return None


def _symbol(raw, t: str, s: dict, broker_symbols, ctx_symbols) -> str | None:
    """Simbolo dell'AI riconosciuto (con i nomi alternativi): vale se è nel messaggio o tra quelli del canale."""
    if not raw or not isinstance(raw, str):
        return None
    aliases = _aliases(s.get("symbol_aliases", ""))
    extra = list(_sw(s.get("allowed_symbols", ""))) + [b.split(".")[0] for b in (broker_symbols or [])]
    sym = find_symbol(normalize(raw), aliases, extra)
    if not sym:
        return None
    if find_symbol(t, aliases, extra) == sym or sym in (ctx_symbols or ()):
        return sym
    return None


def _side(v) -> str | None:
    v = str(v or "").strip().lower()
    return v if v in ("buy", "sell") else None


def _coherent(side, entry, sl, tps) -> bool:
    """BUY: SL sotto e TP sopra l'entrata; SELL il contrario (se i livelli ci sono)."""
    if side is None:
        return False
    buy = side == "buy"
    ok = True
    if entry is not None and sl is not None:
        ok = ok and ((sl < entry) if buy else (sl > entry))
    if entry is not None and tps:
        ok = ok and all((tp > entry) if buy else (tp < entry) for tp in tps)
    if entry is None and sl is not None and tps:
        ok = ok and all((tp > sl) if buy else (tp < sl) for tp in tps)
    return ok


def to_reading(a: dict, text: str, s: dict, broker_symbols=None, ctx=None, reader=None):
    """Risposta dell'AI → lettura nello stesso formato del lettore del programma, solo con valori scritti nel
    messaggio. Ritorna (lettura, None) oppure (None, motivo per cui la risposta non vale)."""
    if not isinstance(a, dict):
        return None, "risposta senza dati"
    ctx = ctx or {}
    reader = reader or {}
    kind = str(a.get("type") or "none").strip().lower()
    if kind not in KINDS:
        return None, f"tipo sconosciuto «{kind}»"
    t = normalize(text)
    prices, pips = _numbers(text)
    every = prices | pips
    res = {"kind": "none", "side": None, "symbol": None, "order_type": "market", "entry": None, "entry2": None,
           "sl": None, "tps": [], "percent": None, "new_sl": None, "new_tp": None, "tp_n": None, "info": ""}
    instr = a.get("is_instruction")
    if kind == "tp_hit":
        res["kind"] = "tp_hit"
        return res, None
    if kind == "none" or instr is False or str(instr).lower() == "false":
        res["kind"] = "none"
        return res, None
    res["kind"] = kind
    ctx_symbols = set(ctx.get("symbols") or ())
    res["symbol"] = _symbol(a.get("symbol"), t, s, broker_symbols, ctx_symbols)
    if not res["symbol"] and reader.get("symbol"):
        res["symbol"] = reader["symbol"]
    dropped = []

    def price(key):
        v = a.get(key)
        f = _written(v, prices)
        if v not in (None, "", 0) and f is None and _num(v) is not None:
            dropped.append(f"{_num(v):g}")
        return f

    def plist(key, pool):
        out = []
        for v in (a.get(key) or []) if isinstance(a.get(key), list) else []:
            f = _written(v, pool)
            if f is None:
                if _num(v) is not None:
                    dropped.append(f"{_num(v):g}")
            elif f not in out:
                out.append(f)
        return out

    if kind == "signal" or kind == "add_entry":
        side = _side(a.get("side"))
        entry, entry2, sl = price("entry"), price("entry2"), price("sl")
        tps = plist("tps", prices)
        if kind == "signal":
            # direzione: quella dell'AI se è coerente con i livelli; se no quella del lettore (se è coerente)
            rside = reader.get("side") if reader.get("kind") == "signal" else None
            if side and rside and side != rside and _coherent(rside, entry, sl, tps) and \
                    not _coherent(side, entry, sl, tps):
                side = rside
            if side is None:
                side = rside
            if side is None:
                return None, "segnale senza direzione"
        res["side"] = side
        res["entry"] = entry
        res["entry2"] = entry2 if entry is not None and entry2 is not None and entry2 != entry and \
            abs(entry2 - entry) / entry <= 0.05 else None
        res["sl"] = sl
        res["tps"] = tps
        slp = _written(a.get("sl_pips"), every)
        if slp is not None and sl is None:
            res["sl_pips"] = slp
        tpp = plist("tp_pips", every)
        if tpp and not tps:
            res["tp_pips"] = tpp
        ot = str(a.get("order_type") or "market").strip().lower()
        res["order_type"] = ot if ot in ("limit", "stop") and entry is not None else "market"
        if kind == "add_entry":
            if entry is None:
                return None, "entrata in più senza prezzo scritto"
            return res, None
        if reader.get("kind") == "signal" and reader.get("side") == side:
            # quello che il lettore ha letto e l'AI no (es. un numero che l'AI ha riscritto male)
            for k in ("entry", "entry2", "sl"):
                if res[k] is None and reader.get(k) is not None:
                    res[k] = reader[k]
            if not res["tps"] and reader.get("tps"):
                res["tps"] = list(reader["tps"])
            for k in ("sl_pips", "tp_pips"):
                if not res.get(k) and reader.get(k) and res["sl" if k == "sl_pips" else "tps"] in (None, []):
                    res[k] = reader[k]
            if res["order_type"] == "market" and reader.get("order_type") in ("limit", "stop") and res["entry"]:
                res["order_type"] = reader["order_type"]
        if res["sl"] is None and not res.get("sl_pips") and not res["tps"] and not res.get("tp_pips") and \
                not (reader.get("kind") == "signal" or (res["symbol"] and re.search(
                    r"\b(?:NOW|ORA|SUBITO|MARKET|ADESSO|AHORA|YA)\b", t))):
            return None, "segnale senza SL e senza TP scritti"
        if not res["symbol"] and s.get("default_symbol"):
            res["symbol"] = s["default_symbol"].strip().upper()
        _sanity(res, side)
        if not res["symbol"]:
            res["info"] = "; ".join(x for x in (res["info"], "simbolo non riconosciuto") if x)
        if res["sl"] is None and not res.get("sl_pips") and not res["tps"] and not res.get("tp_pips"):
            res["info"] = "; ".join(x for x in (res["info"], "segnale senza SL e senza TP") if x)
    elif kind == "levels":
        res["sl"] = price("sl")
        res["tps"] = plist("tps", prices)
        tpp = plist("tp_pips", every)
        if tpp and not res["tps"]:
            res["tp_pips"] = tpp
        if res["sl"] is None:
            return None, "livelli senza Stop Loss scritto"
    elif kind == "breakeven":
        off = _written(a.get("be_offset_pips"), every)
        if off:
            res["be_offset_pips"] = off
    elif kind == "move_sl":
        res["new_sl"] = price("new_sl")
        n = a.get("sl_to_tp")
        if res["new_sl"] is None and isinstance(n, (int, float)) and not isinstance(n, bool) and 1 <= int(n) <= 9 \
                and re.search(rf"\b(?:TP|TARGET|T/P)\s*{int(n)}\b", t):
            res["sl_tp_n"] = int(n)
        if res["new_sl"] is None and not res.get("sl_tp_n"):
            return None, "nuovo SL senza prezzo scritto"
    elif kind == "move_tp":
        res["new_tp"] = price("new_tp")
        if res["new_tp"] is None:
            return None, "nuovo TP senza prezzo scritto"
        n = a.get("tp_number")
        if isinstance(n, (int, float)) and not isinstance(n, bool) and 1 <= int(n) <= 9 and int(n) != res["new_tp"]:
            res["tp_n"] = int(n)
    elif kind in ("close", "partial"):
        pct = _percent(a.get("percent"), t, prices | pips)
        if kind == "close" and pct is not None and pct < 100:
            kind = res["kind"] = "partial"
        if kind == "partial":
            res["percent"] = pct if pct is not None and pct < 100 else None
            if pct is not None and pct >= 100:
                res["kind"] = "close"
            else:
                if a.get("also_breakeven") is True:
                    res["also_breakeven"] = True
                else:
                    nsl = _written(a.get("also_new_sl"), prices)
                    if nsl is not None:
                        res["also_new_sl"] = nsl
    if dropped:
        res["info"] = "; ".join(x for x in (res["info"], "numeri non scritti nel messaggio ignorati: "
                                            + ", ".join(dropped)) if x)
    return res, None


def targets_of(a: dict, keys) -> list | None:
    """Operazioni scelte dall'AI: numeri dei segnali aperti del canale, ["all"] per tutte, None se non dice."""
    raw = a.get("targets") if isinstance(a, dict) else None
    if not isinstance(raw, list) or not raw:
        return None
    if any(str(x).strip().lower() in ("all", "tutte", "*") for x in raw):
        return ["all"]
    valid = {int(k) for k in keys or ()}
    out = []
    for x in raw:
        try:
            k = int(str(x).strip().lstrip("#"))
        except ValueError:
            continue
        if k in valid and k not in out:
            out.append(k)
    return out or None


def _same(r: dict, x: dict) -> bool:
    """La lettura dell'AI dice la stessa cosa del lettore?"""
    if r.get("kind") != x.get("kind"):
        return False
    for k in ("side", "entry", "sl", "new_sl", "new_tp", "percent", "sl_tp_n", "also_breakeven", "also_new_sl"):
        if (r.get(k) or None) != (x.get(k) or None):
            return False
    return list(r.get("tps") or []) == list(x.get("tps") or [])


def merge(r: dict, a: dict, text: str, s: dict, broker_symbols=None, ctx=None) -> tuple[dict, str]:
    """Lettura del programma + risposta dell'AI → lettura finale e nota per il registro.
    L'AI decide se è un'istruzione o no e cosa fare, ma solo con valori scritti nel messaggio; quello che l'AI non
    sa dire bene lo dice il lettore."""
    ctx = ctx or {}
    reason = str((a or {}).get("reason") or "").strip()[:220]
    why = f": {reason}" if reason else ""
    reading, bad = to_reading(a, text, s, broker_symbols, ctx, r)
    if reading is None:
        return r, f"risposta dell'AI non usabile ({bad}): vale la lettura del programma"
    keys = [t["id"] for t in ctx.get("trades") or []]
    actionable = r["kind"] not in ("none", "ignore")
    if reading["kind"] in ("none", "tp_hit"):
        if not actionable or reading["kind"] == r["kind"]:
            return r, "nessuna istruzione, d'accordo con il programma" + why
        out = dict(r, kind="ignore", guarded=r["kind"], info="secondo l'AI non è un'istruzione" + why)
        if reading["kind"] == "tp_hit" and r["kind"] not in ("signal",):
            out = dict(r, kind="tp_hit", info="secondo l'AI annuncia solo un TP raggiunto" + why)
        out["ai"] = "veto"
        return out, "NON è un'istruzione" + why
    if r.get("info") == KW_IGNORE:
        return r, None
    out = dict(reading)
    for k in ("_t",):
        if k in r:
            out[k] = r[k]
    tg = targets_of(a, keys)
    if tg and reading["kind"] != "signal":
        out["_ai_keys"] = tg
    if _same(r, reading):
        out = dict(r, **({"_ai_keys": tg} if "_ai_keys" in out else {}))
        out["ai"] = "ok"
        note = "d'accordo" + why
    elif actionable:
        out["ai"] = "fix"
        note = f"corretto (il programma aveva letto: {describe(r)})" + why
    else:
        out["ai"] = "found"
        note = "istruzione capita dall'AI (il programma non l'aveva riconosciuta)" + why
    if tg and tg != ["all"] and "_ai_keys" in out:
        note += " · operazioni scelte: " + ", ".join(f"#{k}" for k in tg)
    return out, note


# ============================================================================ quando chiedere all'AI
_ACTION = re.compile(
    r"\b(?:CLOSE\w*|CHIUD\w*|EXIT|SL|S/L|STOP\w*|TP\d?|T/P|TARGET\w*|PROFIT\w*|BE|BREAK\s*-?\s*EVEN|PAREGGIO|ENTRY|"
    r"ENTRAT\w*|MOVE\w*|SPOST\w*|SECURE\w*|HALF|METÀ|META|PARTIAL\w*|PARZIAL\w*|CANCEL\w*|DELETE\w*|REMOVE\w*|"
    r"ELIMIN\w*|CANCELL\w*|PENDING|PENDENT\w*|RISK\w*|RISCHI\w*|BUY|SELL|LONG|SHORT|COMPRA\w*|VEND\w*|HOLD\w*|"
    r"CERRA\w*|CIERR\w*|FERME\w*|FECHA\w*|ASEGUR\w*|TAKE|BOOK|LOCK\w*|PROTECT\w*|PROTEGG\w*|COST|LIMIT|ADD|"
    r"AGGIUNG\w*|RE-?ENTRY|TRAIL\w*|OUT|FUORI|NOW|ORA|SUBITO|ADESSO)\b"
    r"|اغلاق|إغلاق|وقف|هدف|شراء|بيع|دخول")
_DIRECTION = re.compile(r"\b(?:BUY|SELL|LONG|SHORT|COMPRA\w*|VEND\w*|ACQUIST\w*)\b|شراء|بيع")


def worth_asking(r: dict, text: str, s: dict, has_trades: bool, waiting: bool) -> bool:
    """Il messaggio merita la seconda lettura dell'AI? I segnali completi e chiari no (si aprono subito), i messaggi
    senza niente di operativo neanche (si risparmiano le richieste gratuite)."""
    k = r.get("kind")
    if r.get("info") == KW_IGNORE:
        return False                                    # parola da ignorare scelta da te: vale sempre
    t = normalize(text)
    if len(t) > 2500:
        return False
    if k == "signal":
        # segnale che si apre subito: non aspetta l'AI. Solo quelli che aspettano comunque lo SL o hanno un problema
        no_sl = r.get("sl") is None and not r.get("sl_pips")
        waits = no_sl and s.get("no_sl_mode", "ignore") == "ignore" and not s.get("reverse")
        problems = r.get("sl_invalid") is not None or "non validi" in (r.get("info") or "") or not r.get("symbol")
        return bool(waits or problems)
    if k in MANAGE:
        return True
    if k == "tp_hit":
        return has_trades
    if k == "ignore":
        return bool(r.get("guarded")) and (has_trades or waiting or r.get("guarded") == "signal")
    # nessuna lettura: solo se c'è qualcosa di operativo (operazioni aperte del canale o un possibile segnale)
    if not _ACTION.search(t):
        return False
    if has_trades or waiting:
        return len(re.findall(r"\w+", t)) <= 120
    return bool(_DIRECTION.search(t) and re.search(r"\d", t))


# ============================================================================ il lettore AI
class AIReader:
    def __init__(self, engine):
        self.engine = engine
        self.http = _http                   # sostituibile nei test: (url, headers, body, timeout) → (codice, json)
        self.models: list[str] = []
        self._models_for = None             # (provider, chiave) per cui ho cercato i modelli
        self.model_pause: dict[str, float] = {}
        self.pause_until = 0.0
        self.pause_why = ""
        self.bad_key = None                 # (provider, chiave) rifiutata: si riprova solo con un'altra chiave
        self.fails = 0
        self._drop: dict[str, set] = {}     # parametri che un modello non accetta
        self.last_model = ""
        self.last_ok = 0.0
        self.last_ms = 0
        self.calls_today = 0
        self._day = dt.date.today()
        self.history: collections.deque = collections.deque(maxlen=40)
        self._was_down = False
        self._refused_logged = None
        self.trace: list = []               # motivi dell'ultimo tentativo, modello per modello
        self.last_error = ""
        self.speed: dict[str, float] = {}   # secondi che ci mette di solito ogni modello a rispondere
        self._slow: set = set()             # modelli a riposo solo perché lenti (nel bot si possono usare)
        self.last_test_speed = 0.0          # secondi della risposta alla prova «Collega»
        self.reader_slow = False            # alla prova «Collega» Google era troppo lento per i messaggi dei canali
        self.last_net = 0.0                 # secondi dell'ultima richiesta, solo rete e servizio

    # ------------------------------------------------------------ stato
    @staticmethod
    def _cfg(s: dict) -> tuple[str, str]:
        prov = s.get("ai_provider") if s.get("ai_provider") in PROVIDERS else "gemini"
        return prov, str(s.get("ai_key") or "").strip()

    def configured(self, s: dict) -> bool:
        return bool(s.get("ai_enabled", True) and self._cfg(s)[1])

    def available(self, s: dict) -> bool:
        """Chiave presente, AI accesa e non in pausa: se no il programma legge da solo, senza aspettare."""
        if not self.configured(s):
            return False
        if self.bad_key == self._cfg(s):
            return False
        return time.time() >= self.pause_until

    def bot_available(self, s: dict) -> bool:
        """AI nel bot di Telegram: chiave presente, interruttore acceso e chiave non rifiutata (le pause della
        lettura dei canali qui non contano: nel bot si può aspettare)."""
        prov, key = self._cfg(s)
        return bool(key and s.get("ai_bot", True) and self.bad_key != (prov, key))

    def status(self, s: dict) -> tuple[str, str]:
        """(colore: ok/warn/off, testo) per la pagina delle impostazioni."""
        prov, key = self._cfg(s)
        name = PROVIDERS[prov]
        if not key:
            return "off", "Spento: nessuna chiave — il programma legge i messaggi da solo, come sempre"
        if self.bad_key == (prov, key):
            return "warn", f"La chiave di {name} è stata rifiutata: il programma legge da solo. Controlla la chiave."
        if not s.get("ai_enabled", True):
            if s.get("ai_bot", True):
                return "ok", (f"Collegata ✓ con {name}: risponde nel bot di Telegram. Sui messaggi dei canali è "
                              "spenta: li legge il programma da solo, subito")
            return "off", "Spento da te — il programma legge i messaggi da solo"
        if time.time() < self.pause_until:
            when = dt.datetime.fromtimestamp(self.pause_until).strftime("%H:%M")
            if self.pause_until - time.time() > 20 * 3600:
                when = dt.datetime.fromtimestamp(self.pause_until).strftime("%d/%m alle %H:%M")
            return "warn", f"In pausa fino alle {when} ({self.pause_why}): intanto il programma legge da solo"
        extra = f" · {self.calls_today} letture oggi" if self.calls_today else ""
        model = f" ({self.last_model})" if self.last_model else ""
        if self.last_model in self.speed:
            model = f" ({self.last_model}, risponde in ~{self.speed[self.last_model]:.1f} s)"
        if self.last_error:
            return "warn", (f"Attivo con {name}{model}, ma l'ultima lettura non è riuscita ({self.last_error[:160]}): "
                            "per quel messaggio ha letto il programma")
        return "ok", f"Attivo con {name}{model}: lavora insieme al programma{extra}"

    def _pause(self, seconds: float, why: str):
        self.fails = 0                      # finita la pausa si riparte da capo
        until = time.time() + seconds
        if until > self.pause_until:
            self.pause_until, self.pause_why = until, why
        if not self._was_down:
            self._was_down = True
            when = dt.datetime.fromtimestamp(self.pause_until).strftime("%H:%M")
            self._log(f"Lettore AI in pausa fino alle {when} ({why}): intanto il programma legge da solo, "
                      "riprende da solo", "warn")

    def _log(self, text: str, level: str = "info"):
        try:
            self.engine.ui.on_log(text, level)
        except Exception:  # noqa: BLE001
            pass

    def _ok(self, model: str, ms: int):
        self.fails = 0
        self.last_model, self.last_ok, self.last_ms = model, time.time(), ms
        if self._was_down:
            self._was_down = False
            self.pause_until, self.pause_why = 0.0, ""
            self._log(f"Lettore AI di nuovo attivo ({model})", "ok")

    def _speed(self, model: str, secs: float):
        old = self.speed.get(model)
        self.speed[model] = secs if old is None else old * 0.6 + secs * 0.4

    def _limit(self, model: str) -> float:
        """Quanto aspettare questo modello: quanto ci mette di solito, con un margine (mai oltre MAX_WAIT)."""
        sp = self.speed.get(model)
        if sp is None:
            return TIMEOUT
        return min(MAX_WAIT, max(5.0, sp * 1.6 + 2))

    def _order(self, models: list) -> list:
        """I modelli veloci (o non ancora provati) nell'ordine migliore; quelli lenti dopo, dal più veloce."""
        def k(item):
            i, m = item
            sp = self.speed.get(m)
            slow = sp is not None and sp > FAST
            return (slow, sp if slow else 0.0, i)
        return [m for _i, m in sorted(enumerate(models), key=k)]

    def _key_refused(self, prov: str, key: str):
        self.bad_key = (prov, key)
        if self._refused_logged != (prov, key):
            self._refused_logged = (prov, key)
            self._log(f"Lettore AI: la chiave di {PROVIDERS[prov]} è stata rifiutata. Il programma legge da solo; "
                      "controlla la chiave in Impostazioni → Lettore AI.", "warn")

    def _count(self):
        today = dt.date.today()
        if today != self._day:
            self._day, self.calls_today = today, 0
        self.calls_today += 1

    # ------------------------------------------------------------ modelli
    async def _discover(self, prov: str, key: str):
        if self._models_for == (prov, key) and self.models:
            return
        found: list[str] = []
        try:
            if prov == "gemini":
                code, data = await asyncio.to_thread(self.http, f"{GEMINI}/models?pageSize=1000",
                                                     {"x-goog-api-key": key}, None, TIMEOUT)
                if code == 200:
                    found = gemini_rank(m.get("name", "") for m in data.get("models") or []
                                        if "generateContent" in (m.get("supportedGenerationMethods") or []))
            else:
                code, data = await asyncio.to_thread(self.http, f"{OPENAI}/models",
                                                     {"Authorization": f"Bearer {key}"}, None, TIMEOUT)
                if code == 200:
                    found = openai_rank(m.get("id", "") for m in data.get("data") or [])
            if code in (401, 403) or (code == 400 and _bad_key_text(data)):
                self.bad_key = (prov, key)
                raise KeyError_(_err_text(data) or f"errore {code}")
        except NetError:
            pass
        self.models = (found or (GEMINI_DEFAULT if prov == "gemini" else OPENAI_DEFAULT))[:6]
        self._models_for = (prov, key)
        self.model_pause = {}
        self._slow = set()
        self._drop = {}

    # ------------------------------------------------------------ richieste
    def _body(self, prov: str, model: str, user: str) -> dict:
        drop = self._drop.get(model, set())
        if prov == "gemini":
            gen = {"responseMimeType": "application/json", "maxOutputTokens": 2048}
            old = re.match(r"gemini-[12]\.", model)
            if old:
                gen["temperature"] = 0              # dai modelli 3 in poi Google chiede di lasciarla com'è (1)
            if "thinking" not in drop:
                if "2.5" in model:
                    gen["thinkingConfig"] = {"thinkingBudget": 0}
                elif not old:
                    # il minimo possibile; se il modello non lo accetta «low» (senza niente penserebbe a lungo)
                    gen["thinkingConfig"] = {"thinkingLevel": "low" if "minimal" in drop else "minimal"}
            return {"systemInstruction": {"parts": [{"text": SYSTEM}]},
                    "contents": [{"role": "user", "parts": [{"text": user}]}], "generationConfig": gen}
        body = {"model": model, "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}],
                "response_format": {"type": "json_object"}, "temperature": 0}
        if re.match(r"gpt-5|o\d", model):
            body.pop("temperature")
            body["reasoning_effort"] = "minimal"
        for p in drop:
            body.pop(p, None)
        return body

    async def _one(self, prov: str, key: str, model: str, user: str, timeout: float, build=None):
        """Una richiesta a un modello: ("ok", testo) / ("next", motivo) / ("retry", "") / ("stop", motivo).
        build(prov, model) → corpo della richiesta diverso da quello della lettura dei messaggi (il bot)."""
        body = build(prov, model) if build else self._body(prov, model, user)
        if prov == "gemini":
            url, headers = f"{GEMINI}/models/{model}:generateContent", {"x-goog-api-key": key}
        else:
            url, headers = f"{OPENAI}/chat/completions", {"Authorization": f"Bearer {key}"}
        def call():                 # quanto ci mette davvero la richiesta (senza le attese del programma)
            t = time.perf_counter()
            try:
                return self.http(url, headers, body, timeout)
            finally:
                self.last_net = time.perf_counter() - t
        code, data = await asyncio.to_thread(call)
        if code == 200:
            try:
                if prov == "gemini":
                    cand = (data.get("candidates") or [{}])[0]
                    parts = (cand.get("content") or {}).get("parts") or []
                    out = "".join(p.get("text", "") for p in parts if not p.get("thought"))
                else:
                    out = data["choices"][0]["message"]["content"] or ""
            except (KeyError, IndexError, TypeError, AttributeError):
                out = ""
            return ("ok", out) if out.strip() else ("next", "risposta vuota")
        msg = _err_text(data)
        low = msg.lower()
        if code == 401 or (code in (400, 403) and _bad_key_text(data)):
            self.bad_key = (prov, key)
            return "stop", "chiave non valida"
        if code == 400:
            # parametro non accettato da questo modello: lo tolgo e riprovo
            param = ((data.get("error") or {}).get("param") or "") if isinstance(data.get("error"), dict) else ""
            drop = self._drop.setdefault(model, set())
            if prov == "gemini" and "thinking" in low and "thinking" not in drop:
                level = ((body.get("generationConfig") or {}).get("thinkingConfig") or {}).get("thinkingLevel")
                drop.add("minimal" if level == "minimal" else "thinking")
                return "retry", ""
            if prov == "openai":
                for p in ("temperature", "reasoning_effort", "response_format"):
                    if (param == p or p in low) and p not in drop:
                        drop.add(p)
                        return "retry", ""
            return "next", f"richiesta non accettata ({msg[:80]})"
        if code in (403, 404):
            # modello ritirato o non dato a questa chiave (es. i 2.5 alle chiavi nuove): si usa il prossimo
            self._slow.discard(model)
            if "new users" in low or "no longer" in low or "deprecat" in low:
                self.model_pause[model] = time.time() + 7 * 86400
                return "next", "ritirato da Google per le chiavi nuove"
            self.model_pause[model] = time.time() + 6 * 3600
            return "next", f"non disponibile per questa chiave ({code})"
        if code == 429:
            if prov == "openai" and ("insufficient_quota" in low or "billing" in low or "quota" in low):
                return "stop", "credito OpenAI finito (ricaricalo sul sito di OpenAI)"
            self._slow.discard(model)
            wait = _retry_delay(data)
            full = json.dumps(data).lower()          # Google scrive «PerDay» nei dettagli, non nel messaggio
            daily = "perday" in full or "per day" in full or "daily" in full
            if prov == "gemini" and (daily or wait is None or wait > 300):
                self.model_pause[model] = _gemini_reset()
            else:
                self.model_pause[model] = time.time() + min(max(wait or 30, 10), 600)
            return "next", "richieste gratuite finite per ora"
        return "next", f"errore del servizio ({code})"

    async def ask(self, text: str, ctx: dict, s: dict, timeout: float | None = None,
                  budget: float | None = None) -> dict | None:
        """Chiede all'AI la lettura del messaggio. None = l'AI non c'è o non ha risposto (vale il lettore).
        Senza timeout ogni modello si aspetta quanto ci mette di solito (con margine) e si usa prima il più veloce.
        In self.trace restano i motivi modello per modello (per capire subito cosa non va)."""
        self.trace = []
        budget = BUDGET if budget is None else budget
        if not self.available(s):
            return None
        prov, key = self._cfg(s)
        start = time.time()
        try:
            await self._discover(prov, key)
        except KeyError_:
            self._key_refused(prov, key)
            self.trace.append(("chiave", "rifiutata"))
            return None
        user = build_prompt(text, ctx)
        tried, last = 0, ""
        models = self._order([m for m in self.models if self.model_pause.get(m, 0) <= time.time()])
        if s.get("ai_model") and s["ai_model"] in self.models:
            models = [s["ai_model"]] + [m for m in models if m != s["ai_model"]]
        for model in models:
            retries = 0
            verdict, out, used, t1 = "budget", "tempo finito", 0.0, time.time()
            lim = self._limit(model) if timeout is None else timeout
            while True:
                left = budget - (time.time() - start)
                if left < 1.5:
                    break
                used = min(lim, left)
                t1 = time.time()
                try:
                    verdict, out = await self._one(prov, key, model, user, used)
                except NetError as e:
                    verdict, out = "net", str(e)
                if verdict == "retry" and retries < 2:
                    retries += 1
                    continue
                break
            if verdict == "budget":
                if not self.trace:
                    self.trace.append((model, "tempo finito per questo messaggio"))
                break
            tried += 1
            if verdict == "ok":
                data = _parse_json(out)
                if data is None:
                    last = "risposta non leggibile"
                    self.trace.append((model, last))
                    continue
                self._count()
                self._speed(model, time.time() - t1)
                self._ok(model, int((time.time() - start) * 1000))
                self.last_error = ""
                return data
            if verdict == "stop":
                self.trace.append((model, out))
                if self.bad_key == (prov, key):
                    self._key_refused(prov, key)
                else:
                    self._pause(3600, out)
                self.last_error = out
                return None
            if verdict == "net":
                if "timed out" in out.lower() or "tempo" in out.lower() or "timeout" in out.lower():
                    if used < lim - 0.01:
                        if not self.trace:
                            self.trace.append((model, f"tempo finito per questo messaggio ({used:.0f} s)"))
                        break                           # finito il tempo per questo messaggio, non è colpa sua
                    # modello troppo lento in questo momento: lo lascio riposare e provo il prossimo
                    self.model_pause[model] = time.time() + 900
                    self._slow.add(model)
                    self.speed[model] = max(self.speed.get(model, 0.0), lim)
                    last = f"troppo lento (più di {lim:.0f} s)"
                    self.trace.append((model, last))
                    self.fails += 1
                    if self.fails >= 3:
                        self._pause(FAIL_PAUSE, "non risponde")
                        break
                    continue
                self.fails += 1
                last = f"nessuna connessione ({out[:80]})"
                self.trace.append((model, last))
                if self.fails >= 2:
                    self._pause(FAIL_PAUSE, "non risponde")
                break                                   # rete giù: inutile provare altri modelli adesso
            last = out
            self.trace.append((model, out))
        if self.models and all(self.model_pause.get(m, 0) > time.time() for m in self.models):
            self._pause(min(self.model_pause.values()) - time.time(), last or "richieste finite")
        if self.trace:
            self.last_error = "; ".join(f"{m}: {w}" for m, w in self.trace)
            log.info("lettore AI: %s", self.last_error)
        return None

    async def review(self, r: dict, text: str, s: dict, ctx: dict, broker_symbols=None) -> tuple[dict, str | None]:
        """Seconda lettura dell'AI. Ritorna (lettura finale, nota per il registro). Non si ferma mai per un errore:
        se qualcosa non va, vale la lettura del programma."""
        try:
            a = await self.ask(text, ctx, s)
        except Exception as e:  # noqa: BLE001
            log.warning("lettore AI: %s", e)
            a = None
        if a is None:
            if self.trace:                  # ci ha provato ma non ha risposto: lo si vede in Attività
                why = "; ".join(f"{m}: {w}" for m, w in self.trace)[:200]
                return r, f"non ha risposto ({why}): vale la lettura del programma"
            return r, None
        try:
            out, note = merge(r, a, text, s, broker_symbols, ctx)
        except Exception as e:  # noqa: BLE001
            log.warning("lettore AI (controllo): %s", e)
            return r, None
        if note:
            self.history.append({"t": time.time(), "channel": ctx.get("channel", ""), "text": text[:160],
                                 "note": note, "reading": describe(out)})
        return out, note

    async def test(self, provider: str, key: str, reader: bool = True, bot: bool = True) -> str:
        """Prova della chiave dalla pagina delle impostazioni: cerca i modelli, fa leggere un messaggio di esempio
        (se la lettura dei canali è accesa) e fa rispondere il bot di Telegram. Se Google è lento la chiave si
        collega lo stesso: nel bot si può aspettare; self.reader_slow dice se per i canali è troppo lento."""
        prov = provider if provider in PROVIDERS else "gemini"
        key = (key or "").strip()
        if not key:
            raise ValueError("incolla prima la chiave")
        self._models_for = None
        self.reader_slow = False
        if self.bad_key == (prov, key):
            self.bad_key = None
        diag = ""
        if self.http is _http:      # quanto ci mette il Mac a raggiungere il server (per capire le lentezze)
            try:
                host = urllib.parse.urlsplit(GEMINI if prov == "gemini" else OPENAI).hostname or ""
                diag = "\n• Collegamento dal Mac al server: " + await asyncio.to_thread(net_check, host)
            except Exception as e:  # noqa: BLE001
                diag = f"\n• Collegamento dal Mac al server: non misurato ({e})"
        try:
            await self._discover(prov, key)
        except KeyError_ as e:
            raise ValueError(f"la chiave non è valida ({e})") from e
        try:
            return await self._test(prov, key, reader, bot) + diag
        except ValueError as e:
            raise ValueError(f"{e}{diag}") from e

    async def _test(self, prov: str, key: str, reader: bool, bot: bool) -> str:
        s = {"ai_enabled": True, "ai_bot": True, "ai_provider": prov, "ai_key": key}
        lines = [f"Collegata ✓ con {PROVIDERS[prov]}."]
        why = ""
        if reader:
            r_line, why = await self._test_reader(prov, key, s)
            if self.bad_key == (prov, key):
                raise ValueError("la chiave è stata rifiutata: controlla di averla copiata tutta")
        else:
            r_line = "spenta (interruttore qui sotto): i messaggi dei canali li legge il programma da solo."
        # il bot di Telegram: qui qualche secondo di attesa non è un problema
        t0 = time.time()
        ans, bwhy = await self.chat("Prova di collegamento. Rispondi solo: OK", [("user", "prova")], s,
                                    timeout=BOT_TIMEOUT, budget=50)
        took = time.time() - t0
        if self.bad_key == (prov, key):
            raise ValueError("la chiave è stata rifiutata: controlla di averla copiata tutta")
        slow_now = any(w in f"{why} {bwhy}".lower() for w in ("lento", "tempo", "timed out", "timeout"))
        if ans is None and (r_line is None or not reader) and not slow_now:
            # non risponde nessun modello e non per lentezza (ritirati, richieste finite…): lo dico
            raise ValueError("l'AI non ha risposto. Ecco cosa è successo con ogni modello:\n"
                             + (why or f"• {bwhy}"))
        if ans:
            b_line = (f"funziona ✓ (risponde in {took:.1f} s; la richiesta a {PROVIDERS[prov]} "
                      f"{self.last_net:.1f} s).")
            if not bot:
                b_line += " Per usarla accendi «Usa l'AI nel bot di Telegram» qui sotto."
        else:
            b_line = (f"adesso Google non risponde ({bwhy}). Il bot la usa appena Google torna a rispondere; "
                      "intanto risponde da solo, come sempre.")
        if reader and r_line is None:
            self.reader_slow = True
            r_line = ("adesso Google è troppo lento (" + "; ".join(w.lstrip("• ") for w in why.split("\n"))[:160]
                      + "): lì la spengo, così le istruzioni dei canali le legge subito il programma da solo. "
                      "Puoi riprovare «Collega» più tardi.")
        return "\n".join(lines + ["• Bot di Telegram: " + b_line, "• Messaggi dei canali: " + r_line])

    async def _test_reader(self, prov: str, key: str, s: dict) -> tuple[str | None, str]:
        """Prova della lettura dei messaggi dei canali (deve essere veloce). (riga per il messaggio, motivi) oppure
        (None, motivi) se non ha risposto."""
        ctx = {"channel": "prova", "trades": [{"id": 1, "symbol": "XAUUSD", "side": "buy", "entry": 2345.0,
                                               "sl": 2338.0, "tps": [2350.0, 2355.0], "opened": "10:02",
                                               "positions": 2, "pending": 0, "text": "GOLD BUY NOW 2345 SL 2338"}],
               "recent": [], "symbols": ["XAUUSD"]}
        saved = (self.pause_until, self.pause_why, self._was_down)
        self.pause_until, self.pause_why, self.fails = 0.0, "", 0
        t0 = time.time()
        # alla prova si aspetta di più (la prima risposta può essere lenta) e si provano tutti i modelli
        a = await self.ask("Ragazzi mettete lo SL a pareggio adesso 🔒", ctx, s, timeout=25, budget=45)
        if a is None:
            why = "\n".join(f"• {m}: {w}" for m, w in self.trace) or f"• {self.pause_why or 'nessuna risposta'}"
            self.pause_until, self.pause_why, self._was_down = saved
            self.fails = 0
            return None, why
        reading, _bad = to_reading(a, "Ragazzi mettete lo SL a pareggio adesso", s, None, ctx)
        got = describe(reading) if reading else "risposta non usabile"
        first = self.last_model
        took = self.speed.get(first, time.time() - t0)
        if took > FAST:
            # il primo modello è lento: provo gli altri, nel lavoro si userà il più veloce
            user = build_prompt("Ragazzi mettete lo SL a pareggio adesso 🔒", ctx)
            for m in [m for m in self.models if m != first and self.model_pause.get(m, 0) <= time.time()][:2]:
                await self._probe(prov, key, m, user, min(25.0, took))
        use = next((m for m in self._order(self.models) if m in self.speed and
                    self.model_pause.get(m, 0) <= time.time()), first)
        sp = self.speed.get(use, took)
        self.last_test_speed = sp
        if use != first:
            self.last_model = use
        if sp > FAST:
            self.reader_slow = True
            return (f"Google adesso ci mette {sp:.0f} s: troppo lento per i messaggi dei canali (le istruzioni non "
                    "devono aspettare), quindi lì la spengo e li legge subito il programma da solo. Puoi riprovare "
                    "«Collega» più tardi."), ""
        msg = f"Funziona ✓  Modello {use}, risponde in {sp:.1f} s."
        if use != first:
            msg += f" ({first} ci metteva {took:.1f} s: si usa il più veloce.)"
        return msg + f" Messaggio di prova «Ragazzi mettete lo SL a pareggio adesso» → {got}", ""

    # ------------------------------------------------------------ il bot di Telegram
    def _chat_body(self, prov: str, model: str, system: str, turns: list) -> dict:
        drop = self._drop.get(model, set())
        if prov == "gemini":
            gen = {"maxOutputTokens": 4096}
            old = re.match(r"gemini-[12]\.", model)
            if old:
                gen["temperature"] = 0.3
            if "thinking" not in drop:
                if "2.5" in model:
                    gen["thinkingConfig"] = {"thinkingBudget": 512}
                elif not old:
                    gen["thinkingConfig"] = {"thinkingLevel": "low"}     # un po' di ragionamento: conti giusti
            contents = [{"role": "model" if r == "assistant" else "user", "parts": [{"text": t}]} for r, t in turns]
            return {"systemInstruction": {"parts": [{"text": system}]}, "contents": contents, "generationConfig": gen}
        body = {"model": model, "messages": [{"role": "system", "content": system}] +
                [{"role": "assistant" if r == "assistant" else "user", "content": t} for r, t in turns],
                "temperature": 0.3}
        if re.match(r"gpt-5|o\d", model):
            body.pop("temperature")
            body["reasoning_effort"] = "low"
        for p in drop:
            body.pop(p, None)
        return body

    async def chat(self, system: str, turns: list, s: dict, timeout: float = BOT_TIMEOUT,
                   budget: float = BOT_BUDGET) -> tuple[str | None, str]:
        """Risposta libera per il bot di Telegram: (testo, "") oppure (None, motivo). turns = [(ruolo, testo)],
        l'ultimo è la domanda. Non tocca la lettura dei messaggi dei canali (pause, velocità, conteggi)."""
        if not self.bot_available(s):
            return None, "AI non attiva"
        prov, key = self._cfg(s)
        start = time.time()
        try:
            await self._discover(prov, key)
        except KeyError_:
            self._key_refused(prov, key)
            return None, "la chiave è stata rifiutata"
        now = time.time()
        models = self._order([m for m in self.models if self.model_pause.get(m, 0) <= now or m in self._slow])
        if s.get("ai_model") and s["ai_model"] in models:
            models = [s["ai_model"]] + [m for m in models if m != s["ai_model"]]
        why = []

        def build(p, m):
            return self._chat_body(p, m, system, turns)
        for model in models:
            retries = 0
            verdict, out = "budget", ""
            while True:
                left = budget - (time.time() - start)
                if left < 3:
                    break
                try:
                    verdict, out = await self._one(prov, key, model, "", min(timeout, left), build=build)
                except NetError as e:
                    verdict, out = "net", str(e)
                if verdict == "retry" and retries < 2:
                    retries += 1
                    continue
                break
            if verdict == "budget":
                why.append("tempo finito")
                break
            if verdict == "ok":
                return out.strip(), ""
            if verdict == "stop":
                if self.bad_key == (prov, key):
                    self._key_refused(prov, key)
                return None, out
            if verdict == "net":
                low = out.lower()
                if "timed out" in low or "timeout" in low or "tempo" in low:
                    why.append(f"{model}: troppo lento")
                    continue
                return None, f"nessuna connessione ({out[:80]})"
            why.append(f"{model}: {out}")
        return None, "; ".join(why) or "nessun modello disponibile adesso (richieste gratuite finite?)"

    async def _probe(self, prov: str, key: str, model: str, user: str, timeout: float):
        """Misura quanto ci mette un modello (alla prova della chiave). Niente se non risponde bene."""
        for _ in range(3):
            t1 = time.time()
            try:
                verdict, out = await self._one(prov, key, model, user, timeout)
            except NetError:
                return
            if verdict == "retry":
                continue
            if verdict == "ok" and _parse_json(out) is not None:
                self._speed(model, time.time() - t1)
            return


class KeyError_(Exception):
    """Chiave rifiutata dal servizio."""


def _err_text(data) -> str:
    if not isinstance(data, dict):
        return ""
    e = data.get("error")
    if isinstance(e, dict):
        return str(e.get("message") or e.get("status") or e.get("code") or "")
    return str(e or "")


def _bad_key_text(data) -> bool:
    txt = json.dumps(data).lower() if isinstance(data, (dict, list)) else str(data).lower()
    return "api_key_invalid" in txt or "api key not valid" in txt or "invalid_api_key" in txt or \
        "incorrect api key" in txt or "api key expired" in txt


def _retry_delay(data) -> float | None:
    """Gemini dice quanto aspettare («retryDelay": "37s»)."""
    try:
        for d in (data.get("error") or {}).get("details") or []:
            v = d.get("retryDelay")
            if v:
                return float(str(v).rstrip("s"))
    except (AttributeError, TypeError, ValueError):
        pass
    return None


def _parse_json(text: str):
    t = (text or "").strip()
    if t.startswith("```"):
        t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    try:
        v = json.loads(t)
    except ValueError:
        m = re.search(r"\{.*\}", t, re.S)
        if not m:
            return None
        try:
            v = json.loads(m.group(0))
        except ValueError:
            return None
    return v if isinstance(v, dict) else None


def _fmt(v) -> str:
    return "—" if v is None else f"{v:g}" if isinstance(v, (int, float)) else str(v)


def build_prompt(text: str, ctx: dict) -> str:
    """Il messaggio con quello che serve per capirlo: operazioni aperte del canale, segnale in attesa, messaggio a
    cui risponde e ultimi messaggi del canale."""
    lines = []
    trades = ctx.get("trades") or []
    lines.append("OPEN TRADES of this channel (newest first):")
    if trades:
        for t in trades:
            tps = "/".join(_fmt(x) for x in t.get("tps") or []) or "—"
            lines.append(f"- id {t['id']}: {t.get('symbol') or '?'} {str(t.get('side') or '?').upper()}, entry "
                         f"{_fmt(t.get('entry'))}, SL {_fmt(t.get('sl'))}, TP {tps}, opened {t.get('opened') or '?'}, "
                         f"{t.get('positions', 0)} open positions, {t.get('pending', 0)} pending orders; from the "
                         f"message: \"{_clip(t.get('text'), 160)}\"")
    else:
        lines.append("(none)")
    w = ctx.get("waiting")
    if w:
        lines.append(f"SIGNAL WAITING FOR ITS SL/TP (sent {w.get('ago', '?')} s ago): \"{_clip(w.get('text'), 200)}\"")
    if ctx.get("reply"):
        lines.append(f"THE NEW MESSAGE REPLIES TO: \"{_clip(ctx['reply'], 300)}\"")
    rec = ctx.get("recent") or []
    if rec:
        lines.append("RECENT MESSAGES of this channel (oldest first):")
        for when, txt in rec:
            lines.append(f"[{when}] \"{_clip(txt, 250)}\"")
    lines.append("")
    lines.append("NEW MESSAGE:")
    lines.append('"""')
    lines.append((text or "")[:2500])
    lines.append('"""')
    return "\n".join(lines)


def _clip(v, n: int) -> str:
    v = re.sub(r"\s+", " ", str(v or "")).strip().replace('"', "'")
    return v if len(v) <= n else v[:n - 1] + "…"
