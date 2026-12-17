"""Risposte alle domande precise sul programma, senza AI e senza costi (tutto sul Mac).

Prima delle regole dell'assistente: se la domanda è una di queste, la risposta è precisa invece di un resoconto
generico.
- impostazioni: valore attuale (anche per canale), cosa fa, dove si cambia («ho il trailing attivo?», «quanto aspetta
  il prezzo?», «cosa fa non entrare oltre il primo TP?»);
- cosa succede quando il canale scrive X («chiudete metà», «SL a pareggio», messaggio modificato, segnale senza SL…):
  con le TUE impostazioni;
- funzioni del programma, problemi e cosa fare («MetaTrader non si collega», «come collego l'AI»…);
- operazioni chiuse con più filtri insieme (canale, strumento, BUY/SELL, periodo, come sono finite), l'ultima
  operazione (prezzi, orari, durata), conteggi, medie al giorno, record;
- operazioni aperte: SL, TP, distanze, quanto guadagni al TP o perdi allo SL;
- il registro dei messaggi: perché un segnale non è stato copiato, cosa ha fatto con l'ultimo messaggio;
- consigli con i numeri («Segnali Pro conviene ancora?», «aumento il lotto?»).
Le domande non diventano mai azioni: «cosa succede se il canale scrive chiudete?» spiega, non chiude niente.
"""
from __future__ import annotations

import datetime as dt
import html
import math
import re
import time

from .brain import (DANGER, bounds, clean, expand, find_channels, match_symbols, mentions_period, norm, period,
                    sides_named, strip_fillers, symbol_names, tickets_in, understand)
from .notifier import money, num, price

# ============================================================================ parole
_STOP = set("""il lo la i gli le un uno una di a da in con su per tra fra e o ma se che chi cosa come quando dove perche
quanto quanta quanti quante quale quali del dello della dei degli delle al allo alla ai agli alle dal dallo dalla dai
dagli dalle nel nello nella nei negli nelle sul sullo sulla sui sugli sulle mi ti si ci vi ne lo me te ho hai ha
abbiamo avete hanno sono sei e siamo siete c questo questa questi queste quel quella quelli quelle mio mia miei mie
tuo tua tuoi tue suo sua suoi sue non piu molto poco tutto tutti tutte ancora gia anche solo sempre mai qui li la
adesso ora poi allora quindi pero bot programma fa fare fai essere stato stata sta stai sto puoi vorrei voglio
dimmi dire sapere""".split())


