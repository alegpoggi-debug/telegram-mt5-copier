"""Cosa sa spiegare l'assistente: parole del trading e funzioni del programma, in parole semplici.

Ogni voce: (parole che la richiamano, spiegazione). Le parole sono già «pulite» (minuscole, senza accenti).
"""
from __future__ import annotations

TERMS: list[tuple[list[str], str, str]] = [
    (["spread"], "Spread",
     "È la differenza tra il prezzo a cui compri (ask) e quello a cui vendi (bid). È il costo che paghi al broker "
     "a ogni operazione: per questo un'operazione appena aperta parte sempre un po' in negativo. Quando il mercato "
     "è agitato o poco attivo (notte, notizie) lo spread si allarga."),
    (["pip", "pips"], "Pip",
     "È l'unità con cui si misurano i movimenti di prezzo. Sull'oro (XAUUSD) di solito 1 pip = 0,10 $ di prezzo "
     "(10 punti); sulle valute come EUR/USD 1 pip = 0,0001. La «distanza minima dallo Stop Loss» del programma è "
     "in pips."),
    (["punto", "punti", "point", "points"], "Punto",
     "È il movimento di prezzo più piccolo possibile per quello strumento (sull'oro di solito 0,01). Un pip vale "
     "di solito 10 punti. Spread, slippage e margini del programma sono in punti."),
    (["lotto", "lotti", "lot", "volume", "micro lotto"], "Lotto",
     "È la quantità che compri o vendi. 1 lotto di oro = 100 once; 0,01 lotti (micro lotto) = 1 oncia: con 0,01 "
     "lotti ogni dollaro di movimento dell'oro vale circa 1 $ di guadagno o perdita. Più lotti = più guadagno e più "
     "rischio, in proporzione."),
    (["stop loss", "stoploss", "sl"], "Stop Loss (SL)",
     "È il prezzo a cui l'operazione si chiude da sola in perdita, per limitare il danno se il mercato va contro. "
     "Lo indica il canale nel segnale e il programma lo mette subito su MetaTrader."),
    (["take profit", "takeprofit", "tp", "target"], "Take Profit (TP)",
     "È il prezzo a cui l'operazione si chiude da sola in guadagno. Se il segnale ha più TP (TP1, TP2…), il "
     "programma può aprire una posizione per ogni TP o usarne uno solo: lo scegli in Impostazioni → Trading."),
    (["pareggio", "break even", "breakeven", "be", "risk free"], "Pareggio (break even)",
     "Vuol dire spostare lo Stop Loss al prezzo di entrata: da quel momento, se il prezzo torna indietro, "
     "l'operazione si chiude in pari invece che in perdita. Il programma lo fa quando il canale lo chiede, dopo il "
     "TP1 se lo hai scelto, oppure quando lo chiedi tu («metti a pareggio»). Lo SL va esattamente al prezzo di entrata "
     "scritto dal canale, anche se il programma è entrato più su o più giù: così non chiudi a pareggio quando il canale "
     "non l'ha fatto. Il bottone «Pareggio» invece usa il prezzo in cui è entrato il programma."),
    (["trailing stop", "trailing"], "Trailing stop",
     "È uno Stop Loss che segue il prezzo quando va a tuo favore, mantenendo sempre la stessa distanza: protegge il "
     "guadagno man mano che cresce. Se il prezzo torna indietro, l'operazione si chiude al livello raggiunto."),
    (["drawdown", "calo massimo", "draw down"], "Calo massimo (drawdown)",
     "È la discesa più grande del conto (o dei risultati) da un punto alto al punto più basso successivo. Serve a "
     "capire quanto «fa male» una strategia nei momenti peggiori. Chiedimi «calo massimo del mese»."),
    (["margine libero", "free margin"], "Margine libero",
     "È la parte del conto ancora disponibile per aprire nuove operazioni. Se scende troppo, il broker può "
     "chiudere le operazioni in automatico (stop out)."),
    (["margine", "margin"], "Margine",
     "È la parte dei tuoi soldi che il broker «blocca» come garanzia finché un'operazione è aperta. Non è una "
     "spesa: torna disponibile quando l'operazione si chiude."),
    (["equity", "patrimonio"], "Patrimonio (equity)",
     "È quanto vale il conto in questo momento: il saldo più (o meno) il risultato delle operazioni ancora aperte. "
     "Se chiudessi tutto adesso, il saldo diventerebbe uguale all'equity."),
    (["saldo", "balance"], "Saldo",
     "È il denaro sul conto contando solo le operazioni già chiuse. Le operazioni aperte non lo cambiano finché non "
     "si chiudono."),
    (["leva", "leverage"], "Leva",
     "Permette di muovere somme più grandi di quelle depositate: con leva 1:100, 1.000 € muovono fino a 100.000 €. "
     "Aumenta guadagni e perdite allo stesso modo: per questo il lotto va scelto con prudenza."),
    (["swap", "rollover"], "Swap",
     "È un piccolo costo (o, raramente, un guadagno) che il broker applica alle operazioni tenute aperte oltre la "
     "mezzanotte del server. Il mercoledì di solito vale triplo."),
    (["commissione", "commissioni", "commission"], "Commissione",
     "È quanto il broker si fa pagare per ogni lotto scambiato, su alcuni tipi di conto. I risultati che ti mostro "
     "sono già al netto di commissioni e swap."),
    (["slippage"], "Slippage",
     "È la differenza tra il prezzo che ti aspettavi e quello a cui l'ordine è stato davvero eseguito, quando il "
     "mercato si muove velocemente. Il programma ti avvisa nell'Attività quando è più alto della soglia scelta."),
    (["ordine limit", "limit", "buy limit", "sell limit"], "Ordine limit",
     "È un ordine in attesa che entra a un prezzo migliore di quello attuale: un BUY LIMIT compra solo se il prezzo "
     "scende fino al livello indicato, un SELL LIMIT vende solo se sale fino a lì."),
    (["ordine stop", "buy stop", "sell stop", "stop order"], "Ordine stop",
     "È un ordine in attesa che entra quando il prezzo rompe un livello: un BUY STOP compra se il prezzo sale fino "
     "a lì, un SELL STOP vende se scende fino a lì."),
    (["ordine a mercato", "a mercato", "market", "now"], "Ordine a mercato",
     "È un'operazione aperta subito al prezzo attuale. Quando il segnale dice «NOW» o non indica un prezzo preciso, "
     "il programma entra a mercato."),
    (["buy", "long", "acquisto", "comprare"], "BUY (long)",
     "Vuol dire comprare: guadagni se il prezzo sale, perdi se scende."),
    (["sell", "short", "vendita", "vendere"], "SELL (short)",
     "Vuol dire vendere: guadagni se il prezzo scende, perdi se sale."),
    (["chiusura parziale", "parziale", "parziali", "partial"], "Chiusura parziale",
     "Vuol dire chiudere solo una parte del lotto (per esempio metà) per incassare una parte del guadagno e lasciare "
     "correre il resto."),
    (["tp1", "tp2", "tp3", "tp multipli", "piu tp"], "TP multipli",
     "Molti segnali hanno più obiettivi: TP1 (vicino), TP2, TP3 (più lontani). In Impostazioni → Trading scegli se "
     "aprire una posizione per ogni TP o usarne uno solo; puoi anche mettere a pareggio quando si raggiunge il TP1."),
    (["segnale", "segnali"], "Segnale",
     "È il messaggio del canale che dice cosa fare: BUY o SELL, su quale strumento, a che prezzo, con Stop Loss e "
     "Take Profit. Il programma lo legge e lo copia su MetaTrader."),
    (["canale", "canali"], "Canale",
     "È il canale Telegram da cui arrivano i segnali. Scegli quali copiare in Impostazioni → Telegram; con ⚙ puoi "
     "dare a ogni canale impostazioni diverse."),
    (["radar"], "Radar",
     "Il Radar simula come sarebbero andati i segnali di un canale, usando i prezzi veri, senza aprire niente. "
     "Serve a capire se un canale è buono prima di copiarlo, o a confrontare le impostazioni."),
    (["migliora impostazioni", "ottimizzatore", "ottimizza"], "Migliora impostazioni",
     "È il pulsante del Radar che prova migliaia di combinazioni di impostazioni sui segnali passati e ti propone "
     "la più costante, quella che guadagna di più e la più tranquilla. Le applichi con un clic."),
    (["modalita prova", "prova", "dry run", "simulazione"], "Modalità prova",
     "Con la modalità prova il programma legge i segnali e scrive cosa farebbe, ma non apre ordini veri. Si cambia "
     "in Impostazioni → Trading."),
    (["conto demo", "demo"], "Conto demo",
     "È un conto con soldi finti offerto dal broker: perfetto per provare il programma senza rischi."),
    (["conto reale", "reale"], "Conto reale",
     "È il conto con soldi veri. Per sicurezza il programma ci apre operazioni solo se lo permetti in "
     "Impostazioni → Trading."),
    (["ponte", "ea", "expert advisor", "telegrambridge", "bridge"], "Ponte (TelegramBridge)",
     "È il piccolo programma che gira dentro MetaTrader e riceve gli ordini dal Copier. Deve restare sul grafico, "
     "con Algo Trading acceso."),
    (["metatrader", "mt5", "meta trader"], "MetaTrader 5",
     "È la piattaforma del broker dove vengono aperte le operazioni. Il Copier ci parla attraverso il ponte "
     "TelegramBridge."),
    (["algo trading", "trading algoritmico", "autotrading"], "Algo Trading",
     "È il pulsante di MetaTrader che permette ai programmi (come il ponte) di aprire e chiudere operazioni. Deve "
     "essere acceso (verde)."),
    (["magic number", "magic"], "Magic number",
     "È un numero che il programma scrive su ogni sua operazione: così riconosce le sue e non tocca quelle aperte "
     "a mano."),
    (["risk reward", "rischio rendimento", "rapporto rischio rendimento", "rischio/rendimento", "rr", "r r", "risk to reward"],
     "Rischio/rendimento (risk reward)",
     "È il rapporto tra quanto puoi guadagnare e quanto puoi perdere in un'operazione: SL a 10 $ e TP a 20 $ = 1:2 "
     "(rischi 1 per guadagnarne 2). Con 1:2 basta vincere più di 1 volta su 3 per guadagnare; con 1:0,5 (TP vicino e SL "
     "lontano, come molti canali) serve vincere più di 2 volte su 3. Chiedimi «rischio rendimento della buy» per le "
     "operazioni aperte."),
    (["scalping", "scalp", "scalper"], "Scalping",
     "Operazioni molto brevi (minuti), con TP e SL vicini. Contano molto lo spread e la velocità: qualche secondo di "
     "ritardo nella copia cambia il prezzo di entrata."),
    (["swing", "swing trading"], "Swing trading",
     "Operazioni che durano giorni, con SL e TP lontani: conta meno la velocità, contano di più lo swap e le notizie."),
    (["notizie", "news", "nfp", "cpi", "fomc", "calendario economico"], "Notizie (news)",
     "I dati economici importanti (NFP, inflazione CPI, tassi della FED…) fanno muovere l'oro di molti dollari in pochi "
     "secondi: lo spread si allarga e SL e TP possono essere presi con scivolamento. Molti canali non mandano segnali "
     "durante le notizie."),
    (["stop out", "margin call", "chiusura forzata"], "Stop out / margin call",
     "Se il conto scende troppo rispetto al margine usato, il broker prima avvisa (margin call) e poi chiude da solo le "
     "operazioni in perdita (stop out). Si evita con lotti adatti al saldo e con lo SL sempre presente."),
    (["hedging", "copertura", "buy e sell insieme"], "Hedging",
     "Avere aperte insieme un BUY e un SELL sullo stesso strumento. Su MetaTrader 5 con conto «hedging» è possibile: il "
     "programma copia i segnali dei canali come arrivano, anche opposti."),
    (["copy trading", "copiare i segnali", "copytrading"], "Copy trading",
     "Copiare in automatico le operazioni di qualcun altro: è quello che fa questo programma con i segnali dei canali "
     "Telegram, con le tue impostazioni di rischio."),
    (["prop firm", "conto finanziato", "challenge", "ftmo"], "Prop firm",
     "Società che ti affidano un conto se superi una prova con limiti di perdita giornaliera e totale. Il programma "
     "funziona anche lì: imposta lotti piccoli e i limiti di posizioni aperte."),
    (["ecn", "stp", "raw spread", "conto raw"], "Conto ECN / raw spread",
     "Tipo di conto con spread molto basso e una commissione per lotto. Per lo scalping sull'oro di solito conviene."),
    (["entry", "entrata", "prezzo di entrata", "punto di entrata"], "Prezzo di entrata",
     "Il prezzo a cui il segnale dice di entrare (o la fascia, es. 2345-2340). Il programma entra al prezzo di mercato del "
     "momento, oppure aspetta il prezzo del segnale se l'opzione è accesa; il pareggio va all'entrata scritta dal canale."),
    (["pareggio dopo il primo tp", "be dopo tp1", "pareggio al tp1"], "Pareggio dopo il primo TP",
     "Con una posizione per ogni TP: quando la prima posizione prende il suo TP, lo SL delle altre va a pareggio "
     "(all'entrata scritta dal canale). Così il resto dell'operazione non può più finire in perdita."),
    (["win rate", "percentuale di vincite", "percentuale vinte"], "Percentuale di vincite",
     "È quante operazioni chiuse sono andate in guadagno su 100. Da sola non basta: conta anche quanto si vince e "
     "quanto si perde in media."),
    (["profit factor", "fattore di profitto"], "Profit factor",
     "È il totale guadagnato diviso il totale perso. Sopra 1 la strategia guadagna; sopra 1,5 è buona; sotto 1 "
     "perde. Chiedimi «medie del mese» per vederlo."),
    (["rischio", "rischio per operazione", "money management", "gestione del rischio"], "Rischio per operazione",
     "È quanto saresti disposto a perdere se un'operazione va a Stop Loss. Il programma può calcolare il lotto in "
     "base a una percentuale del saldo o a un importo fisso (Impostazioni → Trading → Calcolo del lotto)."),
    (["oro", "xauusd", "gold", "xau"], "Oro (XAUUSD)",
     "È il prezzo dell'oro in dollari per oncia. Si muove molto (anche 20-30 $ al giorno), quindi offre occasioni ma "
     "anche rischio: per questo è tra gli strumenti più usati dai canali di segnali."),
    (["forex", "valute", "cambi"], "Forex",
     "È il mercato delle valute (EUR/USD, GBP/USD…). È aperto 24 ore su 24 dal lunedì al venerdì."),
    (["volatilita", "volatile"], "Volatilità",
     "Indica quanto e quanto velocemente si muove il prezzo. Alta volatilità = movimenti grandi: più occasioni ma "
     "anche spread e slippage più alti."),
    (["orari di mercato", "sessioni", "sessione", "apertura del mercato"], "Orari di mercato",
     "Forex e oro sono aperti da domenica sera (verso le 23 italiane) a venerdì sera (verso le 23); l'oro fa anche "
     "una pausa di un'ora ogni sera, alla stessa ora. I momenti più movimentati sono l'apertura di Londra (9 "
     "italiane) e di New York (verso le 15:30), e le notizie economiche americane delle 14:30."),
    (["notifiche", "notifica", "bot"], "Notifiche e assistente",
     "Sono io 🙂 Ti scrivo quando si apre o chiude un'operazione e ogni sera il riepilogo; in più puoi farmi "
     "domande. Si regola in Impostazioni → Notifiche."),
    (["aspetta il prezzo", "fascia di entrata", "zona di entrata", "margine di entrata"], "Aspetta il prezzo",
     "Se il prezzo si è già allontanato da quello del segnale, il programma aspetta che ci torni (entro un margine e "
     "un tempo massimo) invece di entrare a un prezzo peggiore. Se il prezzo è migliore entra subito."),
    (["distanza minima", "distanza dallo stop loss", "distanza minima dallo stop loss"], "Distanza minima dallo SL",
     "Se al momento di entrare il prezzo è troppo vicino allo Stop Loss (per esempio 40 pips o meno), il programma "
     "non entra: sarebbe un'operazione con troppo rischio e poco spazio."),
    (["doppioni", "doppione", "duplicati", "messaggi doppi"], "Doppioni",
     "Se un canale ripete lo stesso segnale (stessi valori), il programma non lo apre due volte."),
]

