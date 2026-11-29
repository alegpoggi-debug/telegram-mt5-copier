"""Il «cervello» dell'assistente: capisce cosa gli scrivi in italiano normale.

Niente servizi esterni: frasi, sinonimi, modi di dire e piccoli errori di battitura vengono riconosciuti qui.
- norm():        minuscole, senza accenti né emoji
- fix_typos():   corregge le parole scritte male («resocnto» → «resoconto»)
- understand():  che cosa vuoi (resoconto, foto, chiudere, prezzo, saluto…)
- period():      di che periodo parli (oggi, ieri, settimana scorsa, da lunedì, ultimi 3 giorni…)
- match_symbols / symbol_names: di quale strumento parli («oro», «bitcoin», «eurusd»…)
"""
from __future__ import annotations

import difflib
import re
import unicodedata

# ============================================================================ parole
VOCAB = set("""
resoconto riepilogo report bilancio rendiconto sommario resoconti riepiloghi
oggi ieri domani stamattina stamani stasera stanotte settimana settimane settimanale mese mesi mensile anno
annuale giorni giorno lunedi martedi mercoledi giovedi venerdi sabato domenica scorsa scorso questa questo
aperte aperta aperti aperto posizioni posizione operazioni operazione ordini ordine pendenti trade trades attive
grafico grafici foto immagine immagini screenshot candele mostra mostrami fammi vedere mandami manda dammi dimmi
fotografia vedi guarda
conto saldo equity margine capitale soldi patrimonio portafoglio
chiudi chiudere chiudile chiudila chiudilo chiudetele chiuse chiusa chiuso chiusi chiusura chiusure
pareggio breakeven pausa fermati ferma sospendi riprendi riparti riattiva ricomincia continua blocca sblocca
stato funziona funzionando funzionante acceso spento collegato collegata attivo attiva online problemi
storico storia ultime ultima ultimo ultimi precedente successiva prossima altra altro
guadagnato guadagno guadagni guadagnando guadagnare perso perdita perdite perdendo perdere profitto profitti
risultato risultati rendimento rende reso
canale canali migliore migliori peggiore peggiori classifica meglio peggio
prezzo prezzi quotazione quotazioni costa vale valore spread mercato mercati borsa aperto chiuso apre chiude
segnale segnali messaggio messaggi mandato scritto arrivato arrivati
lotto lotti rischio impostazioni impostazione modalita prova reale massimo minimo distanza
ciao salve buongiorno buonasera buonanotte pomeriggio grazie aiuto comandi funzioni
quanto quanti quante quale quali come cosa perche quando dove chi motivo mai
percentuale vinte vinto vinti vincite vincenti perse persi perdenti
drawdown calo media totale sempre inizio dall
oro gold argento silver bitcoin euro dollaro sterlina petrolio nasdaq
barzelletta battuta barzellette robot intelligente intelligenza umano consiglio consigli conviene comprare
vendere previsione previsioni versione orario adesso ancora tutto tutte tutti metà meta parte
""".split())

COMMON = set("""
sono sei stai stato stata fatto fatta fare puoi vuoi voglio vorrei potresti sapere dire andata andato andate
andando vanno sta stanno ancora allora invece anche quindi pero bene male tanto poco molto troppo niente nulla
grazie perfetto ottimo capito bravo grande forte stupido scemo inutile idiota cretino schifo ridere
copiato copiare copiati preso presa entrato entrata ignorato ignorati saltato
corso corsa prendi take profit stop loss massima massimi perdono perde rendono guadagnano devo dovrei start menu
annulla conferma procedi lascia stare perdere dormire domani notte loro solo dopo prima poi qui
quella quello quelle quelli configurazione quando
aggiornato aggiornata creato proteggi
scusa scusami senti ascolta allora dimmi dici favore piacere perfavore please raga ragazzi bro zio
ehi hey beh ehm uhm mmm sapresti puoi dirmi vorrei sapere potresti quando puoi
""".split())

NUMBERS = {"un": 1, "uno": 1, "una": 1, "due": 2, "tre": 3, "quattro": 4, "cinque": 5, "sei": 6, "sette": 7,
           "otto": 8, "nove": 9, "dieci": 10, "quindici": 15, "venti": 20, "trenta": 30}
WEEKDAYS = ["lunedi", "martedi", "mercoledi", "giovedi", "venerdi", "sabato", "domenica"]

