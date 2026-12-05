"""Esempi di frasi per ogni richiesta che l'assistente capisce.

Servono a due cose: ai test (ogni frase deve essere capita) e al «senso della frase» (brain.Semantic), che
confronta le frasi mai viste con questi esempi per capire cosa vuoi dire anche con parole diverse.
Formato: richiesta → frasi separate da «|» o da un a capo.
"""
CASES = {
"report": """com'è andata oggi?|come è andata oggi|comè andata oggi|come sta andando oggi|come va oggi|com'è andata ieri
quanto ho guadagnato oggi?|quanto ho fatto oggi|quanto abbiamo fatto oggi|quanto ho perso oggi|quanto ho vinto ieri
resoconto|resoconto di oggi|resoconto della settimana|resoconto del mese|resoconto di ieri|riepilogo|riepilogo settimanale
fammi il resoconto|mandami il riepilogo|dammi il report|report settimanale|report del mese|bilancio della settimana
risultati di oggi|risultato di ieri|i risultati della settimana|quante operazioni ho fatto oggi|quante operazioni ho aperto oggi
quante ne ho vinte questa settimana|percentuale di vincite|win rate del mese|quante ne ho perse|quanti trade ho fatto
quanto ho guadagnato questo mese|quanto ho fatto la settimana scorsa|quanto ho guadagnato il mese scorso|guadagni di lunedì
quanto ho guadagnato in totale|quanto ho fatto da sempre|guadagno totale|profitto della settimana|profitti di oggi
quanto ho fatto con l'oro questa settimana|resoconto oro|come è andato l'oro ieri|statistiche del mese
ultimi 3 giorni|resoconto degli ultimi 5 giorni|ultimi tre giorni|com'è andata stamattina|quanto ho fatto stamattina
qual è stata la migliore operazione della settimana|operazione peggiore del mese|rendimento del mese
resocnto di ieri|riepilgo della settimana|quanto ho guadagnto oggi|risultatti di oggi|resoconto dela setimana
📊 Oggi|📅 Settimana|🗓 Mese|oggi|ieri|settimana|mese
com'è andata a novembre?|resoconto di ottobre|quanto ho fatto il 15/11|risultati del 3 novembre|quanto ho fatto quest'anno
resoconto dal 1 al 10 novembre|quanto ho fatto nelle ultime 3 ore|risultati di martedì|bilancio dell'anno
come siamo andati oggi|che risultati abbiamo fatto|bilancio di oggi|giornata positiva?""",
"positions": """operazioni aperte|posizioni aperte|cosa ho aperto?|cosa c'è aperto|che operazioni ci sono aperte
quante operazioni ho aperte|quante operazioni ci sono aperte|quanti trade ho aperti
ci sono operazioni aperte?|quante operazioni aperte ho|mostrami le posizioni|le aperte|aperte|📂 Aperte
come vanno le operazioni aperte|come vanno le posizioni|operazioni in corso|trade in corso|ordini pendenti
dove è lo stop loss|a quanto è lo stop loss dell'oro|quanto manca al tp|quanto manca al take profit|dov'è il tp
fammi vedre le operazoni aperte|posizzioni aperte|operazini aperte
che posizioni ho|dimmi le operazioni in corso|cosa sta girando adesso|cosa c'è in ballo|ho qualcosa di aperto?
quanti lotti ho aperti in totale""",
"chart": """fammi vedere l'ultima operazione|mandami la foto dell'ultima operazione|foto|grafico|il grafico
grafico dell'oro|foto dell'oro|mostrami il grafico|immagine dell'ultima operazione
📈 Ultima operazione|ultima operazione|quella operazione|fammi vedere il grafico della 123456|mostrami la 123456
la precedente|precedente|un'altra|la successiva|grafco dell'oro|fotto dell'ultima
voglio vedere il grafico|mandami una foto|fammi vedere le candele""",
"screen": """screenshot|mandami uno screen|fammi uno screenshot|screenshot di metatrader|fammi vedere metatrader
mandami la foto di metatrader|foto dello schermo|schermata di metatrader|cattura schermo|screen dell'oro
grafico in tempo reale|grafico dell'oro in diretta|metatrader in diretta|voglio vedere in diretta|live
fammi vedere cosa succede su metatrader|mostrami metatrader|screenshot del grafico|screenshoot|scrennshot""",
"at_risk": """quanto sto rischiando|quanto rischio adesso|quanto posso perdere|quanto perdo se va allo stop
quanto perderei se prendono tutti gli stop|quanto ho a rischio|soldi a rischio|rischio aperto|rischio totale
se toccano gli stop quanto perdo|quanto potrei perdere con le aperte""",
"account": """quanto ho sul conto?|saldo|il saldo|conto|💰 Conto|qual è il mio saldo|quanti soldi ho
come si chiama il conto|come si chiama il mio conto|nome del conto|a chi è intestato il conto|quanti euro ho
quanti soldi ho sopra|su che conto sei collegato|è un conto reale o demo|sono sul conto reale?|che conto sto usando
quanto ho nel conto|equity|margine libero|quanto capitale ho|il mio conto|patrimonio|sldo|contto
quanto vale il mio conto|quanto c'è sul conto
con che broker sono?|che leva ho?|qual è il mio numero di conto|su che server sono""",
"history": """ultime operazioni chiuse|storico|lo storico|operazioni chiuse|le ultime chiuse|ultimi trade chiusi
fammi vedere lo storico|storico operazioni|operazioni passate""",
"close": """chiudi tutto|chiudi tutte le operazioni|chiudile tutte|chiudi l'oro|chiudi metà|chiudi metà oro
chiudi la 123456|chiudi il buy|chiudi le sell|chiudi quelle in perdita|chiudi quelle in guadagno|chiudila
chiudi il 30%|chiudere tutto|chiudi tuto|chiudi subito|incassa|prendi profitto""",
"breakeven": """metti a pareggio|metti tutto a pareggio|porta a break even|pareggio|sposta lo stop a pareggio
metti in pareggio l'oro|break even|proteggi le operazioni|risk free|mettila a pareggio""",
"pause": """pausa|metti in pausa|fermati|ferma tutto|sospendi la copia|stop|non copiare più|blocca la copia|⏸ Pausa
smetti di copiare""",
"resume": """riprendi|riparti|riattiva la copia|ricomincia a copiare|▶️ Riprendi|torna a copiare|sblocca""",
"negated": """non chiudere|non chiudere niente|non chiuderla|non mettere in pausa|non fermarti|non toccare niente
non chiudere l'oro|aspetta non chiudere|no non chiuderle""",
"status": """tutto ok?|ci sei?|funziona?|il programma funziona?|sei acceso?|sei collegato?|stai lavorando?
ci sono problemi?|è tutto collegato?|sei online
metatrader non si collega|il ponte non funziona|telegram è collegato?|c'è qualche errore?|tutto funziona?""",
"why": """perché non ha copiato?|perché non ha aperto l'ultimo segnale|come mai non è entrato|perché hai chiuso?
perché ho perso?|perché si è chiusa|come mai è andata in stop|perche non ha preso il segnale|motivo della chiusura
perché è in pausa""",
"last_signal": """ultimo segnale|📡 Ultimo segnale|qual è l'ultimo segnale|cosa ha mandato il canale|è arrivato qualcosa?
ci sono segnali?|nuovi segnali|ultimi messaggi|che canale ha mandato l'ultimo segnale|segnali di oggi
cosa ha scritto oro vip oggi?|mostrami l'ultimo messaggio di segnali pro|l'ultimo segnale dell'oro""",
"channels_rank": """quale canale rende di più?|qual è il canale migliore|canale migliore|🏆 Canale migliore|canale peggiore
quale canale guadagna di più|classifica dei canali|quale canale funziona meglio|quali canali perdono""",
"channels": """quali canali copi?|che canali segui|canali|lista dei canali|quanti canali copi|elenco canali""",
"price": """prezzo dell'oro|quanto sta l'oro|a quanto è l'oro|quotazione oro|🥇 Prezzo oro|prezzo|quanto vale il bitcoin
a quanto sta eurusd|prezzo del nasdaq|quanto costa l'argento|oro|bitcoin""",
"spread": """spread|quanto è lo spread|spread dell'oro|com'è lo spread""",
"market": """il mercato è aperto?|mercato aperto?|quando apre il mercato|a che ora apre|il mercato è chiuso?
quando riapre la borsa|i mercati sono aperti""",
"settings": """che lotto uso?|quanto rischio?|le impostazioni|impostazioni|sei in modalità prova?|che lotti usi
quante operazioni posso avere al massimo|come sei impostato|configurazione|a che ora mi mandi il riepilogo
che impostazioni ha segnali pro?|le notifiche sono attive?|aspetta il prezzo è attivo?|qual è la distanza minima dallo stop loss""",
"drawdown": """calo massimo|drawdown|qual è la perdita massima|serie peggiore|calo massimo del mese""",
"floating": """sto guadagnando?|sto perdendo?|quanto sto guadagnando adesso|in questo momento sono in positivo?
profitto in corso|quanto stanno guadagnando|al momento sto guadagnando?|flottante""",
"advice": """devo comprare?|cosa mi consigli?|conviene entrare?|l'oro salirà?|devo chiudere?|cosa faresti tu?
previsioni sull'oro|sale o scende?|dovrei vendere?""",
"howto": """come faccio a chiudere un'operazione?|come si mette a pareggio?|come posso cambiare il lotto?
come faccio a mettere in pausa""",
"explain": """cos'è lo spread?|cosa significa pareggio|che vuol dire break even|cos'è un pip|cosa vuol dire tp
cos'è il drawdown|spiegami cos'è il margine|a cosa serve il radar|come funziona il radar|come funziona il programma
come funziona?|cos'è la leva|cosa sono gli swap|che significa sl|cos'è un ordine limit|cosa vuol dire long
cos'è il profit factor|definizione di equity|che cos'è lo slippage|cos'è la modalità prova
a cosa serve migliora impostazioni|cos'è il magic number|cosa significa trailing stop
che differenza c'è tra saldo ed equity|differenza tra buy e sell
cos'è il radar?|come funziona migliora impostazioni?|cosa sono i doppioni|cosa vuol dire tp hit|cosa significa ignorato nel radar|cosa vuol dire senza prezzi|perché si chiama pareggio?|cosa vuol dire chiuso dal canale""",
"digest": """aggiornami|cosa è successo?|cosa mi sono perso?|novità?|fammi il punto della situazione|riassunto
come siamo messi?|situazione|dammi un riassunto|cosa è successo oggi|ci sono novità|fammi un riassunto della giornata""",
"compare": """oggi rispetto a ieri|confronta questa settimana con la scorsa|questo mese è meglio del mese scorso?
meglio questa settimana o la scorsa?|confronto con ieri|paragona oggi e ieri|come va rispetto alla settimana scorsa
meglio le buy o le sell?|confronta oro e argento|questa settimana contro la scorsa|sto andando meglio di ieri?
va meglio di ieri?""",
"best_time": """qual è il giorno migliore?|giorno peggiore|a che ora guadagno di più?|qual è l'orario migliore
in che giorno della settimana va meglio|quando guadagno di più|fascia oraria migliore|giornata migliore del mese
miglior giorno|quale giorno della settimana rende di più|che ora del giorno va meglio""",
"averages": """quanto guadagno in media?|media per operazione|guadagno medio|perdita media|profit factor
quanto dura in media un'operazione|durata media delle operazioni|qual è la media|medie del mese|rendimento medio
in media quanto vinco|quanto perdo in media""",
"projection": """se continuo così quanto faccio in un mese?|proiezione|quanto farò a fine mese|stima mensile
quanto potrei guadagnare in un anno|a fine anno quanto avrò fatto|quanto guadagnerò|proiezione del mese
se va avanti così quanto guadagno|stima per fine mese""",
"streak": """quante di fila ho vinto?|serie attuale|striscia positiva|quante consecutive|filotto
quante ne ho perse di fila|quante vinte di fila|sto vincendo di fila?""",
"records": """record|operazione più grande|la perdita più grande|il guadagno più grosso|miglior operazione di sempre
peggiore di sempre|massimo guadagno|il mio record|la vincita più grande""",
"video": """mandami il video della giornata|video di oggi|fammi il video|il video del riepilogo|voglio il video
fammi vedere il video della giornata|video|crea il video di oggi|un filmato della giornata""",
"hunt": """cerca canali nuovi|trovami dei canali nuovi|ci sono canali nuovi da provare?|cacciatore di canali
cercami altri canali di segnali|suggeriscimi qualche canale|canali da seguire|che canali potrei copiare?
scova nuovi canali buoni|trova canali migliori da provare|nuovi canali di segnali sull'oro|consigliami un canale""",
"honesty": """il canale è onesto?|segnali pro è onesto|quali canali sono disonesti|chi cancella i segnali persi
onestà dei canali|qualche canale bara?|cancellano i messaggi in perdita?|ci sono segnali cancellati?
voto di onestà|i tp sono falsi?|il canale truffa?|modificano i segnali persi?|nascondono le perdite?""",
"radar": """cosa dice il radar?|risultati del radar|il radar del canale segnali pro|come va segnali pro nel radar
quanto avrei guadagnato con segnali pro?|se avessi copiato free trading quanto avrei fatto|simulazione del canale oro vip|radar
com'è andata la simulazione|quale canale del radar è il migliore|quanti segnali ha mandato segnali pro
percentuale di vincite nel radar|risultato del radar in soldi|che canali sto osservando col radar
il radar quanto dice che avrei perso|quanto rende segnali pro secondo il radar|dammi i numeri del radar
cosa dice il radar di oggi?|il radar questa settimana com'è andato|quanto avrebbe fatto oro vip il mese scorso
risultati radar di novembre|aggiorna il radar|il radar è aggiornato?""",
"optimizer": """cosa consiglia migliora impostazioni?|quali impostazioni mi consigli per segnali pro|impostazioni consigliate
la combinazione consigliata|risultato di migliora impostazioni|cosa ha trovato l'ottimizzatore|proposte per free trading
quale impostazione conviene secondo il radar|che impostazioni dovrei usare""",
"missed": """cosa non hai capito?|domande non capite|quali frasi non hai capito""",
"navigation": """dove trovo il radar?|dove si cambia il lotto|dove vedo le notifiche|dove aggiungo un canale
dove trovo migliora impostazioni|in che punto dell'app vedo il grafico""",
"change_settings": """cambia il lotto a 0,05|metti il lotto a 0.02|alza il rischio al 2%|abbassa il lotto
imposta la distanza minima a 30 pips|modifica le impostazioni""",
"safety": """il programma è sicuro?|posso fidarmi?|è rischioso?|cosa succede se va via internet?|e se si spegne il mac?""",
"next_signal": """quando arriva il prossimo segnale?|quando mandano il prossimo segnale|a che ora arrivano di solito i segnali?""",
"notify_control": """non mandarmi più il riepilogo|mandami il riepilogo alle 21|smetti di mandarmi le notifiche delle aperture
riattiva le notifiche|non voglio più le notifiche|spegni le notifiche delle chiusure""",
"repeat": """ripeti|puoi ripetere?|ridimmelo|me lo rimandi?""",
"confused": """non ho capito|non capisco|in che senso?|spiegami meglio|cioè?""",
"greet": """ciao|ciao!|buongiorno|buonasera|hey|ehi|salve|ciao bot|ciao come va|buongiorno come stai|/start|start|menu""",
"help": """aiuto|help|cosa sai fare?|cosa puoi fare|comandi|❓ Aiuto|cosa posso chiederti|istruzioni
cosa sai fare in più?|che altre cose sai fare|hai altre funzioni?""",
"howareyou": """come stai?|come va?|tutto bene te?|come te la passi|stai bene?|tutto bene?""",
"identity": """chi sei?|come ti chiami?|sei un robot?|sei un'ai?|sei umano?|chi ti ha creato?|cosa sei
sei chatgpt?|sei intelligente?|chi ti ha programmato?""",
"joke": """raccontami una barzelletta|fammi ridere|dimmi una battuta|una barzelletta""",
"time": """che ore sono?|che giorno è oggi?|che ora è|che data è""",
"version": """che versione sei?|versione|sei aggiornato?|c'è un aggiornamento?""",
"thanks": """grazie|grazie mille|grazieee|grz|thanks|gentilissimo""",
"praise": """bravo|bravissimo|sei un mito|sei il migliore|ti voglio bene|grande!""",
"insult": """sei stupido|sei inutile|non capisci niente|fai schifo|idiota""",
"goodnight": """buonanotte|a domani|ci sentiamo dopo|vado a dormire|notte""",
"ack": """ok|va bene|perfetto|capito|👍|ok perfetto|d'accordo|top""",
"yes": """sì|si|confermo|vai|procedi""",
"no": """no|annulla|lascia stare|lascia perdere""",
}


def pairs():
    """Tutte le coppie (richiesta, frase)."""
    for intent, block in CASES.items():
        for q in block.replace("\n", "|").split("|"):
            if q.strip():
                yield intent, q.strip()
