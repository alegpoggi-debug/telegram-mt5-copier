"""Tutte le impostazioni del programma (salvate in data/settings.json).

SCHEMA descrive ogni impostazione: la finestra Impostazioni viene costruita da qui.
"""
from __future__ import annotations

import copy
import json
import threading
from pathlib import Path

# ---------------------------------------------------------------- parole chiave predefinite
DEFAULT_KEYWORDS = {
    "kw_buy": "BUY, COMPRA, COMPRARE, LONG, ACQUISTA",
    "kw_sell": "SELL, VENDI, VENDERE, SHORT",
    "kw_limit": "LIMIT",
    "kw_stop_order": "STOP ORDER, BUY STOP, SELL STOP",
    "kw_entry": "ENTRY, ENTRATA, INGRESSO, PREZZO, PRICE, @, OPEN, NOW",
    "kw_sl": "SL, S/L, S.L., STOP LOSS, STOPLOSS, STOP",
    "kw_tp": "TP, T/P, T.P., TAKE PROFIT, TAKEPROFIT, TARGET, TG",
    "kw_breakeven": "BREAKEVEN, BREAK EVEN, BE, PAREGGIO, SL A PAREGGIO, SL IN BE, SL TO ENTRY, MOVE SL TO ENTRY, RISK FREE",
    "kw_close_all": "CLOSE ALL, CLOSE NOW, CHIUDETE, CHIUDI, CHIUDERE TUTTO, CLOSE, EXIT NOW",
    "kw_close_partial": "CHIUDETE METÀ, CHIUDETE META, CLOSE HALF, CLOSE PARTIAL, PARZIALE, PARZIALI, TAKE PARTIAL, SECURE PROFIT, "
                        "SECURE HALF, TAKE HALF, CHIUDETE UNA PARTE, METTETE IN SICUREZZA METÀ",
    "kw_cancel": "CANCEL, CANCELLA, CANCELLATE, ANNULLA, DELETE, ELIMINA, ORDINE CANCELLATO",
    "kw_move_sl": "MOVE SL, NEW SL, NUOVO SL, SPOSTA SL, SPOSTATE SL, SL A, SPOSTA LO SL, SPOSTATE LO SL, METTI LO SL, "
                  "METTETE LO SL, MOVE STOP, NEW STOP, NUOVO STOP, SL UPDATED TO, STOP UPDATED TO, STOP LEVEL UPDATED TO, "
                  "SL MOVED TO, CHANGE SL, MODIFICA SL",
    "kw_move_tp": "MOVE TP, NEW TP, NUOVO TP, SPOSTA TP, SPOSTA IL TP, SPOSTATE IL TP, METTI IL TP, METTETE IL TP, TP A, "
                  "TP UPDATED TO, TP MOVED TO, CHANGE TP, MODIFICA TP, NEW TARGET, NUOVO TARGET",
    "kw_add_entry": "ADD ENTRY, ADD AN ENTRY, ADD MORE, ADD BUY, ADD SELL, ADD POSITION, RE-ENTRY, RE ENTRY, REENTRY, "
                    "SECOND ENTRY, NEW ENTRY, ANOTHER ENTRY, AGGIUNGI, AGGIUNGETE, AGGIUNGIAMO, NUOVA ENTRATA, "
                    "SECONDA ENTRATA, ALTRA ENTRATA, ENTRATA AGGIUNTIVA, RIENTRO, RIENTRATE, RIENTRIAMO",
    "kw_tp_hit": "TP1 HIT, TP 1 HIT, TP1 PRESO, TP1 RAGGIUNTO, TP HIT, TARGET HIT, TP1 ✅, TP1✅",
    "kw_ignore": "",
}

DEFAULT_ALIASES = "GOLD=XAUUSD\nORO=XAUUSD\nXAU=XAUUSD\nSILVER=XAGUSD\nARGENTO=XAGUSD\nDOW=US30\nDJ30=US30\nNASDAQ=NAS100\nNAS=NAS100\nUSTEC=NAS100\nSP500=US500\nSPX=US500\nDAX=GER40\nGER30=GER40\nBTC=BTCUSD\nBITCOIN=BTCUSD\nOIL=USOIL\nPETROLIO=USOIL"