def _stem(w: str) -> str:
    """Radice semplice di una parola italiana («operazioni» → «operazion», «attiva» → «attiv»)."""
    for suf in ("azione", "azioni", "mente", "ando", "endo", "are", "ere", "ire", "ato", "ata", "ati", "ate", "ito",
                "ita", "iti", "ite", "uto", "uta", "uti", "ute", "o", "a", "i", "e"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[:-len(suf)]
    return w


def plain_words(text: str) -> str:
    """Il messaggio in minuscolo, senza accenti e con le abbreviazioni sciolte, ma SENZA correggere le parole."""
    return strip_fillers(expand(norm(text)))


def both(text: str) -> str:
    """Testo corretto + testo originale: le regole trovano la parola in uno dei due (la correzione automatica a volte
    cambia parole giuste: «chiudo» → «chiude», «punti» → «punto»)."""
    return clean(text) + " ¦ " + plain_words(text)


def stems(text: str) -> set:
    return {_stem(w) for w in (clean(text) + " " + plain_words(text)).split() if w not in _STOP and len(w) > 1}


def _any(t: str, pattern: str) -> bool:
    return re.search(pattern, t) is not None


def _esc(s) -> str:
    return html.escape(str(s), quote=False)


def _bt(ts: float, fmt: str = "%d/%m alle %H:%M") -> str:
    """Ora del broker (i tempi delle operazioni sono già nell'ora del server)."""
    return dt.datetime.fromtimestamp(int(ts), dt.timezone.utc).strftime(fmt)


QUESTION = re.compile(r"\?|^(come|cosa|che|quale|quali|quanto|quanta|quanti|quante|quando|dove|perche|chi|posso|si puo|"
                      r"e possibile|esiste|c e|ci sono|serve|conviene|meglio|ho|sono|e|il|la|lo|i|le|a che|di che|da "
                      r"quanto|in che|mi spieghi|spiegami|dimmi|sai|devo|dovrei|secondo te|hai)\b")
# domande che chiedono una spiegazione o «cosa succede se»: mai azioni
HYPO = re.compile(r"\b(cosa|che) (succede|succederebbe|accade|capita|fa|fai|farebbe|faresti|fara|fai tu|combina)\b|"
                  r"\bcome (funzion\w*|lavor\w*|si comport\w*|reagisc\w*|gestisc\w*|ti comport\w*|fa a|fai a|faccio a|"
                  r"si fa|si mette|si cambia|si attiva|si spegne|si accende|si usa)\b|"
                  r"\b(se|quando|qualora|nel caso|caso in cui) (il|un|lo|la|i) (canale|segnale|messaggio|canali)\b|"
                  r"\ba cosa serv\w*|\bche cos\w*|\bcos e\b|\bsignifica\b|\bvuol dire\b|\bdifferenza\b|\be meglio\b|"
                  r"\bspiegami\b|\bmi spieghi\b|\bin che senso\b|\bposso\b|\bsi puo\b|\be possibile\b")


def is_question(text: str) -> bool:
    return bool(QUESTION.search(clean(text)) or QUESTION.search(plain_words(text)) or "?" in (text or "")
                or HYPO.search(both(text)))


# ============================================================================ impostazioni
TRADING = "Impostazioni → Trading"
NOTIFY = "Impostazioni → Notifiche"
GEAR = "⚙ accanto al canale (Impostazioni → Telegram)"
NOGUI = "non si cambia dalla finestra: è un valore di base (se ti serve diverso dimmelo)"

# chiave, nome, dove, parole con cui la chiami, spiegazione
SETTINGS: list[tuple[str, str, str, list[str], str]] = [
    ("dry_run", "Modalità prova", TRADING + " → Modalità", ["modalita prova", "in prova", "dry run", "prova",
     "ordini veri", "soldi veri", "apre davvero", "finto"],
     "Se è accesa il programma legge i segnali e scrive cosa farebbe, ma non apre ordini veri."),
    ("allow_real", "Consenti conto reale", TRADING + " → Modalità", ["conto reale", "reale", "soldi veri",
     "conto vero"], "Se è spenta, sul conto REALE non apre niente (sul conto demo sì)."),
    ("lot", "Lotto", TRADING + " → Dimensione (o " + GEAR + ")", ["lotto", "lotti", "lot", "dimensione",
     "quanto investo", "volume", "rischio per segnale", "percentuale di rischio", "rischio percentuale",
     "importo fisso", "quanto rischio per segnale", "size", "rischio per operazione", "quanto rischio per operazione",
     "rischio massimo per operazione", "rischio a operazione", "rischio per trade", "quanto rischio a trade"],
     "Lotto fisso per ogni posizione, oppure un rischio per segnale (% del saldo o importo fisso): in quel caso il "
     "lotto lo calcola il programma dalla distanza dello Stop Loss."),
    ("max_lot_per_trade", "Lotto massimo per posizione", TRADING + " → Dimensione", ["lotto massimo",
     "massimo lotto", "lotti massimi per operazione"], "Nessuna posizione supera questo lotto, qualunque sia il calcolo."),
    ("max_open_trades", "Posizioni aperte al massimo", TRADING, ["operazioni al massimo", "posizioni massime",
     "massimo di operazioni", "quante operazioni al massimo", "massimo posizioni", "limite di operazioni",
     "quante posizioni puo aprire"], "Oltre questo numero di posizioni aperte, i segnali nuovi non vengono copiati."),
    ("max_trades_per_symbol", "Posizioni al massimo per strumento", TRADING, ["per strumento", "per simbolo",
     "stesso strumento", "stesso simbolo"], "Quante posizioni al massimo sullo stesso strumento (per esempio sull'oro)."),
    ("max_total_lots", "Lotti totali aperti al massimo", TRADING, ["lotti totali", "totale dei lotti",
     "lotti in tutto"], "La somma dei lotti di tutte le posizioni aperte non supera questo valore."),
    ("daily_loss_limit", "Perdita massima giornaliera", NOGUI, ["perdita massima giornaliera", "stop giornaliero",
     "limite di perdita", "perdita giornaliera", "massimo che posso perdere al giorno"],
     "Se in una giornata perdi questa cifra, il programma non apre segnali nuovi fino al giorno dopo (0 = nessun "
     "limite). Le operazioni aperte continuano a essere gestite."),
    ("daily_profit_target", "Obiettivo giornaliero", NOGUI, ["obiettivo giornaliero", "target giornaliero",
     "obiettivo di profitto", "quando ho guadagnato abbastanza"],
     "Raggiunto questo guadagno nella giornata, non apre segnali nuovi fino al giorno dopo (0 = nessun obiettivo)."),
    ("multi_tp_mode", "Segnali con più TP", TRADING + " → Entrata (o " + GEAR + ")", ["piu tp", "tp multipli",
     "una posizione per ogni tp", "solo il primo tp", "solo l ultimo tp", "tanti tp", "diversi tp", "tp1 tp2",
     "posizione per tp", "ogni tp"],
     "Con più TP nel segnale: una posizione per ogni TP (ognuna si chiude al suo TP), oppure una posizione sola con "
     "il primo, l'ultimo o un TP scelto."),
    ("tp_pick", "TP da copiare", TRADING + " → Segnali (o " + GEAR + ")", ["primi tp", "solo i primi tp",
     "tp da copiare", "quali tp", "scegliere i tp", "solo il secondo tp", "solo il tp2", "solo tp2", "solo il terzo tp",
     "primi 3 tp", "primi tre tp", "primi 2 tp", "primi due tp", "primi 4 tp", "solo 3 tp", "solo tre tp", "massimo tp",
     "massimo di tp", "numero di tp", "quanti tp copia", "quanti tp usa", "tp massimi", "max tp", "ignora gli altri tp",
     "tp in piu"],
     "Dal menu a tendina spunti quali TP del segnale copiare: tutti, solo i primi 3, solo il TP2… (con una posizione per ogni TP apre una posizione per ciascun TP scelto). Se il segnale non ha nessuno dei TP scelti uso il suo ultimo TP. Tutti spuntati = tutti i TP, anche TP6, TP7…"),
    ("lot_split", "Ripartizione del lotto tra i TP", GEAR, ["ripartizione", "ripartizione del lotto",
     "dividere il lotto", "percentuali dei tp", "lotto tra i tp", "split"],
     "Con «una posizione per ogni TP» dice quanta parte del lotto va a ogni TP (es. 50,30,20). Vuoto = parti uguali."),
    ("order_type_mode", "Tipo di ordine", NOGUI, ["tipo di ordine", "sempre a mercato", "ordine pendente",
     "ordini limit", "limit o mercato"], "Come nel segnale (mercato, limit o stop), sempre a mercato, oppure sempre "
     "pendente al prezzo di entrata."),
    ("max_entry_distance_points", "Distanza massima dall'entrata", NOGUI, ["distanza massima dall entrata",
     "troppo lontano dall entrata", "distanza massima"], "Se il prezzo è già più lontano di così dall'entrata del "
     "segnale non entra (0 = nessun controllo)."),
    ("skip_past_tp1", "Non entrare oltre il primo TP", TRADING + " → Entrata (o " + GEAR + ")", ["oltre il primo tp",
     "primo tp superato", "segnale in ritardo", "segnali in ritardo", "in ritardo", "tp gia superato",
     "superato il primo tp", "entrare oltre"],
     "Se quando arriva il segnale il prezzo ha già superato il primo TP, il segnale è in ritardo: il programma aspetta "
     "(per il tempo di attesa) che il prezzo torni prima del TP, altrimenti lo lascia perdere. MetaTrader comunque "
     "rifiuta le posizioni con il TP già superato. Vale anche per il Radar."),
    ("pending_expiry_min", "Scadenza degli ordini pendenti", NOGUI, ["scadenza", "ordini pendenti scadono",
     "scadenza ordini", "quanto dura un ordine pendente"], "Dopo quanti minuti un ordine limit/stop non eseguito si "
     "cancella da solo (0 = mai)."),
    ("no_sl_mode", "Segnali senza Stop Loss", TRADING + " → Entrata (o " + GEAR + ")", ["senza stop loss",
     "senza sl", "senza stop", "manca lo sl", "sl predefinito", "stop predefinito"],
     "Cosa fare con un segnale senza SL: ignorarlo, usare uno SL predefinito (in punti) o aprire senza SL (rischioso). "
     "Se il canale manda lo SL in un secondo messaggio, aspetta qualche minuto i livelli."),
    ("no_tp_mode", "Segnali senza Take Profit", NOGUI, ["senza tp", "senza take profit", "manca il tp",
     "tp predefinito"], "Aprire senza TP oppure con un TP predefinito (in punti)."),
    ("sl_adjust_points", "Stop Loss più largo di", TRADING + " → Entrata (o " + GEAR + ")", ["sl piu largo",
     "allarga lo sl", "stop piu largo", "sl piu lontano", "allargare lo stop", "sl diverso dal segnale",
     "sl piu largo del segnale"], "Sposta lo SL più lontano dall'entrata di questi punti rispetto al segnale (negativo "
     "= più vicino, 0 = come il segnale). Serve a non farsi chiudere per un soffio."),
    ("tp_adjust_points", "Take Profit anticipato di", TRADING + " → Entrata (o " + GEAR + ")", ["anticipa il tp",
     "tp anticipato", "tp piu vicino", "anticipare il tp"], "Avvicina il TP all'entrata di questi punti (più facile da "
     "prendere). Negativo = più lontano, 0 = come il segnale."),
    ("default_symbol", "Simbolo se il segnale non lo dice", NOGUI, ["simbolo predefinito", "simbolo di base",
     "segnale senza simbolo"], "Utile se il canale fa segnali solo su uno strumento (es. XAUUSD) senza scriverlo."),
    ("reverse", "Inverti i segnali", NOGUI, ["inverti", "invertire", "al contrario", "segnali invertiti",
     "fare il contrario"], "BUY diventa SELL e viceversa, con SL e TP predefiniti (quelli del canale non hanno più "
     "senso)."),
    ("direction_filter", "Direzioni ammesse", TRADING + " → Entrata (o " + GEAR + ")", ["solo buy", "solo sell",
     "solo i buy", "solo i sell", "direzioni", "direzione", "solo acquisti", "solo vendite"],
     "Copia tutti i segnali, oppure solo i BUY o solo i SELL."),
    ("zone_wait", "Aspetta il prezzo del segnale", TRADING + " → Entrata (o " + GEAR + ")", ["aspetta il prezzo",
     "attesa del prezzo", "aspettare il prezzo", "fascia di entrata", "fascia", "zona di entrata",
     "entra al prezzo del segnale", "prezzo del segnale"],
     "Se il prezzo è fuori dalla fascia del segnale (o lontano dal suo prezzo) aspetta che ci arrivi; se non arriva in "
     "tempo il segnale viene ignorato. Se il prezzo è già migliore (BUY più basso, SELL più alto) entra subito."),
    ("zone_wait_seconds", "Tempo massimo di attesa del prezzo", TRADING + " → Entrata (o " + GEAR + ")",
     ["quanto aspetta", "tempo di attesa", "tempo massimo di attesa", "secondi di attesa", "per quanto aspetta",
      "quanto tempo aspetta", "quanti secondi", "quanti minuti", "minuti di attesa", "quanto aspettare"],
     "Quanto aspettare che il prezzo rientri (vale anche per i segnali in ritardo e lo "
     "spread troppo alto). 0 = non aspetta."),
    ("zone_margin_points", "Margine dell'attesa del prezzo", TRADING + " → Entrata (o " + GEAR + ")",
     ["margine dell attesa", "margine della fascia", "margine di entrata", "margine del prezzo", "quanto lontano",
      "margine dell attesa del prezzo", "margine della zona"], "Quanto può essere lontano il prezzo dalla fascia (o dal prezzo) del segnale, dalla parte "
     "sfavorevole. Oro: 100 punti = 1 dollaro."),
    ("min_sl_distance_pips", "Distanza minima dallo Stop Loss", TRADING + " → Entrata (o " + GEAR + ")",
     ["distanza minima dallo stop", "distanza dallo sl", "troppo vicino allo sl", "vicino allo stop",
      "distanza minima"], "Se il prezzo è già a questa distanza dallo SL o meno, non entra: sarebbe un'operazione con "
     "pochissimo margine (1 pip = 10 punti)."),
    ("max_spread_points", "Spread massimo", TRADING + " → Entrata", ["spread massimo", "limite di spread",
     "limite allo spread"], "Se lo spread è più alto, aspetta (per il tempo di attesa) o non entra "
     "(0 = nessun controllo)."),
    ("ignore_duplicates", "Protezione dai messaggi doppi", TRADING + " → Entrata", ["doppi", "doppioni",
     "messaggi doppi", "segnali doppi", "segnale ripetuto", "stesso segnale due volte", "duplicati"],
     "Lo stesso segnale (stessi livelli) mandato più volte entro qualche minuto si copia una volta sola."),
    ("hours", "Orari di lavoro", TRADING + " → Orari", ["orari", "orario", "fascia oraria", "solo in certi orari",
     "a che ora copia", "di notte", "ore di lavoro", "la notte", "anche di notte", "copia di notte", "notte copia"], "Se acceso, fuori orario i segnali nuovi vengono ignorati (la "
     "gestione delle operazioni aperte continua). Ora del Mac."),
    ("days", "Giorni attivi", NOGUI, ["giorni attivi", "weekend", "sabato", "domenica", "quali giorni",
     "giorni della settimana"], "Nei giorni non attivi i segnali nuovi vengono ignorati."),
    ("symbols", "Simboli ammessi e bloccati", NOGUI, ["simboli ammessi", "simboli bloccati", "solo oro",
     "bloccare un simbolo", "strumenti ammessi", "solo l oro", "solo l argento", "solo alcuni simboli",
     "solo certi simboli", "solo un simbolo", "solo alcuni strumenti", "non copiare l oro", "escludere un simbolo"], "Con una lista di simboli ammessi copia solo quelli; i simboli "
     "bloccati non li copia mai."),
    ("symbol_aliases", "Nomi alternativi dei simboli", NOGUI, ["nomi alternativi", "alias", "nome del simbolo",
     "simbolo non trovato"], "Se il canale chiama uno strumento con un nome diverso dal tuo broker (es. GOLD → "
     "XAUUSD.m): di solito il programma lo trova da solo."),
    ("be_on_tp1", "Pareggio dopo il primo TP", TRADING + " → Gestione (o " + GEAR + ")",
     ["pareggio dopo il primo tp", "pareggio dopo tp1", "be dopo tp1", "pareggio automatico dopo il tp",
      "pareggio al tp1", "dopo il primo tp", "breakeven dopo tp1"],
     "Quando una posizione di un segnale chiude al TP, lo SL delle altre posizioni dello stesso segnale va a pareggio "
     "(all'entrata scritta dal canale)."),
    ("be_price", "Pareggio: dove va lo SL", TRADING + " → Gestione (o " + GEAR + ")", ["dove va lo sl",
     "pareggio dove", "dove mette lo sl", "prezzo del pareggio", "pareggio entrata canale", "pareggio al prezzo",
     "dove lo mette"],
     "Di base lo SL va esattamente al prezzo di entrata scritto dal canale, anche se il programma è entrato più su o "
     "più giù: così non chiudi a pareggio quando il canale è ancora dentro. Se il canale non ha scritto il prezzo, o il "
     "prezzo è già oltre, si usa l'entrata del programma e il registro dice perché. Il bottone «Pareggio» usa il "
     "prezzo del programma."),
    ("be_offset_points", "Margine del pareggio", TRADING + " → Gestione (o " + GEAR + ")", ["margine del pareggio",
     "pareggio piu", "offset del pareggio", "punti del pareggio", "pareggio con margine"],
     "Solo quando il pareggio va al prezzo del programma (bottone «Pareggio», o canale senza prezzo scritto): lo SL va "
     "all'entrata più questi punti, per coprire spread e commissioni."),
    ("be_after_points", "Pareggio automatico dopo X punti", TRADING + " → Gestione (o " + GEAR + ")",
     ["pareggio dopo x punti", "pareggio automatico dopo", "pareggio dopo punti", "pareggio automatico",
      "be automatico"], "Quando un'operazione guadagna questi punti, lo SL va a pareggio da solo (0 = no)."),
    ("trailing_points", "Trailing stop", TRADING + " → Gestione (o " + GEAR + ")", ["trailing", "trailing stop",
     "stop che segue", "segue il prezzo", "sl che segue"],
     "Quando un'operazione guadagna più di questi punti, lo SL la segue a questa distanza (si sposta solo in "
     "guadagno). 0 = spento."),
    ("tp_hit_action", "Quando il canale scrive «TP raggiunto»", TRADING + " → Gestione (o " + GEAR + ")",
     ["tp raggiunto", "tp preso", "tp hit", "quando scrive tp", "messaggio tp"],
     "Cosa fare quando il canale scrive «TP1 preso»: niente, SL a pareggio, chiudere una parte, o tutte e due."),
    ("follow_breakeven", "Segui il pareggio del canale", TRADING + " → Gestione (o " + GEAR + ")",
     ["segui il pareggio", "pareggio del canale", "breakeven del canale", "sl a pareggio del canale"],
     "Quando il canale scrive «SL a pareggio» (breakeven, BE, «SL all'entrata»), lo SL va a pareggio."),
    ("follow_move_sl", "Segui «sposta lo SL a …»", TRADING + " → Messaggi del canale (o " + GEAR + ")",
     ["sposta lo sl", "nuovo sl", "nuovo stop", "move sl", "sl a"], "Quando il canale scrive un nuovo SL, lo sposta."),
    ("follow_move_tp", "Segui «sposta il TP a …»", TRADING + " → Messaggi del canale (o " + GEAR + ")",
     ["sposta il tp", "nuovo tp", "move tp"], "Quando il canale scrive un nuovo TP, lo sposta."),
    ("follow_add_entry", "Segui «aggiungi un'entrata a …»", TRADING + " → Messaggi del canale (o " + GEAR + ")",
     ["aggiungi un entrata", "entrata in piu", "seconda entrata", "aggiungere", "re entry"],
     "Quando il canale scrive di aggiungere un'entrata a un prezzo, apre un'altra posizione dello stesso segnale."),
    ("protect_chatter", "Protezione dai messaggi che non sono istruzioni", TRADING + " → Messaggi del canale",
     ["protezione dai messaggi", "messaggi che non sono istruzioni", "commenti", "chiacchiere", "pubblicita",
      "racconti", "protezione"],
     "Commenti, racconti («ho chiuso a +50»), domande, riepiloghi dei risultati e pubblicità non diventano mai "
     "segnali né istruzioni. Le righe pubblicitarie in fondo a un segnale vero non lo bloccano."),
    ("updates_target", "Messaggi senza «rispondi»", NOGUI, ["senza rispondi", "senza risposta",
     "aggiornamenti senza risposta", "ultimo segnale o tutto il canale", "a quale segnale"],
     "Un messaggio di gestione che non risponde a un segnale («SL a pareggio») vale per l'ultimo segnale del canale "
     "(di base) o per tutte le sue posizioni. Se risponde a un segnale vale sempre per quello."),
    ("follow_edits", "Segui i messaggi modificati", NOGUI, ["messaggi modificati", "modifiche", "segnale modificato",
     "messaggio modificato", "se modifica", "corregge il segnale"],
     "Se il canale modifica un segnale già copiato, aggiorna SL e TP; se un messaggio modificato diventa un segnale, "
     "lo apre. Modifiche di messaggi vecchi (ore dopo) non chiudono niente."),
    ("follow_close", "Segui «chiudete»", NOGUI, ["segui chiudete", "chiudete del canale", "quando dice chiudete"],
     "Quando il canale scrive di chiudere, chiude le posizioni di quel segnale."),
    ("follow_partial", "Segui «chiudete metà»", NOGUI, ["chiudete meta", "chiusura parziale", "parziale",
     "chiudi meta"], "Quando il canale scrive di chiudere una parte, chiude quella percentuale (di base il 50%)."),
    ("follow_cancel", "Segui «cancellate l'ordine»", NOGUI, ["cancellate l ordine", "cancella l ordine",
     "annulla l ordine"], "Cancella gli ordini pendenti del segnale quando il canale lo dice."),
    ("notify_open", "Notifiche di apertura", NOTIFY, ["notifiche di apertura", "avviso quando apre",
     "notifica apertura", "messaggio quando apre"], "Un messaggio su Telegram per ogni operazione aperta."),
    ("notify_close", "Notifiche di chiusura", NOTIFY, ["notifiche di chiusura", "avviso quando chiude",
     "notifica chiusura"], "Un messaggio su Telegram per ogni operazione chiusa, con il risultato."),
    ("notify_summary", "Riepilogo della giornata", NOTIFY, ["riepilogo", "riepilogo della giornata",
     "resoconto della sera", "a che ora il riepilogo", "riepilogo serale", "quando arriva il riepilogo"],
     "Ogni sera il riepilogo della giornata (operazioni, risultato, conto). L'ora si sceglie nella pagina Notifiche o "
     "scrivendomi «riepilogo alle 21»."),
    ("notify_summary_format", "Riepilogo come video", NOTIFY, ["video", "riepilogo video", "video del riepilogo"],
     "Al posto del testo, un video animato della giornata (circa 20 secondi)."),
    ("streak_alert", "Avviso dopo 3 Stop Loss di fila", NOTIFY, ["3 sl di fila", "tre sl", "stop loss di fila",
     "avviso sl", "tre stop", "3 stop", "stop di fila", "sl di fila", "sl consecutivi", "stop consecutivi",
     "perdite di fila", "perdite consecutive", "3 perdite", "tre perdite"],
     "Se un canale prende 3 SL di fila controllo i dati e ti dico il motivo più probabile, "
     "con il pulsante per smettere di copiarlo."),
    ("notify_chat", "Rispondi quando gli scrivi", NOTIFY, ["rispondi", "risponde quando scrivo", "chat col bot"],
     "Se è spenta il bot non risponde ai tuoi messaggi (le notifiche arrivano lo stesso)."),
    ("hunter_auto", "Cacciatore di canali automatico", "Impostazioni → Radar", ["cacciatore", "cerca canali da solo",
     "canali nuovi da solo", "domenica cerca"], "La domenica cerca da solo canali nuovi, li prova col Radar e ti "
     "propone solo quelli buoni."),
    ("ai_bot", "AI nel bot di Telegram", "Impostazioni → Lettore AI", ["ai nel bot", "intelligenza artificiale nel bot",
     "ai risponde"], "Con una chiave (gratis) di Google Gemini o OpenAI, l'AI risponde alle domande più libere con "
     "tutti i dati del programma. Non fa mai azioni."),
    ("ai_enabled", "AI sui messaggi dei canali", "Impostazioni → Lettore AI", ["ai sui messaggi", "lettore ai",
     "ai legge i messaggi", "ai sui canali"], "L'AI aiuta a leggere i messaggi dei canali difficili da capire. Se è "
     "lenta resta spenta: li legge il programma da solo, subito."),
    ("mt5_auto_open", "Apri MetaTrader all'avvio", "Impostazioni → MetaTrader", ["apre metatrader da solo",
     "apertura automatica di metatrader", "metatrader all avvio", "riapre metatrader"],
     "All'avvio apre MetaTrader da solo e, se si chiude o si blocca, lo riapre."),
    ("slippage_points", "Avviso di scivolamento", NOGUI, ["avviso di scivolamento", "avviso slippage",
     "soglia dello slippage", "eseguito peggio"], "Se un'operazione viene aperta più di questi punti peggio del prezzo di un attimo prima, "
     "lo scrive nel registro (non annulla niente)."),
    ("paused", "Copia in pausa", "pulsante nella Home, oppure scrivimi «pausa» / «riprendi»", ["copia in pausa",
     "in pausa", "pausa"], "In pausa non apre segnali nuovi; le operazioni aperte continuano a essere gestite."),
]

_SEARCH = []
for _k, _label, _where, _words, _expl in SETTINGS:
    _SEARCH.append((_k, [stems(w) for w in _words + [_label]], [plain_words(w) for w in _words]))
# radici che compaiono in tante impostazioni («segnale», «canale», «messaggi», «prezzo»…): da sole non bastano a
# capire di quale impostazione si parla («il canale manda il segnale in due messaggi» non è «AI sui messaggi dei canali»)
_COUNT: dict = {}
for _k, _groups, _ph in _SEARCH:
    for _w in set().union(*_groups):
        _COUNT[_w] = _COUNT.get(_w, 0) + 1
_GENERIC = {w for w, n in _COUNT.items() if n >= 5}


def find_settings(text: str) -> list[tuple[float, str]]:
    """Le impostazioni di cui parla la domanda, con un punteggio (1 = nominata in modo chiaro; più frasi della stessa
    impostazione nella domanda = più sicuro)."""
    q = stems(text)
    t = " " + plain_words(text) + " ¦ " + clean(text) + " "
    out = []
    for k, groups, phrases in _SEARCH:
        best = 0.0
        hits = [ph for ph in phrases if ph and f" {ph} " in t]
        if hits:
            # la frase più lunga conta di più; ogni altra frase trovata aggiunge un po'
            best = max(1.0 + 0.05 * len(h.split()) for h in hits) + 0.1 * (len(set(hits)) - 1)
        for g in groups:
            if g and not g <= _GENERIC:
                hit = len(g & q) / len(g)
                if hit >= 0.99 and len(g) >= 2:
                    best = max(best, 0.95)
                elif hit >= 0.66 and len(g) >= 3:
                    best = max(best, 0.7)
        if best:
            out.append((best, k))
    return sorted(out, key=lambda x: -x[0])


def _days(v) -> str:
    names = ["lun", "mar", "mer", "gio", "ven", "sab", "dom"]
    v = list(v or [])
    if len(v) == 7:
        return "tutti i giorni"
    return ", ".join(names[i] for i in sorted(v) if 0 <= i < 7) or "nessuno"


def value_text(key: str, s: dict, ccy: str = "EUR") -> str:
    """Il valore attuale di un'impostazione, in parole."""
    on = lambda b: "acceso ✅" if b else "spento ❌"         # noqa: E731
    v = s.get(key)
    if key == "lot":
        return {"fixed": f"lotto fisso <b>{num(s['fixed_lot'])}</b> per posizione",
                "risk_percent": f"rischio <b>{num(s['risk_percent'], 1)}%</b> del saldo per segnale",
                "risk_money": f"rischio <b>{num(s['risk_money'])} {ccy}</b> per segnale"}.get(s["lot_mode"], s["lot_mode"])
    if key == "multi_tp_mode":
        return {"split": "una posizione per ogni TP", "first": "una posizione, solo il primo TP",
                "last": "una posizione, solo l'ultimo TP",
                "index": f"una posizione, solo il TP n° {s.get('tp_index', 1)}"}.get(v, str(v))
    if key in ("tp_pick", "max_tps"):
        pick = [int(x) for x in (s.get("tp_pick") or []) if str(x).isdigit()]
        if pick and not {1, 2, 3, 4, 5} <= set(pick):
            return ("<b>solo il TP" + str(pick[0]) + "</b>" if len(pick) == 1 else
                    "<b>solo i TP " + ", ".join(str(x) for x in sorted(pick)) + "</b>")
        if s.get("max_tps"):
            return f"<b>solo i primi {int(s['max_tps'])} TP</b>"
        return "tutti i TP del segnale"
    if key == "lot_split":
        return v or "parti uguali"
    if key == "order_type_mode":
        return {"as_signal": "come nel segnale", "market": "sempre a mercato",
                "limit": "sempre pendente al prezzo di entrata"}.get(v, str(v))
    if key == "no_sl_mode":
        return {"ignore": "ignora il segnale", "default": f"SL predefinito a {s.get('default_sl_points')} punti",
                "none": "apre senza SL (rischioso)"}.get(v, str(v))
    if key == "no_tp_mode":
        return {"open": "apre senza TP", "default": f"TP predefinito a {s.get('default_tp_points')} punti"}.get(v, str(v))
    if key == "direction_filter":
        return {"both": "BUY e SELL", "buy": "solo BUY", "sell": "solo SELL"}.get(v, str(v))
    if key == "be_price":
        return {"channel": "all'entrata scritta dal canale", "program": "al prezzo in cui è entrato il programma"}.get(
            v, str(v))
    if key == "tp_hit_action":
        return {"nothing": "non fa niente", "breakeven": "SL a pareggio", "partial":
                f"chiude il {s.get('tp_hit_partial_percent', 50)}%", "partial_be":
                f"chiude il {s.get('tp_hit_partial_percent', 50)}% e mette SL a pareggio"}.get(v, str(v))
    if key == "updates_target":
        return {"last_signal": "l'ultimo segnale del canale", "all_channel": "tutte le posizioni del canale"}.get(v, str(v))
    if key == "follow_partial":
        return on(v) + f" (se il canale non dice quanto: {s.get('partial_percent', 50)}%)"
    if key == "follow_add_entry":
        return on(v) + f" (al massimo {s.get('add_entry_max', 1)} per segnale)"
    if key == "zone_wait":
        return on(v) + (f" · aspetta fino a {s.get('zone_wait_seconds')} secondi, margine "
                        f"{s.get('zone_margin_points')} punti" if v else "")
    if key == "zone_wait_seconds":
        sec = int(v or 0)
        return (f"<b>{sec} secondi</b>" + (f" ({sec // 60} minuti)" if sec >= 120 else "")
                + ("" if s.get("zone_wait") else " (l'attesa del prezzo però è spenta: vale per i segnali in ritardo e "
                                                  "lo spread)"))
    if key == "zone_margin_points":
        return f"<b>{v} punti</b> (oro: {num((v or 0) / 100)} $)" + ("" if s.get("zone_wait") else
                                                                    " (l'attesa del prezzo è spenta)")
    if key == "min_sl_distance_pips":
        return f"<b>{v} pips</b>" if v else "nessun controllo"
    if key in ("max_spread_points", "max_entry_distance_points"):
        return f"<b>{v} punti</b>" if v else "nessun controllo"
    if key in ("sl_adjust_points", "tp_adjust_points", "be_offset_points"):
        return f"<b>{v} punti</b>" if v else "0 (come il segnale)" if key != "be_offset_points" else "0 punti"
    if key in ("be_after_points", "trailing_points"):
        return f"<b>{v} punti</b>" + (f" (passo {s.get('trailing_step_points')} punti)" if key == "trailing_points"
                                      and v else "") if v else "spento ❌"
    if key == "pending_expiry_min":
        return f"{v} minuti" if v else "mai"
    if key in ("daily_loss_limit", "daily_profit_target"):
        return f"<b>{num(v)} {ccy}</b>" if v else "nessuno"
    if key == "ignore_duplicates":
        return on(v) + (f" (entro {s.get('duplicate_window_min')} minuti)" if v else "")
    if key == "hours":
        return (f"acceso ✅ dalle {s.get('hours_start')} alle {s.get('hours_end')}" if s.get("hours_enabled")
                else "spento ❌ (copia a qualsiasi ora)")
    if key == "days":
        return _days(v)
    if key == "symbols":
        a, b = (s.get("allowed_symbols") or "").strip(), (s.get("blocked_symbols") or "").strip()
        return (f"ammessi: {_esc(a) if a else 'tutti'} · bloccati: {_esc(b) if b else 'nessuno'}")
    if key == "symbol_aliases":
        return _esc(" · ".join((v or "").split("\n"))) if v else "nessuno (li trova da solo)"
    if key == "notify_summary":
        return on(v) + (f" alle <b>{s.get('notify_summary_time', '22:00')}</b>" if v else "")
    if key == "notify_summary_format":
        return "video 🎬" if v == "video" else "testo"
    if key == "slippage_points":
        return f"{v} punti"
    if key in ("max_lot_per_trade", "max_total_lots"):
        return f"<b>{num(v)}</b>"
    if isinstance(v, bool):
        return on(v)
    if isinstance(v, (int, float)):
        return f"<b>{num(v) if isinstance(v, float) else v}</b>"
    return _esc(str(v)) if v not in (None, "") else "(vuoto)"


def _setting_keys(key: str) -> list[str]:
    """Le chiavi vere dietro una voce (per le personalizzazioni dei canali)."""
    return {"lot": ["lot_mode", "fixed_lot", "risk_percent", "risk_money"], "hours": ["hours_enabled", "hours_start",
            "hours_end"], "symbols": ["allowed_symbols", "blocked_symbols"],
            "tp_pick": ["tp_pick", "max_tps"]}.get(key, [key])


# ============================================================================ cosa fa il programma quando il canale…
def _yn(b) -> str:
    return "✅" if b else "❌ (spento: lo ignoro)"


def _beh_partial(s):
    return ("✂️ <b>Se il canale scrive «chiudete metà» / «chiudete una parte»</b>\n"
            f"Chiudo la parte che dice (se non lo dice il {s.get('partial_percent', 50)}%) delle posizioni di quel "
            f"segnale {_yn(s.get('follow_partial', True))}. Se nello stesso messaggio dice anche «SL a pareggio», sulla "
            f"parte che resta lo SL va all'entrata scritta dal canale {_yn(s.get('follow_breakeven', True))}.\n"
            "Se il messaggio risponde a un segnale vale per quello; altrimenti per "
            + value_text("updates_target", s) + ".\n"
            "<i>Con lotti piccoli (0,01) una posizione non si può dividere: in quel caso chiude intere alcune posizioni "
            "del segnale.</i>")


def _beh_close(s):
    return ("🛑 <b>Se il canale scrive «chiudete» / «close all» / «esci»</b>\n"
            f"Chiudo subito le posizioni di quel segnale {_yn(s.get('follow_close', True))} e cancello i suoi ordini "
            "in attesa. Se il messaggio risponde a un segnale vale solo per quello; altrimenti per "
            + value_text("updates_target", s) + ". Non tocca mai gli altri canali.\n"
            "Un «chiudete» arrivato ore dopo, o in un messaggio modificato molto tempo dopo, non chiude niente.")


def _beh_be(s):
    return ("⚖️ <b>Se il canale scrive «SL a pareggio» / «breakeven» / «SL all'entrata»</b>\n"
            f"Sposto lo SL {_yn(s.get('follow_breakeven', True))} "
            + ("<b>esattamente al prezzo di entrata scritto dal canale</b>, anche se il programma è entrato più su o "
               "più giù" if s.get("be_price", "channel") == "channel" else "al prezzo in cui è entrato il programma "
               f"(+ {s.get('be_offset_points', 0)} punti)")
            + ". «SL a +20 pips» = 20 pips oltre l'entrata del canale.\n"
            "Se il prezzo è già oltre quel livello (lì lo SL chiuderebbe subito) uso l'entrata del programma; se è "
            "oltre anche quella non tocco niente. Nel registro c'è sempre il perché.")


def _beh_move_sl(s):
    return ("🎯 <b>Se il canale scrive «nuovo SL a 2350» / «move SL to …»</b>\n"
            f"Sposto lo SL a quel prezzo {_yn(s.get('follow_move_sl', True))}, se ha senso: dalla parte giusta del prezzo "
            "(altrimenti chiuderebbe subito) e non troppo lontano (errore di battitura). «SL al TP1» = SL al prezzo del "
            "primo TP. Vale anche per gli ordini ancora in attesa.")


def _beh_move_tp(s):
    return ("🎯 <b>Se il canale scrive «nuovo TP a …»</b>\n"
            f"Sposto il TP {_yn(s.get('follow_move_tp', True))}, se è dalla parte giusta del prezzo. Con una posizione "
            "per ogni TP ognuna tiene il suo: «TP2 a …» cambia solo quella del TP2; un TP senza numero («Tp 4310», "
            "«nuovo TP 4330») non li rende mai tutti uguali: se è uno dei TP che ci sono già non cambio niente, se è "
            "nuovo cambio solo l'ultimo TP.")


def _beh_tp_hit(s):
    return ("✅ <b>Se il canale scrive «TP1 preso» / «TP hit»</b>\n"
            f"Con le tue impostazioni: <b>{value_text('tp_hit_action', s)}</b>. Le posizioni che hanno davvero preso "
            "il TP sono già chiuse da MetaTrader."
            + (" In più, quando una posizione chiude al TP, le altre dello stesso segnale vanno a pareggio (pareggio "
               "dopo il primo TP acceso)." if s.get("be_on_tp1") else ""))


def _beh_cancel(s):
    return ("🗑 <b>Se il canale scrive «cancellate l'ordine» / «not active»</b>\n"
            f"Cancello gli ordini in attesa di quel segnale {_yn(s.get('follow_cancel', True))}. Le posizioni già "
            "aperte restano.")


def _beh_edit(s):
    return ("✏️ <b>Se il canale modifica un messaggio</b>\n"
            f"Segui i messaggi modificati: {_yn(s.get('follow_edits', True))}. Se modifica un segnale già copiato "
            "aggiorno SL e TP; se un messaggio modificato diventa un segnale lo apro; se diventa un'istruzione diversa "
            "(per esempio «SL a pareggio») la eseguo. Un'istruzione già eseguita non si ripete e le modifiche fatte ore "
            "dopo non chiudono niente.")


def _beh_delete(_s):
    return ("🗑 <b>Se il canale cancella un messaggio</b>\n"
            "Non succede niente: le operazioni già aperte restano con il loro SL e TP. Il Radar i messaggi cancellati non "
            "li vede, quindi per un canale che cancella i segnali persi il Radar può sembrare migliore della realtà.")


def _beh_add(s):
    return ("➕ <b>Se il canale scrive «aggiungete un'entrata a 2345»</b>\n"
            f"Apro un'altra posizione dello stesso segnale a quel prezzo {_yn(s.get('follow_add_entry', False))} "
            f"(al massimo {s.get('add_entry_max', 1)} per segnale), con lo stesso SL e gli stessi TP: a mercato se il "
            "prezzo è già lì, altrimenti con un ordine in attesa che si cancella da solo quando il segnale finisce. Mai "
            "nella direzione opposta e mai oltre lo SL.")


def _beh_no_sl(s):
    return ("⚠️ <b>Se il segnale non ha lo Stop Loss</b>\n"
            f"Con le tue impostazioni: <b>{value_text('no_sl_mode', s)}</b>. Se il canale manda SL e TP in un secondo "
            "messaggio poco dopo, aspetto quei livelli e poi apro.")


def _beh_no_tp(s):
    return ("⚠️ <b>Se il segnale non ha il Take Profit</b>\n"
            f"Con le tue impostazioni: <b>{value_text('no_tp_mode', s)}</b>. «TP: 100/200 pips» va bene: li calcolo dal "
            "prezzo di entrata.")


def _beh_multi_tp(s):
    return ("🎯 <b>Se il segnale ha più TP (TP1, TP2, TP3…)</b>\n"
            f"Con le tue impostazioni: <b>{value_text('multi_tp_mode', s)}</b>"
            + (f", copiando {value_text('tp_pick', s)} (gli altri TP li ignoro)"
               if value_text('tp_pick', s) != "tutti i TP del segnale" else "")
            + (f", lotto diviso: {value_text('lot_split', s)}" if s.get("multi_tp_mode") == "split" else "") + "."
            + (" Quando la prima prende il TP, le altre vanno a pareggio." if s.get("be_on_tp1") else ""))


def _beh_late(s):
    return ("⏱ <b>Se il segnale arriva in ritardo (prezzo già oltre il primo TP)</b>\n"
            f"Non entrare oltre il primo TP: {value_text('skip_past_tp1', s)}. "
            + (f"Aspetto fino a {s.get('zone_wait_seconds')} secondi che il prezzo torni prima del TP, altrimenti lo "
               "lascio perdere." if s.get("skip_past_tp1", True) else "Entro lo stesso, ma MetaTrader rifiuta le "
               "posizioni con il TP già superato.")
            + " Il Radar fa lo stesso, così i canali che pubblicano in ritardo non sembrano migliori di come sono.")


def _beh_far(s):
    return ("📍 <b>Se il prezzo è lontano da quello del segnale</b>\n"
            f"Aspetta il prezzo del segnale: {value_text('zone_wait', s)}. "
            + ("Se il prezzo è dalla parte sfavorevole oltre il margine aspetto che rientri; se è già migliore (BUY più "
               "basso, SELL più alto) entro subito." if s.get("zone_wait") else
               "Entro subito al prezzo di mercato.")
            + f" Distanza minima dallo SL: {value_text('min_sl_distance_pips', s)}: più vicino di così non entro.")


def _beh_limit(s):
    return ("⏳ <b>Se il segnale è un ordine in attesa (BUY LIMIT, SELL STOP…)</b>\n"
            f"Tipo di ordine: {value_text('order_type_mode', s)}. L'ordine scade dopo "
            f"{value_text('pending_expiry_min', s)}. Se il prezzo l'ha già superato (MetaTrader lo rifiuterebbe) entro "
            "a mercato, solo se il prezzo è ancora tra lo SL e il primo TP. «Cancellate» lo toglie.")


def _beh_dup(s):
    return ("🔁 <b>Se il canale manda lo stesso segnale due volte</b>\n"
            f"Protezione dai doppi: {value_text('ignore_duplicates', s)}: lo stesso segnale (stessi livelli) lo copio una "
            "volta sola. Se cambia anche solo un TP è un segnale diverso.")


def _beh_two_channels(s):
    return ("🔁 <b>Se due canali mandano lo stesso segnale</b>\n"
            f"Protezione dai doppi: {value_text('ignore_duplicates', s)}. Vale anche tra canali diversi: se il segnale è "
            "identico (stesso strumento, direzione, entrata, SL e TP) lo copio una volta sola, dal canale che arriva prima. "
            "Se anche un solo livello è diverso sono due segnali e li apro tutti e due (occhio al rischio doppio: «Posizioni "
            "aperte al massimo» e «Posizioni per simbolo» mettono un limite).")


def _beh_market_closed(_s):
    return ("🌙 <b>Se il segnale arriva a mercato chiuso</b>\n"
            "MetaTrader non accetta operazioni a mercato chiuso: il segnale non viene copiato e nell'Attività trovi il "
            "motivo («mercato chiuso» o «nessuna quotazione»). Alla riapertura non lo riapro da solo, perché il prezzo nel "
            "frattempo è cambiato. Lo stesso vale nella pausa giornaliera dell'oro.")


def _beh_levels_later(s):
    if s.get("no_sl_mode", "ignore") == "ignore":
        return ("🧩 <b>Se SL e TP arrivano in un messaggio dopo il segnale</b>\n"
                "Molti canali scrivono «GOLD BUY NOW» e SL e TP poco dopo: aspetto fino a 3 minuti il messaggio con i "
                "livelli e poi apro con quelli. Se non arrivano, o arrivano più tardi, non apro niente (e lo vedi "
                "nell'Attività).")
    return ("🧩 <b>Se SL e TP arrivano in un messaggio dopo il segnale</b>\n"
            f"Segnale senza SL: {value_text('no_sl_mode', s)}. Quando poi il canale manda SL e TP li applico alle "
            "posizioni di quel segnale (nuovo SL, e il TP se è uno solo).")


def _beh_chatter(s):
    return ("🛡 <b>Se il canale scrive commenti, risultati o pubblicità</b>\n"
            f"Protezione dai messaggi che non sono istruzioni: {value_text('protect_chatter', s)}. «Ho chiuso a +50», "
            "«TP1 ✅✅ +100 pips», «Join VIP 👉 link», analisi e domande non diventano mai segnali né istruzioni. Una riga "
            "pubblicitaria in fondo a un segnale vero non lo blocca.")


def _beh_reply(s):
    return ("↩️ <b>Messaggi in risposta a un segnale</b>\n"
            "Se il messaggio del canale risponde a un segnale, vale solo per quel segnale. Se non risponde a niente vale "
            f"per {value_text('updates_target', s)}, solo dello stesso canale.")


BEHAVIOR = [  # (argomento nella domanda, risposta)
    (r"\b(mercato (e )?chiuso|a mercato chiuso|mercati chiusi|weekend|fine settimana|sabato|domenica)\b",
     _beh_market_closed),
    (r"\b(due|2|piu|diversi|altri|altro) canal\w*\b.*\b(stess\w*|ugual\w*|identic\w*)\b|\b(stess\w*|ugual\w*|identic\w*)"
     r"\b.*\b(due|2|piu|diversi) canal\w*\b", _beh_two_channels),
    (r"\b(sl e tp|sl tp|sl e il tp|livelli|stop e target|sl e target|stop loss e take profit)\b.*\b(dopo|secondo messaggio|"
     r"altro messaggio|messaggio dopo|separat\w*|in ritardo|piu tardi)\b|\b(due messaggi|messaggi separati|in due "
     r"messaggi|in un secondo messaggio)\b", _beh_levels_later),
    (r"\b(meta|parziale|parzial\w*|una parte|parte|percentual\w*|\d+ ?%|close half|secure|half)\b", _beh_partial),
    (r"\b(pareggio|break ?even|be|all entrata|risk free|sl all entrata|entry)\b", _beh_be),
    (r"\b(tp\d? (preso|raggiunto|hit|colpito|presi)|hit|raggiunto|preso il tp|tp ✅)\b", _beh_tp_hit),
    (r"\b(nuovo tp|sposta\w* (il )?tp|move tp|tp a \d|cambia\w* (il )?tp)\b", _beh_move_tp),
    (r"\b(nuovo sl|nuovo stop|sposta\w* (lo )?(sl|stop)|move sl|sl a \d|cambia\w* (lo )?(sl|stop))\b", _beh_move_sl),
    (r"\b(cancell\w* (l )?ordin\w*|annull\w*|not active|non attivo|cancel)\b", _beh_cancel),
    (r"\b(modific\w*|edit\w*|corregg\w*|corrett\w*|cambia il messaggio)\b", _beh_edit),
    (r"\b(cancell\w* (il |un )?(messaggio|segnale)|elimin\w*|cancella i messaggi|cancella i segnali)\b", _beh_delete),
    (r"\b(aggiung\w*|seconda entrata|re ?entry|add entry|entrata in piu|buy more|sell more)\b", _beh_add),
    (r"\b(chiudete|chiudi|chiude|chiusura|close|esci|uscite|chiudere)\b", _beh_close),
    (r"\bsenza (lo )?(sl|stop)\b|\bnon ha (lo )?(sl|stop)\b|\bmanca (lo )?(sl|stop)\b", _beh_no_sl),
    (r"\bsenza (il )?(tp|take)\b|\bnon ha (il )?(tp|take)\b|\bmanca (il )?(tp|take)\b", _beh_no_tp),
    (r"\b(piu tp|tanti tp|diversi tp|tp multipl\w*|\d tp|tp1 tp2|piu take)\b", _beh_multi_tp),
    (r"\b(ritardo|gia (superato|passato|oltre)|in ritardo|tardi)\b", _beh_late),
    (r"\b(limit|pendent\w*|buy stop|sell stop|in attesa)\b", _beh_limit),
    (r"\b(doppi\w*|ripet\w*|due volte|stesso segnale)\b", _beh_dup),
    (r"\b(commento|commenti|pubblicit\w*|chiacchier\w*|spam|risultati|racconta)\b", _beh_chatter),
    (r"\b(prezzo (lontano|diverso)|lontano dal prezzo|fuori dalla fascia|fascia|zona)\b", _beh_far),
    (r"\b(rispond\w*|risposta|reply)\b", _beh_reply),
]
_CHANNEL_SAYS = re.compile(r"\b(canale|segnale|messaggio|canali|scrive|scrivono|dice|dicono|manda|mandano|mette|"
                           r"modifica|cancella|pubblica)\b")


_KIND_BEH = {"breakeven": _beh_be, "move_sl": _beh_move_sl, "move_tp": _beh_move_tp, "add_entry": _beh_add,
             "close": _beh_close, "partial": _beh_partial, "cancel": _beh_cancel, "tp_hit": _beh_tp_hit,
             "levels": _beh_levels_later}


def instant_applies(s: dict, r: dict) -> bool:
    """«GOLD BUY NOW» senza livelli con «entra subito» acceso (come Engine.process)."""
    return r.get("kind") == "signal" and r.get("sl") is None and not r.get("sl_pips") \
        and s.get("no_sl_mode", "ignore") == "ignore" and not s.get("reverse") and s.get("instant_entry", True) \
        and not r.get("tps") and not r.get("tp_pips") and r.get("order_type", "market") == "market" \
        and r.get("sl_invalid") is None and r.get("tp_invalid") is None


def kind_answer(kind: str, s: dict, r: dict | None = None, text: str = "") -> str | None:
    """«Prova un messaggio» sul bot: cosa farebbe il programma con questo tipo di messaggio, con le impostazioni s
    (per i segnali lo dice già il calcolo degli ordini)."""
    r = r or {}
    unknown = ("non riconosco lo strumento del segnale. Se il tuo broker lo chiama in un altro modo, aggiungilo in "
               "Impostazioni → Orari e simboli → Nomi alternativi.")
    if kind == "signal":
        if not r.get("symbol"):
            return "niente: " + unknown
        if instant_applies(s, r):
            return ("entrerei subito a mercato con uno SL provvisorio (la distanza tipica tra entrata e SL degli ultimi "
                    "segnali del canale, o lo SL predefinito) e senza TP; quando il canale manda il segnale completo "
                    "metterei il SUO SL e i SUOI TP sulle stesse posizioni, senza aprirne altre.")
        if r.get("sl") is None and not r.get("sl_pips") and s.get("no_sl_mode", "ignore") == "ignore" \
                and not s.get("reverse"):
            from .parser import LEVELS_WAIT          # come Engine.process: «GOLD BUY NOW», poi SL e TP
            return (f"dal vivo non lo scarterei subito: molti canali mandano SL e TP nel messaggio dopo, quindi "
                    f"aspetterei fino a {LEVELS_WAIT // 60} minuti quei livelli e poi aprirei con quelli. Se non "
                    "arrivano, niente.")
        return None
    if kind == "none":
        if re.search(r"(?i)\b(buy|sell|long|short|compra|vendi)\b", text) and \
                re.search(r"(?i)\b(sl|tp\d?|stop|take|target)\b", text):
            return "niente: sembra un segnale, ma non lo riconosco come tale. Probabilmente " + unknown
        return ("niente: non è un segnale né un'istruzione" + (" (la protezione dai messaggi che non sono istruzioni "
                                                               "è accesa)" if s.get("protect_chatter", True) else "")
                + ".")
    if kind == "ignore":
        return f"niente: {_esc(r.get('info') or 'messaggio da ignorare')}."
    if r.get("at_tp") and kind in ("breakeven", "partial", "close"):
        from .parser import describe
        what = describe(dict(r, at_tp=None)).replace("Gestione: ", "")
        return (f"non subito: lo ricorderei sul segnale aperto e lo farei quando il prezzo arriva al suo TP{r['at_tp']} "
                f"({_esc(what)}). Se la posizione di quel TP si chiude da sola lì, la presa di profitto è già fatta.")
    if kind == "close_at":
        lv = r.get("new_sl")
        return (f"metterei la chiusura a {lv:g} su tutte le posizioni del canale: se è dalla parte della perdita diventa "
                "lo SL (solo se è più stretto di quello che c'è), se è dalla parte del profitto diventa il TP. Così si "
                "chiude tutto lì anche a programma chiuso." if lv is not None else None)
    if kind == "partial" and r.get("worst"):
        n = r.get("worst_n")
        return ((f"chiuderei le {n} posizioni peggiori del segnale" if n else
                 "chiuderei circa metà delle posizioni del segnale, partendo dalle peggiori (BUY: entrate più alte; "
                 "SELL: più basse; a parità quelle col TP più vicino); con una sola posizione ne chiuderei metà")
                + (" e metterei lo SL a pareggio sulle altre." if r.get("also_breakeven") else "."))
    fn = _KIND_BEH.get(kind)
    if fn is None:
        return None
    try:
        txt = fn(s)
    except Exception:   # noqa: BLE001 - una spiegazione in meno, non un errore
        return None
    body = txt.split("\n", 1)[1] if "\n" in txt else txt
    if "risponde a un segnale" in body:
        return body
    return (body + " Vale solo per le operazioni di quel canale: se il messaggio risponde a un segnale solo per quello, "
            f"altrimenti per {value_text('updates_target', s)}.")


def behavior_answer(t: str, s: dict) -> str | None:
    """«Cosa succede se il canale scrive chiudete metà?» → cosa fa il programma, con le impostazioni attuali."""
    if not HYPO.search(t) and not _any(t, r"\b(come (gestisc\w*|fa con|tratta)|cosa fa con|che fa con)\b"):
        return None
    if not _CHANNEL_SAYS.search(t):
        return None
    for pat, fn in BEHAVIOR:
        if re.search(pat, t):
            return fn(s)
    return None


# ============================================================================ funzioni del programma
FEATURES = [  # (domanda, risposta); {…} = valori del momento
    (r"\bradar\b.*\b(affidabil\w*|preciso|precisa|giusto|sbaglia\w*|vero|veri|credere|fidarmi|realistic\w*)\b|"
     r"\b(affidabil\w*|preciso|fidarmi)\b.*\bradar\b",
     "📡 <b>Quanto è affidabile il Radar</b>\nRigioca i messaggi veri del canale sui prezzi veri al minuto di MetaTrader, con le "
     "TUE impostazioni, come farebbe la copia: spread storico, posizioni che MetaTrader rifiuterebbe (TP già superato), "
     "segnali in ritardo, attesa del prezzo, pareggi, chiusure del canale. Limiti: i messaggi cancellati dal canale non "
     "li vede e quelli modificati li vede già modificati; dentro il minuto il percorso del prezzo è stimato. Con pochi "
     "segnali (meno di 20-30) il risultato dice poco. È una simulazione: non apre niente."),
    (r"\bradar\b.*\b(cos e|che cos\w*|come funziona|a cosa serve|come si usa|come lo uso|spiegami|cosa fa)\b|"
     r"\b(cos e|cosa fa|a cosa serve|come funziona)\b.*\bradar\b",
     "📡 <b>Il Radar</b>\nRilegge i messaggi passati di un canale (anche uno che non copi) e simula cosa sarebbe successo "
     "copiandolo, sui prezzi veri di MetaTrader e con le tue impostazioni: operazioni, vinte e perse, guadagno con il "
     "lotto che scegli, calo massimo. Nell'app: Impostazioni → Radar → scegli il canale → «Aggiorna». Da qui: «analizza "
     "NOME col radar», «cosa dice il radar?». Non apre niente."),
    (r"\b(migliora impostazioni|ottimizzator\w*|ottimizzazion\w*)\b.*\b(cos e|come funziona|a cosa serve|affidabil\w*|"
     r"cosa fa|spiegami|come si usa)\b|\b(cos e|cosa fa|come funziona|a cosa serve)\b.*\bmigliora impostazioni\b",
     "🔧 <b>Migliora impostazioni</b>\nPrende i dati dell'ultimo Radar del canale e prova migliaia di combinazioni "
     "(TP, pareggio, attesa del prezzo, margine, SL più largo, trailing…). Le prova sui mesi vecchi e le controlla su quelli "
     "mai visti, e scarta quelle che vincono solo per fortuna. Ti propone la consigliata (equilibrio), quella che "
     "guadagna di più e la più tranquilla; le applichi tu, solo a quel canale. Scrivimi «migliora le impostazioni di "
     "NOME»."),
    (r"\b(cacciatore|cerca canali|canali nuovi)\b.*\b(cos e|come funziona|a cosa serve|cosa fa|spiegami)\b|"
     r"\b(cos e|come funziona|a cosa serve)\b.*\bcacciatore\b",
     "🔎 <b>Il cacciatore di canali</b>\nCerca canali di segnali nuovi (simili ai tuoi, nominati dai tuoi, e con la ricerca "
     "di Telegram in più lingue), fa un controllo veloce e poi il Radar completo sui migliori; ti propone solo quelli che "
     "avrebbero guadagnato, anche con impostazioni su misura. Non si iscrive a niente da solo. Scrivimi «cerca canali "
     "nuovi»."),
    (r"\b(canali insieme|combinazion\w* di canali|combinare (i )?canali)\b",
     "🧩 <b>Canali insieme</b>\nProva col Radar le combinazioni dei tuoi canali (cosa sarebbe successo copiandoli insieme, "
     "con i limiti di posizioni aperte) e ti dice quali funzionano meglio insieme. Scrivimi «quali canali funzionano "
     "meglio insieme?»."),
    (r"\b(vocal\w*|audio|messaggio vocale|parlare)\b.*\b(posso|funzion\w*|capisci|mandare|mando|come)\b|"
     r"\b(posso|si puo)\b.*\bvocal\w*\b",
     "🎙 <b>Vocali</b>\nSì: mandami un vocale (fino a 2 minuti) e lo ascolto sul Mac, senza servizi esterni, poi ti rispondo "
     "come se l'avessi scritto. La prima volta preparo l'ascolto (qualche minuto). Le azioni chiedono sempre conferma."),
    (r"\b(screenshot|schermata|screen)\b.*\b(come|posso|funziona|cos e)\b",
     "📸 <b>Screenshot di MetaTrader</b>\nScrivimi «screenshot» (o «screenshot dell'oro a 5 minuti»): ti mando la schermata "
     "vera di MetaTrader; «in diretta» la aggiorna ogni 5 secondi per 5 minuti."),
    (r"\bpausa\b.*\b(un solo canale|solo un canale|un canale|singolo canale|quel canale|canale)\b|"
     r"\b(fermare|smettere di copiare|non copiare piu)\b.*\b(un canale|solo un canale|quel canale|un solo canale)\b",
     "⏸ <b>Pausa di un solo canale</b>\nNell'app: Impostazioni → Telegram → ⚙ accanto al canale → «Copia in pausa». Non apro "
     "più segnali nuovi di quel canale; le operazioni già aperte continuano a essere gestite e il Radar lo osserva lo "
     "stesso. Dopo l'avviso «3 SL di fila» c'è anche il pulsante qui su Telegram. Per riprendere: «riprendi»."),
    (r"\b(prova un messaggio|provare un messaggio|testare un messaggio|come legge|come capisce i messaggi|come leggi)\b",
     "🧪 <b>Prova un messaggio</b>\nAnche qui: scrivimi «prova:» seguito dal messaggio (o «prova per NOME: …» per usare "
     "le impostazioni di un canale), oppure <b>inoltrami</b> il messaggio direttamente dal canale. Ti dico come lo leggo "
     "(segnale, SL, TP, istruzione…) e cosa farei, senza aprire niente. Nell'app: Impostazioni → «Prova un messaggio»."),
    (r"\b(registro|attivita|log)\b.*\b(dove|vedo|trovo|guardo|leggo)\b|\bdove (vedo|trovo) (cosa ha fatto|i messaggi)\b",
     "📜 <b>Cosa ha fatto il programma</b>\nNell'app, nella Home, l'Attività mostra ogni messaggio dei canali, come l'ha letto "
     "e cosa ha fatto (aperto, ignorato e perché). Da qui: «ultimi segnali», «perché non ha copiato?»."),
    (r"\b(mac|computer|pc)\b.*\b(spengo|spento|spegne|dorme|dormire|stop|sospensione|stand ?by|chiudo|chiuso|riavvio)\b|"
     r"\b(spengo|spegnere|chiudo) (il )?(mac|computer|pc)\b",
     "💻 <b>Se spegni il Mac (o va in stop)</b>\nLe operazioni già aperte sono al sicuro: SL e TP sono su MetaTrader, sul "
     "server del broker, e si chiudono da soli. Però finché il Mac è spento il programma non copia i segnali nuovi e non "
     "esegue i messaggi dei canali (pareggio, chiudete…). Quando riaccendi riparte da solo, ma i messaggi arrivati nel "
     "frattempo non li esegue. Conviene tenere il Mac acceso e non in stop (Impostazioni di Sistema → Batteria/Risparmio "
     "energia)."),
    (r"\b(metatrader|mt5)\b.*\b(chiudo|chiuso|chiudere|spengo|spento)\b|\b(chiudo|chiudere|spengo) (metatrader|mt5)\b",
     "📉 <b>Se chiudi MetaTrader</b>\nLe operazioni aperte restano sul server del broker con SL e TP. Senza MetaTrader però il "
     "programma non può aprire né gestire niente. Se «Apri MetaTrader all'avvio» è acceso lo riapre da solo."),
    (r"\b(consum\w*|pesante|rallent\w*|batteria|cpu|memoria)\b",
     "🪶 <b>Quanto consuma</b>\nPoco: aspetta i messaggi di Telegram e legge lo stato di MetaTrader qualche volta al secondo. I "
     "calcoli pesanti (Radar, Migliora impostazioni, cacciatore) girano a priorità bassa solo quando li chiedi (o la "
     "domenica per il cacciatore), e la copia dei segnali ha sempre la precedenza."),
    (r"\b(costa|costo|costi|pagare|pago|pagamento|abbonament\w*|gratis|gratuit\w*)\b(?!.*\b(oro|gold|prezzo dell)\b)",
     "🆓 <b>Costi</b>\nIl programma è tuo e gratis: niente abbonamenti. Gli unici costi sono quelli del broker (spread, "
     "commissioni, swap). L'AI è facoltativa e con la chiave gratuita di Google Gemini non paghi niente."),
    (r"\bconto (reale|vero)\b|\bsoldi veri\b",
     "💼 <b>Conto reale</b>\nSì, funziona anche sul conto reale. Per sicurezza le aperture sul reale sono bloccate finché non "
     "accendi «Consenti conto reale» (Impostazioni → Trading → Modalità). Prima prova sul demo e guarda il Radar dei "
     "canali; parti con un lotto piccolo."),
    (r"\b(piu conti|due conti|altro conto|un secondo conto|piu metatrader|due metatrader)\b",
     "👥 <b>Più conti</b>\nIl programma lavora con il MetaTrader collegato (un conto alla volta). Per cambiare conto basta "
     "accedere all'altro conto in MetaTrader: il programma usa quello."),
    (r"\b(lingu\w*|inglese|arabo|spagnolo|russo|hindi)\b",
     "🌍 <b>Lingue</b>\nCapisce i segnali e i messaggi dei canali in italiano, inglese e nelle lingue più usate dai canali "
     "di segnali (spagnolo, portoghese, francese, tedesco, arabo…). Per i canali più strani c'è il Lettore AI."),
    (r"\b(quanti canali|piu canali|tanti canali)\b.*\b(posso|massimo|copiare|seguire)\b",
     "📡 <b>Quanti canali</b>\nQuanti vuoi: ogni canale si copia con le sue impostazioni (⚙). Più canali = più operazioni "
     "insieme: controlla i limiti di posizioni aperte e prova «quali canali funzionano meglio insieme?»."),
    (r"\b(come (aggiungo|metto|copio|seguo) (un |il )?canale|aggiungere un canale|copiare un canale nuovo)\b",
     "➕ <b>Aggiungere un canale</b>\nImpostazioni → Telegram: accendi l'interruttore «Copia» accanto al canale (devi "
     "esserci iscritto con il tuo Telegram; se non lo vedi premi «Aggiorna elenco»). Le scelte si salvano subito. Prima "
     "di copiarlo guardalo col Radar."),
    (r"\b(come (tolgo|rimuovo|smetto di copiare|elimino) (un |il )?canale|togliere un canale)\b",
     "➖ <b>Togliere un canale</b>\nImpostazioni → Telegram: spegni «Copia» accanto al canale (o 🗑 per toglierlo dall'elenco). "
     "Le sue operazioni aperte restano e continuano a essere gestite."),
    (r"\b(crypto|cripto\w*|bitcoin|btc|eth|ethereum|indic[ei]|nasdaq|us30|us100|dax|ger40|petrolio|oil|forex|valut\w*|"
     r"azion[ei]|argento|silver|strumenti|coppie|eurusd|gbpusd)\b.*\b(copia|copiare|copi|funziona|si puo|posso|anche|"
     r"supporta|legge|capisce|va bene)\b|\b(copia|copiare|funziona|supporta|legge|capisce)\b.*\b(crypto|cripto\w*|"
     r"bitcoin|btc|eth|indic[ei]|nasdaq|us30|dax|petrolio|forex|valut\w*|azion[ei]|argento|silver|altri strumenti)\b",
     "🌐 <b>Quali strumenti copia</b>\nTutti quelli che il tuo broker ha su MetaTrader 5: oro e argento, valute (EURUSD…), "
     "indici (US30, NAS100, GER40…), petrolio e crypto (BTCUSD, ETHUSD, se il broker le offre). Il nome lo trova da solo "
     "anche se il canale lo scrive diverso (GOLD → XAUUSD.m); se uno strumento non c'è lo dice nell'Attività. Per copiare "
     "solo alcuni strumenti o bloccarne uno ci sono i simboli ammessi e bloccati."),
    (r"\b(impostazion\w*|regol\w*) (per|di un|del|dei|diverse per|separate per|personalizzat\w* per) (ogni |singol\w* |"
     r"un |ciascun )?canal\w*\b|\b(ogni canale|canale per canale|ciascun canale)\b.*\b(impostazion\w*|divers\w*|lott\w*|"
     r"regol\w*)\b",
     "⚙️ <b>Impostazioni per canale</b>\nOgni canale può avere le sue: Impostazioni → Telegram → ⚙ accanto al canale. Lì "
     "cambi lotto o rischio, più TP, pareggio, attesa del prezzo, «Non entrare oltre il primo TP», trailing… e «Copia in "
     "pausa». Quello che non cambi resta come nelle impostazioni generali. «Migliora impostazioni» applica i suoi "
     "consigli proprio lì. Chiedimi «che impostazioni ha NOME?»."),
    (r"\b(risultat\w*|pips|guadagn\w*|profitt\w*|numeri)\b.*\b(divers\w*|meno|non tornano|non corrispond\w*|piu bass\w*|"
     r"peggior\w*)\b.*\b(canal\w*|miei|mio|io)\b|\bcanal\w*\b.*\b(dice|scrive|dichiara|fa vedere|mostra|pubblica)\b.*\b("
     r"pips|guadagn\w*|risultat\w*|vint\w*)\b.*\b(io|miei|mio|meno|divers\w*|invece)\b",
     "📊 <b>Perché i tuoi risultati sono diversi da quelli del canale</b>\n"
     "• Il canale conta i pips dal SUO prezzo di entrata, spesso fino al TP più lontano; tu entri qualche secondo dopo, "
     "al prezzo vero e con lo spread.\n"
     "• Molti canali non contano gli SL presi o cancellano i segnali andati male: il Radar invece li rigioca tutti sui "
     "prezzi veri.\n"
     "• Con «una posizione per ogni TP» una parte chiude al TP1: incassi meno del «+150 pips» del TP3.\n"
     "• Segnali in ritardo, attesa del prezzo e distanza minima dallo SL ti fanno saltare segnali che il canale conta.\n"
     "• Commissioni e swap del broker.\n"
     "Per i numeri veri: «quanto ho fatto con NOME?» e il Radar del canale."),
    (r"\b(foto|immagin\w*|fotografi\w*)\b.*\b(canal\w*|segnal\w*|legge|leggi|capisc\w*|copia\w*|mand\w*)\b|"
     r"\b(segnal\w*|canal\w*)\b.*\b(in foto|come foto|con la foto|solo foto|immagin\w*)\b",
     "📷 <b>Segnali in foto</b>\nLeggo il testo dei messaggi, compresa la didascalia sotto una foto. Il contenuto "
     "dell'immagine invece no: se il canale manda il segnale solo come immagine, senza testo, non viene copiato."),
    (r"\b(windows|mt4|metatrader 4|vps|linux)\b|\b(telefono|cellulare|iphone|android|smartphone)\b.*\b(posso|funziona|"
     r"usare|uso|app|installare|copiare)\b",
     "💻 <b>Dove funziona</b>\nIl programma gira sul Mac, collegato a MetaTrader 5 (non MetaTrader 4: il ponte è per MT5). "
     "Dal telefono usi questo bot: domande, notifiche, pausa, chiusure, grafici e screenshot."),
    (r"\b(veloc\w*|quanto ci mette|quanto tempo ci mette|in quanto tempo|ci mette tanto|e lento|lenta a)\b.*\b(copia\w*|"
     r"apr\w*|entra\w*|segnal\w*|eseg\w*|ordin\w*)\b|\b(copia\w*|apr\w*|entra\w*)\b.*\b(veloc\w*|quanto ci mette|"
     r"in quanto tempo)\b",
     "⚡ <b>Velocità</b>\nAppena il messaggio arriva su Telegram lo leggo e mando l'ordine a MetaTrader: di solito meno "
     "di un secondo, più il tempo del broker. Con il Lettore AI acceso solo i messaggi difficili aspettano l'AI (qualche "
     "secondo): i segnali chiari partono subito. Se nel frattempo il prezzo si è mosso, l'Attività lo segna come "
     "scivolamento."),
    (r"\b(bottone|pulsante|tasto) (del |di )?(pareggio|break ?even|be)\b|\b(pareggio|break ?even)\b.*\b(bottone|pulsante|"
     r"tasto)\b",
     lambda s: ("⚖️ <b>Il bottone «Pareggio»</b>\nNella Home, sotto le operazioni aperte: «Pareggio» a sinistra vale per "
                "quelle selezionate, a destra per tutte. Sposta lo SL al prezzo di entrata del programma più "
                f"{value_text('be_offset_points', s)} (il margine del pareggio, per coprire spread e commissioni), solo "
                "se il prezzo è già oltre. Qui su Telegram: «metti a pareggio» (chiedo conferma). Il pareggio deciso dal "
                "canale invece va all'entrata scritta dal canale.")),
]


def feature_answer(t: str, s: dict | None = None) -> str | None:
    for pat, ans in FEATURES:
        if re.search(pat, t):
            return ans(s or {}) if callable(ans) else ans
    return None


# ============================================================================ ricerca libera (l'ultima possibilità)
def _doc_stems(text: str) -> set:
    return {_stem(w) for w in plain_words(_plain(text)).split() if w not in _STOP and len(w) > 2}


_INDEX: tuple | None = None


def _index():
    """Tutto quello che so (impostazioni, cosa succede se…, funzioni, parole del trading) come elenco di radici, con il
    peso delle parole rare (una parola che compare dappertutto, come «prezzo», conta poco)."""
    global _INDEX
    if _INDEX is None:
        from . import knowledge
        from .settings import DEFAULTS
        base = dict(DEFAULTS)
        docs = []
        for key, label, _where, words, expl in SETTINGS:
            docs.append((_doc_stems(" ".join([label, label] + words + [expl])), ("setting", key)))
        for i, (_pat, fn) in enumerate(BEHAVIOR):
            try:
                docs.append((_doc_stems(fn(base)), ("behavior", i)))
            except Exception:   # noqa: BLE001
                continue
        for i, (_pat, ans) in enumerate(FEATURES):
            try:
                docs.append((_doc_stems(ans(base) if callable(ans) else ans), ("feature", i)))
            except Exception:   # noqa: BLE001
                continue
        for i, (aliases, title, text) in enumerate(knowledge.TERMS):
            docs.append((_doc_stems(" ".join(list(aliases) + [title, title, text])), ("term", i)))
        df: dict = {}
        for st, _ref in docs:
            for w in st:
                df[w] = df.get(w, 0) + 1
        n = len(docs)
        _INDEX = (docs, {w: math.log((n + 1) / (c + 0.5)) for w, c in df.items()})
    return _INDEX


def search(text: str, min_score: float = 0.55):
    """L'argomento più vicino alla domanda: (punteggio, (tipo, chiave)) oppure None se niente è abbastanza vicino.
    Servono almeno due parole in comune e la maggior parte del «peso» della domanda."""
    docs, idf = _index()
    q = {w for w in stems(text) if w in idf}
    if len(q) < 2:
        return None
    qw = sum(idf[w] for w in q)
    scored = []
    for st, ref in docs:
        ov = q & st
        if len(ov) < 2:
            continue
        scored.append((sum(idf[w] for w in ov) / qw, -len(st), ref))   # a pari punteggio: l'argomento più specifico
    if not scored:
        return None
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    best = scored[0]
    # tre o più argomenti ugualmente vicini: la domanda è troppo generica, meglio chiedere che indovinare
    if best[0] < min_score or sum(1 for x in scored if x[0] >= best[0] - 0.03) > 2:
        return None
    return best[0], best[2]


# ============================================================================ risposte con i dati
class QA:
    """Risponde alle domande precise usando l'assistente (dati di MetaTrader, registro, Radar)."""

    def __init__(self, assistant):
        self.a = assistant

    @property
    def eng(self):
        return self.a.engine

    # ------------------------------------------------------------ comuni
    def _cid(self, name: str):
        eng = self.eng
        for cid, n in eng.channels.items():
            if n == name:
                return cid
        for c in eng.settings.get().get("radar_channels", []):
            if c.get("name") == name and c.get("id"):
                return int(c["id"])
        for c in eng.settings.get().get("tg_channels", []) or []:
            if isinstance(c, dict) and c.get("name") == name and c.get("id"):
                return int(c["id"])
        return None

    def _settings(self, text: str) -> tuple[dict, str | None]:
        chans = find_channels(text, self.a._channel_names())
        if chans:
            cid = self._cid(chans[0])
            if cid is not None:
                return self.eng.settings_for(cid), chans[0]
        return self.eng.settings.get(), None

    def _ccy(self) -> str:
        return self.a._ccy()

    async def answer(self, text: str):
        """Il testo della risposta, True se ha già risposto da sé, None se non è una domanda di questo tipo."""
        t = clean(text)
        if not t or len(t) < 3:
            return None
        q = is_question(text)
        t = both(text)
        handlers = (self._problems, self._ai, self._behavior, self._features, self._why_be, self._why_custom,
                    self._journal, self._advice, self._positions, self._trades, self._setting)
        if understand(text) in DANGER | {"change_settings", "notify_control"}:
            # un comando («non mandarmi le notifiche», «cambia il lotto», «chiudi la sell») resta un comando: qui solo
            # le spiegazioni che non possono essere comandi («cosa succede se il canale scrive chiudete?», «perché…»)
            handlers = (self._behavior, self._features, self._why_be, self._why_custom)
        for fn in handlers:
            out = await fn(text, t, q)
            if out:
                return out
        return None

    # ------------------------------------------------------------ problemi
    async def _problems(self, text, t, q):
        eng = self.eng
        s = eng.settings.get()
        st = eng.status_snapshot()
        if _any(t, r"\b(metatrader|mt5|mt 5|ponte|bridge|algo trading)\b") and _any(
                t, r"\b(non|problem\w*|errore|scollegat\w*|si colleg\w*|collega\w*|va|funzion\w*|connett\w*|rosso)\b") \
                and not _any(t, r"\b(chiudo|chiuso|chiudere|spengo|spento)\b"):
            if st["mt5"]:
                return ("✅ <b>Adesso MetaTrader è collegato</b> e funziona. Se ogni tanto si scollega: lascia MetaTrader "
                        "aperto con TelegramBridge sul grafico e Algo Trading acceso (verde); «Apri MetaTrader all'avvio» "
                        "(Impostazioni → MetaTrader) lo riapre da solo se si chiude o si blocca.")
            return ("🔧 <b>MetaTrader non è collegato. Cosa fare</b>\n"
                    "1. Apri MetaTrader 5 (con «Apri MetaTrader all'avvio» lo apre il programma).\n"
                    "2. TelegramBridge deve essere su un grafico: Impostazioni → MetaTrader → «Installa il ponte»; la "
                    "prima volta in MetaEditor premi «Compila», poi trascinalo su un grafico qualsiasi.\n"
                    "3. In alto in MetaTrader «Algo Trading» deve essere verde, e nelle proprietà di TelegramBridge "
                    "«Consenti trading algoritmico» spuntato.\n"
                    "4. In Impostazioni → MetaTrader la cartella dei dati deve essere quella del tuo MetaTrader («Trova da "
                    "solo»).\nAppena si collega lo vedi nella Home e io te lo dico.")
        if _any(t, r"\btelegram\b") and _any(t, r"\b(non|problem\w*|scollegat\w*|accesso|login|codice|entrare|"
                                             r"colleg\w*)\b") and not _any(t, r"\b(bot|notific\w*)\b"):
            if st["telegram"]:
                return "✅ <b>Telegram è collegato</b>: leggo i messaggi dei tuoi canali in tempo reale."
            return ("🔧 <b>Telegram non è collegato</b>\nImpostazioni → Telegram → «Accedi»: numero di telefono, poi il codice "
                    "che ti manda Telegram (e la password se hai la verifica in due passaggi). Si fa una volta sola; "
                    "dopo resta collegato anche ai riavvii.")
        if _any(t, r"\b(notific\w*|avvis\w*)\b") and _any(t, r"\b(non|arriv\w*|mand\w*|ricev\w*|smesso|piu)\b") \
                and not _any(t, r"\b(spegni|disattiva|togli|non voglio|basta)\b"):
            on = lambda k: "✅" if s.get(k, True) else "❌ spenta"     # noqa: E731
            return ("🔔 <b>Notifiche</b>\nVisto che ti sto rispondendo, il bot è collegato. Le notifiche: aperture "
                    f"{on('notify_open')} · chiusure {on('notify_close')} · riepilogo {on('notify_summary')} alle "
                    f"{s.get('notify_summary_time', '22:00')} · 3 SL di fila {on('streak_alert')}.\n"
                    "Si accendono in Impostazioni → Notifiche (o scrivimi «manda le notifiche di chiusura»). Arrivano "
                    "solo per le operazioni del programma e solo mentre il programma è acceso e collegato a MetaTrader"
                    + ("" if st["mt5"] else " — e adesso MetaTrader non è collegato") + ".")
        if _any(t, r"\bnon (apre|copia|entra|esegue|fa|prende|ha (aperto|copiato|fatto))\b|\bnon (si )?apr\w*\b|"
                   r"\bnon (copia|copiano|funziona|funzionano)\b|\bnon fa (niente|nulla)\b|\bnon succede niente\b") and \
                _any(t, r"\b(operazion\w*|segnal\w*|trade|niente|nulla|programma|copia|copiare|funziona)\b") and \
                not _any(t, r"\bultim\w* segnal\w*\b"):
            return self._diagnosis()
        return None

    def _diagnosis(self) -> str:
        """Perché il programma potrebbe non aprire operazioni: tutto quello che lo blocca adesso."""
        eng = self.eng
        s = eng.settings.get()
        st = eng.status_snapshot()
        bad, ok = [], []
        (ok if st["mt5"] else bad).append("MetaTrader " + ("collegato" if st["mt5"] else
                                                          "NON collegato: senza non apro niente («MetaTrader non si collega»)"))
        (ok if st["telegram"] else bad).append("Telegram " + ("collegato" if st["telegram"] else
                                                             "NON collegato: non leggo i canali (Impostazioni → Telegram)"))
        if s.get("paused"):
            bad.append("la copia è IN PAUSA: scrivimi «riprendi»")
        if s.get("dry_run"):
            bad.append("MODALITÀ PROVA accesa: leggo i segnali ma non apro ordini veri (Impostazioni → Trading)")
        acc = st.get("account") or {}
        if acc.get("trade_mode") == 2 and not s.get("allow_real"):
            bad.append("conto REALE con «Consenti conto reale» spento: aperture bloccate")
        copied = list(eng.channels.values())
        if not copied:
            bad.append("nessun canale da copiare: accendi «Copia» in Impostazioni → Telegram")
        paused = [n for _c, n in self.a._paused_channels()]
        if paused:
            bad.append("canali in pausa: " + ", ".join(_esc(str(n)) for n in paused))
        now = dt.datetime.now()
        if now.weekday() not in s.get("days", list(range(7))):
            bad.append("oggi non è un giorno attivo")
        if s.get("hours_enabled"):
            a, b, hm = s["hours_start"], s["hours_end"], now.strftime("%H:%M")
            if not ((a <= hm <= b) if a <= b else (hm >= a or hm <= b)):
                bad.append(f"fuori orario (copio dalle {a} alle {b})")
        if s.get("max_open_trades") and len(st["positions"]) >= s["max_open_trades"]:
            bad.append(f"già {len(st['positions'])} posizioni aperte: è il massimo che hai scelto")
        sig = [j for j in list(getattr(eng, "journal", [])) if j.get("kind") == "signal"]
        last = sig[-1] if sig else None
        out = ["🩺 <b>Perché potrebbe non aprire operazioni</b>"]
        if bad:
            out.append("⚠️ Cosa lo blocca adesso:\n" + "\n".join("• " + b for b in bad))
        else:
            out.append("✅ Niente lo blocca: " + ", ".join(ok) + ", copia attiva, " + (
                f"{len(copied)} canali da copiare" if len(copied) != 1 else "1 canale da copiare") + ".")
        if last:
            res = "; ".join(last.get("results") or []) or "nessun risultato"
            out.append(f"\n📡 Ultimo segnale ricevuto ({_esc(str(last.get('channel')))}, "
                       f"{dt.datetime.fromtimestamp(last['t']):%d/%m %H:%M}): {_esc(res[:300])}")
        else:
            out.append("\n📭 Da quando il programma è acceso non è arrivato nessun segnale dai canali copiati.")
        out.append("<i>Ogni segnale non copiato ha il suo motivo nell'Attività dell'app; chiedimi «perché non ha copiato "
                   "l'ultimo segnale?».</i>")
        return "\n".join(out)

    # ------------------------------------------------------------ AI
    async def _ai(self, text, t, q):
        if not _any(t, r"\b(ai|ia|intelligenza artificiale|gemini|openai|chatgpt|gpt|lettore ai|chiave ai|api key)\b"):
            return None
        s = self.eng.settings.get()
        ai = getattr(self.eng, "ai", None)
        if _any(t, r"\b(come|dove|chiave|key|configur\w*|collego|attivo|attivarla|metto|installo|aggiungo|uso)\b") and \
                not _any(t, r"\b(e collegat\w*|e attiv\w*|funziona|va|sei)\b"):
            return ("🧠 <b>Collegare l'AI (gratis)</b>\n1. Nell'app: Impostazioni → Lettore AI → «Prendi la chiave gratis»: "
                    "si apre la pagina di Google AI Studio, accedi con il tuo account Google e crea la chiave.\n"
                    "2. Copiala e incollala nella casella della pagina Lettore AI (mai qui in chat).\n"
                    "3. Premi «Collega»: ti dico se funziona e quanto è veloce.\n"
                    "Con la chiave gratuita non paghi niente. Nel bot risponde alle domande più libere con tutti i dati "
                    "del programma; sui messaggi dei canali aiuta solo se è abbastanza veloce. Non fa mai azioni e non "
                    "riceve mai numero di conto, nome o password.")
        if _any(t, r"\b(gratis|costa|pagare|pago|costo)\b"):
            return ("🧠 L'AI è facoltativa e con la chiave gratuita di Google Gemini non costa niente (ha un limite di "
                    "richieste al giorno; se lo superi il programma continua da solo).")
        if ai is None:
            return None
        # lo stato solo se la domanda è sull'AI («l'AI è collegata?», «e l'AI?»), non se la nomina e basta
        if not (_any(t, r"\b(collegat\w*|attiv\w*|funzion\w*|accesa|acceso|spent\w*|c e|stato|abilitat\w*|connes\w*|"
                        r"disponibil\w*|risponde|lavora|ce l ho|ho l|uso l|sto usando)\b")
                or len(plain_words(text).split()) <= 3):
            return None
        color, msg = ai.status(s)
        bot = ai.bot_available(s)
        return ("🧠 <b>Lettore AI</b>\n" + ("✅" if color == "ok" else "⚠️" if color == "warn" else "⚪️") + " "
                + _esc(msg) + "\n"
                + ("Nel bot di Telegram: attiva — le domande più libere le passo all'AI con tutti i dati."
                   if bot else "Nel bot di Telegram: spenta — rispondo io con le mie regole.")
                + ("" if bot else "\nPer collegarla: Impostazioni → Lettore AI → «Prendi la chiave gratis», incolla, "
                                  "«Collega»."))

    # ------------------------------------------------------------ cosa succede se…
    async def _behavior(self, text, t, q):
        s, _name = self._settings(text)
        return behavior_answer(t, s)

    async def _features(self, text, t, q):
        if not q and not HYPO.search(t):
            return None
        return feature_answer(t, self.eng.settings.get())

    # ------------------------------------------------------------ impostazioni
    async def _setting(self, text, t, q):
        if not q:
            return None
        found = find_settings(text)
        if not found or found[0][0] < 0.95:
            return None
        from . import knowledge
        if _any(t, r"\b(cos e|cosa e|che cos\w*|cosa significa|che significa|cosa vuol dire|che vuol dire|cosa sono|"
                   r"definizione)\b") and (knowledge.lookup(clean(text)) or knowledge.lookup(plain_words(text))) \
                and not _any(t, r"\b(impostazion\w*|opzione|voce|interruttore)\b") and found[0][0] < 1.15:
            return None     # «cos'è il trailing stop?» = la definizione; «cosa vuol dire margine del pareggio?» = l'impostazione
        # domande sui risultati o sulle operazioni non sono domande sulle impostazioni
        if found[0][0] < 1.0 and _any(t, r"\b(guadagn\w*|pers[oaie]|perdit\w*|risultat\w*|resocont\w*|aperte|chiuse)\b"):
            return None
        s, name = self._settings(text)
        general = self.eng.settings.get()
        ccy = self._ccy()
        top = found[0][1]
        # una seconda impostazione nominata altrettanto chiaramente, o una della stessa famiglia («quanto aspetta il
        # prezzo?» = attesa accesa/spenta + secondi)
        keys = [top] + [k for sc, k in found[1:3] if sc >= 1.0 and (
            sc >= found[0][0] - 0.02 or k.split("_")[0] == top.split("_")[0])][:1]
        out = []
        for key in keys:
            row = next(r for r in SETTINGS if r[0] == key)
            _k, label, where, _w, expl = row
            line = f"⚙️ <b>{label}</b>" + (f" di {_esc(name)}" if name else "") + f": {value_text(key, s, ccy)}"
            over = general.get("channel_overrides") or {}
            custom = []
            for cid, o in over.items():
                if any(x in (o or {}) for x in _setting_keys(key)):
                    cname = self.eng.channels.get(int(cid)) if str(cid).lstrip("-").isdigit() else None
                    if cname and cname != name:
                        custom.append(f"{_esc(cname)}: {value_text(key, dict(general, **o), ccy)}")
            if custom:
                line += "\n🔧 Personalizzata per " + " · ".join(custom[:4])
            out.append(line + f"\n{expl}\n📍 {where}")
        return "\n\n".join(out)

    # ------------------------------------------------------------ perché lo SL è a pareggio
    async def _why_be(self, text, t, q):
        if not (_any(t, r"\b(perche|come mai|chi ha)\b") and _any(t, r"\b(sl|stop)\b") and
                _any(t, r"\b(pareggio|break ?even|be|entrata|in pari|0)\b")):
            return None
        why = self.a._mt5()
        if why:
            return why
        eng = self.eng
        pos = [p for p in eng.my_positions() if p.get("sl")]
        at_be = []
        for p in pos:
            d = 1 if p["side"] == "buy" else -1
            written = eng._written_entry(p)[0] if hasattr(eng, "_written_entry") else None
            near = abs(p["sl"] - p["price_open"]) <= max(abs(p["price_open"]) * 0.0006, 1e-9) or (
                written and abs(p["sl"] - written) <= max(abs(written) * 0.0003, 1e-9))
            if near or (p["sl"] - p["price_open"]) * d >= 0:
                at_be.append((p, written))
        s = eng.settings.get()
        if not at_be:
            return ("⚖️ Adesso nessuna operazione aperta ha lo SL a pareggio. Lo SL va a pareggio quando il canale lo "
                    "scrive («SL a pareggio», «TP raggiunto» se l'hai scelto), dopo il primo TP "
                    + ("(acceso)" if s.get("be_on_tp1") else "(spento)") + " o dopo X punti di guadagno ("
                    + value_text("be_after_points", s) + "), oppure con il bottone «Pareggio».")
        lines = []
        items = list(getattr(eng, "journal", []))
        for p, written in at_be[:6]:
            ch = self.a._channel(p["ticket"], p.get("comment", ""))
            ev = [j for j in items if j.get("channel") == ch and (
                "pareggio" in str(j.get("reading", "")).lower() or "tp raggiunto" in str(j.get("reading", "")).lower()
                or any("pareggio" in r.lower() or "entrata del canale" in r.lower() for r in j.get("results") or []))]
            where = (f"all'entrata scritta dal canale ({price(written)})" if written and abs(p["sl"] - written) <=
                     max(abs(written) * 0.0003, 1e-9) else f"a {price(p['sl'])} (entrata {price(p['price_open'])})")
            row = f"• #{p['ticket']} {p['side'].upper()} {_esc(p['symbol'])}" + (f" · {_esc(ch)}" if ch else "") + \
                f": SL {where}"
            if ev:
                j = ev[-1]
                row += (f"\n   ← messaggio del canale delle {dt.datetime.fromtimestamp(j['t']):%H:%M}: "
                        f"«{_esc(j['text'][:80])}»")
            else:
                causes = []
                if s.get("be_on_tp1"):
                    causes.append("il pareggio dopo il primo TP (un'altra posizione dello stesso segnale ha preso il TP)")
                if s.get("be_after_points"):
                    causes.append(f"il pareggio dopo {s['be_after_points']} punti di guadagno")
                causes.append("il bottone «Pareggio» o un messaggio del canale arrivato prima che riaccendessi il "
                              "programma")
                row += "\n   Probabilmente: " + "; oppure ".join(causes)
            lines.append(row)
        return ("⚖️ <b>Perché lo SL è a pareggio</b>\n" + "\n".join(lines)
                + "\n<i>Il pareggio va esattamente all'entrata scritta dal canale (Impostazioni → Trading → Gestione → "
                  "«Pareggio: dove va lo SL»). Nell'Attività dell'app c'è la riga con il motivo.</i>")

    # ------------------------------------------------------------ perché più posizioni / perché quel lotto
    async def _why_custom(self, text, t, q):
        if not _any(t, r"\b(perche|come mai|motivo|com e che|come e possibile)\b"):
            return None
        s, name = self._settings(text)
        many = _any(t, r"\b(2|3|4|5|due|tre|quattro|cinque|piu|tante|diverse|multiple|doppi\w*|molte) (operazion\w*|"
                       r"posizion\w*|trade|ordini)\b|\b(operazion\w*|posizion\w*|trade) (doppi\w*|in piu|duplicat\w*)\b|"
                       r"\b(aperto|apre|apri|ha aperto) (due|2|tre|3) volte\b")
        if many and _any(t, r"\b(segnal\w*|stess\w*|sol[oa]|un messaggio|una volta|aperto|apre|ha aperto|aperte|aperti|"
                            r"entrato|copiato)\b"):
            mode = s.get("multi_tp_mode", "split")
            lines = ["🎯 <b>Perché più posizioni per un segnale</b>" + (f" ({_esc(name)})" if name else "")]
            if mode == "split":
                lines.append("Il segnale aveva più TP e «Segnali con più TP» è su <b>una posizione per ogni TP</b>: ne apro "
                             "una per ogni TP, ognuna si chiude al suo TP (così incassi una parte presto e lasci correre il "
                             "resto). Ripartizione del lotto: " + value_text("lot_split", s) + ".")
            else:
                lines.append(f"«Segnali con più TP» adesso è su: {value_text('multi_tp_mode', s)}, quindi un segnale = "
                             "una posizione.")
            lines.append("Altri motivi possibili: il canale ha scritto «aggiungete un'entrata» (rientro "
                         + _yn(s.get("follow_add_entry", False)) + "), ha mandato di nuovo il segnale con un livello "
                         "diverso (la protezione dai doppi blocca solo quelli identici), oppure due canali hanno mandato "
                         "segnali simili.")
            lines.append("📍 Impostazioni → Trading → Entrata → «Segnali con più TP» (o ⚙ accanto al canale). Chiedimi "
                         "«perché ha aperto?» per vedere il messaggio e cosa ho fatto.")
            return "\n".join(lines)
        if _any(t, r"\blott\w*\b") and _any(t, r"\b(divers\w*|sbagliat\w*|piu grande|piu piccol\w*|piu alt\w*|piu bass\w*|"
                                             r"non e|strano|strani|cambiat\w*|dimezzat\w*|ridott\w*|minor\w*|maggior\w*|"
                                             r"diviso|differente|non corrisponde|non torna|basso|alto|piccolo|grande)\b"):
            mode = s.get("lot_mode", "fixed")
            lines = ["📏 <b>Perché il lotto può essere diverso da quello impostato</b>",
                     "Adesso" + (f" per {_esc(name)}" if name else "") + ": " + value_text("lot", s, self._ccy())]
            if mode == "fixed":
                if s.get("multi_tp_mode") == "split" and (s.get("lot_split") or "").strip():
                    lines.append("• Con più TP il lotto viene <b>diviso</b> tra le posizioni secondo la ripartizione "
                                 f"({value_text('lot_split', s)}): ogni posizione ha solo la sua parte.")
                else:
                    lines.append("• Con più TP ogni posizione ha il lotto intero (la ripartizione è vuota).")
            else:
                lines.append("• Con il rischio per segnale il lotto lo calcola il programma dalla distanza dello SL: SL "
                             "largo = lotto piccolo, SL stretto = lotto grande. Con più TP il rischio è diviso tra le "
                             "posizioni.")
            lines.append(f"• Lotto massimo per operazione: {num(s.get('max_lot_per_trade', 0))}; lotti aperti in totale al "
                         f"massimo: {num(s.get('max_total_lots', 0))}: se li superi il lotto viene ridotto.")
            lines.append("• Il broker arrotonda al suo passo (di solito 0,01) e non apre sotto il suo lotto minimo.")
            over = (self.eng.settings.get().get("channel_overrides") or {})
            custom = []
            for cid, o in over.items():
                if any(k in (o or {}) for k in ("fixed_lot", "lot_mode", "risk_percent", "risk_money", "lot_split")):
                    cname = self.eng.channels.get(int(cid)) if str(cid).lstrip("-").isdigit() else None
                    if cname:
                        custom.append(_esc(cname))
            if custom:
                lines.append("• Canali con il lotto personalizzato (⚙): " + ", ".join(custom[:5]) + ".")
            lines.append("📍 Impostazioni → Trading → Dimensione (o ⚙ accanto al canale).")
            return "\n".join(lines)
        return None

    # ------------------------------------------------------------ registro dei messaggi
    async def _journal(self, text, t, q):
        eng = self.eng
        items = [j for j in list(getattr(eng, "journal", [])) if not j.get("edited")]
        chans = find_channels(text, self.a._channel_names())
        if chans:
            items = [j for j in items if j.get("channel") in chans]
        why_not = _any(t, r"\bperche\b.*\bnon\b.*\b(copiat\w*|copia\w*|apert\w*|apre|entrat\w*|pres[oa]|eseguit\w*|"
                          r"fatto)\b") or _any(t, r"\bnon (ha|hai) (copiato|aperto|preso|eseguito)\b")
        if why_not and not _any(t, r"\b(operazioni|niente|nulla|mai|piu)\b(?! .*segnal)"):
            sig = [j for j in items if j.get("kind") == "signal"]
            if not sig:
                return None                     # risponde l'assistente (con il motivo della pausa ecc.)
            j = sig[-1]
            res = j.get("results") or []
            head = (f"📡 L'ultimo segnale di <b>{_esc(str(j['channel']))}</b> "
                    f"({dt.datetime.fromtimestamp(j['t']):%d/%m %H:%M}):\n<blockquote>{_esc(j['text'][:300])}"
                    "</blockquote>")
            if any(r.startswith("APERTO") for r in res):
                return head + "✅ Questo l'ho copiato: " + _esc("; ".join(r for r in res if r.startswith("APERTO")))
            reasons = [self.a._explain(r.replace("NON eseguito: ", "")) for r in res if r]
            return head + "⛔️ Non l'ho copiato perché:\n" + "\n".join("• " + r for r in (reasons or [
                "non è stato registrato un motivo (forse non l'ho letto come segnale: «" + _esc(
                    str(j.get("reading", ""))[:120]) + "»)"]))
        if _any(t, r"\b(cosa|che) (ha fatto|hai fatto|e successo|ne hai fatto|hai combinato)\b") and \
                _any(t, r"\b(messaggi\w*|segnal\w*|canal\w*)\b"):
            if not items:
                return "📭 Da quando il programma è acceso non è arrivato nessun messaggio" + (
                    f" da {_esc(chans[0])}." if chans else " dai canali.")
            j = items[-1]
            res = "; ".join(j.get("results") or []) or "niente (non era un'istruzione)"
            return (f"📡 Ultimo messaggio di <b>{_esc(str(j['channel']))}</b> "
                    f"({dt.datetime.fromtimestamp(j['t']):%d/%m %H:%M}):\n<blockquote>{_esc(j['text'][:300])}"
                    f"</blockquote>📖 L'ho letto così: {_esc(str(j.get('reading', ''))[:200])}\n"
                    f"⚙️ Cosa ho fatto: {_esc(res[:400])}")
        if chans and _any(t, r"\b(ha|hanno) (mandato|scritto|pubblicato|inviato|postato)\b|\b(mandato|scritto) qualcosa\b"):
            today = dt.datetime.now().replace(hour=0, minute=0, second=0).timestamp()
            day = [j for j in items if j["t"] >= today] if mentions_period(text) and "oggi" in t else items
            if not day:
                return f"📭 {_esc(chans[0])} " + ("oggi " if "oggi" in t else "") + \
                    "non ha mandato messaggi (da quando il programma è acceso)."
            n_sig = sum(1 for j in day if j.get("kind") == "signal")
            lines = [f"📡 <b>{_esc(chans[0])}</b>: {len(day)} messaggi" + (" oggi" if "oggi" in t else "")
                     + f", di cui {n_sig} segnali. Gli ultimi:"]
            for j in day[-3:][::-1]:
                lines.append(f"• {dt.datetime.fromtimestamp(j['t']):%H:%M} «{_esc(j['text'][:90])}» → "
                             f"{_esc(('; '.join(j.get('results') or []) or 'niente')[:120])}")
            return "\n".join(lines)
        # «quanti TP aveva l'ultimo segnale di Segnali Pro?», «che SL aveva il segnale?»
        if _any(t, r"\b(quant[ei]|che|quale|quali|a quanto|dove) (tp|take profit|target|sl|stop loss|stop|entrata|"
                   r"livelli)\b") and _any(t, r"\b(ultimo segnale|il segnale|del segnale|nel segnale|quel segnale)\b") \
                and not _any(t, r"\b(apert\w*|posizion\w*|operazion\w*|in corso)\b"):
            sig = [j for j in items if j.get("kind") == "signal"]
            if sig:
                j = sig[-1]
                res = "; ".join(j.get("results") or []) or "niente"
                return (f"📡 L'ultimo segnale di <b>{_esc(str(j['channel']))}</b> "
                        f"({dt.datetime.fromtimestamp(j['t']):%d/%m %H:%M}):\n<blockquote>{_esc(j['text'][:300])}"
                        f"</blockquote>📖 L'ho letto così: {_esc(str(j.get('reading', ''))[:200])}\n"
                        f"⚙️ Cosa ho fatto: {_esc(res[:400])}")
        if _any(t, r"\bquant\w* segnal\w*\b") and _any(t, r"\b(al giorno|ogni giorno|a settimana|manda|mandano|fa)\b"):
            return self._signals_per_day(text, chans)
        return None

    def _signals_per_day(self, text, chans):
        from . import radar as R
        eng = self.eng
        names = chans or list(dict.fromkeys(list(eng.channels.values()) + [
            c.get("name") for c in eng.settings.get().get("radar_channels", [])]))
        lines = []
        for n in names[:8]:
            cid = self._cid(n)
            rep = R.load_report(cid) if cid is not None else None
            if rep and rep.days:
                sig = sum(1 for x in rep.signals if x.parent is None)
                lines.append(f"• <b>{_esc(n)}</b>: circa {num(sig / max(1, rep.days), 1)} segnali al giorno "
                             f"({sig} in {rep.days} giorni, dal Radar)")
        if not lines:
            return None
        return "📡 <b>Quanti segnali mandano</b>\n" + "\n".join(lines)

    # ------------------------------------------------------------ operazioni aperte
    async def _positions(self, text, t, q):
        eng = self.eng
        want_tp = _any(t, r"\bse (la |il )?\w* ?(prende|arriva|tocca|colpisce|raggiunge|va)\w* (al |il |a )?(tp|take|target)\b|"
                          r"\b(al|col|con il) tp quanto\b|\bquanto (guadagno|prendo|faccio|vinco)\b.*\b(tp|take|target)\b")
        want_sl = _any(t, r"\bse (la |il )?\w* ?(prende|arriva|tocca|colpisce|va)\w* (allo |lo |a )?(sl|stop)\b|"
                          r"\bquanto (perdo|rischio)\b.*\b(sl|stop)\b|\b(allo|con lo) (sl|stop) quanto\b") or (
            _any(t, r"\bquanto (sto )?rischi\w*\b") and (len(sides_named(text)) == 1 or
                                                     find_channels(text, self.a._channel_names())))
        if _any(t, r"\b(perche|come mai|motivo)\b") or (_any(t, r"\bultim\w*\b") and not _any(t, r"\bapert\w*\b")):
            return None
        # «se chiudo tutto adesso quanto guadagno?»
        want_now = _any(t, r"\bse (le |la |lo |li )?(chiud\w*|chiudessi)\b") and _any(
            t, r"\b(quanto|guadagn\w*|perd\w*|prend\w*|incass\w*|faccio)\b") and not _any(
            t, r"\b(metatrader|mt5|programma|app|mac|computer|telegram)\b")
        # «da quanto è aperta la sell?», «quando è stata aperta la buy?»
        want_age = _any(t, r"\bda quanto( tempo)?( e| sono| sta| stanno)? (apert\w*|in corso|dentro)\b|"
                           r"\b(quando|a che ora|che giorno) (e stata |sono state |l ho |l hai |l ha |ha |ho |hai |e )?"
                           r"(apert\w*|entrat\w*)\b") and not _any(t, r"\bultim\w*\b")
        # «quale operazione aperta va meglio?»
        want_best = _any(t, r"\b(sta|stanno) andando (meglio|peggio)\b|\b(miglior\w*|peggior\w*) "
                            r"(operazion\w* |posizion\w* )?(apert\w*|in corso)\b|\b(apert\w*|in corso) (che )?"
                            r"(va|sta andando) (meglio|peggio)\b") and not _any(
            t, r"\b(canal\w*|a che ora|quando|giorn\w*|orari\w*|simbol\w*|period\w*)\b")
        want_dist = _any(t, r"\bquant\w* (manca|mancano|punt[oi]|pips|dista|distano)\b|\bdi quant\w* (punt[oi]|pips|dollari)\b|"
                            r"\bdistanz\w*\b")
        want_rr = _any(t, r"\b(rischio rendimento|risk reward|rapporto rischio|r r)\b")
        want_level = _any(t, r"\b(che|qual e lo|qual e il|dov e lo|dov e il|a quanto e|quanto e) (sl|stop|tp|take)\b|"
                             r"\b(che|quale) (sl|stop loss|stop|tp|take profit) ha\b")
        want_profit = _any(t, r"\b(in profitto|in guadagno|in perdita|in positivo|in negativo|sta guadagnando|sta perdendo|"
                              r"quanto (sta facendo|fa|guadagna|perde))\b")
        pos_words = _any(t, r"\b(apert\w*|posizion\w*|in corso|la buy|la sell|il buy|il sell|buy|sell|operazione)\b")
        if not (want_tp or want_sl or want_dist or want_rr or want_level or want_now or want_age or want_best
                or (want_profit and pos_words)):
            return None
        if not pos_words and not (want_tp or want_sl or want_now):
            return None
        why = self.a._mt5()
        if why:
            return why
        pos = eng.my_positions()
        if not pos:
            return "😌 Nessuna operazione aperta in questo momento."
        sel = list(pos)
        nums = [n for n in tickets_in(text) if n in {p["ticket"] for p in pos}]
        if nums:
            sel = [p for p in pos if p["ticket"] in nums]
        sides = sides_named(text)
        if len(sides) == 1:
            sel = [p for p in sel if p["side"] == next(iter(sides))]
        syms = match_symbols(text, {p["symbol"] for p in pos})
        if syms:
            sel = [p for p in sel if p["symbol"] in syms]
        chans = find_channels(text, self.a._channel_names())
        if chans:
            sel = [p for p in sel if self.a._channel(p["ticket"], p.get("comment", "")) in chans]
        if not sel:
            return "🤔 Non trovo un'operazione aperta così. Scrivimi «aperte» per vederle tutte."
        ccy = self._ccy()
        if want_best and len(sel) > 1:
            worst = _any(t, r"\b(peggio|peggior\w*)\b")
            sel = [(min if worst else max)(sel, key=lambda x: float(x.get("profit") or 0))]
        opened, bnow = {}, None
        if want_age:
            _c, entries, bnow = await self.a._trades(days=30)
            opened = {e["pos"]: e["time"] for e in entries}
        lines = []
        tot_tp = tot_sl = 0.0
        per: dict = {}
        for p in sorted(sel, key=lambda x: x["ticket"])[:8]:
            d = 1 if p["side"] == "buy" else -1
            sym = p["symbol"]
            if sym not in per:
                v = await self.a._value_per_price(sym)
                if not v:
                    move = (float(p.get("price_current") or 0) - p["price_open"]) * d * p["volume"]
                    v = float(p.get("profit") or 0) / move if abs(move) > 1e-9 else None
                per[sym] = v
            v = per[sym]
            info = ((eng.state or {}).get("symbols") or {}).get(sym) or {}
            pt = info.get("point") or (0.01 if p["price_open"] >= 500 else 0.00001)
            now_p = float(p.get("price_current") or 0)
            ch = self.a._channel(p["ticket"], p.get("comment", ""))
            head = (f"{'🟢' if d > 0 else '🔴'} <b>{p['side'].upper()} {_esc(sym)} {num(p['volume'])}</b> #{p['ticket']}"
                    + (f" · {_esc(ch)}" if ch else ""))
            parts = [f"entrata {price(p['price_open'])}"]
            if p.get("sl"):
                parts.append(f"SL {price(p['sl'])}")
            if p.get("tp"):
                parts.append(f"TP {price(p['tp'])}")
            parts.append(f"ora {price(now_p)} · {money(float(p.get('profit') or 0), ccy)}")
            row = head + "\n" + " · ".join(parts)
            extra = []
            if want_age:
                t0 = opened.get(p["ticket"])
                if t0:
                    age = max(0, int((bnow or time.time()) - t0))
                    span = (f"{age // 86400} g {age % 86400 // 3600} h" if age >= 86400 else
                            f"{age // 3600} h {age % 3600 // 60} min")
                    extra.append(f"aperta il {_bt(t0)} (ora del broker), da <b>{span}</b>")
                else:
                    extra.append("non trovo l'ora di apertura negli ultimi 30 giorni")
            if (want_dist or want_level) and now_p:
                if p.get("tp"):
                    dtp = abs(p["tp"] - now_p)
                    extra.append(f"al TP mancano {num(dtp, 2)} ({dtp / pt:.0f} punti, {dtp / pt / 10:.0f} pips)")
                if p.get("sl"):
                    dsl = abs(now_p - p["sl"])
                    extra.append(f"allo SL {num(dsl, 2)} ({dsl / pt:.0f} punti, {dsl / pt / 10:.0f} pips)")
                if p.get("sl"):
                    dsl0 = abs(p["price_open"] - p["sl"])
                    extra.append(f"SL a {dsl0 / pt:.0f} punti ({dsl0 / pt / 10:.0f} pips) dall'entrata")
            if (want_tp or want_rr) and p.get("tp") and v:
                at_tp = (p["tp"] - p["price_open"]) * d * p["volume"] * v
                tot_tp += at_tp
                extra.append(f"se prende il TP: <b>{money(at_tp, ccy)}</b>")
            elif want_tp and not p.get("tp"):
                extra.append("senza TP")
            if (want_sl or want_rr) and p.get("sl") and v:
                at_sl = (p["sl"] - p["price_open"]) * d * p["volume"] * v
                tot_sl += at_sl
                extra.append(f"se prende lo SL: <b>{money(at_sl, ccy)}</b>" + (" 🔒 (in guadagno)" if at_sl >= 0 else ""))
            elif want_sl and not p.get("sl"):
                extra.append("⚠️ senza SL: la perdita non ha limite")
            if want_rr and p.get("sl") and p.get("tp"):
                risk, rew = abs(p["price_open"] - p["sl"]), abs(p["tp"] - p["price_open"])
                if risk > 0:
                    extra.append(f"rischio/rendimento 1:{rew / risk:.1f}")
            if extra:
                row += "\n" + " · ".join(extra)
            lines.append(row)
        out = "\n\n".join(lines)
        if want_best and len(pos) > 1:
            out = (("📉 <b>Quella che va peggio</b>" if _any(t, r"\b(peggio|peggior\w*)\b") else
                    "📈 <b>Quella che va meglio</b>") + f" (su {len(pos)} aperte):\n" + out)
        if want_now:
            now_tot = sum(float(p.get("profit") or 0) for p in sel)
            out += (f"\n\n💶 Se chiudi {'tutte e ' + str(len(sel)) if len(sel) > 1 else 'adesso'}: <b>{money(now_tot, ccy)}</b>"
                    " (il risultato in corso adesso: il prezzo si muove, quindi può cambiare di qualcosa). Per chiudere "
                    "scrivimi «chiudi tutto» (ti chiedo conferma).")
        if len(sel) > 1 and want_tp and tot_tp:
            out += f"\n\n🎯 Se prendono tutte il TP: <b>{money(tot_tp, ccy)}</b>"
        if len(sel) > 1 and want_sl and tot_sl:
            out += f"\n🛡 Se prendono tutte lo SL: <b>{money(tot_sl, ccy)}</b>"
        if want_tp or want_sl:
            out += "\n<i>Calcolato dai prezzi di entrata, senza commissioni e swap.</i>"
        return out

    # ------------------------------------------------------------ operazioni chiuse
    async def _closed(self, text, default_days=365):
        """Operazioni chiuse del programma nel periodo nominato (di base: tutto quello che ricordo), con i filtri."""
        label, kind, n = period(text) if mentions_period(text) else ("dall'inizio (ultimo anno)", "last_days",
                                                                       default_days)
        now_guess = int(time.time())
        a0, _b0 = bounds(kind, n, now_guess + 4 * 3600)
        days = max(3, int((now_guess - a0) / 86400) + 4)
        closed, entries, now = await self.a._trades(days=min(400, days))
        now = now or now_guess
        a, b = bounds(kind, n, now)
        sel, ent, pos, desc, err = self.a._filter(text, closed, entries, self.eng.my_positions())
        sel = [c for c in sel if a <= c["time"] < b]
        return sel, ent, pos, desc, err, label, now

    def _kind_of(self, c) -> str:
        k = self.a._exit_kind(c)
        if k == "sl" and abs(c["profit"]) < 0.005:
            return "be"
        return k

    async def _trades(self, text, t, q):
        names = self.a._channel_names()
        # confronti tra periodi e giorni della settimana: le risposte giuste esistono già
        if _any(t, r"\b(rispetto (a|al|alla|allo|ai|alle)|confront\w*|paragon\w*)\b") and (
                mentions_period(text) or len(find_channels(text, names)) >= 2):
            await self.a.do_compare(text)
            return True
        if _any(t, r"\bgiorn\w* della settimana\b"):
            await self.a.do_best_time(re.sub(r"(?i)della settimana", "", text) + " ultimi 90 giorni")
            return True
        # «l'ultima operazione» (una sola: «ultime operazioni chiuse» è lo storico)
        last_q = _any(t, r"\bultim[ao] (operazione|trade|posizione|op|entrata)\b") and _any(
            t, r"\b(a che prezzo|prezzo|entrat\w*|chius\w*|uscit\w*|quando|durat\w*|dura|quanto (ho )?(fatto|guadagnato|"
               r"perso|preso)|che canale|quale canale|di che canale|lott\w*|ora)\b")
        count_q = _any(t, r"\bquant[ei] (volte|operazion\w*|trade|op)\b|\bnumero (di|delle) operazion\w*\b|"
                          r"\bquant[ei] (ne )?(ho )?(vint\w*|pers\w*|chius\w*)\b") and not _any(
            t, r"\b(apert\w*|in corso)\b")
        # «quanti stop ho preso?», «quanti TP questo mese?» (non «quanti TP ha il segnale?»)
        chans = find_channels(text, names)
        t_nc = t                                  # senza i nomi dei canali («Segnali Pro» non è «il segnale»)
        for ch in chans:
            for form in (clean(ch), plain_words(ch)):
                if form:
                    t_nc = t_nc.replace(form, " ")
        if _any(t, r"\bquanto (ho |hai |abbiamo )?(preso|fatto|guadagnato|perso|incassato|vinto) (di|coi|con i|con gli|"
                   r"dai|dagli|con lo|con il|col|allo|al|a) (tp|take profit|target|sl|stop|stop loss)\b"):
            count_q = True                        # «quanto ho preso di TP questo mese?» = operazioni al TP e quanto
        if not count_q and _any(t, r"\bquant[ei] (volte )?(sl|stop loss|stop|tp|take profit|target|pareggi\w*|"
                                   r"break ?even)\b") and (
                _any(t, r"\b(pres[oi]|prend\w*|fatt[oi]|beccat\w*|colpit\w*|chius\w*|toccat\w*|arrivat\w*|"
                        r"pigliat\w*|abbiamo|ho|hai|ha)\b") or mentions_period(text)
                or chans) and not _any(t_nc, r"\b(segnal\w*|metti|mette|copia|apre|imposta\w*|apert\w*|in corso)\b"):
            count_q = True
        outcome = None
        for name, pat in (("sl", r"\b(sl|stop ?loss|stop)\b"), ("tp", r"\b(tp|take ?profit|target)\b"),
                          ("be", r"\b(pareggio|break ?even|be|in pari)\b"),
                          ("win", r"\b(vint\w*|vincent\w*|in guadagno|positiv\w*)\b"),
                          ("loss", r"\b(pers[eoai]|perdent\w*|in perdita|negativ\w*)\b"),
                          ("other", r"\b(chius\w* (prima|a mano|dal canale)|dal canale)\b")):
            if re.search(pat, t):
                outcome = name
                break
        per_day = _any(t, r"\b(al giorno|per giorno|ogni giorno|giornalier\w*)\b") and _any(
            t, r"\b(media|in media|mediamente|guadagn\w*|perd\w*|faccio|fatto)\b") and not _any(t, r"\bsegnal\w*\b")
        record = _any(t, r"\b(record|piu lunga|massim\w*|migliore|peggiore|piu lunghe|al massimo)\b") and _any(
            t, r"\b(di fila|consecutiv\w*|serie|filotto|striscia)\b")
        more = _any(t, r"\bpiu (vinte|vincite|vittorie) o (perse|perdite|sconfitte)\b|\bpiu (perse|perdite) o "
                       r"(vinte|vincite)\b")
        several = len(chans) >= 2 and _any(t, r"\b(quanto|risultat\w*|guadagn\w*|fatto)\b")
        extreme = _any(t, r"\b(miglior\w*|peggior\w*|piu grande|piu grossa|piu brutta|piu bella)\b") and _any(
            t, r"\boperazion\w*|\btrade\b") and (chans or sides_named(text) or symbol_names(text) or
                                                    mentions_period(text)) and not _any(t, r"\b(di fila|serie)\b")
        worst_ch = _any(t, r"\bcanal\w*\b") and _any(t, r"\b(perdere|perso|perdit\w*|peggio|peggior\w*|meno)\b") and \
            _any(t, r"\b(di piu|piu|maggior\w*|peggio|peggiore)\b") and not chans
        total_q = _any(t, r"\bquant\w* (operazion\w*|trade) (ha fatto|ho fatto|in totale|totali|ha aperto|ho aperto|"
                          r"fatte|ha copiato|abbiamo fatto)\b|\b(in totale|totale) quant\w* (operazion\w*|trade)\b") and \
            not _any(t, r"\b(apert\w* adesso|adesso apert\w*|ho apert\w*|in corso)\b")
        if not (last_q or (count_q and (outcome or total_q or mentions_period(text))) or per_day or record or more
                or several or worst_ch or total_q or extreme):
            return None
        why = self.a._mt5()
        if why:
            return why
        await self.a.typing()
        ccy = self._ccy()
        if last_q:
            return await self._last_trade(text, t, ccy)
        sel, _ent, pos, desc, err, label, now = await self._closed(text)
        if err:
            return err
        tot = sum(c["profit"] for c in sel)
        wins = [c for c in sel if c["profit"] > 0.005]
        losses = [c for c in sel if c["profit"] < -0.005]
        if several:
            lines = [f"📊 <b>Risultati {label}</b>{desc and ''}"]
            for ch in chans:
                part = [c for c in sel if c["channel"] == ch]
                w = sum(1 for c in part if c["profit"] > 0.005)
                lines.append(f"• <b>{_esc(ch)}</b>: {money(sum(c['profit'] for c in part), ccy)} · "
                             f"{len(part)} operazioni, {w} vinte" + (f" ({100 * w / len(part):.0f}%)" if part else ""))
            return "\n".join(lines)
        if worst_ch:
            by: dict = {}
            for c in sel:
                by.setdefault(c["channel"] or "(canale sconosciuto)", []).append(c)
            if not by:
                return f"📭 Nessuna operazione chiusa {label}."
            rank = sorted(by.items(), key=lambda x: sum(c["profit"] for c in x[1]))
            ch, items = rank[0]
            res = sum(c["profit"] for c in items)
            lines = [f"📉 <b>Il canale che è andato peggio {label}: {_esc(ch)}</b> con {money(res, ccy)} "
                     f"({len(items)} operazioni)"]
            for ch2, it2 in rank[1:5]:
                lines.append(f"• {_esc(ch2)}: {money(sum(c['profit'] for c in it2), ccy)} ({len(it2)} operazioni)")
            if res < 0:
                lines.append("Se vuoi fermarlo: ⚙ accanto al canale → «Copia in pausa», oppure prima guardalo col Radar e "
                             "con «Migliora impostazioni».")
            return "\n".join(lines)
        if extreme:
            if not sel:
                return f"📭 Nessuna operazione chiusa {label}{desc}."
            worst = _any(t, r"\b(peggior\w*|piu brutta)\b")
            c = (min if worst else max)(sel, key=lambda x: x["profit"])
            return (("📉 <b>Operazione peggiore" if worst else "📈 <b>Operazione migliore") + f" {label}</b>{desc}: "
                    f"{c['side']} {_esc(c['symbol'])} {num(c['volume'])} lotti, <b>{money(c['profit'], ccy)}</b> · "
                    f"entrata {price(c['entry_price'])} il {_bt(c['entry_time'])} → uscita {price(c['exit_price'])} il "
                    f"{_bt(c['time'])}" + (f" · {_esc(c['channel'])}" if c["channel"] else "") + f" (su {len(sel)} "
                    "operazioni chiuse, orari del broker)")
        if more:
            return (f"⚖️ {label.capitalize()}{desc}: <b>{len(wins)} vinte</b> e <b>{len(losses)} perse</b>"
                    + (f" (più {len(sel) - len(wins) - len(losses)} in pari)" if len(sel) > len(wins) + len(losses) else "")
                    + f" · risultato {money(tot, ccy)}. "
                    + ("Più vinte 👍" if len(wins) > len(losses) else "Più perse 👎" if len(losses) > len(wins) else
                       "Pari."))
        if record:
            best_w = best_l = cw = cl = 0
            for c in sorted(sel, key=lambda x: x["time"]):
                if c["profit"] > 0.005:
                    cw, cl = cw + 1, 0
                elif c["profit"] < -0.005:
                    cl, cw = cl + 1, 0
                best_w, best_l = max(best_w, cw), max(best_l, cl)
            return (f"🏅 <b>Record {label}</b>{desc}: {best_w} {'vinta' if best_w == 1 else 'vinte'} di fila (la serie "
                    f"migliore) · {best_l} {'persa' if best_l == 1 else 'perse'} di fila (la peggiore), su {len(sel)} "
                    "operazioni chiuse.")
        if per_day:
            first = min((c["time"] for c in sel), default=now)
            days = max(1, int((now - first) / 86400) + 1)
            active = len({c["time"] // 86400 for c in sel})
            return (f"📆 <b>In media al giorno {label}</b>{desc}: {money(tot / days, ccy)} al giorno di calendario "
                    f"({money(tot, ccy)} in {days} giorni)" + (f" · {money(tot / active, ccy)} per giorno con operazioni "
                                                               f"({active} giorni)" if active else "")
                    + f" · {len(sel)} operazioni.")
        # conteggi
        if outcome == "win":
            part, what = wins, "vinte"
        elif outcome == "loss":
            part, what = losses, "perse"
        elif outcome in ("sl", "tp", "be", "other"):
            part = [c for c in sel if self._kind_of(c) == outcome]
            what = {"sl": "chiuse allo Stop Loss", "tp": "chiuse al Take Profit", "be": "chiuse a pareggio",
                    "other": "chiuse prima di SL e TP (dal canale, da te o dal trailing)"}[outcome]
        else:
            part, what = sel, "chiuse"
        lines = [f"🔢 <b>{len(part)}</b> operazioni {what} {label}{desc}"
                 + (f" su {len(sel)} chiuse" if part is not sel and sel else "")
                 + (f" · risultato {money(sum(c['profit'] for c in part), ccy)}" if part else "")]
        if part is sel and sel:
            lines.append(f"Vinte {len(wins)} · perse {len(losses)} ({100 * len(wins) / len(sel):.0f}% vinte) · "
                         f"risultato {money(tot, ccy)}")
            if pos and total_q:
                lines.append(f"In più adesso aperte: {len(pos)}")
        for c in part[-3:][::-1]:
            lines.append(f"• {_bt(c['time'], '%d/%m %H:%M')} {c['side']} {_esc(c['symbol'])} "
                         f"{money(c['profit'], ccy)}" + (f" · {_esc(c['channel'])}" if c["channel"] else ""))
        return "\n".join(lines)

    async def _last_trade(self, text, t, ccy):
        closed, entries, _now = await self.a._trades(days=30)
        sel, ent, pos, desc, err = self.a._filter(text, closed, entries, self.eng.my_positions())
        if err:
            return err
        open_ids = {p["ticket"] for p in pos}
        last_open = max((e for e in ent if e["pos"] in open_ids), key=lambda e: e["time"], default=None)
        last_closed = sel[-1] if sel else None
        want_closed = _any(t, r"\b(chius\w*|uscit\w*|finit\w*|durat\w*|dura|quanto (ho )?(fatto|guadagnato|perso|preso))\b")
        if last_open and (not last_closed or (last_open["time"] > last_closed["entry_time"] and not want_closed)):
            p = next(p for p in pos if p["ticket"] == last_open["pos"])
            return (f"📂 L'ultima operazione{desc} è ancora <b>aperta</b>: {p['side'].upper()} {_esc(p['symbol'])} "
                    f"{num(p['volume'])} lotti, entrata a <b>{price(p['price_open'])}</b> il "
                    f"{_bt(last_open['time'])} (ora del broker)"
                    + (f", SL {price(p['sl'])}" if p.get("sl") else "") + (f", TP {price(p['tp'])}" if p.get("tp") else "")
                    + f". Adesso fa {money(float(p.get('profit') or 0), ccy)}"
                    + (f" · canale {_esc(last_open['channel'])}" if last_open.get("channel") else "") + ".")
        if not last_closed:
            return f"📭 Nessuna operazione{desc} negli ultimi 30 giorni."
        c = last_closed
        dur = max(0, c["time"] - c["entry_time"])
        k = {"tp": "al Take Profit ✅", "sl": "allo Stop Loss 🛑", "be": "a pareggio ⚖️"}.get(self._kind_of(c),
                                                                                         "prima di SL e TP")
        return (f"📈 <b>Ultima operazione chiusa{desc}</b>: {c['side']} {_esc(c['symbol'])} "
                f"{num(c['volume'])} lotti" + (f" · canale {_esc(c['channel'])}" if c["channel"] else "")
                + f"\nEntrata a <b>{price(c['entry_price'])}</b> il {_bt(c['entry_time'])}"
                + f"\nChiusa a <b>{price(c['exit_price'])}</b> il {_bt(c['time'])} {k}"
                + f"\nDurata {dur // 3600} h {dur % 3600 // 60} min · risultato <b>{money(c['profit'], ccy)}</b>"
                + "\n<i>Orari del broker.</i>")

    # ------------------------------------------------------------ consigli con i numeri
    async def _advice(self, text, t, q):
        names = self.a._channel_names()
        chans = find_channels(text, names)
        if chans and _any(t, r"\b(conviene|vale la pena|e buono|e bravo|va bene|funziona|devo smettere|smett\w*|"
                             r"continuo|continuare|tengo|tenerlo|lascio|lasciarlo|tolgo|toglierlo|fidarmi|affidabil\w*|"
                             r"merita)\b"):
            return await self._channel_verdict(chans[0])
        if _any(t, r"\blott\w*\b") and _any(t, r"\b(aument\w*|alz\w*|raddoppi\w*|diminu\w*|abbass\w*|piu grande|"
                                            r"piu piccolo|cambi\w*|piu alto|piu basso)\b") and \
                _any(t, r"\b(conviene|devo|dovrei|posso|meglio|secondo te|consigli\w*|e il caso|ha senso|faccio bene)\b"):
            return await self._lot_advice(t)
        if _any(t, r"\b(guadagn\w*|fare|ottenere|tirare fuori) (di )?piu\b|\bpiu (soldi|profitt\w*|guadagn\w*)\b|"
                   r"\bmigliorare (i )?risultati\b") and _any(t, r"\b(come|cosa|consigl\w*|posso|devo|modo)\b"):
            return await self._more_profit()
        return None

    async def _channel_verdict(self, name: str) -> str:
        from . import optimizer as O, radar as R
        ccy = self._ccy()
        lines = [f"🤔 <b>{_esc(name)} conviene?</b> Ecco cosa dicono i numeri"]
        score = 0
        if not self.a._mt5():
            try:
                closed, _e, now = await self.a._trades(days=95)
                mine = [c for c in closed if c["channel"] == name]
                if mine:
                    tot = sum(c["profit"] for c in mine)
                    w = sum(1 for c in mine if c["profit"] > 0.005)
                    rec = [c for c in mine if c["time"] >= (now or time.time()) - 30 * 86400]
                    lines.append(f"💼 Risultati veri (90 giorni): {money(tot, ccy)} · {len(mine)} operazioni, "
                                 f"{100 * w / len(mine):.0f}% vinte"
                                 + (f" · ultimi 30 giorni {money(sum(c['profit'] for c in rec), ccy)}" if rec else ""))
                    score += (2 if tot > 0 else -2) if len(mine) >= 8 else (1 if tot > 0 else -1)
                else:
                    lines.append("💼 Risultati veri: nessuna operazione copiata negli ultimi 90 giorni.")
            except Exception:   # noqa: BLE001
                pass
        cid = self._cid(name)
        rep = R.load_report(cid) if cid is not None else None
        if rep and rep.stats:
            try:
                st, _lab, lot, rccy = self.a._radar_stats(rep, "")
                late = sum(1 for x in rep.signals if "ritardo" in x.status or "rifiuta" in x.status)
                lines.append(f"📡 Radar ({rep.days} giorni, {num(lot)} lotti): {self.a._radar_value(st, rccy)} · "
                             f"{st['executed']} operazioni, " + (f"{num(st['winrate'], 0)}% vinte" if st.get("winrate")
                                                                is not None else "")
                             + (f" · {late} segnali in ritardo" if late else ""))
                val = st.get("money") if st.get("money") is not None else st.get("points", 0)
                if st["executed"] >= 15:
                    score += 2 if (val or 0) > 0 else -2
                elif st["executed"] >= 5:
                    score += 1 if (val or 0) > 0 else -1
                if late and late >= max(3, 0.25 * max(1, st["signals"])):
                    lines.append("⚠️ Tanti segnali arrivano quando il prezzo ha già superato il primo TP: copiarlo è "
                                 "difficile.")
                    score -= 1
            except Exception:   # noqa: BLE001
                pass
        else:
            lines.append(f"📡 Radar: nessuna analisi (scrivimi «analizza {_esc(name)} col radar»).")
        try:
            data = O.load_result(cid) if cid is not None else None
            pick = ((data or {}).get("result") or {}).get("picks", {}).get("consigliata")
            if pick:
                res = data["result"]
                pm = pick["m"]["tot"] / max(1e-9, (res.get("weeks") or 1) / 4.345)
                lines.append(f"🔧 «Migliora impostazioni» ha una combinazione da circa {money(pm, ccy)} al mese: "
                             f"«impostazioni consigliate per {_esc(name)}».")
        except Exception:   # noqa: BLE001
            pass
        if score >= 3:
            lines.append("👍 <b>Finora conviene</b>: risultati veri e Radar vanno nella stessa direzione.")
        elif score >= 1:
            lines.append("🙂 <b>Sembra di sì, ma con pochi dati</b>: tienilo d'occhio.")
        elif score <= -3:
            lines.append("👎 <b>Finora non conviene</b>: valuta la pausa (⚙ accanto al canale → «Copia in pausa») o prova "
                         "«Migliora impostazioni».")
        elif score <= -1:
            lines.append("😐 <b>Per ora no</b>, ma i dati sono pochi: guardalo ancora un po' prima di decidere.")
        else:
            lines.append("🤷 <b>Non si può ancora dire</b>: servono più operazioni (o un Radar più lungo).")
        lines.append("<i>Sono numeri del passato: non garantiscono il futuro.</i>")
        return "\n".join(lines)

    async def _lot_advice(self, t) -> str:
        why = self.a._mt5()
        if why:
            return why
        s = self.eng.settings.get()
        st = self.eng.status_snapshot()
        ccy = self._ccy()
        bal = float((st["account"] or {}).get("balance") or 0)
        closed, _e, _now = await self.a._trades(days=95)
        lines = ["📏 <b>Cambiare il lotto?</b> I numeri", "Adesso: " + value_text("lot", s, ccy)]
        if closed:
            cum = peak = dd = 0.0
            for c in sorted(closed, key=lambda x: x["time"]):
                cum += c["profit"]
                peak = max(peak, cum)
                dd = max(dd, peak - cum)
            losses = [c["profit"] for c in closed if c["profit"] < -0.005]
            avg_l = sum(losses) / len(losses) if losses else 0.0
            tot = sum(c["profit"] for c in closed)
            lines.append(f"Ultimi 90 giorni: {money(tot, ccy)} su {len(closed)} operazioni · calo massimo "
                         f"{money(-dd, ccy)}" + (f" ({100 * dd / bal:.1f}% del saldo)" if bal else "")
                         + (f" · perdita media {money(avg_l, ccy)}" if losses else ""))
            if bal:
                lines.append(f"Con il lotto doppio: risultato {money(2 * tot, ccy)}, ma calo massimo {money(-2 * dd, ccy)} "
                             f"({200 * dd / bal:.1f}% del saldo).")
                risk = abs(avg_l) / bal * 100 if losses else 0
                if tot <= 0:
                    lines.append("👎 Con risultati negativi aumentare il lotto aumenta solo le perdite: prima sistema i "
                                 "canali (Radar, «Migliora impostazioni»).")
                elif dd / bal > 0.10 or risk > 2:
                    lines.append("⚠️ Il rischio è già alto per il tuo saldo: io non lo aumenterei.")
                elif len(closed) < 30:
                    lines.append("🙂 Va bene, ma con poche operazioni i numeri dicono poco: se aumenti, fallo a piccoli "
                                 "passi.")
                else:
                    lines.append("🙂 C'è margine: aumentarlo un po' (non raddoppiarlo di colpo) è ragionevole. Una regola "
                                 "prudente è non rischiare più dell'1-2% del saldo per segnale.")
        else:
            lines.append("Non ho ancora operazioni chiuse per fare i conti: parti piccolo.")
        lines.append("<i>Il lotto si cambia nell'app: Impostazioni → Trading → Dimensione (o ⚙ per un canale).</i>")
        return "\n".join(lines)

    async def _more_profit(self) -> str:
        lines = ["💡 <b>Guadagnare di più senza rischiare di più</b>"]
        try:
            if not self.a._mt5():
                closed, _e, _now = await self.a._trades(days=95)
                by: dict = {}
                for c in closed:
                    by.setdefault(c["channel"] or "?", []).append(c["profit"])
                if by:
                    rank = sorted(by.items(), key=lambda x: -sum(x[1]))
                    best, worst = rank[0], rank[-1]
                    if sum(worst[1]) < 0 and worst[0] != best[0]:
                        lines.append(f"1. Togli o metti in pausa i canali che perdono: <b>{_esc(worst[0])}</b> ha "
                                     f"fatto {money(sum(worst[1]), self._ccy())} in 90 giorni.")
                    lines.append(f"2. Il canale migliore finora è <b>{_esc(best[0])}</b> "
                                 f"({money(sum(best[1]), self._ccy())}).")
        except Exception:   # noqa: BLE001
            pass
        lines += ["• «Migliora impostazioni» su ogni canale: TP, pareggio e attesa del prezzo su misura, provate anche "
                  "sui mesi mai visti.",
                  "• Lascia acceso «Non entrare oltre il primo TP»: i segnali in ritardo sono quelli che fanno perdere.",
                  "• Pareggio all'entrata scritta dal canale (di base): non chiudi a pareggio quando il canale è ancora "
                  "dentro.",
                  "• «Quali canali funzionano meglio insieme?» e «cerca canali nuovi»: più canali buoni, non più lotto.",
                  "• Non alzare il lotto per recuperare: aumenta guadagni e perdite allo stesso modo."]
        return "\n".join(lines)

    # ------------------------------------------------------------ quando non ho capito
    def fallback(self, text: str) -> str | None:
        """Messaggio non capito: se nomina un'impostazione o una funzione, rispondo su quella invece di «non ho capito»."""
        t = clean(text)
        if not t:
            return None
        ans = feature_answer(t, self.eng.settings.get())
        if ans:
            return ans
        s, name = self._settings(text)
        # parla di un messaggio del canale («il canale manda SL e TP in due messaggi»): cosa faccio in quel caso
        tb = both(text)
        if _CHANNEL_SAYS.search(tb):
            for pat, fn in BEHAVIOR:
                if re.search(pat, tb):
                    return fn(s) + "\n<i>Ho capito così: se intendevi altro, scrivimelo con altre parole 🙂</i>"
        found = find_settings(text)
        if found and found[0][0] >= 0.7:
            key = found[0][1]
            row = next(r for r in SETTINGS if r[0] == key)
            return (f"⚙️ <b>{row[1]}</b>" + (f" di {_esc(name)}" if name else "") + f": "
                    f"{value_text(key, s, self._ccy())}\n{row[4]}\n📍 {row[2]}\n<i>Se intendevi altro, scrivimelo con "
                    "altre parole 🙂</i>")
        # ultima possibilità: l'argomento più vicino tra tutto quello che so del programma
        hit = search(text)
        if not hit:
            return None
        kind, key = hit[1]
        if kind == "setting":
            row = next(r for r in SETTINGS if r[0] == key)
            out = (f"⚙️ <b>{row[1]}</b>" + (f" di {_esc(name)}" if name else "") + f": "
                   f"{value_text(key, s, self._ccy())}\n{row[4]}\n📍 {row[2]}")
        elif kind == "behavior":
            out = BEHAVIOR[key][1](s)
        elif kind == "feature":
            ans = FEATURES[key][1]
            out = ans(s) if callable(ans) else ans
        else:
            from . import knowledge
            _aliases, title, txt = knowledge.TERMS[key]
            out = f"📖 <b>{title}</b>\n{txt}"
        return out + "\n<i>Ho capito così: se intendevi altro, scrivimelo con altre parole 🙂</i>"


# ============================================================================ per l'AI
def _plain(text: str) -> str:
    return re.sub(r"<[^>]+>", "", text).replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")


def knowledge_text(s: dict, ccy: str = "EUR") -> str:
    """Tutto quello che so del programma, in testo semplice (per l'AI del bot)."""
    out = ["IMPOSTAZIONI (valore attuale · cosa fa · dove si cambia):"]
    for key, label, where, _w, expl in SETTINGS:
        try:
            out.append(f"- {label}: {_plain(value_text(key, s, ccy))} · {expl} · {where}")
        except Exception:   # noqa: BLE001
            continue
    out.append("\nCOSA FA IL PROGRAMMA QUANDO IL CANALE SCRIVE…:")
    for _pat, fn in BEHAVIOR:
        try:
            out.append("- " + _plain(fn(s)).replace("\n", " "))
        except Exception:   # noqa: BLE001
            continue
    out.append("\nFUNZIONI DEL PROGRAMMA:")
    for _pat, ans in FEATURES:
        try:
            out.append("- " + _plain(ans(s) if callable(ans) else ans).replace("\n", " "))
        except Exception:   # noqa: BLE001
            continue
    return "\n".join(out)