# strumenti: parole che li indicano → simbolo «standard» (il broker può aggiungere un suffisso)
INSTRUMENTS = {
    "XAUUSD": ["oro", "gold", "xau", "xauusd"],
    "XAGUSD": ["argento", "silver", "xag", "xagusd"],
    "BTCUSD": ["bitcoin", "btc", "btcusd"],
    "ETHUSD": ["ethereum", "eth", "ethusd"],
    "EURUSD": ["eurusd", "euro dollaro", "eur usd"],
    "GBPUSD": ["gbpusd", "sterlina", "cable", "pound"],
    "USDJPY": ["usdjpy", "yen"],
    "US30": ["dow", "dow jones", "us30"],
    "NAS100": ["nasdaq", "nas100", "us100", "ustec"],
    "US500": ["sp500", "s&p", "spx", "us500"],
    "GER40": ["dax", "ger40", "de40"],
    "USOIL": ["petrolio", "oil", "wti", "usoil"],
}
NICE = {"XAUUSD": "🥇 Oro", "XAGUSD": "🥈 Argento", "BTCUSD": "₿ Bitcoin", "ETHUSD": "Ethereum", "EURUSD": "💶 EUR/USD",
        "GBPUSD": "💷 GBP/USD", "USDJPY": "💴 USD/JPY", "US30": "Dow Jones", "NAS100": "Nasdaq", "US500": "S&P 500",
        "GER40": "DAX", "USOIL": "🛢 Petrolio"}