DEFAULTS = {
    # Telegram
    "tg_api_id": "",
    "tg_api_hash": "",
    "tg_channels": [],  # lista di {"id": int, "name": str}
    # MetaTrader
    "mt5_dir": "",
    "mt5_app": "",                 # l'app di MetaTrader in cui gira il ponte (la trova e la ricorda il programma)
    "mt5_auto_open": True,         # apre MetaTrader all'avvio del programma, se non è già aperto
    "mt5_self_repair": True,       # riapre MetaTrader se si chiude o si blocca
    "magic": 770077,
    "slippage_points": 30,   # solo per l'avviso: esecuzione peggiore di questi punti (non annulla nulla)
    # Volume e rischio
    "dry_run": True,
    "allow_real": False,
    "paused": False,
    "paused_channels": {},   # canali di cui non apro più segnali nuovi: {"id canale": {"since": ..., "why": ...}}
    "lot_mode": "fixed",
    "fixed_lot": 0.01,
    "risk_percent": 1.0,
    "risk_money": 10.0,
    "max_lot_per_trade": 0.10,
    "max_open_trades": 6,
    # Ingresso
    "multi_tp_mode": "split",
    "tp_index": 1,
    "max_tps": 0,                     # usa solo i primi N TP del segnale (0 = tutti, come sempre)
    "tp_pick": [],                    # TP da copiare scelti dal menu (es. [1, 2, 3] o [2]); vuoto = tutti
    "lot_split": "",
    "order_type_mode": "as_signal",
    "max_entry_distance_points": 0,
    "skip_past_tp1": True,            # non entrare se il prezzo ha già superato il primo TP (segnale in ritardo)
    "ignore_duplicates": True,
    "duplicate_window_min": 10,
    "radar_channels": [],  # canali solo osservati dal Radar: lista di {"id": int, "name": str}
    "radar_days": 30,
    "channel_overrides": {},  # impostazioni per canale delle versioni prima della 3.68 (restano salvate, non usate)
    "channel_sets": {},  # 4.02: le impostazioni proprie di un canale, {"id canale": {chiave: valore}}; il resto viene dalla Base
    "general_before_merge": {},  # 3.68: le generali com'erano prima di prendere quelle del canale (non si perde niente)
    "asked_410": False,               # fatto una volta: «close worst entries» acceso e «take profits» senza attesa
    "overrides_merged": False,  # 3.68: quelle del canale copiato sono già diventate le generali
    "removed_chats": [],
    # notifiche su Telegram (bot dell'utente)
    "notify_enabled": False,
    "notify_bot_token": "",
    "notify_chat_id": "",
    "notify_open": True,
    "notify_close": True,
    "notify_summary": True,
    "notify_summary_time": "22:00",      # canali tolti dall'elenco con il cestino
    "iphone": False,                    # app per iPhone: il Mac risponde al telefono collegato (iphone.py)
    "buddy": True,                      # Claude scrive e risponde sul bot come un assistente (buddy.py)
    "notify_chat": True,                # il bot risponde quando gli scrivi (assistente)
    "notify_summary_format": "text",    # riepilogo serale: "text" (scritto) o "video" (video animato)
    "hunter_auto": True,                # cacciatore di canali: la domenica cerca canali nuovi da solo
    "streak_alert": True,               # avviso con il motivo dopo 3 Stop Loss di fila sullo stesso canale
    "zone_wait": False,
    "zone_wait_seconds": 15,
    "min_sl_distance_pips": 40,   # non entra se il prezzo è a questi pips (o meno) dallo Stop Loss; 0 = no
    "zone_margin_points": 0,
    "max_spread_points": 0,
    "pending_expiry_min": 0,
    "no_sl_mode": "ignore",
    "default_sl_points": 300,
    "no_tp_mode": "open",
    "default_tp_points": 300,
    "sl_adjust_points": 0,
    "tp_adjust_points": 0,
    "reverse": False,
    "default_symbol": "",
    "direction_filter": "both",
    # Orari e simboli
    "allowed_symbols": "",
    "blocked_symbols": "",
    "symbol_aliases": DEFAULT_ALIASES,
    # Gestione automatica
    "be_on_tp1": True,
    "be_tp_n": 1,                    # pareggio dopo il TP1 o il TP2 del canale
    "be_before_one": {},             # com'erano i pareggi prima della 3.73 (adesso se ne sceglie uno solo)
    "be_offset_points": 10,
    "be_after_points": 0,
    "trailing_points": 0,
    "trailing_step_points": 10,
    # Gestione del rischio (3.68)
    "scale_in": False,               # entrate in più se il prezzo scende verso lo SL
    "scale_in_count": 2,             # quante entrate in più al massimo per segnale
    "scale_in_sl_points": 300,       # l'ultima entrata in più a questi punti dallo SL
    "hustle_min_rr": 0,              # solo achustle VIP: non entra se TP/SL è più piccolo di così (0 = spento, lo accende il capo)
    "scale_in_lot_pct": 100,         # lotto di ogni entrata in più, in % di quello della prima
    "zone_add": False,               # non più usata dalla 3.73: l'entrata in più si mette solo quando lo dice il canale
    "zone_add_lot_pct": 50,          # entrata in più chiesta dal canale: lotto in % della prima (minimo 0,01)
    "zone_add_tp": 1,                # … e il suo TP: 1 o 2
    "close_top_mode": "off",         # chiudi le entrate più alte: off / back (prezzo tornato lì) / tp1 (al TP1)
    "follow_close_worst": False,     # «close worst/top entries» del canale: chiude le entrate più alte
    # Messaggi del canale
    "updates_target": "last_signal",
    "follow_edits": True,
    "follow_breakeven": False,       # un pareggio solo per volta: vedi one_breakeven
    "be_price": "channel",            # pareggio: esattamente all'entrata scritta dal canale ("program" = dove è entrato)
    "follow_close": True,
    "follow_partial": True,
    "take_levels": 1,                # «prendete profitto» senza dire quanto, entrate a livelli diversi: livelli da chiudere
    "take_percent": 30,              # … e con un livello solo: percentuale da chiudere
    "take_tp_first": "far",          # posizioni da 0,01 (non si dividono): prima quella col TP più lontano / vicino
    "take_again_min": 10,            # … e dopo quanti minuti si può rifare sullo stesso segnale
    "partial_percent": 50,           # non più usata dalla 3.70 (resta salvata)
    "follow_cancel": True,
    "follow_move_sl": True,
    "follow_move_tp": True,          # «sposta il TP a …» del canale
    "claude_risk": "off",            # SPERIMENTALE (risk.py): Claude sceglie TP e lotti. off / watch / on
    "claude_risk_pct": 2.0,          # … perdendo al massimo questa % del conto in un trade
    "claude_risk_about": "",         # … e tenendo conto di come si descrive chi usa il programma
    "claude_mode": "on",             # Claude legge tutti i messaggi: on (decide lui) / watch (solo a guardare) / off
    "claude_timeout": 15,            # secondi: se Claude non risponde in tempo vale la lettura del programma
    "follow_add_entry": False,       # «aggiungi un'entrata a …»: apre posizioni in più, quindi di base è spento
    "add_entry_max": 1,              # entrate aggiunte al massimo per ogni segnale
    "protect_chatter": True,         # commenti, racconti, domande, risultati e pubblicità non sono mai istruzioni
    "tp_hit_action": "nothing",
    "tp_hit_partial_percent": 50,
    # Lettore AI: lavora insieme al lettore del programma (solo se c'è una chiave; senza, il programma legge da solo)
    "ai_enabled": True,
    "ai_provider": "gemini",          # "gemini" (Google, gratis) oppure "openai" (ChatGPT)
    "ai_key": "",
    "ai_model": "",                   # vuoto = sceglie da solo il modello migliore disponibile
    "ai_bot": True,                   # l'AI risponde anche nel bot di Telegram (domande libere, analisi)
    **DEFAULT_KEYWORDS,
}

