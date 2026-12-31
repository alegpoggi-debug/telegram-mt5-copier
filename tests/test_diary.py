"""Diario di Claude: messaggi, voti, regole, copia. Senza rete e senza il Claude vero.

Eseguire con:  python -m tests.test_diary
"""
import tempfile
import time
from pathlib import Path

from app import claude_reader as CR
from app.diary import DAYS, Diary

PASSED = []


def check(cond, name, detail=""):
    if not cond:
        raise AssertionError(f"FALLITO: {name} {detail}")
    PASSED.append(name)


def main():
    p = Path(tempfile.mkdtemp()) / "diario.json"
    d = Diary(p)
    check(d.entries == [] and d.rules_text() == "", "vuoto: nessuna regola aggiunta")
    a = d.add(text="Keep taking profits", kind="partial", read="chiusura parziale", why="3.0 s", did=["chiuso 0.01"],
              trades=["BUY 0.02 da 2000 (+1.10), SL 1994, prezzo 2001"], key=7, edited=False)
    b = d.add(text="Good morning", kind="ignore", read="Ignorato", why="", did=[], trades=[], key=None, edited=False)
    day = d.days()[0]
    check([e["id"] for e in d.of_day(day)] == [b["id"], a["id"]], "dal più recente")
    check([e["id"] for e in d.of_day(day, True)] == [a["id"]], "senza i commenti")
    d.judge(b["id"], True)
    check(not d.rules, "«Giusto» non crea regole")
    d.judge(a["id"], False)
    check(not d.rules and d.entries[0]["ok"] is False, "«Sbagliato» senza nota: segnato, nessuna regola")
    d.judge(a["id"], False, "  non chiudere se il guadagno\n è meno di 2 $ ")
    check([r["text"] for r in d.rules] == ["non chiudere se il guadagno è meno di 2 $"], "la nota diventa una regola", d.rules)
    d.judge(a["id"], False, "non chiudere sotto 3 $")
    check([r["text"] for r in d.rules] == ["non chiudere sotto 3 $"], "nota cambiata: stessa regola, non un doppione")
    t = d.rules_text()
    check("1. non chiudere sotto 3 $" in t and "Keep taking profits" in t and "never\nopen a trade" in t, "testo per Claude", t)
    d2 = Diary(p)
    check(d2.rules == d.rules and len(d2.entries) == 2, "resta salvato dopo il riavvio")
    from app.diary import reason, results, tag
    check([tag(k)[1] for k in ({"kind": "signal", "read": "SEGNALE SELL"}, {"kind": "partial", "read": "Gestione: chiusura parziale 50%"}, {"kind": "ignore", "m": "vip"},
                               {"kind": "none", "m": "update"}, {"kind": "tp_hit"}, {"kind": "none"}, {"kind": "none", "m": "update", "did": ["Avrebbe fatto: Apro altre 3"]})]
          == ["SEGNALE", "ORDINE · prendere profitto (50%)", "TRADE SOLO DEL VIP", "AGGIORNAMENTO", "AGGIORNAMENTO", "COMMENTO", "LA TUA REGOLA"], "che tipo di messaggio è")
    check(results({"did": ["Avrebbe aperto SELL con SL 3660", "OK chiusura 100% XAUUSD.m #1051"]}) == ["Apre SELL con SL 3660", "OK chiusura 100%"]
          and reason({"why": "1.9 s · stop già lì · il programma avrebbe letto: Info"}) == "stop già lì", "senza parole da macchina")
    e9 = d.add(text="prova nota", kind="none", read="x")
    n9 = len(d.rules)
    d.judge(e9["id"], False, "mancano dei messaggi", False)
    check(len(d.rules) == n9 and "mancano dei messaggi" in d.export(day) and "mancano dei messaggi" not in d.rules_text(), "«Solo nota»: Claude non la segue")
    d.entries.remove(next(x for x in d.entries if x["id"] == e9["id"]))
    x = d.export(day, {"7": "+4.20 (chiuso)"})
    check("SBAGLIATO → non chiudere sotto 3 $" in x and "+4.20 (chiuso)" in x and "REGOLE ATTIVE" in x, "copia", x)
    d.set_rule(0, "non chiudere sotto 5 $")
    check(d.rules[0]["text"] == "non chiudere sotto 5 $", "regola cambiata a mano")
    d.judge(a["id"], True)
    check(not d.rules, "cambiato in «Giusto»: la regola si toglie")
    d.judge(a["id"], False, "x")
    d.remove_rule(0)
    d.remove_rule(5)
    check(not d.rules, "regola tolta")
    d.entries[0]["t"] = time.time() - (DAYS + 1) * 86400
    d.add(text="nuovo", kind="none")
    check([e["text"] for e in d.entries] == ["Good morning", "nuovo"], "i messaggi vecchi si tolgono da soli")
    p.write_text("{rotto")
    check(Diary(p).entries == [] and p.with_name("diario.rovinato.json").exists(), "file rovinato: messo da parte")

    # regole cambiate: Claude riparte con quelle nuove
    made = []

    class Fake:
        asked = 0

        def __init__(self, exe, model, system):
            self.system = system
            made.append(system)

        def alive(self):
            return True

        def close(self):
            pass
    c = CR.ClaudeReader()
    c.find, c.make, c.rules = (lambda: "claude"), Fake, d.rules_text
    c._ready()
    c._ready()
    check(len(made) == 1 and made[0] == CR.SYSTEM, "senza regole: istruzioni normali, un solo avvio")
    e = d.add(text="close 2 more", kind="partial", read="parziale")
    d.judge(e["id"], False, "con 0,02 non chiudere")
    check(c.stale(), "regola nuova: va riavviato")
    c._ready()
    check(len(made) == 2 and "con 0,02 non chiudere" in made[1], "riavviato con la regola")
    q = CR.ClaudeReader.prompt("x", {"trades": [{"side": "buy", "entry": 2000, "sl": 1994, "tps": [2003], "positions": 1,
                                                 "each": [{"lots": 0.02, "open": 2000, "tp": 2003, "gain": 1.1}]}]})
    check("position: 0.02 lots, opened at 2000, target 2003, gain now +1.10" in q, "Claude vede lotti e guadagno", q)
    print(f"TUTTI I {len(PASSED)} TEST DEL DIARIO SUPERATI")


if __name__ == "__main__":
    main()
