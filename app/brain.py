"""Il «cervello» dell'assistente: capisce cosa gli scrivi in italiano normale.

Niente servizi esterni e niente costi: tutto gira sul Mac.
- norm():          minuscole, senza accenti né emoji
- fix_typos():     corregge le parole scritte male («resocnto» → «resoconto»)
- understand():    che cosa vuoi, con le regole (resoconto, foto, chiudere, prezzo, saluto…)
- Semantic:        il «senso della frase»: confronta le frasi mai viste con centinaia di esempi (e con quelle che
                   ti ha insegnato tu) per capire cosa vuoi dire anche con parole diverse
- analyze():       regole + canali/periodi/strumenti nominati + senso della frase, con il grado di sicurezza
- split_multi():   più domande nello stesso messaggio («com'è andata oggi e cosa ho aperto?»)
- period()/bounds(): di che periodo parli (oggi, ieri, settimana scorsa, novembre, 15/11, dal 1 al 10…)
- symbol_names / match_symbols / find_channels: di quale strumento o canale parli
"""
from __future__ import annotations

import datetime as dt
import difflib
import math
import re
import unicodedata
from collections import Counter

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
gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre
media medie medio durata record proiezione stima striscia consecutive filotto confronta confronto paragona
rispetto differenza significa spiegami definizione serve aggiornami novita successo riassunto situazione
fascia orari giornata migliore peggiore sempre ultime ore quest
metatrader schermo schermata schermate diretta live screen screenshot realtime intestato intestatario chiama
rischiando rischierei perderei perdo
""".split())

COMMON = set("""
sono sei stai stato stata fatto fatta fare puoi vuoi voglio vorrei potresti sapere dire andata andato andate
andando vanno sta stanno ancora allora invece anche quindi pero bene male tanto poco molto troppo niente nulla
grazie perfetto ottimo capito bravo grande forte stupido scemo inutile idiota cretino schifo ridere
copiato copiare copiati preso presa entrato entrata ignorato ignorati saltato
corso corsa prendi take profit stop loss massima massimi perdono perde rendono guadagnano devo dovrei start menu
annulla conferma procedi lascia stare perdere dormire domani notte loro solo dopo prima poi qui
quella quello quelle quelli configurazione quando
gira girando girano gli conti configurazione rischiando graficamente proteggi
aggiornato aggiornata creato daccordo dati dato
simulazione simulazioni simulato simulata ottimizzatore ottimizzazione consigliate consigliata consigliato
consigliati proposte proposta notifiche notifica combinazione combinazioni osservati osservato
configurato configurata configurati impostato impostata impostati collegato collegata
ripeti ripetere broker leva server chatgpt intelligente mandarmi inviarmi scrivermi mandarlo
aggiorna aggiungi collega cambia attiva disattiva imposta usa togli rimuovi installa configura apri scegli accendi spegni trova avvia lancia rifai ricalcola
aggiornato aggiornata creato proteggi
scusa scusami senti ascolta allora dimmi dici favore piacere perfavore please raga ragazzi bro zio
ehi hey beh ehm uhm mmm sapresti puoi dirmi vorrei sapere potresti quando puoi
letto tetto molto tutto detto scritto dentro sotto sopra forse meglio peggio sempre qualcosa nessuno niente ogni
altro altri altre subito presto tardi sera mattina mattino pomeriggio casa lavoro tempo volta volte modo punto mano
vita cosa cose fare farai faccio fanno fatte dice dico detto vado vai andare andiamo vieni venire torna tornare
sento senti visto vista vedo vede guardo stesso stessa stessi proprio davvero veramente sicuro sicura certo certa
bello bella brutto brutta buono buona cattivo grande piccolo piccola nuovo nuova vecchio vecchia lungo lunga corto
alto alta basso bassa primo prima ultimo seconda secondo terzo terza oppure comunque mentre dove come quale quali
nostro nostra vostro vostra loro suoi sue mio mia miei mie tuo tua tuoi tue suo sua questo questa questi queste
quello quella quelli quelle qualche ciascuno tanto tanti tante poco pochi poche troppo troppi troppe abbastanza
lettera parola parole numero numeri soldi euro dollari volere potere dovere sapere avere essere stare dare
dormire mangiare bere uscire entrare parlare chiedere rispondere aspettare aspetta aspetto capire capisco
lasciare lascia prendere metto mette mettere tenere tieni tiene porta portare usare usa uso cercare trova
trovare pensare penso credo credere sembra piace piacere serve servire basta bastano stasera stanotte domattina
amico amici amica famiglia moglie marito figlio figlia mamma papa fratello sorella ragazzo ragazza persona gente
telefono computer internet messaggio messaggi chat gruppo programma programmi app applicazione
""".split())

MONTHS = ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre", "ottobre",
          "novembre", "dicembre"]
_M = "|".join(MONTHS)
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
        if len(w) <= 5 and r < 0.8:                     # parole corte: solo se davvero quasi uguali
            continue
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


# abbreviazioni da chat → parole intere
ABBREV = {"xke": "perche", "xk": "perche", "perke": "perche", "pk": "perche", "nn": "non", "cmq": "comunque",
          "qnt": "quanto", "qnto": "quanto", "qnte": "quante", "qnti": "quanti", "ke": "che", "k": "che", "x": "per",
          "tt": "tutto", "tvb": "ti voglio bene", "sn": "sono", "qlc": "qualcosa", "qlcs": "qualcosa",
          "msg": "messaggio", "op": "operazione", "ops": "operazioni", "pos": "posizioni", "sett": "settimana",
          "risp": "rispondi", "pls": "per favore", "plz": "per favore", "thx": "grazie", "grz": "grazie",
          "nulla": "niente", "dv": "dove", "qnd": "quando", "qndo": "quando", "cn": "con", "sl": "sl", "be": "be",
          "anke": "anche", "kosa": "cosa", "ki": "chi", "ankora": "ancora", "kome": "come", "pke": "perche",
          "ce": "c e", "cè": "c e", "gg": "giorni", "h": "ore", "min": "minuti", "eur": "euro"}


def expand(t: str) -> str:
    return " ".join(ABBREV.get(w, w) for w in t.split())


def clean(text: str) -> str:
    return strip_fillers(fix_typos(expand(strip_fillers(norm(text)))))


def _has(t: str, pattern: str) -> bool:
    return re.search(pattern, t) is not None


# ============================================================================ intenzioni
# (nome, schema che la riconosce, schema che la esclude). Conta l'ordine: vince la prima che corrisponde.
_Q_HOW = (r"\b(come (si|faccio|posso|devo)|cosa devo fare per|in che modo|spiegami come|come (aggiorno|aggiungo|collego|"
          r"cambio|attivo|disattivo|metto|imposto|uso|utilizzo|tolgo|rimuovo|installo|configuro|apro|scelgo|accendo|spengo|"
          r"vedo|trovo|faccio a))\b")
RULES = [
    ("greet_short", r"^(ciao|salve|buongiorno|buonasera|buon pomeriggio|hey|ehi|ei|hola|yo|eccomi|bot)( \w+)?"
                    r"( come (va|stai))?$", None),
    ("missed", r"\b(cosa non hai capito|domande non capite|frasi non capite|cosa non sei riuscit\w*|"
               r"(quali|che) (frasi|domande|messaggi) non hai capito|domande che non hai capito)\b", None),
    ("repeat", r"^(ripeti|ripetilo|ripetimelo|ridimmelo|ridimmi|ridillo|puoi ripetere|me lo (rimandi|ripeti|ridici)|"
               r"rimandamelo|rimandalo|di nuovo|ancora una volta|ripeti per favore|puoi ripeterlo)$", None),
    ("confused", r"^(non ho capito|non capisco|non ho capito bene|in che senso|cioe|cosa intendi|spiegami meglio|"
                 r"non e chiaro|non mi e chiaro|come scusa|scusa non ho capito|eh|cosa|che vuol dire|che significa|"
                 r"non capisco cosa (intendi|vuoi dire)|me lo spieghi meglio)$", None),
    ("notify_control", r"\b(non (manda\w*|invia\w*|scrive\w*|scrivi\w*|voglio)( piu)?|smetti\w*|spegni|disattiva|togli|"
                       r"basta( con)?|riattiva|attiva|accendi|rimetti)\b.*\b(notific\w*|riepilog\w*|avvisi)\b"
                       r"|\b(riepilogo|resoconto)\b.*\balle \d{1,2}([:.]\d{2})?\b|\balle \d{1,2}([:.]\d{2})?\b.*\b(riepilogo|resoconto)\b",
     None),
    ("honesty", r"\b(onest\w*|disonest\w*|truff\w*|imbrogli\w*|bara|barano|scorrett\w*)\b"
                r"|\b(cancella\w*|elimina\w*|nascond\w*)\b( \w+){0,3} (segnal\w*|perdit\w*|messagg\w*|sl|stop loss)\b"
                r"|\b(segnal\w*|tp|take profit) (sono |erano )?(cancellat\w*|eliminat\w*|nascost\w*|falsi|finti)\b"
                r"|\bmodifica\w* (i |le )?(segnal\w*|perdit\w*) (persi|in perdita|perdenti|dopo)\b",
     r"\b(impostazion\w*|lott\w*|rischio|notific\w*|ordine|ordini|pendent\w*)\b"),
    ("video", r"\b(video|filmato|clip)\b", r"\b(tutorial|come si|come faccio|youtube)\b"),
    ("hunt", r"\bcacciator\w*\b|\b(nuov\w*|altri) canal\w*\b"
             r"|\bcanal\w* (nuov\w*|da (seguire|copiare|provare)|(che )?(potrei|posso|dovrei) (seguire|copiare|provare)|diversi)\b"
             r"|\b(cerca\w*|trova\w*|scova\w*|scopri\w*|suggerisci\w*|consigliami|proponi\w*)\b( \w+){0,3} canal\w*\b",
     r"\b(miei|che (seguo|copio|osservo|ho)|impostazion\w*|insieme|combinar\w*|abbinar\w*|onest\w*|ottimizz\w*|"
     r"migliora|miglioralo|migliorala|analizz\w*)\b"),
    ("help", r"\b(altre funzioni|altre cose|cos altro|cosa altro|che altro (sai|fai|puoi)|cosa sai fare in piu|"
             r"cosa sai fare di piu|funzioni nuove|novita del bot)\b", None),
    ("digest", r"\b(aggiornami|cosa (e|mi sono|ho) (successo|perso)|che (e )?successo|cos e successo|novita|"
               r"fammi (un |il )?riassunto|riassunto|riassumi|cosa mi sono perso|come siamo messi|situazione|"
               r"fammi il punto|punto della situazione|cosa e cambiato|cos e cambiato|che e cambiato|"
               r"ci sono cambiamenti|c e di nuovo|ce di nuovo|niente di nuovo|qualcosa di nuovo)\b",
     r"\b(guadagn\w*|profitt\w*|perdit\w*|soldi|risultat\w*)\b"),
    ("navigation", r"\b(dove (trovo|si trova|si trovano|vedo|si vede|si vedono|si cambia|si cambiano|cambio|metto|"
                   r"si mette|aggiungo|si aggiunge|attivo|si attiva|imposto|si imposta|clicco|premo|tocco|vado)|"
                   r"in che punto|in quale (pagina|parte|schermata|menu)|in che (pagina|schermata|menu))\b", None),
    ("howto", _Q_HOW, r"\bcome si chiam\w*\b"),
    ("explain", r"\b(cos e|cosa e|che cos e|che cosa e|cosa significa|che significa|cosa vuol dire|che vuol dire|"
                r"cosa vuole dire|cosa si intende|significato|definizione|spiegami (cos|cosa|che|il|la|lo|l|un|una|"
                r"gli|le|i)|a cosa serve|a cosa servono|a che serve|come funziona|come funzionano|cosa sono|"
                r"che sono|che differenza|differenza tra|cosa intendi (per|con)|che intendi (per|con)|"
                r"perche si chiama|perche si dice)\b",
     r"\b(e successo|e cambiato|arrivat\w*|mandato|scritto|pubblicato)\b"),
    ("combo", r"\bcanal\w*\b.*\b(insieme|combinar\w*|combinat\w*|abbinar\w*|abbinat\w*|accoppiar\w*|unire|uniti)\b"
              r"|\b(combinazion\w*|mix|gruppo|gruppi|coppia|coppie|abbinament\w*) (di |dei |tra |fra i |dei miei )?canal\w*\b"
              r"|\b(insieme|combinar\w*|abbinar\w*)\b.*\bcanal\w*\b", None),
    ("improve", r"\b(migliora\w*|ottimizza|ottimizzami|ottimizzalo|ottimizzala|ottimizzate|sistema\w*|trova\w*|"
                r"cerca\w*|calcola\w*|ricalcola\w*|rifai|rifammi|fai|fammi|lancia|avvia|fai partire)\b"
                r"( \w+){0,4} (le |i |delle |dei )?(sue |tue |mie |nuove |migliori )?(impostazion\w*|settaggi\w*|parametri|"
                r"migliora impostazioni|ottimizzazion\w*)\b(?! consigliat)"
                r"|\b(ottimizza|ottimizzami|ottimizzalo|ottimizzala|analizza e migliora|analizzalo e miglioralo|"
                r"analizzala e migliorala|migliorami|miglioralo|migliorala)\b"
                r"|\b(puoi|potresti|riesci a|riusciresti a|voglio|vorrei|devi|dovresti)( \w+){0,2} "
                r"(ottimizzar\w*|migliorarl[eoai]|analizzare e migliorare)\b",
     r"\b(quali|quale|che impostazion\w* (dovrei|devo|conviene|mi consigli|uso)|consigliat\w*|consiglia\w*|proposte|"
     r"vedere|mostra\w*|vedi|dimmi|dici|sapere|leggere|elenca\w*|ricordami|risultat\w*|esito|ha trovato|"
     r"cosa dice|come e andat\w*|hai fatto|hai gia)\b"),
    ("optimizer", r"\b(migliora impostazioni|ottimizzator\w*|ottimizzazion\w*|ottimizza\w*|impostazion\w* consigliat\w*|"
                  r"combinazion\w* consigliat\w*|combinazioni|cosa consiglia|consigliat[ae]|propost[ae]|"
                  r"(che|quali|quale) impostazion\w* (dovrei|devo|conviene|mi consigli|uso|usare|metto|mettere)|"
                  r"impostazion\w* (migliori|ideali|giuste|perfette)|quale impostazione)\b", None),
    ("radar", r"\b(radar|simulazion\w*|simula|simulare|simulato|simulati|avrei (fatto|guadagnato|perso|vinto)|"
              r"avremmo (fatto|guadagnato|perso)|avrebbe\w* (fatto|guadagnato|perso|reso|vinto)|se avessi copiato|"
              r"(potrebbe|potrebbero) (guadagnare|rendere|fare|vincere)|guadagnerebbe\w*|renderebbe\w*|"
              r"se copiassi|analisi del canale|sto osservando|"
              r"osservati|osservo|quanti segnali (ha|hanno) (mandato|inviato|pubblicato))\b", None),
    ("at_risk", r"\bquanto (sto rischiando|stiamo rischiando|rischio (adesso|ora|in questo momento|in tutto|al momento|"
                r"con le aperte|sulle aperte)|posso perdere|potrei perdere|perdo se|perderei|rischierei)\b"
                r"|\bse (va|vanno|prende|prendono|tocca|toccano|arriva|arrivano) (allo|lo|gli|agli|al|ai) (stop|sl)\b"
                r"|\brischio (aperto|attuale|in corso|totale)\b|\b(a|in) rischio\b"
                r"|\b(cosa|che cosa|quanto) (ho|c e|metto) a rischio\b", None),
    ("next_signal", r"\b(prossimo segnale|prossimi segnali|prossima operazione|prossima entrata|quando arriva\w* (il |un |i |dei )?"
                    r"(prossimo |nuovo |nuovi |altro |altri )?segnal\w*|quando (mandano|manda|mandera|manderanno|"
                    r"pubblica|pubblicano)|(a che ora|quando) arrivano (di solito |solitamente )?(i )?segnali)\b",
     r"\b(migliori|migliore|peggiori|peggiore|guadagn\w*|rendono)\b"),
    ("safety", r"\b(e sicuro|sicurezza|rischioso|pericoloso|posso fidarmi|mi posso fidare|e affidabile|cosa succede se|"
               r"e se (si spegne|va via|cade|salta|manca|si blocca|si chiude)|se (va via|manca|cade|salta) (la corrente|"
               r"internet|la connessione|la luce|il wifi))\b", r"\bcanal\w*\b"),
    ("projection", r"\b(se continuo|se va avanti|se andiamo avanti|se continua|proiezion\w*|proietta\w*|"
                   r"di questo passo|a questo ritmo|continuando cosi|andando avanti cosi|quanto (faro|guadagnero|"
                   r"potrei fare|potrei guadagnare|avro fatto|avro guadagnato)|a fine (mese|anno|settimana)|"
                   r"stima|stime|stimami|stimare|in un anno quanto)\b", None),
    ("advice", r"\b(devo|dovrei|conviene|mi consigli\w*|consiglio|cosa compro|compro o vendo|previsione|previsioni|"
               r"prevedi|salira|scendera|andra su|andra giu|sale o scende|cosa faresti|investire|investo)\b",
     r"\b(canal\w*|giorno della settimana|giorni della settimana|ora del giorno|orario|orari)\b"),
    ("why", r"\b(perche|come mai|motivo|per quale ragione)\b", None),
    ("negated", r"\b(non|mai) (chiuder\w*|chiud\w*|mettere|metterla|metterle|metterlo|metti|fermar\w*|ferma\w*|"
                r"toccar\w*|tocca\w*|vendere|comprare)\b", None),
    ("close", r"\b(chiudi|chiudere|chiudile|chiudila|chiudilo|chiudimele|chiudetele|chiudimi|close|esci|"
              r"liquida|incassa|prendi (il )?profitto)\b", r"\b(quando|quante|quanti|ha chiuso|hai chiuso)\b"),
    ("breakeven", r"\b(metti|mettimi|porta|portale|portala|portami|sposta|spostami|fai|mettile|mettila|mettilo)\b.*\b(pareggio|break ?even|be|"
                  r"in pari|all entrata|a entrata|al prezzo di entrata|al prezzo d entrata)\b"
                  r"|^(a |in )?(pareggio|break ?even)\b|\bproteggi\w*\b|\brisk ?free\b"
                  r"|\b(stop|sl|stop loss) (a|in|al) (pareggio|pari|be|break ?even|entrata)\b", None),
    ("pause", r"\b(pausa|fermati|ferma|ferma tutto|sospendi|stoppa|blocca|non copiare|smetti|basta (copiare|"
              r"segnali|operare|trading|operazioni)|stand ?by|smettila|smetti di aprire|non aprire (piu|altre|nuove)|"
              r"non (aprire|copiare) (piu|altro|nient\w*)|per oggi basta|basta per oggi|basta cosi per oggi)\b"
              r"|\bstop\b(?! ?loss)",
     r"\b(quanto|perche|e in pausa|sei in pausa|dove|gli stop|lo stop|sposta|spostare|metti lo stop|"
     r"stop (a|in|al) (pareggio|pari|be|entrata)|loro stop|con (gli |i loro )?stop|stop delle|stop dell"
     # «quanti stop ho preso?», «3 stop di fila»: lo Stop Loss, non «fermati»
     r"|quant[ei] (\w+ ){0,2}stop|stop (\w+ ){0,2}(di fila|consecutiv\w*|pres[oi]|pers[oi])|\d+ stop|(due|tre) stop"
     r"|(pres[oi]|pers[oi]|prend[eio]|prendere|beccat\w*|bloccat\w*|toccat\w*) (\w+ ){0,3}stop"
     # «trailing stop», «buy stop», «stop out»: nomi, non «fermati»
     r"|trailing stop|(buy|sell|ordine|ordini) stop|stop (out|limit))\b"),
    ("resume", r"\b(riprendi|riparti|riattiva|riattivati|ricomincia|sblocca|riavvia la copia|torna a copiare|"
               r"ricomincia a copiare|torna operativo|rimettiti a copiare|torna a lavorare|tornare a (copiare|operare|"
               r"lavorare)|riprendere|ripartire|riattivare|ricominciare)\b",
     None),
    ("status", r"\b(stai andando|stai girando|stai funzionando|sei attivo|sei acceso|sei collegato|sei online|"
               r"sei vivo|sei sveglio|non si collega|non si connette|non funziona|non va|non parte|si e bloccato|"
               r"e bloccato|disconness\w*|scollegat\w*|non e collegat\w*)\b"
               r"|\b(come va|come sta|com e|tutto ok con|tutto bene con) (metatrader|mt5)\b",
     r"\b(canal\w*|perche|conto|account)\b"),
    ("joke", r"\b(barzellett\w*|battut\w*|fammi ridere|scherzo|fai ridere|qualcosa di divertente)\b", None),
    ("identity", r"\b(chi sei|come ti chiami|sei un robot|sei un bot|sei (una |un )?(ai|ia|intelligenza|umano|persona|"
                 r"vero)|chi ti ha (fatto|creato|programmato)|cosa sei|tuo nome|con chi (sto parlando|parlo)|"
                 r"sei un (programma|software|app|computer|robottino)|chatgpt|chat gpt|gpt|sei intelligente|"
                 r"quanto sei intelligente|sei furbo|sei sveglio di testa)\b", None),
    ("howareyou", r"^(e )?(come stai|tutto bene|come va|come te la passi|stai bene|come butta)( tu| te)?$", None),
    ("market", r"\b(mercato|mercati|borsa|weekend|fine settimana)\b.*\b(aperto|aperti|chiuso|chiusi|apre|aprono|chiude|"
               r"chiudono)\b|\b(quando|a che ora) (apre|aprono|riapre|riaprono|chiude|chiudono)\b"
               r"|\bmercato (e )?aperto\b|\b(aperto|aperti|chiuso|chiusi) (il |i |la )?(mercato|mercati|borsa)\b"
               r"|\b(si opera|si puo operare|si lavora|si fa trading|si puo fare trading|si puo tradare)\b"
               r"|^(ora |adesso )?(e )?(aperto|chiuso)( ora| adesso| oggi)?$", None),
    ("spread", r"\bspread\b", None),
    ("price", r"\b(prezzo|prezzi|quotazion\w*|quota|quanto (vale|sta|costa)|a quanto (sta|e|si trova)|valore attuale|"
              r"livello attuale|dov e il prezzo|dove sta|quanto fa|a quanto e arrivat\w*|dove e arrivat\w*)\b",
     r"\b(aperta a|entrata|stop loss|take profit|sl|tp|conto|saldo|patrimonio|equity|capitale|soldi|media|"
     r"mediamente|ho fatto|abbiamo fatto|oggi|ieri|aspetta il prezzo|attesa)\b"),
    ("time", r"\b(che ore sono|che ora e|che ora sono|che giorno e|che data e|data di oggi|orario attuale)\b",
     r"\b(migliori|migliore|peggiori|peggiore|guadagn\w*)\b"),
    ("version", r"\b(versione|aggiornat\w*|ultima versione|aggiornamento|aggiornamenti)\b", None),
    ("last_signal", r"\b(ultim\w* (segnal\w*|messagg\w*)|segnali di oggi|nuovi segnali|cosa ha (mandato|scritto|"
                    r"detto)|e arrivato qualcosa|arrivato (un |qualche )?segnale|ci sono segnali|segnali (sono )?arrivati|"
                    r"arrivati (dei |i )?segnali|che segnali|(hanno|ha) (mandato|scritto|pubblicato)|"
                    r"arrivato (dai|dal|da) canal\w*|e arrivato)\b", None),
    ("channels_rank", r"\b(canal\w*)\b.*\b(miglior\w*|peggior\w*|rend\w*|guadagn\w*|classifica|meglio|peggio|"
                      r"funziona|perde|perdono|piu bravo|piu bravi|va meglio|vanno meglio|conviene|piu soldi|"
                      r"piu forte|profittevol\w*|fa perdere|fanno perdere|fa guadagnare|fanno guadagnare)\b"
                      r"|\b(miglior\w*|peggior\w*|quale) canal\w*\b|\bclassifica\b", None),
    ("channels", r"\b(quali|che|quanti|lista|elenco|segui|copi|ascolti|osservi)\b.*\bcanal\w*\b|^canal\w*$", None),
    ("change_settings", r"\b(cambia|cambiare|cambiami|modifica|modificare|imposta|impostare|metti|mettimi|alza|alzare|"
                        r"abbassa|abbassare|aumenta|aumentare|diminuisci|diminuire|riduci|ridurre|porta|setta|settare)\b.*"
                        r"\b(lott\w*|rischio|distanza|attesa|margine|impostazion\w*|lot|massimo|minimo)\b"
                        r"|\b(lotto|rischio) (a|al) \d", None),
    ("positions", r"\b(lotti (ho )?apert\w*|lotti in totale|volume aperto|quanti lotti ho)\b", None),
    ("settings", r"\b(notific\w*|aspetta il prezzo|attesa del prezzo|fascia di entrata|lott\w*|rischio|rischi|rischiando|rischiare|rischi per|impostazion\w*|modalita prova|in prova|quante operazioni "
                 r"(posso|al massimo)|massimo di|distanza minima|come sei impostato|configurazion\w*|configurat\w*|"
                 r"riepilogo serale|a che ora (mi )?(mandi|invii|arriva|arrivano|manderai) (il )?(riepilogo|"
                 r"resoconto|notific\w*))\b", None),
    ("compare", r"\b(rispetto (a|al|alla|allo|ai|alle|agli)|confronta\w*|confronto|paragona\w*|paragone|contro|vs|"
                r"versus)\b|\b(meglio|peggio) (di|del|della|dello|dei|delle|degli|rispetto)\b"
                r"|\b(meglio|peggio)\b.*\b(o|oppure)\b|\b(era|e stata|e stato|sono stati|andava|andata) (meglio|peggio)\b",
     r"\b(di solito|a che ora|in che ora|che giorno|quale giorno|in che giorno)\b"),
    ("best_time", r"\b(giorn\w* (migliore|peggiore|migliori|peggiori)|(miglior|peggior) giorn\w*|a che ora|in che ora|"
                  r"orari\w* (migliore|migliori|peggiore)|ora migliore|ora peggiore|fascia oraria|"
                  r"(che|quale) giorno della settimana|giorno della settimana|quando guadagno di piu|"
                  r"quando (va|vanno|vado) meglio|che ora del giorno|in (quale|che) giorno|quale giorno|"
                  r"momento migliore|momenti migliori|giorno in cui|ora in cui|orario in cui|giorni in cui|"
                  r"ora del giorno|ore del giorno|giorn\w* con (piu|meno)|ora con (piu|meno)|ore (sono )?le migliori|"
                  r"ore migliori|ore peggiori|che ore sono le)\b",
     r"\b(mercato|apre|chiude|riepilogo|notifica|notifiche)\b"),
    ("drawdown", r"\b(drawdown|draw down|calo massimo|perdita massima|serie (peggiore|negativa|di perdite)|"
                 r"periodo peggiore|quanto ho perso al massimo)\b", None),
    ("streak", r"\b(di fila|consecutiv\w*|striscia|serie (attuale|positiva|vincente|in corso)|filotto)\b", None),
    ("records", r"\b(record|piu grande|piu grosso|piu grossa|massimo guadagno|guadagno massimo|maggior guadagno|"
                r"vincita piu|perdita piu|peggior perdita|di sempre)\b", None),
    ("averages", r"\b(in media|media|medie|medio|mediamente|profit factor|fattore di profitto|aspettativa|expectancy|"
                 r"quanto (dura|durano)|durata)\b", None),
    ("floating", r"\b(sto|stiamo|stanno|sono) (guadagn\w*|perd\w*|in positivo|in negativo|in perdita|in guadagno|"
                 r"in profitto|in rosso|in verde)\b|\bquanto (sto|stiamo|stanno) (facendo|andando)\b|\b(profitto|guadagno|perdita) (apert[oa]|latente)\b|\b(in questo momento|al momento|adesso|"
                 r"ora|attualmente|in corso)\b.*\b(guadagn\w*|perd\w*|profitt\w*|in positivo|in negativo|verde|rosso)\b"
                 r"|\b(profitto|guadagno) (in corso|flottante|attuale)\b|\bflottante\b", None),
    ("screen", r"\b(screenshot\w*|screen|schermat\w*|schermo|cattura (lo |dello )?schermo|in diretta|diretta|"
               r"tempo reale|real ?time|live)\b"
               r"|\b(vedere|mostra\w*|foto\w*|immagin\w*|grafic\w*|guarda\w*|vedi)\b.*\b(metatrader|mt5|meta trader)\b"
               r"|\b(metatrader|mt5)\b.*\b(foto\w*|immagin\w*|vedere|mostra\w*|grafic\w*)\b",
     r"\b(ultim[ao]|precedente|successiva|quell[ao]|operazione|trade|posizione|conto|saldo|collegat\w*|"
     r"scollegat\w*|install\w*|come (si|faccio|posso)|dove)\b|\d{4,}"),
    ("chart", r"\b(foto|fotografia|grafico|grafici|graficamente|immagine|immagini|screenshot|screen|chart|candele)\b"
              r"|\b(ultim[ao]|quell[ao]|precedente|prossima|successiva) (operazione|trade|posizione)\b"
              r"|^(la |l )?(precedente|successiva|prossima|un altra|altra)$|\b(com e|come e) andata l ultima\b"
              r"|\b(vedere|mostra\w*|vedi|guarda)\b.*#?\b\d{4,}\b|\b(vedere|mostra\w*|vedi) (l |la )?ultima\b", None),
    ("account", r"\b(saldo|conto|equity|margine|capitale|soldi|patrimonio|portafoglio|quanto ho|broker|leva|leverage|"
                r"server|numero di conto|numero del conto|login|intestat\w*|account)\b"
                r"|\bquant[io] (euro|dollari) (ho|ci sono|c e)\b|\bho sopra\b|\b(demo|reale) o (demo|reale)\b"
                r"|\bsono (su|in|sul|nel) (un )?(demo|reale)\b",
     r"\b(ho|abbiamo) (guadagnato|perso|fatto|vinto)\b"),
    ("history", r"\b(storico|storia|ultime operazioni|ultimi trade|chiuse|chiusi|chiusa|chiuso|operazioni passate|"
                r"concluse|conclusi|terminate|terminati|completate)\b",
     r"\b(oggi|ieri|settiman\w*|mese|anno|giorni|lunedi|martedi|mercoledi|giovedi|venerdi|sabato|domenica|"
     r"stamattina|totale|quante|quanti|" + _M + r")\b"),
    ("positions", r"\b(aperte|aperta|aperti|aperto|in corso|posizioni|posizione|pendenti|ordini|attive|attivi|"
                  r"stop loss|take profit|sl|tp|quanto manca|a che punto|in ballo|in piedi|(sta|stanno) girando|"
                  r"dove (sono|e|sta|stanno) (gli |lo |il |i )?(stop|sl|tp|take|target)|(che|quali) (operazioni|trade|"
                  r"posizioni) (stanno|sono|ci sono|ho))\b",
     r"\b(quant[ei]|quanti)\b(?!.*\blotti\b).*\b(ho|hai|ha|abbiamo) aperto\b"),
    ("report", r"\b(resocont\w*|riepilog\w*|report|bilancio|rendiconto|sommario|risultat\w*|guadagn\w*|profitt\w*|"
               r"pers[oaie]|perdit\w*|vint[oaie]|vincit\w*|percentual\w*|win ?rate|andando|andata|andato|andate|"
               r"quanto|quante|quanti|statistic\w*|oggi|ieri|settiman\w*|mese|anno|giorni|ho fatto|abbiamo fatto|"
               r"totale|in tutto|migliore operazione|peggiore operazione|operazione migliore|operazione peggiore|"
               r"rendimento|com e andata|come e andata|come sta andando|come va|i conti|conti di|" + _M + r")\b", None),
    ("status", r"\b(stato|funzion\w*|acces[oa]|spent[oa]|attivo|attiva|collegat\w*|online|ci sei|tutto ok|tutto bene|"
               r"problem\w*|errori|sei sveglio|sei li|stai lavorando|tutto a posto|tutto apposto|operativo|operativi)\b",
     None),
    ("goodnight", r"\b(buonanotte|notte|a domani|ci sentiamo|ci vediamo|a dopo|a piu tardi|a presto|ciao ciao|"
                  r"arrivederci|vado a dormire|vado a letto|a letto)\b", None),
    ("greet", r"\b(ciao|salve|buongiorno|buonasera|buon pomeriggio|hey|ehi|ei|hola|yo|start|menu|eccomi)\b", None),
    ("help", r"\b(aiuto|help|comandi|sai fare|cosa puoi fare|cosa fai|funzioni|istruzioni|cosa posso chiederti|"
             r"cosa ti posso chiedere|che domande|domande posso|cosa posso (domandarti|farti)|aiutami|aiutarmi|"
             r"mi puoi aiutare|puoi aiutarmi|mi aiuti)\b", None),
    ("thanks", r"\b(grazie|graziee|grz|thx|thanks|gentilissimo|gentile|ringrazi\w*)\b", None),
    ("praise", r"\b(bravo|bravissimo|grande|sei forte|sei un mito|ottimo lavoro|ti amo|ti voglio bene|sei il migliore|"
               r"fantastico|geniale|spettacolo)\b", None),
    ("insult", r"\b(stupid\w*|scem\w*|inutile|idiota|cretin\w*|fai schifo|non capisci|non servi|deficiente|incapace)\b",
     None),
    ("ack", r"^((ok|okay|okk|va bene|perfetto|capito|d accordo|benissimo|ottimo|top|certo|bene|ah|chiaro|"
            r"ricevuto|bene bene|ok ok|daccordo|intesi|chiarissimo)( |$))+$", None),
    ("yes", r"^(si|sii|si si|esatto|confermo|conferma|vai|procedi|fallo|certo che si)$", None),
    ("no", r"^(no|nope|annulla|lascia stare|lascia perdere|niente|non farlo|no grazie|meglio di no)$", None),
]
VOCAB.update({"cerca", "cercami", "cercale", "trova", "trovami", "trovale", "sistema", "sistemami", "sistemale",
              "migliora", "migliorami", "miglioralo", "migliorala", "ottimizza", "ottimizzami", "ottimizzalo",
              "ottimizzala", "ricalcola", "rifammi", "analizza", "analizzalo", "analizzala", "guadagnerebbe",
              "renderebbe", "potrebbe", "riesci", "riusciresti", "ottimizzare", "migliorare", "analizzare",
              "ottimizzarle", "migliorarle", "ottimizzarlo", "migliorarlo", "insieme", "combinare", "abbinare",
              "combinati", "abbinati", "combinazione", "combinazioni"})
RULE_WORDS: set = set()
for _n, _p, _x in RULES:        # le parole intere usate nelle regole sono «giuste»: non vanno corrette
    _src = re.sub(r"\\w\*?|\\d\{[^}]*\}", "§", re.sub(r"\\[bsS]", " ", _p + " " + (_x or "")))
    RULE_WORDS.update(re.findall(r"(?<![a-z])[a-z]{4,}(?![a-z\[(?§])", _src))
VOCAB.update(RULE_WORDS)
_TARGETS = sorted((VOCAB - COMMON) | RULE_WORDS)
_COMMON_TARGETS = sorted(COMMON)
_COMPILED = [(n, re.compile(p), re.compile(x) if x else None) for n, p, x in RULES]

# azioni: cambiano qualcosa (chiedono sempre conferma) → mai indovinate dal «senso della frase», mai in più domande
DANGER = {"close", "breakeven", "pause", "resume", "negated", "notify_control", "improve"}
# richieste che non vanno sostituite dal discorso di prima («e l'oro?» non trasforma un «chiudi» in un resoconto)
ACTIONS = DANGER | {"why", "advice", "howto", "explain"}
# chiacchiere: da sole non bastano per «più domande in un messaggio»
CHAT = {"greet", "thanks", "ack", "yes", "no", "praise", "insult", "goodnight", "howareyou", "joke", "identity", "help"}
# richieste che possono continuare con «e ieri?», «e l'oro?», «e il canale X?»
FOLLOW_UP = {"report", "positions", "chart", "history", "drawdown", "channels_rank", "price", "spread", "account",
             "compare", "best_time", "averages", "projection", "streak", "records", "channel_info", "radar", "optimizer",
             "settings", "next_signal", "screen", "at_risk"}
# cosa proporre quando non è sicuro («Intendevi…?»)
LABELS = {
    "report": "📊 Un resoconto", "positions": "📂 Le operazioni aperte", "chart": "📈 Il grafico di un'operazione",
    "account": "💰 Il conto", "history": "🧾 Le ultime chiuse", "close": "✖️ Chiudere operazioni",
    "breakeven": "⚖️ Mettere a pareggio", "pause": "⏸ Mettere in pausa", "resume": "▶️ Riprendere la copia",
    "status": "🩺 Lo stato del programma", "why": "❓ Il perché di qualcosa", "last_signal": "📡 L'ultimo segnale",
    "channels_rank": "🏆 La classifica dei canali", "channels": "📡 I canali che copio", "price": "💹 Un prezzo",
    "spread": "💹 Lo spread", "market": "🕐 Se il mercato è aperto", "settings": "⚙️ Le impostazioni",
    "drawdown": "📉 Il calo massimo", "floating": "🟢 Il profitto in corso", "advice": "🙏 Un consiglio",
    "howto": "💡 Come si fa qualcosa", "explain": "📖 Una spiegazione", "digest": "📰 Un riassunto della situazione",
    "compare": "⚖️ Un confronto", "best_time": "🕐 Giorni e orari migliori", "averages": "➗ Le medie",
    "projection": "🔮 Una stima per il futuro", "streak": "🔥 Le serie di fila", "records": "🏅 I record",
    "help": "❓ Cosa so fare", "time": "🕐 L'ora", "version": "🧩 La versione", "identity": "🤖 Chi sono",
    "joke": "😄 Una battuta", "channel_info": "📡 Un canale", "radar": "📡 I risultati del Radar",
    "optimizer": "🔧 Le impostazioni consigliate", "improve": "⚡ Analizzare e migliorare un canale",
    "combo": "🧩 I canali che funzionano meglio insieme",
    "video": "🎬 Il video della giornata", "hunt": "🔎 Cercare canali nuovi", "honesty": "🔎 Quanto fidarsi di un canale",
    "screen": "📸 Uno screenshot di MetaTrader", "at_risk": "🛡 Quanto rischi con le aperte",
    "navigation": "🧭 Dove trovare qualcosa nell'app",
    "change_settings": "⚙️ Cambiare un'impostazione", "safety": "🛡 La sicurezza", "next_signal": "⏳ Il prossimo segnale",
    "missed": "📝 Le domande che non ho capito", "notify_control": "🔔 Cambiare le notifiche",
    "repeat": "🔁 Ripetere l'ultima risposta", "confused": "🤔 Spiegare meglio",
}


def understand(text: str) -> str:
    """Che cosa vuole l'utente secondo le regole: il nome dell'azione, o «unknown»."""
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
                         r"e quello|e quella|e il|e la|e lo|e l|e i|e le|e gli|e a|e di|e da)\b", t)) \
        and len(t.split()) <= 8


def timeframe(text: str) -> str:
    """Il periodo delle candele nominato («a 5 minuti», «m15», «orario», «giornaliero»…), o ""."""
    t = clean(text)
    for tf, pat in (("M15", r"\b(15|quindici) minut\w*|\bquarto d ora\b|\bm15\b"),
                    ("M30", r"\b(30|trenta) minut\w*|\bmezz ?ora\b|\bm30\b"),
                    ("M5", r"\b(5|cinque) minut\w*|\bm5\b"),
                    ("M1", r"\b(1|un|uno) minut\w*|\bm1\b"),
                    ("H4", r"\b(4|quattro) ore\b|\bh4\b"),
                    ("H1", r"\b(1|un|una) ora\b|\bh1\b|\b(grafico|candele) orari[oe]\b|\borario\b(?! (migliore|peggiore))"),
                    ("D1", r"\bgiornalier\w*|\bdaily\b|\bd1\b|\b(1|un) giorno\b")):
        if re.search(pat, t):
            return tf
    return ""


def core_intent(text: str, channels=()) -> str:
    """Cosa chiede la frase senza periodi, strumenti e nomi di canali («e quanto vale l'oro?» → price,
    «e l'oro?» → unknown): serve a capire se è una domanda nuova o il seguito di quella di prima."""
    t = " " + clean(text) + " "
    t = re.sub(_PERIOD_WORDS, " ", t)
    for names in INSTRUMENTS.values():
        for n in names:
            t = t.replace(f" {n} ", " ")
    for name in find_channels(text, channels):
        for w in norm(name).split():
            t = re.sub(rf"\b{re.escape(w)}\b", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return understand(t) if t else "unknown"


_PERIOD_WORDS = (r"\b(oggi|ieri|settiman\w*|mese|mesi|anno|giorn\w*|lunedi|martedi|mercoledi|giovedi|venerdi|sabato|"
                 r"domenica|stamattina|stamani|totale|sempre|inizio|scors[oa]|ore|ora|" + _M + r")\b")


def mentions_period(text: str) -> bool:
    t = clean(text)
    if re.search(r"\b\d{1,2}[/\-]\d{1,2}\b", (text or "")):
        return True
    return _has(t, _PERIOD_WORDS.replace("|ore|ora|", "|ultime \\w+ ore|ultima ora|"))


def period_words(text: str) -> str:
    """Le parole che indicano il periodo (per riusarle: «quanto ho fatto oggi con l'oro e con l'argento»)."""
    t = clean(text)
    m = re.search(r"\b(dal \d{1,2}( \w+)? al \d{1,2}( \w+)?|\d{1,2} (" + _M + r")|ultim[ie] \w+ (giorni|giorno|settimane|"
                  r"mesi|ore)|l altro ieri|settimana scorsa|scorsa settimana|mese scorso|scorso mese|questa settimana|"
                  r"questo mese|quest anno|da lunedi|oggi|ieri|stamattina|settimana|mese|anno|lunedi|martedi|mercoledi|"
                  r"giovedi|venerdi|sabato|domenica|" + _M + r")\b", t)
    if m:
        return m.group(0)
    m = re.search(r"\b\d{1,2}[/\-]\d{1,2}\b", text or "")
    return m.group(0) if m else ""


# ============================================================================ periodi
def _number(t: str) -> int | None:
    m = re.search(r"\b(\d{1,3})\b", t)
    if m:
        return int(m.group(1))
    for w, n in NUMBERS.items():
        if re.search(rf"\b{w}\b", t):
            return n
    return None


def period(text: str, default="today") -> tuple:
    """(etichetta, tipo, numero). Tipi: today, day_ago (n giorni fa), last_days (ultimi n giorni), last_hours,
    since_monday, since_month, since_year, prev_week, prev_month, weekday (n = 0 lunedì … 6 domenica),
    month (n = 1…12), date (n = (mese, giorno)), range (n = (mese1, giorno1, mese2, giorno2); mese 0 = questo)."""
    t = clean(text)
    raw = (text or "").lower()
    m = re.search(rf"\bdal (\d{{1,2}})(?: ({_M}))? al (\d{{1,2}})(?: ({_M}))?\b", t)
    if m:
        d1, d2 = int(m.group(1)), int(m.group(3))
        m2 = MONTHS.index(m.group(4)) + 1 if m.group(4) else 0
        m1 = MONTHS.index(m.group(2)) + 1 if m.group(2) else m2
        if 1 <= d1 <= 31 and 1 <= d2 <= 31:
            label = f"dal {d1}{' ' + MONTHS[m1 - 1] if m1 else ''} al {d2}{' ' + MONTHS[m2 - 1] if m2 else ''}"
            return label, "range", (m1, d1, m2, d2)
    m = re.search(r"\b(\d{1,2})[/\-](\d{1,2})(?:[/\-]\d{2,4})?\b", raw)
    if m and 1 <= int(m.group(1)) <= 31 and 1 <= int(m.group(2)) <= 12:
        d, mo = int(m.group(1)), int(m.group(2))
        return f"del {d} {MONTHS[mo - 1]}", "date", (mo, d)
    m = re.search(rf"\b(\d{{1,2}}) ({_M})\b", t)
    if m and 1 <= int(m.group(1)) <= 31:
        d, mo = int(m.group(1)), MONTHS.index(m.group(2)) + 1
        return f"del {d} {MONTHS[mo - 1]}", "date", (mo, d)
    m = re.search(r"\bultim[ae] (\w+) ore\b", t)
    if m or _has(t, r"\bultima ora\b"):
        n = (_number(m.group(1)) if m else 1) or 1
        return ("dell'ultima ora" if n == 1 else f"delle ultime {n} ore"), "last_hours", n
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
    if _has(t, r"\b(quest anno|questo anno|da inizio anno|dall inizio dell anno|anno in corso)\b"):
        return "di quest'anno", "since_year", 0
    m = re.search(rf"\b({_M})\b", t)
    if m:
        mo = MONTHS.index(m.group(1)) + 1
        return f"di {MONTHS[mo - 1]}", "month", mo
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
    if default == "quarter":
        return "degli ultimi 90 giorni", "last_days", 90
    if default == "year":
        return "dell'ultimo anno", "last_days", 365
    return "di oggi", "today", 0


def _ts(y: int, m: int, d: int) -> int:
    return int(dt.datetime(y, m, d, tzinfo=dt.timezone.utc).timestamp())


def bounds(kind: str, n, now: int) -> tuple[int, int]:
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
    if kind == "last_hours":
        return now - max(1, n) * 3600, now + 1
    wd = (midnight // day + 3) % 7                       # 1/1/1970 era giovedì → 0 = lunedì
    if kind == "since_monday":
        return midnight - wd * day, end_today
    if kind == "prev_week":
        mon = midnight - wd * day
        return mon - 7 * day, mon
    if kind == "weekday":
        back = (wd - n) % 7
        return midnight - back * day, midnight - back * day + day
    today = dt.datetime.fromtimestamp(midnight, dt.timezone.utc)
    first = _ts(today.year, today.month, 1)
    if kind == "since_month":
        return first, end_today
    if kind == "prev_month":
        pm = (today.replace(day=1) - dt.timedelta(days=1)).replace(day=1)
        return _ts(pm.year, pm.month, 1), first
    if kind == "since_year":
        return _ts(today.year, 1, 1), end_today
    try:
        if kind == "month":
            y = today.year if n <= today.month else today.year - 1
            a = _ts(y, n, 1)
            b = _ts(y + (n == 12), n % 12 + 1, 1)
            return a, min(b, end_today)
        if kind == "date":
            mo, d = n
            y = today.year if (mo, d) <= (today.month, today.day) else today.year - 1
            a = _ts(y, mo, d)
            return a, a + day
        if kind == "range":
            m1, d1, m2, d2 = n
            m2 = m2 or today.month
            m1 = m1 or m2
            y2 = today.year if (m2, d2) <= (today.month, today.day) else today.year - 1
            y1 = y2 if (m1, d1) <= (m2, d2) else y2 - 1
            a = _ts(y1, m1, d1)
            return a, min(_ts(y2, m2, d2) + day, end_today)
    except ValueError:                                   # data impossibile (31 febbraio…)
        pass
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


def sides_named(text: str) -> set:
    t = clean(text)
    out = set()
    if _has(t, r"\b(buy|acquist\w*|long|compr\w*)\b"):
        out.add("buy")
    if _has(t, r"\b(sell|vendit\w*|short|vend\w*)\b"):
        out.add("sell")
    return out


# ============================================================================ canali
GENERIC_CH = set("""canale canali channel channels signals signal segnali segnale trading trader trade trades vip free
gold oro forex fx official ufficiale group gruppo the di il la pro premium club team academy room""".split())


def _same_word(a: str, b: str) -> bool:
    return a == b or (len(a) >= 5 and len(b) >= 4 and _typo_distance(a, b, 1) <= 1)


def find_channels(text: str, names) -> list[str]:
    """Canali nominati nel messaggio (anche solo con una parte del nome o con un errore di battitura)."""
    words = norm(text).split()
    found = []
    for name in names or ():
        toks = norm(name).split()
        best = 0
        for i in range(len(toks)):
            for j in range(len(words)):
                k = 0
                while i + k < len(toks) and j + k < len(words) and _same_word(toks[i + k], words[j + k]):
                    k += 1
                if not k:
                    continue
                run = toks[i:i + k]
                chars = sum(len(x) for x in run)
                if (k >= 2 and chars >= 7) or (k == len(toks) and chars >= 4 and run[0] not in GENERIC_CH) or \
                        (k == 1 and len(run[0]) >= 5 and run[0] not in GENERIC_CH and run[0] not in VOCAB
                         and run[0] not in COMMON):
                    best = max(best, chars)
        if best:
            found.append((best, name))
    found.sort(key=lambda x: -x[0])
    return [n for _b, n in found]


# ============================================================================ senso della frase
_STOP = set("""il lo la i gli le l un uno una di a da in con su per tra fra e ed o che mi ti ci si del dello della dei
degli delle al allo alla ai agli alle dal dallo dalla dai dagli dalle nel nello nella nei negli nelle sul sullo sulla sui
sugli sulle c""".split())


def _feats(t: str) -> Counter:
    f = Counter()
    s = f" {t} "
    for n in (3, 4, 5):
        for i in range(len(s) - n + 1):
            g = s[i:i + n]
            if g.strip():
                f["c" + g] += 1
    ws = [w for w in t.split() if w not in _STOP]
    for w in ws:
        f["w" + w] += 3
    for a, b in zip(ws, ws[1:]):
        f["b" + a + " " + b] += 2
    return f


class Semantic:
    """Riconosce il senso di una frase confrontandola con gli esempi (pezzi di parole + parole + coppie di parole,
    pesati: le parole rare contano di più). Si può arricchire con le frasi che insegna l'utente."""
    SURE, GAP, MAYBE = 0.50, 0.07, 0.28

    def __init__(self, examples=()):
        self.items = [(i, t) for i, t in examples]
        self._build()

    def add(self, intent: str, text: str):
        self.items.append((intent, text))
        self._build()

    def _build(self):
        feats = [(i, _feats(clean(t))) for i, t in self.items]
        df = Counter()
        for _i, f in feats:
            df.update(f.keys())
        n = len(feats)
        self.idf = {k: math.log((1 + n) / (1 + c)) + 1 for k, c in df.items()}
        self.unknown_idf = math.log(1 + n) + 1
        self.exact = {}
        self.vecs = []
        for (intent, text), (_i, f) in zip(self.items, feats):
            self.exact[clean(text)] = intent
            v = {k: (1 + math.log(c)) * self.idf[k] for k, c in f.items()}
            norm_ = math.sqrt(sum(x * x for x in v.values())) or 1.0
            self.vecs.append((intent, {k: x / norm_ for k, x in v.items()}))

    def rank(self, text: str) -> list[tuple[str, float]]:
        return [(i, s) for i, s, _w in self.rank_words(text)]

    def rank_words(self, text: str) -> list[tuple[str, float, bool]]:
        """[(richiesta, somiglianza, c'è almeno una parola intera in comune con l'esempio più vicino)]."""
        t = clean(text)
        if t in self.exact:
            return [(self.exact[t], 1.0, True)]
        f = _feats(t)
        if not f:
            return []
        v = {k: (1 + math.log(c)) * self.idf.get(k, self.unknown_idf) for k, c in f.items()}
        nq = math.sqrt(sum(x * x for x in v.values())) or 1.0
        words = {k for k in v if k[0] == "w"}
        best: dict[str, tuple] = {}
        for intent, d in self.vecs:
            s = sum(x * d.get(k, 0.0) for k, x in v.items()) / nq
            if s > best.get(intent, (0.0, False))[0]:
                best[intent] = (s, any(k in d for k in words))
        return sorted(((i, sc, w) for i, (sc, w) in best.items()), key=lambda x: -x[1])


def _examples():
    from .brain_examples import pairs
    return list(pairs())


SEMANTIC = Semantic(_examples())
NO_SUGGEST = {"yes", "no", "ack", "negated", "unknown"}


def analyze(text: str, channels=(), semantic: Semantic | None = None) -> dict:
    """Cosa vuoi e quanto è sicuro: {"intent", "sure", "how", "suggest"}."""
    sem = semantic or SEMANTIC
    what = understand(text)
    if what != "unknown":
        return {"intent": what, "sure": True, "how": "regole", "suggest": []}
    if channels and find_channels(text, channels):
        return {"intent": "channel_info", "sure": True, "how": "canale", "suggest": []}
    if mentions_period(text):
        return {"intent": "report", "sure": True, "how": "periodo", "suggest": []}
    if symbol_names(text):
        return {"intent": "price", "sure": True, "how": "strumento", "suggest": []}
    ranked = [(i, s, w) for i, s, w in sem.rank_words(text) if i != "unknown"]
    if ranked:
        top, score, shared = ranked[0]
        second = ranked[1][1] if len(ranked) > 1 else 0.0
        if score >= 0.999 or (score >= sem.SURE and score - second >= sem.GAP and shared and top not in DANGER):
            return {"intent": top, "sure": True, "how": "senso", "score": round(score, 3), "suggest": []}
        sugg = [i for i, s, _w in ranked[:5] if s >= sem.MAYBE and i not in NO_SUGGEST and i not in DANGER][:3]
        return {"intent": "unknown", "sure": False, "how": "senso", "score": round(score, 3), "suggest": sugg}
    return {"intent": "unknown", "sure": False, "how": "", "suggest": []}


def route(text: str, channels=(), semantic: Semantic | None = None) -> str:
    return analyze(text, channels, semantic)["intent"]


# ============================================================================ più domande in un messaggio
_SPLIT_HARD = re.compile(r"[?;!\n]+|,\s+|\.\s+")
_SPLIT_SOFT = re.compile(r"\s+(?:e poi|poi|inoltre|e anche|e dimmi|e fammi|e mandami|e mostrami|e|ed)\s+", re.I)


def split_multi(text: str, channels=()) -> list[tuple[str, str]] | None:
    """Se il messaggio contiene più domande diverse, la lista [(richiesta, pezzo di testo)]; altrimenti None.
    Le azioni (chiudere, pareggio, pausa) non vengono mai divise né mischiate con altro."""
    frags = []
    for hard in _SPLIT_HARD.split(text or ""):
        frags += [f.strip() for f in _SPLIT_SOFT.split(hard) if f and f.strip()]
    whole = understand(text)
    # comandi, spiegazioni («differenza tra saldo ed equity»), confronti («oro e argento»), perché: mai divisi
    if len(frags) < 2 or len(clean(text).split()) < 3 or whole in DANGER or \
            whole in ("explain", "compare", "howto", "why", "advice"):
        return None
    steps: list[list[str]] = []
    pending = ""
    for f in frags:
        piece = f"{pending} {f}".strip()
        it = understand(piece)
        if it == "unknown":
            if channels and find_channels(piece, channels):
                it = "channel_info"
            elif steps and steps[-1][0] not in CHAT and (mentions_period(piece) or symbol_names(piece)):
                it = steps[-1][0]                       # «… e di ieri», «… e con l'argento»: stessa domanda
                if not mentions_period(piece) and mentions_period(steps[-1][1]):
                    piece += " " + period_words(steps[-1][1])
            elif mentions_period(piece):
                it = "report"
            elif symbol_names(piece):
                it = "price"
        if it == "unknown":
            if steps:
                steps[-1][1] += " " + piece             # pezzo senza senso da solo: completa quello prima
            else:
                pending = piece
            continue
        if it in DANGER:
            return None
        pending = ""
        if steps and steps[-1][0] == it:
            prev = steps[-1][1]
            other_period = mentions_period(prev) and mentions_period(piece) and period(prev)[1:] != period(piece)[1:]
            other_symbol = symbol_names(prev) and symbol_names(piece) and set(symbol_names(prev)) != set(symbol_names(piece))
            if not (other_period or other_symbol):
                steps[-1][1] += " " + piece             # stessa domanda ripetuta: una risposta sola
                continue
        steps.append([it, piece])
    if len(steps) < 2 or all(s[0] in CHAT for s in steps):
        return None
    return [(i, t) for i, t in steps[:4]]