# ---------------------------------------------------------------- schema per la finestra
# (chiave, etichetta, tipo, opzioni, aiuto)
SCHEMA = {
    "Volume e rischio": [
        ("dry_run", "Modalità PROVA (legge e mostra, ma non apre ordini)", "bool", None, "Tienila attiva finché non hai verificato che tutto funziona."),
        ("allow_real", "Permetti operazioni sul conto REALE", "bool", None, "Se disattivato, sul conto reale il programma non apre nulla."),
        ("lot_mode", "Come calcolare il lotto", "choice", [("fixed", "Lotto fisso per ogni posizione"), ("risk_percent", "% del saldo rischiata per segnale"), ("risk_money", "Importo fisso rischiato per segnale")], None),
        ("fixed_lot", "Lotto fisso", "float", (0.01, 100, 2), None),
        ("risk_percent", "Rischio % per segnale", "float", (0.01, 20, 2), "Diviso tra le posizioni del segnale. Serve lo SL."),
        ("risk_money", "Importo rischiato per segnale (valuta conto)", "float", (0.1, 100000, 2), "Diviso tra le posizioni del segnale. Serve lo SL."),
        ("max_lot_per_trade", "Lotto massimo per singola posizione", "float", (0.01, 100, 2), None),
        ("max_open_trades", "Posizioni aperte massime", "int", (1, 500), None),
    ],
    "Ingresso": [
        ("multi_tp_mode", "Segnali con più TP", "choice", [("split", "Una posizione per ogni TP"), ("first", "Una posizione, solo primo TP"), ("last", "Una posizione, solo ultimo TP"), ("index", "Una posizione, TP numero…")], None),
        ("tp_index", "TP numero (se scelto sopra)", "int", (1, 10), None),
        ("tp_pick", "TP da copiare (TP1…TP5; vuoto = tutti)", "tp_pick", None,
         "Spunta i TP da copiare: tutti, solo i primi 3, solo il TP2… Se il segnale non ha nessuno dei TP scelti si usa il "
         "suo ultimo TP. Con tutti e 5 spuntati si copiano anche TP6, TP7…"),
        ("max_tps", "Usa solo i primi TP del segnale (0 = tutti)", "int", (0, 10),
         "Esempio 3: con TP1…TP5 copia solo TP1, TP2 e TP3 (gli altri TP vengono ignorati). Vale anche per «solo "
         "l'ultimo TP» (diventa il TP3)."),
        ("lot_split", "Ripartizione lotto tra i TP (es. 50,30,20 — vuoto = uguale)", "str", None, "Percentuali del lotto/rischio per TP1, TP2, TP3… Con lotto fisso, il lotto fisso diventa il totale del segnale."),
        ("order_type_mode", "Tipo di ordine", "choice", [("as_signal", "Come indicato nel segnale"), ("market", "Sempre a mercato"), ("limit", "Sempre pendente al prezzo di entrata")], None),
        ("max_entry_distance_points", "Distanza massima dal prezzo di entrata (punti, 0 = nessun controllo)", "int", (0, 1000000), "Se il prezzo è già troppo lontano dall'entrata del segnale, non entra."),
        ("skip_past_tp1", "Non entrare se il prezzo ha già superato il primo TP (segnale in ritardo)", "bool", None,
         "Se quando arriva il segnale il prezzo è già oltre il primo TP, il segnale è in ritardo: il programma aspetta "
         "(per il tempo di «Aspetta il prezzo del segnale») che il prezzo torni prima del TP, altrimenti lo lascia "
         "perdere. MetaTrader comunque rifiuta le posizioni con il TP già superato."),
        ("pending_expiry_min", "Scadenza ordini pendenti (minuti, 0 = mai)", "int", (0, 100000), None),
        ("no_sl_mode", "Segnali senza Stop Loss", "choice", [("ignore", "Ignora il segnale"), ("default", "Usa lo SL predefinito"), ("none", "Apri senza SL (rischioso)")], None),
        ("default_sl_points", "SL predefinito (punti)", "int", (1, 1000000), None),
        ("no_tp_mode", "Segnali senza Take Profit", "choice", [("open", "Apri senza TP"), ("default", "Usa il TP predefinito")], None),
        ("default_tp_points", "TP predefinito (punti)", "int", (1, 1000000), None),
        ("sl_adjust_points", "Allarga lo SL di (punti)", "int", (-100000, 100000), "Positivo = SL più lontano, negativo = più vicino."),
        ("tp_adjust_points", "Anticipa il TP di (punti)", "int", (-100000, 100000), "Positivo = TP più vicino (più facile da prendere)."),
        ("default_symbol", "Simbolo da usare se il segnale non lo indica (vuoto = ignora)", "str", None, "Utile se il canale fa segnali solo su uno strumento, es. XAUUSD."),
        ("reverse", "Inverti i segnali (BUY ↔ SELL)", "bool", None, None),
        ("direction_filter", "Direzioni ammesse", "choice", [("both", "BUY e SELL"), ("buy", "Solo BUY"), ("sell", "Solo SELL")], None),
    ],
    "Simboli": [
        ("allowed_symbols", "Simboli ammessi (separati da virgola, vuoto = tutti)", "str", None, None),
        ("blocked_symbols", "Simboli bloccati (separati da virgola)", "str", None, None),
        ("symbol_aliases", "Nomi alternativi (uno per riga: NOME_CANALE=NOME_BROKER)", "text", None, "Il suffisso del broker (es. .m, .pro) viene trovato da solo."),
    ],
    "Gestione automatica": [
        ("be_on_tp1", "Pareggio da solo quando il prezzo arriva al TP", "bool", None,
         "Le posizioni ancora aperte del segnale vanno a pareggio."),
        ("be_tp_n", "A quale TP", "choice", [(1, "Al TP1"), (2, "Al TP2")], None),
        ("be_offset_points", "Pareggio + (punti)", "int", (-10000, 10000), "Lo SL va al prezzo di entrata più questi punti, per coprire commissioni."),
        ("be_after_points", "Sposta a pareggio dopo X punti di profitto (0 = no)", "int", (0, 1000000), None),
        ("trailing_points", "Trailing stop a X punti (0 = no)", "int", (0, 1000000), None),
        ("trailing_step_points", "Passo del trailing (punti)", "int", (1, 100000), None),
    ],
    "Gestione del rischio": [
        ("hustle_min_rr", "Solo achustle VIP: rapporto minimo tra TP e SL", "float", (0, 10, 2),
         "1,4 = entra se il TP è almeno 1,4 volte lo SL (rapporto 1:1,4). 0 = spento. Mo non c'entra."),
        ("zone_add_lot_pct", "Entrata in più chiesta dal canale: lotto (% della prima)", "int", (10, 100), "Minimo 0,01."),
        ("zone_add_tp", "Entrata in più chiesta dal canale: TP", "choice", [(1, "TP1"), (2, "TP2")], None),
        ("scale_in", "Entrate in più se il prezzo scende verso lo SL", "bool", None,
         "Dopo l'entrata del segnale mette degli ordini in attesa più vicini allo Stop Loss, con lo stesso SL e gli stessi "
         "TP: se il prezzo scende un po' prima di ripartire entri anche lì, a un prezzo migliore. Gli ordini non presi si "
         "cancellano quando il prezzo arriva al TP1 o il segnale si chiude."),
        ("scale_in_count", "Quante entrate in più al massimo", "int", (1, 5),
         "Divise in parti uguali tra l'entrata e il livello scelto qui sotto."),
        ("scale_in_sl_points", "L'ultima entrata in più a quanti punti dallo SL", "int", (0, 100000),
         "Oro: 100 punti = 1 dollaro. Per esempio 300 = l'ultima entrata 3 $ prima dello SL."),
        ("scale_in_lot_pct", "Lotto di ogni entrata in più (% della prima)", "int", (10, 200),
         "100 = stesso lotto della prima entrata, 50 = metà."),
        ("close_top_mode", "Chiudi le entrate più alte", "choice",
         [("off", "Mai da solo"), ("back", "Quando il prezzo torna lì (a circa zero)"), ("tp1", "Al TP1")],
         "Solo se hai entrate a livelli davvero diversi (per esempio con le entrate in più): chiude quelle peggiori (BUY: "
         "le più alte; SELL: le più basse) e tiene le migliori. Con un'entrata sola non fa niente."),
        ("follow_close_worst", "Esegui «chiudete le entrate peggiori» del canale", "bool", None,
         "Quando il canale scrive «close worst/top entries»: chiude le tue entrate più alte, solo se ne hai a livelli "
         "diversi. Con un'entrata sola non fa niente."),
    ],
    "Messaggi del canale": [
        ("claude_mode", "Claude legge i messaggi", "choice",
         [("on", "Sempre: decide lui"), ("watch", "Solo a guardare (scrive nel registro)"), ("off", "Spento")],
         "Usa Claude Code installato sul Mac, con il tuo abbonamento (niente crediti API). Se non risponde legge il "
         "programma."),
        ("claude_risk", "Claude gestisce il rischio (sperimentale)", "choice",
         [("off", "Spento"), ("watch", "Solo a guardare"), ("on", "Acceso")],
         "Per ogni segnale sceglie quali TP seguire e con che lotti."),
        ("claude_risk_pct", "Quanto puoi perdere in un trade (% del conto)", "float", (0.1, 20, 1), None),
        ("claude_risk_about", "Come sei tu (per Claude)", "str", None, None),
        ("claude_timeout", "Quanto aspettare Claude al massimo (secondi)", "int", (3, 60), None),
        ("updates_target", "Gli aggiornamenti senza 'rispondi' valgono per", "choice", [("last_signal", "L'ultimo segnale del canale"), ("all_channel", "Tutte le posizioni del canale")], "Se il messaggio è una risposta a un segnale vale sempre per quel segnale."),
        ("follow_edits", "Segui i messaggi modificati (aggiorna SL/TP o apre se diventa un segnale)", "bool", None, None),
        ("follow_breakeven", "Esegui 'SL a pareggio' del canale", "bool", None, None),
        ("be_price", "Pareggio: dove va lo SL", "choice",
         [("channel", "All'entrata scritta dal canale (consigliato)"), ("program", "Al prezzo in cui è entrato il programma")],
         "Come il canale: lo SL va esattamente al prezzo di entrata scritto nel segnale, anche se il programma è entrato "
         "più su o più giù (per esempio nel margine). Così non chiudi «a pareggio» quando il canale è ancora dentro. "
         "Vale per i pareggi chiesti dal canale ('SL a pareggio', 'TP raggiunto', 'chiudete metà e pareggio') e per "
         "quelli automatici (dopo il TP1, dopo X punti). Se il canale non ha scritto il prezzo o il prezzo è già oltre, "
         "si usa l'entrata del programma e il registro dice perché. Il bottone «Pareggio» usa il prezzo del programma."),
        ("follow_move_sl", "Esegui 'nuovo SL a …' del canale", "bool", None, None),
        ("follow_move_tp", "Esegui 'nuovo TP a …' del canale", "bool", None, None),
        ("follow_add_entry", "Esegui 'aggiungi un'entrata a …' del canale", "bool", None,
         "Apre una posizione in più sullo stesso segnale, con lo stesso SL e gli stessi TP (se il messaggio non ne dà altri). "
         "L'ordine resta valido solo finché il segnale è aperto."),
        ("add_entry_max", "Entrate aggiunte al massimo per segnale", "int", (1, 10), None),
        ("protect_chatter", "Protezione dai messaggi che non sono istruzioni", "bool", None,
         "Commenti, racconti («ho aggiunto un'entrata e ho fatto…»), domande, riepiloghi dei risultati e pubblicità "
         "non diventano mai segnali né istruzioni."),
        ("follow_close", "Esegui 'chiudete' del canale", "bool", None, None),
        ("follow_partial", "Segui «prendete profitto» / «chiudete una parte» del canale", "bool", None,
         "Lo fa sempre, anche in perdita. Se il canale dice quanto chiude quello, altrimenti quanto scegli qui sotto."),
        ("take_levels", "Prendete profitto: livelli da chiudere", "int", (1, 10),
         "Se le entrate sono a livelli diversi: quanti livelli togliere ogni volta, dal peggiore. Se sono tutti quelli "
         "aperti chiude tutto il segnale."),
        ("take_percent", "Prendete profitto: percentuale da chiudere", "int", (1, 100),
         "Se le entrate sono tutte allo stesso livello: quanto togliere ogni volta. 100 = chiude tutto."),
        ("take_tp_first", "Prendete profitto: quale TP chiudere prima", "choice",
         [("far", "Il più lontano"), ("near", "Il più vicino")],
         "Le posizioni da 0,01 non si dividono: ne chiude alcune intere, cominciando da questo TP."),
        ("take_again_min", "Prendete profitto: si può rifare dopo (minuti)", "int", (0, 240),
         "Se il canale lo riscrive prima, sullo stesso segnale non chiude altro. 0 = lo fa ogni volta."),
        ("follow_cancel", "Esegui 'cancellate l'ordine' del canale", "bool", None, None),
        ("tp_hit_action", "Quando il canale scrive 'TP raggiunto'", "choice", [("nothing", "Non fare nulla"), ("breakeven", "Sposta SL a pareggio"), ("partial", "Chiudi una parte"), ("partial_be", "Chiudi una parte e SL a pareggio")], None),
        ("tp_hit_partial_percent", "Parte da chiudere al 'TP raggiunto' (%)", "int", (1, 99), None),
    ],
    "Parole chiave": [
        ("kw_buy", "Parole per BUY", "str", None, None),
        ("kw_sell", "Parole per SELL", "str", None, None),
        ("kw_limit", "Parole per ordine LIMIT", "str", None, None),
        ("kw_stop_order", "Parole per ordine STOP (pendente)", "str", None, None),
        ("kw_entry", "Parole per il prezzo di entrata", "str", None, None),
        ("kw_sl", "Parole per Stop Loss", "str", None, None),
        ("kw_tp", "Parole per Take Profit", "str", None, None),
        ("kw_breakeven", "Frasi per 'SL a pareggio'", "str", None, None),
        ("kw_move_sl", "Frasi per 'nuovo SL a …'", "str", None, None),
        ("kw_move_tp", "Frasi per 'nuovo TP a …'", "str", None, None),
        ("kw_add_entry", "Frasi per 'aggiungi un'entrata a …'", "str", None, None),
        ("kw_close_all", "Frasi per 'chiudete'", "str", None, None),
        ("kw_close_partial", "Frasi per 'chiudete parziale'", "str", None, None),
        ("kw_cancel", "Frasi per 'cancellate l'ordine'", "str", None, None),
        ("kw_tp_hit", "Frasi per 'TP raggiunto'", "str", None, None),
        ("kw_ignore", "Ignora i messaggi che contengono", "str", None, "Es. RISULTATI, PROMO, VIP"),
    ],
}


