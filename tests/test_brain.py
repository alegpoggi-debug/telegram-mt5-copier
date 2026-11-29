"""Test del «cervello» dell'assistente: capire frasi italiane scritte in mille modi, anche con errori.
python -m tests.test_brain
"""
import collections
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import brain  # noqa: E402
from tests.brain_cases import CASES  # noqa: E402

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
    print(f"TUTTI I {len(PASSED)} TEST DEL CERVELLO SUPERATI")


if __name__ == "__main__":
    main()