def norm(text: str) -> str:
    t = unicodedata.normalize("NFKD", (text or "").lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = t.replace("'", " ").replace("’", " ").replace("`", " ")
    t = re.sub(r"[^\w%#.&]+", " ", t)
    t = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", t)          # punti, ma non quelli dei numeri (2350.5)
    t = re.sub(r"(\w)\1{2,}", r"\1\1", t)             # «grazieeee» → «graziee»
    return re.sub(r"\s+", " ", t).strip()


def _typo_distance(a: str, b: str, limit: int) -> int:
    """Quanti errori di battitura separano due parole (lettera sbagliata, mancante, in più o scambiata)."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev2, prev = None, list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        cur = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            cost = a[i - 1] != b[j - 1]
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                cur[j] = min(cur[j], prev2[j - 2] + 1)
        if min(cur) > limit:
            return limit + 1
        prev2, prev = prev, cur
    return prev[-1]


def _closest(w: str, words, best=None) -> tuple:
    """La parola più vicina (meno errori; a parità, la più simile). best = (parola, errori, somiglianza)."""
    limit = 1 if len(w) <= 5 else 2
    best = best or (None, limit + 1, 0.0)
    for c in words:
        if c[0] != w[0] and not (c[0] == w[1:2] or c[1:2] == w[0]):     # di solito la prima lettera è giusta
            continue
        d = _typo_distance(w, c, limit)
        if d > limit or d > best[1]:
            continue
        r = difflib.SequenceMatcher(None, w, c).ratio()
        if d < best[1] or r > best[2]:
            best = (c, d, r)
    return best


def fix_typos(t: str) -> str:
    """Corregge le parole scritte un po' male: prima verso le parole che il programma conosce, poi verso
    quelle comuni (così «apere» diventa «aperte» e non «sapere»)."""
    out = []
    for w in t.split():
        if len(w) >= 4 and not w.isdigit() and w not in VOCAB and w not in COMMON:
            dom = _closest(w, _TARGETS)
            com = _closest(w, _COMMON_TARGETS)
            pick = com if com[0] and com[1] < dom[1] else dom     # a parità vincono le parole del programma
            w = pick[0] or w
        out.append(w)
    return " ".join(out)


FILLER_START = r"^(scusa|scusami|senti|ascolta|allora|dimmi|mi dici|mi sai dire|sapresti dirmi|puoi dirmi|vorrei sapere|" \
               r"per favore|per piacere|perfavore|ehi bot|hey bot|ciao bot|bot|raga|ragazzi|bro|zio|oh|ok|ah|beh|" \
               r"senti un po|ma|e allora|dai|ehm|uhm|mmm|ok allora|ok e)\b ?"
FILLER_END = r" ?\b(per favore|per piacere|perfavore|please|pls|grazie|grazie mille|dai|bro|zio|raga|bot|allora|" \
             r"adesso grazie|se puoi|quando puoi)$"


def strip_fillers(t: str) -> str:
    """Toglie le parole di contorno («scusa», «per favore», «grazie»…) se resta qualcos'altro."""
    for _ in range(4):
        new = re.sub(FILLER_END, "", re.sub(FILLER_START, "", t)).strip()
        if not new or new == t:
            break
        t = new
    return t


def clean(text: str) -> str:
    return strip_fillers(fix_typos(strip_fillers(norm(text))))


def _has(t: str, pattern: str) -> bool:
    return re.search(pattern, t) is not None


# ============================================================================ intenzioni
# (nome, schema che la riconosce, schema che la esclude). Conta l'ordine: vince la prima che corrisponde.
_Q_HOW = r"\b(come (si|faccio|posso|devo)|cosa devo fare per|in che modo|spiegami come)\b"
RULES = [
    ("greet_short", r"^(ciao|salve|buongiorno|buonasera|buon pomeriggio|hey|ehi|ei|hola|yo|eccomi|bot)( \w+)?"
                    r"( come (va|stai))?$", None),
    ("howto", _Q_HOW, None),
    ("advice", r"\b(devo|dovrei|conviene|mi consigli\w*|consiglio|cosa compro|compro o vendo|previsione|previsioni|"
               r"prevedi|salira|scendera|andra su|andra giu|sale o scende|cosa faresti|investire|investo)\b", None),
    ("why", r"\b(perche|come mai|motivo|per quale ragione)\b", None),
    ("close", r"\b(chiudi|chiudere|chiudile|chiudila|chiudilo|chiudimele|chiudetele|chiudimi|close|esci|"
              r"liquida|incassa|prendi (il )?profitto)\b", r"\b(quando|quante|quanti|ha chiuso|hai chiuso)\b"),
    ("breakeven", r"\b(metti|porta|portale|portala|sposta|fai|mettile|mettila|mettilo)\b.*\b(pareggio|break ?even|be)\b"
                  r"|^(a |in )?(pareggio|break ?even)\b|\bproteggi\w*\b|\brisk ?free\b", None),
    ("pause", r"\b(pausa|fermati|ferma|ferma tutto|sospendi|stoppa|blocca|non copiare|smetti)\b|\bstop\b(?! ?loss)",
     r"\b(quanto|perche|e in pausa|sei in pausa)\b"),
    ("resume", r"\b(riprendi|riparti|riattiva|ricomincia|sblocca|riavvia la copia|torna a copiare|ricomincia a copiare)\b",
     None),
    ("joke", r"\b(barzellett\w*|battut\w*|fammi ridere|scherzo|fai ridere|qualcosa di divertente)\b", None),
    ("identity", r"\b(chi sei|come ti chiami|sei un robot|sei un bot|sei (una |un )?(ai|ia|intelligenza|umano|persona|"
                 r"vero)|chi ti ha (fatto|creato|programmato)|cosa sei|tuo nome)\b", None),
    ("howareyou", r"^(e )?(come stai|tutto bene|come va|come te la passi|stai bene|come butta)( tu| te)?$", None),
    ("market", r"\b(mercato|mercati|borsa|weekend|fine settimana)\b.*\b(aperto|aperti|chiuso|chiusi|apre|aprono|chiude|"
               r"chiudono)\b|\b(quando|a che ora) (apre|aprono|riapre|chiude|chiudono)\b|\bmercato (e )?aperto\b", None),
    ("spread", r"\bspread\b", None),
    ("price", r"\b(prezzo|prezzi|quotazion\w*|quota|quanto (vale|sta|costa)|a quanto (sta|e|si trova)|valore attuale|"
              r"livello attuale|dov e il prezzo|dove sta)\b", r"\b(aperta a|entrata|stop loss|take profit|sl|tp)\b"),
    ("time", r"\b(che ore sono|che ora e|che ora sono|che giorno e|che data e|data di oggi|orario attuale)\b", None),
    ("version", r"\b(versione|aggiornat\w*|ultima versione|aggiornamento|aggiornamenti)\b", None),
    ("last_signal", r"\b(ultim\w* (segnal\w*|messagg\w*)|segnali di oggi|nuovi segnali|cosa ha (mandato|scritto|"
                    r"detto)|e arrivato qualcosa|arrivato (un |qualche )?segnale|ci sono segnali)\b", None),
    ("channels_rank", r"\b(canal\w*)\b.*\b(miglior\w*|peggior\w*|rend\w*|guadagn\w*|classifica|meglio|peggio|"
                      r"funziona|perde|perdono)\b|\b(miglior\w*|peggior\w*|quale) canal\w*\b|\bclassifica\b", None),
    ("channels", r"\b(quali|che|quanti|lista|elenco|segui|copi|ascolti|osservi)\b.*\bcanal\w*\b|^canal\w*$", None),
    ("settings", r"\b(lott\w*|rischio|rischi|impostazion\w*|modalita prova|in prova|conto reale|quante operazioni "
                 r"(posso|al massimo)|massimo di|distanza minima|come sei impostato|configurazion\w*)\b", None),
    ("drawdown", r"\b(drawdown|draw down|calo massimo|perdita massima|serie (peggiore|negativa|di perdite)|"
                 r"periodo peggiore|quanto ho perso al massimo)\b", None),
    ("floating", r"\b(sto|stiamo|stanno|sono) (guadagn\w*|perd\w*|andando|in positivo|in negativo)\b|\b(in questo momento|al momento|adesso|"
                 r"ora|attualmente|in corso)\b.*\b(guadagn\w*|perd\w*|profitt\w*|in positivo|in negativo|verde|rosso)\b"
                 r"|\b(profitto|guadagno) (in corso|flottante|attuale)\b|\bflottante\b", None),
    ("chart", r"\b(foto|fotografia|grafico|grafici|immagine|immagini|screenshot|screen|chart|candele)\b"
              r"|\b(ultim[ao]|quell[ao]|precedente|prossima|successiva) (operazione|trade|posizione)\b"
              r"|^(la |l )?(precedente|successiva|prossima|un altra|altra)$"
              r"|\b(vedere|mostra\w*|vedi|guarda)\b.*#?\b\d{4,}\b", None),
    ("account", r"\b(saldo|conto|equity|margine|capitale|soldi|patrimonio|portafoglio|quanto ho)\b",
     r"\b(quanto ho (guadagnato|perso|fatto|vinto))\b"),
    ("history", r"\b(storico|storia|ultime operazioni|ultimi trade|chiuse|chiusi|chiusa|chiuso|operazioni passate)\b",
     r"\b(oggi|ieri|settiman\w*|mese|anno|giorni|lunedi|martedi|mercoledi|giovedi|venerdi|sabato|domenica|"
     r"stamattina|totale|quante|quanti)\b"),
    ("positions", r"\b(aperte|aperta|aperti|aperto|in corso|posizioni|posizione|pendenti|ordini|attive|stop loss|"
                  r"take profit|sl|tp|quanto manca)\b", r"\b(quant[ei]|quanti)\b.*\b(ho|hai|ha|abbiamo) apert\w*"),
    ("report", r"\b(resocont\w*|riepilog\w*|report|bilancio|rendiconto|sommario|risultat\w*|guadagn\w*|profitt\w*|"
               r"pers[oaie]|perdit\w*|vint[oaie]|vincit\w*|percentual\w*|win ?rate|andando|andata|andato|andate|"
               r"quanto|quante|quanti|statistic\w*|oggi|ieri|settiman\w*|mese|anno|giorni|ho fatto|abbiamo fatto|"
               r"totale|in tutto|migliore operazione|peggiore operazione|operazione migliore|operazione peggiore|"
               r"rendimento|com e andata|come e andata|come sta andando|come va)\b", None),
    ("status", r"\b(stato|funzion\w*|acces[oa]|spent[oa]|attivo|attiva|collegat\w*|online|ci sei|tutto ok|tutto bene|"
               r"problem\w*|errori|sei sveglio|sei li|stai lavorando)\b", None),
    ("goodnight", r"\b(buonanotte|notte|a domani|ci sentiamo|a dopo|ciao ciao|arrivederci|vado a dormire)\b", None),
    ("greet", r"\b(ciao|salve|buongiorno|buonasera|buon pomeriggio|hey|ehi|ei|hola|yo|start|menu|eccomi)\b", None),
    ("help", r"\b(aiuto|help|comandi|sai fare|cosa puoi fare|cosa fai|funzioni|istruzioni|cosa posso chiederti|"
             r"cosa ti posso chiedere)\b", None),
    ("thanks", r"\b(grazie|graziee|grz|thx|thanks|gentilissimo|gentile)\b", None),
    ("praise", r"\b(bravo|bravissimo|grande|sei forte|sei un mito|ottimo lavoro|ti amo|ti voglio bene|sei il migliore|"
               r"fantastico|geniale|spettacolo)\b", None),
    ("insult", r"\b(stupid\w*|scem\w*|inutile|idiota|cretin\w*|fai schifo|non capisci|non servi|deficiente|incapace)\b",
     None),
    ("ack", r"^((ok|okay|okk|va bene|perfetto|capito|d accordo|benissimo|ottimo|top|certo|bene|ah|chiaro|"
            r"ricevuto|bene bene|ok ok|daccordo|intesi|chiarissimo)( |$))+$", None),
    ("yes", r"^(si|sii|si si|esatto|confermo|conferma|vai|procedi|fallo|certo che si)$", None),
    ("no", r"^(no|nope|annulla|lascia stare|lascia perdere|niente|non farlo|no grazie|meglio di no)$", None),
]
for _n, _p, _x in RULES:        # le parole intere usate nelle regole sono «giuste»: non vanno corrette
    _src = re.sub(r"\\w\*?|\\d\{[^}]*\}", "§", re.sub(r"\\[bsS]", " ", _p + " " + (_x or "")))
    VOCAB.update(re.findall(r"(?<![a-z])[a-z]{4,}(?![a-z\[(?§])", _src))
_TARGETS = sorted(VOCAB - COMMON)
_COMMON_TARGETS = sorted(COMMON)
_COMPILED = [(n, re.compile(p), re.compile(x) if x else None) for n, p, x in RULES]
ACTIONS = {"close", "breakeven", "pause", "resume", "why", "advice", "howto"}
FOLLOW_UP = {"report", "positions", "chart", "history", "drawdown", "channels_rank", "price", "spread", "account"}


def route(text: str) -> str:
    """Come understand(), con i ripieghi: un periodo da solo è un resoconto, uno strumento da solo è il prezzo."""
    what = understand(text)
    if what == "unknown" and mentions_period(text):
        return "report"
    if what == "unknown" and symbol_names(text):
        return "price"
    return what


def understand(text: str) -> str:
    """Che cosa vuole l'utente: il nome dell'azione."""
    raw = (text or "").strip()
    t = clean(raw)
    if not t:
        return "ack" if raw else "help"
    if t.startswith("start") or raw.startswith("/start"):
        return "greet"
    for name, pat, excl in _COMPILED:
        if pat.search(t) and not (excl and excl.search(t)):
            return "greet" if name == "greet_short" else name
    return "unknown"


def is_follow_up(text: str) -> bool:
    """«e ieri?», «invece l'oro?», «e la settimana scorsa?»: continua il discorso di prima."""
    t = clean(text)
    return bool(re.match(r"^(e|ed|invece|mentre|anche|pure|e invece|e per|e con|e su|e nel|e nella|e del|e della|"
                         r"e quello|e quella)\b", t)) and len(t.split()) <= 8


def mentions_period(text: str) -> bool:
    t = clean(text)
    return _has(t, r"\b(oggi|ieri|settiman\w*|mese|anno|giorn\w*|lunedi|martedi|mercoledi|giovedi|venerdi|sabato|"
                   r"domenica|stamattina|stamani|totale|sempre|inizio|scors[oa])\b")


# ============================================================================ periodi
def _number(t: str) -> int | None:
    m = re.search(r"\b(\d{1,3})\b", t)
    if m:
        return int(m.group(1))
    for w, n in NUMBERS.items():
        if re.search(rf"\b{w}\b", t):
            return n
    return None


def period(text: str, default="today") -> tuple[str, str, int]:
    """(etichetta, tipo, numero). Tipi: today, day_ago (n giorni fa), last_days (ultimi n giorni),
    since_monday, since_month, prev_week, prev_month, weekday (n = 0 lunedì … 6 domenica)."""
    t = clean(text)
    m = re.search(r"\bultim[ie] (\w+) (giorni|giorno|settimane|mesi)\b", t)
    if m:
        n = _number(m.group(1)) or 1
        unit = {"giorni": 1, "giorno": 1, "settimane": 7, "mesi": 30}[m.group(2)]
        return f"degli ultimi {n} {m.group(2)}", "last_days", n * unit
    if _has(t, r"\b(24 ore|ventiquattro ore|ultima giornata)\b"):
        return "delle ultime 24 ore", "last_days", 1
    if _has(t, r"\b(l altro ieri|altro ieri|altroieri)\b"):
        return "di l'altro ieri", "day_ago", 2
    if _has(t, r"\bieri\b"):
        return "di ieri", "day_ago", 1
    if _has(t, r"\b(settimana scorsa|scorsa settimana)\b"):
        return "della settimana scorsa", "prev_week", 0
    if _has(t, r"\b(mese scorso|scorso mese)\b"):
        return "del mese scorso", "prev_month", 0
    if _has(t, r"\b(questa settimana|da lunedi|settimana in corso|di questa settimana)\b"):
        return "di questa settimana (da lunedì)", "since_monday", 0
    if _has(t, r"\b(questo mese|da inizio mese|dall inizio del mese|mese in corso)\b"):
        return "di questo mese", "since_month", 0
    if _has(t, r"\b(sempre|in totale|da quando|dall inizio|totale|tutto il periodo|anno|annuale|365)\b"):
        return "dell'ultimo anno", "last_days", 365
    if _has(t, r"\bsettiman\w*\b"):
        return "della settimana (ultimi 7 giorni)", "last_days", 7
    if _has(t, r"\b(mese|mensile|30 giorni)\b"):
        return "del mese (ultimi 30 giorni)", "last_days", 30
    for i, d in enumerate(WEEKDAYS):
        if re.search(rf"\b{d}\b", t):
            return f"di {d[:-1] + 'ì' if d.endswith('di') else d}", "weekday", i
    if default == "month":
        return "degli ultimi 30 giorni", "last_days", 30
    return "di oggi", "today", 0


def bounds(kind: str, n: int, now: int) -> tuple[int, int]:
    """Inizio e fine (orario del broker, fine esclusa) del periodo."""
    day = 86400
    midnight = now // day * day
    end_today = midnight + day
    if kind == "today":
        return midnight, end_today
    if kind == "day_ago":
        return midnight - n * day, midnight - (n - 1) * day
    if kind == "last_days":
        return midnight - (max(1, n) - 1) * day, end_today
    wd = (midnight // day + 3) % 7                       # 1/1/1970 era giovedì → 0 = lunedì
    if kind == "since_monday":
        return midnight - wd * day, end_today
    if kind == "prev_week":
        mon = midnight - wd * day
        return mon - 7 * day, mon
    import datetime as dt
    d = dt.datetime.fromtimestamp(midnight, dt.timezone.utc)
    first = int(d.replace(day=1).timestamp())
    if kind == "since_month":
        return first, end_today
    if kind == "prev_month":
        pm = (d.replace(day=1) - dt.timedelta(days=1)).replace(day=1)
        return int(pm.timestamp()), first
    if kind == "weekday":
        back = (wd - n) % 7
        return midnight - back * day, midnight - back * day + day
    return midnight, end_today


# ============================================================================ strumenti
def _base(sym: str) -> str:
    return re.sub(r"[^a-z0-9]", "", sym.lower().split(".")[0])


def symbol_names(text: str) -> list[str]:
    """Strumenti nominati, come simbolo standard (es. «oro» → XAUUSD)."""
    t = " " + clean(text) + " "
    out = []
    for std, names in INSTRUMENTS.items():
        if any(f" {n} " in t for n in names):
            out.append(std)
    for w in t.split():                                   # simboli scritti per esteso: «gbpjpy», «audusd»…
        if re.fullmatch(r"[a-z]{6}", w) and w not in VOCAB and w.upper() not in out and \
                w[:3] in {"eur", "usd", "gbp", "jpy", "aud", "nzd", "cad", "chf", "xau", "xag"}:
            out.append(w.upper())
    return out


def match_symbols(text: str, symbols) -> set:
    """Quali dei simboli dati (es. quelli delle operazioni) sono nominati nel messaggio."""
    std = symbol_names(text)
    words = set(clean(text).split())
    out = set()
    for s in symbols:
        b = _base(s)
        if any(b.startswith(_base(x)) for x in std) or b in words or (len(b) >= 6 and b[:6] in words):
            out.add(s)
        elif (b.startswith("gold") and "XAUUSD" in std) or (b.startswith("silver") and "XAGUSD" in std):
            out.add(s)
    return out


def tickets_in(text: str) -> list[int]:
    return [int(x) for x in re.findall(r"#?\b(\d{4,})\b", norm(text)) if not re.fullmatch(r"20\d\d", x)]


def half_requested(text: str) -> float | None:
    t = clean(text)
    m = re.search(r"\b(\d{1,2})\s?(%|per ?cento\b)", t)
    if m and 0 < int(m.group(1)) < 100:
        return float(m.group(1))
    if _has(t, r"\b(meta|mezza|parziale|parte|un po)\b"):
        return 50.0
    return None
