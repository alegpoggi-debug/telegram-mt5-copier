"""Test del lettore dei segnali: tanti modi diversi di scrivere lo stesso segnale."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.parser import parse_message  # noqa: E402
from app.settings import DEFAULTS  # noqa: E402

PASSED = []


def check(cond, name, detail=""):
    if not cond:
        raise AssertionError(f"FALLITO: {name} {detail}")
    PASSED.append(name)
    print("  ✓", name)


def P(text):
    return parse_message(text, dict(DEFAULTS))


def sig(text, side, entry, entry2, sl, tps, name):
    r = P(text)
    got = (r["kind"], r["side"], r["symbol"], r["entry"], r["entry2"], r["sl"], r["tps"])
    exp = ("signal", side, "XAUUSD", entry, entry2, sl, tps)
    check(got == exp, name, f"\n     letto:   {got}\n     atteso:  {exp}")


def main():
    # il segnale segnalato: «Stop Loss (SL):», «Take Profit 1 (TP1):», «Entry Point:» con emoji e ✅
    sig("""XAUUSD (GOLD)

📊 Trade Details:📈 BUY

⚪️ Entry Point: 3660-3655

🔴 Stop Loss (SL):  3650

🟢 Take Profit 1 (TP1): 3665✅

🟢 Take Profit 2 (TP2): 3670✅

