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
    print(f"TUTTI I {len(PASSED)} TEST DEL LETTORE DEI SEGNALI SUPERATI")


if __name__ == "__main__":
    main()