# impostazioni che prima della 3.68 si potevano personalizzare per ogni canale (servono a unirle nelle generali)
CHANNEL_KEYS = ["lot_mode", "fixed_lot", "risk_percent", "risk_money", "multi_tp_mode", "no_sl_mode",
                "default_sl_points", "follow_breakeven", "be_price", "be_on_tp1", "be_after_points", "be_offset_points",
                "tp_hit_action", "tp_hit_partial_percent", "zone_wait", "zone_wait_seconds", "zone_margin_points", "skip_past_tp1",
                "min_sl_distance_pips", "tp_index", "max_tps", "tp_pick", "lot_split", "sl_adjust_points", "tp_adjust_points",
                "trailing_points", "trailing_step_points", "direction_filter", "follow_move_sl", "follow_move_tp",
                "follow_add_entry", "add_entry_max", "protect_chatter"]


def picked_tps(s: dict, n: int) -> list[int]:
    """Quali TP del segnale copiare (1 = TP1…), su n TP: «TP da copiare» (menu) e «solo i primi N».
    Se il segnale non ha nessuno dei TP scelti si usa il suo ultimo TP (non si perde il segnale)."""
    idx = list(range(1, n + 1))
    mt = int(s.get("max_tps") or 0)
    if mt > 0:
        idx = idx[:mt]
    pick = set()
    for x in s.get("tp_pick") or []:
        try:
            if int(x) >= 1:
                pick.add(int(x))
        except (TypeError, ValueError):
            continue
    if pick and not {1, 2, 3, 4, 5} <= pick:          # tutti e 5 spuntati = tutti i TP (anche TP6, TP7…)
        chosen = [i for i in idx if i in pick]
        idx = chosen or idx[-1:]
    return idx