🟢 Take Profit 3 (TP3): 3675✅""", "buy", 3660.0, 3655.0, 3650.0, [3665.0, 3670.0, 3675.0],
        "«Stop Loss (SL): 3650», «Take Profit 1 (TP1): 3665», «Entry Point: 3660-3655»")
    sig("XAUUSD SELL\nEntry Point: 3700-3705\nStop Loss (SL): 3712\nTake Profit 1 (TP1): 3690\nTake Profit 2 (TP2): 3680",
        "sell", 3700.0, 3705.0, 3712.0, [3690.0, 3680.0], "lo stesso formato per i SELL")
    sig("GOLD BUY\nEntry Price: 2350\nSL [S/L]: 2340\nTP1 [target]: 2360", "buy", 2350.0, None, 2340.0, [2360.0],
        "parentesi quadre tra la parola e il prezzo")
    sig("XAUUSD BUY 2350\nSL (2340)\nTP1 (2360)\nTP2 (2370)", "buy", 2350.0, None, 2340.0, [2360.0, 2370.0],
        "prezzo tra parentesi «SL (2340)»")
    sig("XAUUSD BUY\nEntry Level: 2350\nStop Loss: 2340\nTP1) 2360\nTP2) 2370", "buy", 2350.0, None, 2340.0,
        [2360.0, 2370.0], "«Entry Level:» e «TP1)»")
    sig("XAUUSD BUY\nEntry Zone: 2350 - 2345\nSL: 2340\nTP: 2360", "buy", 2350.0, 2345.0, 2340.0, [2360.0],
        "«Entry Zone:» con la fascia")
    # formati che funzionavano già: devono restare uguali
    sig("BUY GOLD 2000 SL 1990 TP 2010 TP 2020", "buy", 2000.0, None, 1990.0, [2010.0, 2020.0], "formato corto su una riga")
    sig("XAUUSD BUY 2000\nSL 1990\nTP1 2005\nTP2 2010\nTP3 2020", "buy", 2000.0, None, 1990.0, [2005.0, 2010.0, 2020.0],
        "TP1/TP2/TP3 senza due punti")
    sig("XAUUSD SELL @ 2380-2385\nSL: 2392\nTP1: 2370\nTP2: 2360", "sell", 2380.0, 2385.0, 2392.0, [2370.0, 2360.0],
        "«@» con la fascia e i due punti")
    sig("GOLD BUY NOW 2345\nSL 2335\nTP 2355", "buy", 2345.0, None, 2335.0, [2355.0], "«BUY NOW»")
    sig("XAUUSD BUY 2350\nStop Loss 2340\nTake Profit 1 2360\nTake Profit 2 2370", "buy", 2350.0, None, 2340.0,
        [2360.0, 2370.0], "«Take Profit 1 2360» (numero del TP senza parentesi)")
    sig("XAUUSD BUY 2350\nSL - 2340\nTP 1 - 2360\nTP 2 - 2370", "buy", 2350.0, None, 2340.0, [2360.0, 2370.0],
        "trattino come separatore")
    sig("XAUUSD BUY 2350,5\nSL 2340,5\nTP 2360,5", "buy", 2350.5, None, 2340.5, [2360.5], "virgola decimale")
    r = P("XAUUSD BUY LIMIT 2340\nSL 2330\nTP 2360")
    check(r["order_type"] == "limit" and r["entry"] == 2340.0 and r["sl"] == 2330.0, "ordine LIMIT", r)
    r = P("XAUUSD SELL STOP 2330\nSL 2340\nTP 2310")
    check(r["order_type"] == "stop" and r["sl"] == 2340.0, "ordine STOP con lo SL", r)
    # messaggi di gestione: non diventano segnali
    check(P("TP1 HIT ✅")["kind"] == "tp_hit", "«TP1 HIT» resta un TP raggiunto")
    check(P("Move SL to entry")["kind"] == "breakeven", "«SL to entry» resta pareggio")
    check(P("SL (BE) moved")["kind"] != "signal", "«SL (BE)» non diventa un segnale")
    # ---- istruzioni del canale: nuovo SL, nuovo TP, entrata in più
    def kind(text, k, field=None, value=None, name=None):
        r = P(text)
        ok = r["kind"] == k and (field is None or r.get(field) == value)
        check(ok, name or f"«{text}» → {k}", (r["kind"], r.get(field) if field else None, r.get("info")))
    for text, v in (("Spostate lo SL a 3640", 3640.0), ("Move SL to 3640", 3640.0), ("SL a 3640", 3640.0),
                    ("Sl: 4990", 4990.0), ("SL : 4213", 4213.0), ("⚠️Stop level updated to 3536.❗️❗️", 3536.0),
                    ("Updated to SL 4725.", 4725.0), ("❗️SL:4493 UPDATED", 4493.0)):
        kind(text, "move_sl", "new_sl", v)
    for text, v in (("Sposta il TP a 3680", 3680.0), ("Move TP to 3680", 3680.0), ("New TP 3680", 3680.0),
                    ("TP:5035", 5035.0)):
        kind(text, "move_tp", "new_tp", v)
    for text in ("TP2 a 3690", "Nuovo TP2: 3690", "TP 2: 3690"):
        kind(text, "move_tp", "tp_n", 2)
    for text in ("Aggiungete un'entrata a 3633", "Add entry at 3633", "Re-entry 3633", "Nuova entrata a 3633",
                 "Add another entry 3633 SL 3620", "Aggiungi un'altra entrata a 3633"):
        kind(text, "add_entry", "entry", 3633.0)
    r = P("Aggiungete un'altra entrata a 3633 con SL 3620 e TP 3660")
    check(r["kind"] == "add_entry" and r["sl"] == 3620.0 and r["tps"] == [3660.0], "entrata in più con SL e TP suoi", r)
    for text in ("SL to BE", "Move SL to BE", "SL a pareggio", "BE now", "Breakeven"):
        kind(text, "breakeven")
    for text in ("Close all", "Chiudete tutto", "Close the transactions, we're going in reverse.",
                 "Close the transaction quickly; I will send a new signal."):
        kind(text, "close")
    # ---- protezione: commenti, racconti, domande, risultati e pubblicità non sono istruzioni
    not_instructions = [
        "ho aggiunto una nuova entrata a 3633 e ho fatto 500€!",                 # l'esempio di chi copia
        "Ho spostato lo SL a 3640 e ho chiuso in profitto 🔥",
        "I added an entry at 3633 and made $400", "I moved my SL to 3640, thanks bro",
        "Grazie ragazzi, ho preso TP2 +150 pips 💰", "should I move SL to 3640?", "Domani nuova entrata? 🤔",
        "I'll be glad to join VIP", "glad to be back with u guys.", "nothing comes close to your group",
        "hi there should i close my buy position? the othee broker hit TP. this one doesnt",
        "Bit close early boooyeeaah  explode💥💥💥💥💥", "Thank you sir 🙏🏻\nI close with $10",
        "WE ARE CLOSING THE WEEK WITH A GREAT PROFIT. THE WEEKLY REPORT WILL BE SHARED SHORTLY.",
        "Today's results: XAUUSD BUY +150 pips, XAUUSD SELL +80 pips",
        "Today's FOREX VIP channel results 20.05.2026🎯\n\nXAUUSD SELL: +50 pip\nXAUUSD SELL: +100 pip\nXAUUSD BUY: -80 pip",
        "Join VIP now! https://t.me/xyz new entry at 3633", "Tp 1 +200 Pip ❤️", "tp 3 bro boom！",
        "Abbiamo chiuso la settimana con +2000 pips, complimenti a tutti!", "I will buy next Month to 100% again",
        "all done my bro recent trade on buy got me 300 profit legend",
        "I bought 4897.1 once see go up to 4901 bring SL to entry and put tp for 4907",
        "Boom bosssss still holding part with break even 🙈🙈", "Up at midnight need to be in work at 5:30",
    ]
    bad = [(t, P(t)["kind"]) for t in not_instructions if P(t)["kind"] not in ("none", "ignore", "tp_hit")]
    check(not bad, "messaggi che non sono istruzioni: mai segnali né comandi", bad)
    r = P("ho aggiunto una nuova entrata a 3633 e ho fatto 500€!")
    check(r["kind"] == "ignore" and "racconta" in r["info"] and r.get("guarded") == "add_entry",
          "l'esempio «ho aggiunto una nuova entrata…»: riconosciuto come racconto", r)
    # protezione spenta: si torna a leggere tutto come prima
    r = parse_message("ho aggiunto una nuova entrata a 3633 e ho fatto 500€!", dict(DEFAULTS, protect_chatter=False))
    check(r["kind"] == "add_entry", "con la protezione spenta legge anche i racconti", r["kind"])
    # i segnali veri restano segnali anche con emoji, ✅ e parole come VIP
    for text in ("XAUUSD BUY NOW 4433 ✅\nSL : 4420\nTp : 4445\nTp : 4460", "VIP SIGNAL 🔥 XAUUSD SELL NOW 4170\nSl : 4180\nTp : 4165",
                 "XAUUSD SELL NOW 4847\nSl : 4856 ( 90 pip )\nTp : 4842", "XAUUSD SIGNAL BUY 4206 🔥"):
        check(P(text)["kind"] == "signal", f"segnale vero: «{text[:30]}…»", P(text).get("info"))
    # ---- TP in pips, più TP con «/», errori di battitura del canale (canale «XAUUSD GOLD SIGNALS»)
    r = P("Gold Sell Now @ 4192 - 4198\n\nSl: 4202\n\nTP: 100/200PIPS")
    check(r["kind"] == "signal" and r["tps"] == [] and r.get("tp_pips") == [100.0, 200.0] and r["sl"] == 4202.0,
          "«TP: 100/200PIPS»: distanze in pips, non prezzi", r)
    r = P("gold sell now @ 4639-4649\n\nsl:4652\n\ntp:50/100pips")
    check(r.get("tp_pips") == [50.0, 100.0], "«tp:50/100pips»", r)
    r = P("Gold Sell Now @ 4120\nSl: 4130\nTP: 50/100")
    check(r.get("tp_pips") == [50.0, 100.0] and not r["tps"], "TP piccolissimi senza «pips»: sono pips", r)
    r = P("Gold Sell Now @ 4452 - 4457\n\nSl: 4462\n\nTP: 4442/4432")
    check(r["tps"] == [4442.0, 4432.0], "«TP: 4442/4432»: due TP", r["tps"])
    r = P("Gold Sell Now @ 4388 - 4395\n\nSl: 4598")
    check(r["sl"] is None and r.get("sl_invalid") == 4598.0 and "errore di battitura" in r["info"],
          "SL a 210 $ dall'entrata: errore di battitura, non usato", r)
    r = P("Gold Sell Now @ 4028 - 4035\n\nSl: 3038\n\nTP: 100/200Pips")
    check(r["sl"] is None and "non valido" in r["info"], "SL dalla parte sbagliata: non usato", r)
    r = P("XAUUSD SELL NOW 4820\nSl :4830\nTp :4825\nTp :4810")
    check(r["tps"] == [4810.0] and "4825" in r["info"], "TP dalla parte sbagliata: tolto", r)
    r = P("XAUUSD BUY NOW 45645\nSl :4556\nTp :4570")
    check(r["sl"] is None and not r["tps"] and not r.get("tp_pips"), "entrata sbagliata (45645): niente livelli assurdi", r)
    kind("Still hold the sell, move sl to 3986", "move_sl", "new_sl", 3986.0)
    kind("+50Pips ! Secure half now", "partial", "percent", 50.0)
    kind("Close and secure half, keep it nice and clean zone.", "partial", "percent", 50.0)
    # segnali con una riga pubblicitaria in fondo (molti canali la aggiungono a ogni segnale): restano segnali
    sig("XAUUSD BUY \n\nENTRY 4236 - 4230\nSL 4220\nTP 4240\nTP 4244\n    \n⭐️ Deposit $300 get FREE VIP:\n"
        "👉 https://puvip.co/VvQz2e", "buy", 4236.0, 4230.0, 4220.0, [4240.0, 4244.0], "segnale + «Deposit $300 FREE VIP» + link")
    sig("GOLD SELL NOW 2350\nSL 2360\nTP 2340\n\nJoin our VIP channel for more signals 👉 t.me/goldvip",
        "sell", 2350.0, None, 2360.0, [2340.0], "segnale + «Join our VIP» + t.me")
    sig("XAUUSD BUY 2350\nSL 2340\nTP 2360\nUse code SUN11 for 10% discount on GOLD VIP", "buy", 2350.0, None, 2340.0,
        [2360.0], "segnale + codice sconto")
    for text, name in (("⭐️ Deposit $300 get FREE VIP and BUY GOLD signals every day:\n👉 https://puvip.co/x",
                        "pubblicità da sola"),
                       ("Join VIP 🔥 BUY GOLD 2350 SL 2340 TP 2360 was +100 pips for our members! t.me/goldvip",
                        "pubblicità con un segnale passato dentro la frase"),
                       ("Yesterday BUY GOLD 2350 SL 2340 TP 2360 ✅✅ +100 pips\nJoin VIP 👉 t.me/goldvip",
                        "risultato di ieri + pubblicità")):
        check(P(text)["kind"] in ("none", "ignore"), f"non è un segnale: {name}", P(text))
    print(f"TUTTI I {len(PASSED)} TEST DEL LETTORE DEI SEGNALI SUPERATI")


if __name__ == "__main__":
    main()
