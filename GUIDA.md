# Telegram → MT5 Copier: guida rapida (Mac)

Copia in automatico su MetaTrader 5 i segnali del canale Telegram che scegli. È **gratuito**: non usa crediti a pagamento (Claude, se lo vuoi, lavora con il tuo abbonamento) e tutto si imposta dalla finestra del programma.

---

## 1) Avvio (la prima volta installa tutto da solo)
1. Estrai lo zip, per esempio in *Documenti*.
2. Fai doppio clic su **`Avvia.command`**.
   - La prima volta il Mac potrebbe bloccarlo. In quel caso fai **tasto destro → Apri → Apri**. Serve solo la prima volta.
   - Se manca Python, il Mac propone di installarlo: accetta e poi rifai doppio clic su `Avvia.command`.
   - La prima installazione dura 1–3 minuti.
3. Si apre la finestra. In alto c'è il riquadro blu **Configurazione** con 4 passaggi: man mano che li completi diventano ✅.

## 2) Collegare Telegram: pulsante "Configura Telegram"
1. Premi **Apri my.telegram.org** e accedi con il tuo numero. Poi apri *API development tools*, crea un'app con nome a piacere e copia **api_id** e **api_hash** nei due campi.
2. Premi **Accedi a Telegram**: scrivi il numero (+39…) e il codice che ricevi nell'app Telegram. Se hai la verifica in due passaggi, ti chiede anche la password.
3. Si carica l'elenco dei tuoi canali: accendi **Copia** su GTMoFx (il canale da seguire).

## 3) Collegare MetaTrader 5: pulsante "Configura MetaTrader"
Prima installa MetaTrader 5 per Mac (dal sito del broker o da metatrader5.com), accedi al tuo **conto DEMO** e aprilo almeno una volta.
1. Premi **Installa il ponte in MetaTrader**: il file viene copiato da solo nella cartella giusta.
2. **Chiudi e riapri MetaTrader**.
3. Nel *Navigatore* (a sinistra) apri *Expert Advisors* e **trascina "TelegramBridge" su un grafico qualsiasi**.
4. Nella finestra che compare, scheda *Comuni*, spunta **Consenti Algo Trading** e premi OK.
5. Premi il pulsante **Algo Trading** in alto in MetaTrader: deve diventare **verde**.

Se "TelegramBridge" non compare: tasto destro su *Expert Advisors* → *Aggiorna*. Se ancora non c'è, aprilo con MetaEditor e premi *Compila*.

Quando il pallino **MetaTrader 5** nella finestra diventa verde, il collegamento è completo.

## 4) Prove (importante)
- Il programma parte in **MODALITÀ PROVA**: legge i messaggi e mostra cosa farebbe, ma **non apre ordini**.
- Con **🧪 Prova un messaggio** incolli un messaggio del canale e vedi subito come viene letto e quali ordini partirebbero.
- Quando tutto è giusto, vai in *Impostazioni → Trading* e spegni **Modalità prova**. Prova prima sul **conto demo**.
- Sul conto **reale** il programma non apre nulla finché non attivi *Consenti conto reale*.

---

## Impostazioni (pulsante nero in alto a destra)
| Pagina | Cosa trovi |
|---|---|
| **Telegram** | il tuo account e il canale da copiare |
| **MetaTrader** | il ponte e l'apertura automatica |
| **Claude** | legge lui i messaggi con il tuo abbonamento: stato, «Prova adesso», sempre / solo a guardare / spento |
| **Trading** | modalità prova, lotto, TP da copiare, gestione del rischio, pareggio; il resto è sotto «Altre impostazioni» |
| **Prova un messaggio** | incolli un messaggio e vedi come verrebbe letto |
| **Notifiche** | il bot di Telegram |

### Gestione del rischio (spenta finché non la accendi)
- **Entrate in più se il prezzo scende verso lo SL**: scegli quante, a quanti punti dallo SL l'ultima, e con che lotto. Quelle non prese si cancellano al TP1. *Più entrate vuol dire perdere di più se il prezzo tocca lo SL.*
- **Chiudi le entrate più alte**: mai da solo, quando il prezzo torna lì, oppure al TP1. Solo se le entrate sono a livelli diversi.
- **Segui «chiudete le entrate peggiori» del canale**: la stessa cosa, quando lo scrive il canale.

## La finestra principale
- Ogni segnale aperto ha la sua **scheda**: risultato in corso e la barra **SL → Entrata → TP** che si riempie con il prezzo. Sotto: *Grafico*, *Pareggio*, *Chiudi 50%*, *Chiudi* (solo quel segnale).
- **Tutte**: pareggio, chiudi 50% o **Chiudi tutto** (chiede conferma).
- **Pausa / Riprendi**: ferma i nuovi segnali; la gestione delle posizioni aperte continua.

## Da sapere
- Tieni aperti **MetaTrader** e il **programma**. L'app Telegram invece non serve aperta. Finché il programma è aperto, il Mac non va in stop.
- Le distanze sono in **punti** di MetaTrader: sul forex 1 pip = 10 punti; sull'oro 1 dollaro = 100 punti.
- Il programma tocca solo le operazioni che ha aperto lui. Le tue operazioni manuali restano libere.
- Il registro dettagliato si trova in `data/app.log`.

| Problema | Soluzione |
|---|---|
| Pallino MetaTrader rosso | TelegramBridge non è sul grafico, oppure *Algo Trading* non è verde |
| "simbolo non trovato sul broker" | *Orari e simboli → Nomi alternativi*: aggiungi `NOME_DEL_CANALE=NOME_DEL_BROKER` |
| Un messaggio non viene riconosciuto | incollalo in **Prova un messaggio** e aggiungi la parola mancante in *Parole chiave* |
| "RIFIUTATO … Invalid stops" | il prezzo è già oltre lo SL o il TP del segnale |
| "prezzo troppo lontano dall'entrata" | è la protezione *Distanza massima*: aumentala o mettila a 0 |

**Avvertenza:** il programma esegue i segnali e le tue regole ma non garantisce guadagni; il trading comporta il rischio di perdere il capitale. Fai sempre prima le prove sul conto demo.