# impostazioni che si possono cambiare in un canale solo (4.02). Le altre valgono per tutto il conto: prova, reale, posizioni massime, Claude
CHANNEL_OWN = frozenset(
    [r[0] for g in ("Volume e rischio", "Ingresso", "Gestione automatica", "Gestione del rischio", "Messaggi del canale") for r in SCHEMA[g]]
    + CHANNEL_KEYS + ["ignore_duplicates", "duplicate_window_min", "max_spread_points"]) - {
    "dry_run", "allow_real", "max_open_trades", "default_symbol", "reverse", "claude_mode", "claude_risk", "claude_risk_pct", "claude_risk_about",
    "claude_timeout", "updates_target", "follow_edits"}
# impostazioni che vanno sempre insieme
TOGETHER = [{"lot_mode", "fixed_lot", "risk_percent", "risk_money"}, {"tp_pick", "max_tps", "multi_tp_mode", "tp_index"},
            {"be_on_tp1", "be_tp_n", "be_after_points", "follow_breakeven"}]


def for_channel(general: dict, cid) -> dict:
    """Impostazioni valide per un canale: quelle della Base, con sopra quelle proprie della sua cartella (4.02)."""
    s = dict(general)
    own = {k: v for k, v in ((general.get("channel_sets") or {}).get(str(cid)) or {}).items() if k in CHANNEL_OWN}
    if own:
        s.update(copy.deepcopy(own))
        one_breakeven(s, own)
    s["channel_paused"] = str(cid) in (general.get("paused_channels") or {})
    return s


