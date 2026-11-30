"""Test del «cervello» dell'assistente: capire frasi italiane scritte in mille modi, anche con errori.
python -m tests.test_brain
"""
import collections
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import brain  # noqa: E402
from app.brain_examples import CASES  # noqa: E402

PASSED = []
DAY = 86400


def check(cond, name, detail=""):
    if not cond:
        raise AssertionError(f"FALLITO: {name} {detail}")
    PASSED.append(name)


def phrases():
    for want, block in CASES.items():
        for q in block.replace("\n", "|").split("|"):
            if q.strip():
                yield want, q.strip()


def typo(w, rnd):
    if len(w) < 6:
        return w
    i = rnd.randrange(1, len(w) - 1)
    k = rnd.choice(["swap", "del", "dup"])
    if k == "swap":
        return w[:i] + w[i + 1] + w[i] + w[i + 2:]
    if k == "del":
        return w[:i] + w[i + 1:]
    return w[:i] + w[i] + w[i:]


def main():
    # ---- tutte le frasi di esempio, scritte bene
    wrong = [(w, brain.route(q), q) for w, q in phrases() if brain.route(q) != w]
    n = sum(1 for _ in phrases())
    check(n >= 350, "tante frasi di esempio", n)
    check(not wrong, f"capisce tutte le {n} frasi scritte bene", wrong[:10])

    # ---- le stesse con errori di battitura e parole di contorno (12 varianti per frase)
    rnd = random.Random(5)
    pre = ["", "scusa ", "senti ", "ehi bot ", "mi dici ", "per favore ", "allora ", "dimmi ", "raga ", "ascolta "]
    post = ["", " per favore", " grazie", "?", "??", " please", " dai", " bro"]
    alone = {"greet", "ack", "yes", "no", "howareyou", "thanks", "goodnight", "praise", "insult"}
    tot, bad = 0, collections.Counter()
    for want, q in phrases():
        for _ in range(12):
            words = q.split()
            j = rnd.randrange(len(words))
            words[j] = typo(words[j], rnd)
            v = " ".join(words)
            if want not in alone:
                v = rnd.choice(pre) + v + rnd.choice(post)
            tot += 1
            if brain.route(v) != want:
                bad[(want, brain.route(v))] += 1
    rate = 100 * (1 - sum(bad.values()) / tot)
    print(f"  varianti con errori: {tot}, capite {rate:.1f}%")
    check(rate >= 98.5, "capisce anche con errori di battitura e parole in più", (rate, bad.most_common(5)))

    # ---- azioni pericolose: mai scambiate per domande (e viceversa)
    for q in ["quante operazioni ho chiuso oggi?", "perché hai chiuso?", "quando chiude il mercato?", "ultime chiuse",
              "a quanto è lo stop loss?", "lo stop loss era troppo stretto", "il mercato è in pausa?", "quanto ho perso?"]:
        check(brain.route(q) not in ("close", "pause", "breakeven"), f"«{q}» non è un comando", brain.route(q))

    # ---- correzione degli errori
    for bad_w, good in [("resocnto", "resoconto"), ("chiuid", "chiudi"), ("aperet", "aperte"), ("grafco", "grafico"),
                        ("sldo", "saldo"), ("pareggo", "pareggio"), ("settimaan", "settimana"), ("chisue", "chiuse")]:
        check(brain.fix_typos(bad_w) == good, f"corregge «{bad_w}»", brain.fix_typos(bad_w))
    for ok in ["loro", "solo", "dopo", "sapere", "vorrei", "quando"]:
        check(brain.fix_typos(ok) == ok, f"non tocca «{ok}»", brain.fix_typos(ok))
    check(brain.clean("scusa, mi dici le aperte per favore?") == "le aperte", "toglie le parole di contorno")
    check(brain.clean("tutto ok?") == "tutto ok", "«tutto ok» resta intero")

    # ---- periodi
    now = 20000 * DAY + 15 * 3600                    # venerdì 4/10/2024 alle 15:00 (orario del broker)
    mid = 20000 * DAY
    cases = {
        "com'è andata oggi": (mid, mid + DAY), "ieri": (mid - DAY, mid), "l'altro ieri": (mid - 2 * DAY, mid - DAY),
        "ultimi 3 giorni": (mid - 2 * DAY, mid + DAY), "ultimi tre giorni": (mid - 2 * DAY, mid + DAY),
        "settimana": (mid - 6 * DAY, mid + DAY), "questa settimana": (mid - 4 * DAY, mid + DAY),
        "settimana scorsa": (mid - 11 * DAY, mid - 4 * DAY), "lunedì": (mid - 4 * DAY, mid - 3 * DAY),
        "giovedì": (mid - DAY, mid), "venerdì": (mid, mid + DAY), "sabato": (mid - 6 * DAY, mid - 5 * DAY),
        "mese": (mid - 29 * DAY, mid + DAY),
        "ultime 2 settimane": (mid - 13 * DAY, mid + DAY),
    }
    for q, want in cases.items():
        _l, kind, n = brain.period(q)
        check(brain.bounds(kind, n, now) == want, f"periodo «{q}»", (kind, n, brain.bounds(kind, n, now), want))
    _l, kind, n = brain.period("mese scorso")
    a, b = brain.bounds(kind, n, now)
    check(b == mid - 3 * DAY and a == mid - 33 * DAY, "mese scorso (settembre)", (a, b))
    check(brain.period("drawdown", default="month")[1:] == ("last_days", 30), "periodo predefinito: un mese")

    # ---- strumenti
    check(brain.symbol_names("prezzo dell'oro") == ["XAUUSD"] and brain.symbol_names("bitcoin?") == ["BTCUSD"]
          and brain.symbol_names("quanto sta gbpjpy") == ["GBPJPY"] and brain.symbol_names("grazie mille") == [],
          "riconosce gli strumenti")
    check(brain.match_symbols("chiudi l'oro", {"XAUUSD.m", "EURUSD"}) == {"XAUUSD.m"}
          and brain.match_symbols("chiudi gold", {"GOLD", "EURUSD"}) == {"GOLD"}
          and brain.match_symbols("chiudi eurusd", {"XAUUSD.m", "EURUSD.m"}) == {"EURUSD.m"}, "simboli del broker")
    check(brain.half_requested("chiudi metà") == 50 and brain.half_requested("chiudi il 30%") == 30
          and brain.half_requested("chiudi tutto") is None, "chiusure parziali")
    check(brain.tickets_in("chiudi la #123456 e la 7654321") == [123456, 7654321] and brain.tickets_in("nel 2024") == [],
          "numeri delle operazioni")

    # ---- proseguire il discorso
    check(brain.is_follow_up("e ieri?") and brain.is_follow_up("invece l'oro?") and not brain.is_follow_up("ieri"),
          "riconosce le domande che proseguono il discorso")

    # ---- frasi NUOVE, mai viste tra gli esempi (scritte apposta in modi diversi)
    from tests.brain_new_phrases import ALSO_OK, NEW
    tot = answered = suggested = 0
    misses = []
    for want, qs in NEW.items():
        for q in qs:
            a = brain.analyze(q)
            okset = {want} | ALSO_OK.get(q, set())
            tot += 1
            answered += a["intent"] in okset
            suggested += a["intent"] in okset or bool(okset & set(a["suggest"]))
            if a["intent"] not in okset:
                misses.append((want, a["intent"], q))
    print(f"  frasi nuove: {tot}, capite subito {100 * answered / tot:.1f}%, con «Intendevi…?» {100 * suggested / tot:.1f}%")
    check(tot >= 380 and answered / tot >= 0.97, "capisce le frasi nuove", misses[:8])
    check(suggested / tot >= 0.98, "frasi nuove: la risposta giusta o tra le proposte", misses[:8])

    # ---- domande sul Radar, su «Migliora impostazioni», sull'app e da chat
    from tests.brain_new_phrases import APP, APP_ALSO_OK, APP_CHANNELS
    wrong = [(w, brain.route(q, APP_CHANNELS), q) for w, qs in APP.items() for q in qs
             if brain.route(q, APP_CHANNELS) not in {w} | APP_ALSO_OK.get(q, set())]
    check(sum(len(v) for v in APP.values()) >= 130 and not wrong, "capisce le domande su Radar, app e notifiche", wrong[:6])

    # ---- «analizza e migliora» un canale da Telegram (fa partire un calcolo: solo se chiesto chiaramente)
    ch = ["Gold Signals VIP", "Forex Pro", "Segnali Pro"]
    want = {
        "improve": ["migliora le impostazioni di gold signals vip", "migliorami le impostazioni di forex pro",
                    "ottimizza forex pro", "trova le impostazioni migliori per segnali pro",
                    "cerca le impostazioni migliori per forex pro", "sistemami le impostazioni di forex pro",
                    "analizza e migliora forex pro", "riesci a ottimizzare segnali pro?",
                    "puoi migliorare le impostazioni di forex pro", "rifai il calcolo di migliora impostazioni",
                    "guarda quanto guadagnerebbe forex pro e migliorami le impostazioni",
                    "vorrei ottimizzare gold signals vip", "fai migliora impostazioni su segnali pro"],
        "radar": ["vedi quanto potrebbe guadagnare gold signals vip con il radar", "quanto potrebbe guadagnare forex pro",
                  "analizza gold signals vip col radar", "fammi il radar di forex pro", "aggiorna il radar di forex pro",
                  "quanto guadagnerebbe segnali pro"],
        "optimizer": ["quali impostazioni mi consigli per forex pro", "impostazioni consigliate per forex pro",
                      "cosa consiglia migliora impostazioni", "risultato di migliora impostazioni"],
    }
    not_improve = ["come faccio a migliorare le impostazioni", "cos e migliora impostazioni", "che impostazioni ho",
                   "fammi vedere le impostazioni", "mostrami le impostazioni di forex pro", "puoi migliorare il mio umore",
                   "vorrei migliorare", "migliora il mio trading", "quanto potrei guadagnare il mese prossimo",
                   "dimmi le impostazioni di forex pro"]
    want["combo"] = ["quali canali funzionano meglio insieme", "che canali posso combinare",
                     "migliore combinazione di canali", "quali canali copiare insieme",
                     "trova i canali che lavorano meglio insieme", "mettere insieme i canali conviene?",
                     "gruppo di canali migliore"]
    want["channels_rank"] = ["quale canale va meglio"]
    want["optimizer"] += ["combinazioni consigliate", "quante combinazioni ha provato"]
    wrong = [(w, brain.route(q, ch), q) for w, qs in want.items() for q in qs if brain.route(q, ch) != w]
    wrong += [("non improve", "improve", q) for q in not_improve if brain.route(q, ch) == "improve"]
    check(not wrong, "«migliora le impostazioni di …», «quanto potrebbe guadagnare …» e le domande simili", wrong)

    # ---- sicurezza: una frase che non è un comando non diventa mai «chiudi/pausa/pareggio», neanche con errori
    rnd = random.Random(9)
    danger_wrong = []
    for want, q in list(phrases()) + [(w, q) for w, qs in NEW.items() for q in qs]:
        if want in brain.DANGER:
            continue
        for _ in range(6):
            words = q.split()
            j = rnd.randrange(len(words))
            words[j] = typo(words[j], rnd)
            v = " ".join(words)
            if brain.route(v) in brain.DANGER:
                danger_wrong.append((want, brain.route(v), v))
    check(not danger_wrong, "nessuna domanda scambiata per un comando", danger_wrong[:5])
    vague = ["mostrami tutto", "dimmi tutto", "boh", "fai tu", "vai tranquillo", "qualcosa", "tutto"]
    check(all(brain.route(q) not in brain.DANGER and not (set(brain.analyze(q)["suggest"]) & brain.DANGER)
              for q in vague), "frasi vaghe: mai un comando, neanche tra le proposte")

    # ---- abbreviazioni da chat e parole comuni che non vanno «corrette»
    check(brain.clean("xke nn ha aperto") == "perche non ha aperto" and brain.clean("qnt ho fatto oggi") ==
          "quanto ho fatto oggi" and brain.clean("chiudi tt") == "chiudi tutto", "abbreviazioni da chat")
    for ok in ["letto", "girando", "dati", "tornare", "soldi"]:
        check(brain.fix_typos(ok) == ok, f"non tocca «{ok}»", brain.fix_typos(ok))
    check(brain.fix_typos("soldini") == "soldi", "«soldini» → «soldi» (non «ordini»)", brain.fix_typos("soldini"))

    # ---- mesi, date, intervalli, ore
    for q, want in {"com'è andata a novembre?": ("month", 11), "quanto ho fatto il 15/11": ("date", (11, 15)),
                    "risultati del 3 settembre": ("date", (9, 3)), "dal 1 al 10 novembre": ("range", (11, 1, 11, 10)),
                    "ultime 3 ore": ("last_hours", 3), "quest'anno": ("since_year", 0)}.items():
        check(brain.period(q)[1:] == want, f"periodo «{q}»", brain.period(q))
    sep = (now // DAY * DAY)                         # 4/10/2024
    a, b = brain.bounds("month", 9, now)
    check(b - a == 30 * DAY and a == brain._ts(2024, 9, 1), "settembre intero")
    a, b = brain.bounds("month", 11, now)
    check(a == brain._ts(2023, 11, 1), "novembre (dell'anno prima: non è ancora arrivato)")
    a, b = brain.bounds("date", (10, 2), now)
    check((a, b) == (sep - 2 * DAY, sep - DAY), "il 2/10")
    a, b = brain.bounds("range", (9, 28, 10, 2), now)
    check((a, b) == (sep - 6 * DAY, sep - DAY), "dal 28/9 al 2/10")
    a, b = brain.bounds("since_year", 0, now)
    check(a == brain._ts(2024, 1, 1) and b == sep + DAY, "da inizio anno")
    check(brain.bounds("date", (2, 31), now) == (sep, sep + DAY), "data impossibile: nessun errore")
    check(brain.mentions_period("quanto ho fatto il 15/11?") and brain.mentions_period("a novembre")
          and not brain.mentions_period("chiudi l'oro"), "riconosce quando si parla di un periodo")

    # ---- canali nominati (anche in parte o con un errore)
    names = ["Segnali Pro", "Canale Oro VIP", "FREE TRADİNG SİGNALS", "Goldfinger"]
    check(brain.find_channels("come va segnali pro?", names) == ["Segnali Pro"]
          and brain.find_channels("come va il canale oro vip", names) == ["Canale Oro VIP"]
          and brain.find_channels("e il free trading?", names) == ["FREE TRADİNG SİGNALS"]
          and brain.find_channels("goldfnger questa settimana", names) == ["Goldfinger"], "trova i canali nominati")
    check(not brain.find_channels("resoconto dell'oro", names) and not brain.find_channels("come vanno i segnali", names)
          and not brain.find_channels("il canale migliore", names), "non scambia parole comuni per un canale")
    check(brain.analyze("segnali pro", names)["intent"] == "channel_info", "nome del canale da solo: info sul canale")

    # ---- più domande nello stesso messaggio
    check(brain.split_multi("com'è andata oggi e cosa ho aperto?") ==
          [("report", "com'è andata oggi"), ("positions", "cosa ho aperto")], "due domande in un messaggio")
    check(brain.split_multi("saldo e operazioni aperte") == [("account", "saldo"), ("positions", "operazioni aperte")],
          "due domande brevi")
    check(brain.split_multi("resoconto di oggi e di ieri") == [("report", "resoconto di oggi"), ("report", "di ieri")],
          "stessa domanda per due periodi")
    check(brain.split_multi("quanto ho fatto oggi con l'oro e con l'argento")[1] == ("report", "con l'argento oggi"),
          "la seconda parte eredita il periodo")
    check(brain.split_multi("chiudi l'oro e l'argento") is None and brain.split_multi("dimmi com'è andata e chiudi tutto")
          is None, "i comandi non vengono mai divisi")
    check(brain.split_multi("tp e sl") is None and brain.split_multi("grazie e buonanotte") is None,
          "non divide quando non serve")

    # ---- impara frasi nuove
    sem = brain.Semantic(list(brain.SEMANTIC.items))
    q = "la mia roba di oggi come va"
    sem.add("report", q)
    check(brain.analyze(q, semantic=sem)["intent"] == "report", "ricorda una frase insegnata")
    for off in ["la pizza è buona", "chi ha vinto la partita", "domani vado al mare", "il mio cane si chiama fido"]:
        a = brain.analyze(off)
        check(not a["sure"] or a["how"] == "regole", f"fuori tema: «{off}» non viene preso per una richiesta", a)
    print(f"TUTTI I {len(PASSED)} TEST DEL CERVELLO SUPERATI")


if __name__ == "__main__":
    main()