TERMS += [
    (["ignorato", "ignorati", "ignorata"], "Segnale «ignorato» (Radar)",
     "Nel Radar vuol dire che, con le tue impostazioni, quel segnale non sarebbe stato copiato: per esempio era un "
     "doppione, arrivava in un giorno o orario escluso, lo spread era troppo alto, il prezzo era già troppo vicino "
     "allo Stop Loss o era già scappato via. Accanto trovi il motivo preciso."),
    (["senza prezzi"], "Segnale «senza prezzi» (Radar)",
     "Il Radar non ha trovato i prezzi di quel momento su MetaTrader (storico non disponibile per quello strumento o "
     "quel periodo), quindi non può simulare com'è andato. Non conta nei risultati."),
    (["scaduto", "scaduta", "mai eseguito", "ordine mai eseguito"], "Ordine «scaduto» / «mai eseguito» (Radar)",
     "Era un ordine in attesa (LIMIT o STOP) e il prezzo non è mai arrivato al livello di entrata nel tempo previsto: "
     "nessuna operazione, nessun guadagno né perdita."),
    (["tp hit", "tp raggiunto", "tp1 hit", "tp preso"], "«TP raggiunto»",
     "È il messaggio con cui il canale avvisa che un obiettivo è stato preso. In Impostazioni → Trading scegli cosa fare "
     "quando arriva: niente, chiudere una parte, mettere a pareggio, o tutte e due."),
    (["chiuso dal canale", "chiusa dal canale", "chiudete"], "Chiuso dal canale",
     "Il canale ha scritto di chiudere (per esempio «chiudete ora») prima che si arrivasse a TP o SL: il programma ha "
     "chiuso come da impostazioni."),
    (["modificato dal canale", "messaggio modificato", "modificati"], "Messaggio modificato dal canale",
     "Il canale ha cambiato il testo del segnale dopo averlo pubblicato (per esempio ha corretto lo Stop Loss): il "
     "programma se ne accorge e aggiorna l'operazione, se lo hai permesso nelle impostazioni."),
    (["lotto della stima", "lotto del radar"], "Lotto della stima del Radar",
     "È il lotto che il Radar usa per trasformare i punti in soldi. Si cambia in Impostazioni → Radar, in basso "
     "(«Stima in denaro»). Non cambia niente della copia vera."),
]

APP_OVERVIEW = (
    "🤖 <b>Come funziona il Copier</b>\n"
    "1. Legge i messaggi dei canali Telegram che hai scelto.\n"
    "2. Capisce i segnali (BUY/SELL, prezzo, SL, TP) e i messaggi di gestione (chiudete, pareggio, TP raggiunto…).\n"
    "3. Apre e gestisce le operazioni su MetaTrader 5 attraverso il ponte TelegramBridge, con le tue impostazioni "
    "di lotto e sicurezza.\n"
    "4. Il Radar simula i canali senza aprire niente, e «Migliora impostazioni» cerca le impostazioni migliori.\n"
    "5. Io ti aggiorno qui e rispondo alle tue domande.")


def lookup(clean_text: str):
    """La voce più adatta alla domanda (la parola più lunga trovata vince). None se non ce n'è."""
    t = f" {clean_text} "
    best = None
    for aliases, title, text in TERMS:
        for a in aliases:
            if f" {a} " in t and (best is None or len(a) > best[0]):
                best = (len(a), title, text)
    return (best[1], best[2]) if best else None


def topics() -> list[str]:
    return [title for _a, title, _t in TERMS]