def merge_channel_overrides(data: dict) -> str | None:
    """Una volta sola (3.68): le impostazioni personalizzate del canale che copi diventano quelle generali, così il
    programma continua a comportarsi come prima. Le personalizzazioni restano salvate nel file (non si cancella
    niente). Con più canali copiati personalizzati vale quello col nome di GTMoFx, se c'è; altrimenti niente.
    Ritorna il nome del canale usato, o None."""
    if data.get("overrides_merged"):
        return None
    data["overrides_merged"] = True
    over = data.get("channel_overrides") or {}
    copied = [c for c in (data.get("tg_channels") or []) if isinstance(c, dict) and str(c.get("id")) in over]
    if len(copied) > 1:
        copied = [c for c in copied if "MOFX" in str(c.get("name", "")).upper().replace(" ", "")
                  or "GOLDTRADERMO" in str(c.get("name", "")).upper().replace(" ", "")] or []
    if len(copied) != 1:
        return None
    ch = copied[0]
    vals = {k: v for k, v in (over.get(str(ch.get("id"))) or {}).items() if k in CHANNEL_KEYS and k in data}
    data["general_before_merge"] = {k: data[k] for k in vals}
    data.update(vals)
    return str(ch.get("name") or ch.get("id"))


# valori di base delle versioni precedenti: chi non li ha cambiati riceve quelli nuovi
OLD_DEFAULTS = {"kw_move_sl": "MOVE SL, NEW SL, NUOVO SL, SPOSTA SL, SPOSTATE SL, SL A",
                "kw_close_partial": "CHIUDETE METÀ, CHIUDETE META, CLOSE HALF, CLOSE PARTIAL, PARZIALE, PARZIALI, "
                                    "TAKE PARTIAL, SECURE PROFIT"}


def one_breakeven(data: dict, changed: dict | None = None):
    """Un solo pareggio per volta (3.73): da solo al TP, da solo dopo X punti, oppure quando lo dice il canale. Se ne
    risulta più d'uno resta quello appena acceso, altrimenti il primo nell'ordine qui sotto."""
    keys = ("be_on_tp1", "be_after_points", "follow_breakeven")
    on = [k for k in keys if data.get(k)]
    if len(on) < 2:
        return
    new = [k for k in on if changed and changed.get(k)] or on
    for k in on:
        if k != new[0]:
            data[k] = 0 if k == "be_after_points" else False


def asked_410(data: dict):
    """Una volta sola (4.10), chiesto da chi usa il programma: «close worst entries» si segue, e «take profits» si rifà ogni volta che il
    canale lo scrive. Anche nelle cartelle dei canali che avevano un valore loro. Poi valgono le scelte di sempre."""
    if data.get("asked_410"):
        return
    data["asked_410"] = True
    want = {"follow_close_worst": True, "take_again_min": 0}
    data.update(want)
    for own in (data.get("channel_sets") or {}).values():
        own.update({k: v for k, v in want.items() if k in own})


def own_sets(general: dict, own: dict, changed: dict, keep=()) -> dict:
    """Le impostazioni proprie di un canale dopo una modifica. Quello che torna uguale alla Base segue di nuovo la Base, tranne le chiavi in
    keep (incollate apposta per questo canale). Lotto, TP e pareggio si tengono interi: mezzo gruppo si mescolerebbe con la Base."""
    changed = {k: v for k, v in changed.items() if k in CHANNEL_OWN}
    new = {k: v for k, v in dict(own, **changed).items() if k in CHANNEL_OWN}
    now = dict(general, **new)
    one_breakeven(now, changed)
    for g in TOGETHER:
        if g & set(new):
            new.update({k: now[k] for k in g})
    for g in TOGETHER + [{k} for k in changed if not any(k in t for t in TOGETHER)]:
        if g & set(changed) and not g & set(keep) and all(now[k] == general[k] for k in g):
            new = {k: v for k, v in new.items() if k not in g}
    return new


class SettingsStore:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()
        self.data = copy.deepcopy(DEFAULTS)
        self.merged_from = None
        self.real_locked = False
        backup = path.with_name(path.stem + ".bak.json")
        saved = None
        if path.exists():
            try:
                saved = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(saved, dict):
                    raise ValueError("non è un dizionario")
            except (OSError, ValueError):
                # file rovinato (Mac spento di colpo, disco pieno): NON lo sovrascrivo con le impostazioni di base,
                # lo metto da parte e riprendo l'ultima copia buona (canali, accesso, parole chiave restano)
                saved = None
                try:
                    path.replace(path.with_name(path.stem + ".rovinato.json"))
                except OSError:
                    pass
                try:
                    saved = json.loads(backup.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    saved = None
        if isinstance(saved, dict):
            for k, old_default in OLD_DEFAULTS.items():      # parole chiave di base aggiornate
                if saved.get(k) == old_default:
                    saved[k] = DEFAULTS[k]
            self.data.update({k: v for k, v in saved.items() if k in DEFAULTS})
            if saved.get("account_pick") == "demo" and self.data["allow_real"]:
                self.data["allow_real"] = False          # 3.76: aveva scelto «Demo». Tolto il pulsante, il reale resta fermo
                self.real_locked = True
            self.merged_from = merge_channel_overrides(self.data)
            if not self.data.get("be_before_one"):           # le scelte di prima restano scritte qui
                self.data["be_before_one"] = {k: self.data.get(k) for k in ("be_on_tp1", "be_after_points",
                                                                            "follow_breakeven")}
            one_breakeven(self.data)
            asked_410(self.data)
        else:
            self.data["overrides_merged"] = self.data["asked_410"] = True        # installazione nuova: niente da unire
        self.save()
        if isinstance(saved, dict):
            try:                                            # copia buona di riserva, una volta a ogni avvio
                backup.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
            except OSError:
                pass

    def get(self) -> dict:
        with self._lock:
            return copy.deepcopy(self.data)

    def __getitem__(self, key):
        with self._lock:
            return copy.deepcopy(self.data[key])

    def update(self, changes: dict):
        with self._lock:
            for k, v in changes.items():
                if k in DEFAULTS:
                    self.data[k] = v
            one_breakeven(self.data, changes)
            self._save_locked()

    def set_channel(self, cid, own: dict):
        """Le impostazioni proprie di un canale (vuoto = segue in tutto la Base)."""
        with self._lock:
            every = dict(self.data.get("channel_sets") or {})
            every.pop(str(cid), None)
            if own:
                every[str(cid)] = copy.deepcopy(own)
            self.data["channel_sets"] = every
            self._save_locked()

    def save(self):
        with self._lock:
            self._save_locked()

    def _save_locked(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)


def split_words(s: str) -> list[str]:
    return [w.strip() for w in (s or "").split(",") if w.strip()]


def parse_aliases(s: str) -> dict:
    out = {}
    for line in (s or "").splitlines():
        if "=" in line:
            a, b = line.split("=", 1)
            if a.strip() and b.strip():
                out[a.strip().upper()] = b.strip().upper()
    return out
