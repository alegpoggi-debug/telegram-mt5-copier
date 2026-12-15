"""Test del Radar: simulazione dei segnali su prezzi costruiti a mano (risultati noti in anticipo).
python -m tests.test_radar
"""
import copy
import datetime as dt
import os
import sys
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp())
os.environ["TGMT5_DATA"] = str(TMP / "data")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import radar  # noqa: E402
from app.settings import DEFAULTS  # noqa: E402

PASSED = []
T0 = 1_763_000_000 // 86400 * 86400 + 3 * 86400 + 9 * 3600   # una domenica alle 9:00 (ora del broker)


def check(cond, name, detail=""):
    if not cond:
        raise AssertionError(f"FALLITO: {name} {detail}")
    PASSED.append(name)


def S(**kw):
    s = copy.deepcopy(DEFAULTS)
    s.update({"days": [0, 1, 2, 3, 4, 5, 6]})
    s.update(kw)
    return s


def bars_from(path, start=T0 - 600):
    """path: lista di prezzi (uno per minuto) → candele M1 con piccolo range."""
    out = []
    for i, p in enumerate(path):
        prev = path[i - 1] if i else p
        o, c = prev, p
        out.append((start + 60 * i, round(o, 2), round(max(o, c) + 0.05, 2), round(min(o, c) - 0.05, 2), round(c, 2)))
    return out


def ramp(a, b, n):
    return [a + (b - a) * i / (n - 1) for i in range(n)]


def run(msgs, s, bars, spread=0.0, resolve=lambda raw: "XAUUSD", spec=None):
    m = [{"id": i + 1, "t": t, "utc": t - 7200, "text": text, "reply_to": rep, "edited": False}
         for i, (t, text, rep) in enumerate(msgs)]
    return radar.analyze(m, s, resolve, lambda sym: bars, {"XAUUSD": spread}, {"XAUUSD": 0.01},
                         {"XAUUSD": spec} if spec else None)


def main():
    flat = [2000.0] * 10
    # 1) BUY che prende il TP
    b = bars_from(flat + ramp(2000, 2012, 30) + [2012] * 30)
    sig, _, st, _ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010", None)], S(), b)
    check(sig[0].status == "vinto" and abs(sig[0].points - 1000) < 1, "BUY al TP: vinto +1000 punti", (sig[0].status, sig[0].points))
    st_m, _ = radar.summarize(sig, [], 0, lot=0.01, usd_to_acc=1.0)
    check(st_m["in_money"] and abs(st_m["money"] - 10.0) < 1e-6, "stima in dollari con 0,01 lotti", st_m["money"])
    st_m, _ = radar.summarize(sig, [], 0, lot=0.5, usd_to_acc=0.9)
    check(abs(st_m["money"] - round(sig[0].points * 1.0 * 0.5 * 0.9, 2)) < 0.011, "stima con il lotto scelto e in euro",
          st_m["money"])
    check(st["wins"] == 1 and st["winrate"] == 100.0, "statistiche vittorie")

    # 2) BUY che prende lo SL
    b = bars_from(flat + ramp(2000, 1985, 30) + [1985] * 10)
    sig, _, st, _ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010", None)], S(), b)
    check(sig[0].status == "perso" and abs(sig[0].points + 1000) < 1, "BUY allo SL: perso −1000", sig[0].points)

    # 3) SELL al TP
    b = bars_from(flat + ramp(2000, 1988, 20) + [1988] * 10)
    sig, *_ = run([(T0, "SELL GOLD 2000 SL 2010 TP 1990", None)], S(), b)
    check(sig[0].status == "vinto" and abs(sig[0].points - 1000) < 1, "SELL al TP: vinto", sig[0].points)

    # 4) stessa candela tocca SL e TP: prudente, conta lo SL
    b = bars_from(flat + [2000.0]) + [(T0 + 60, 2000, 2015, 1985, 2000)] + bars_from([2000] * 5, T0 + 120)
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010", None)], S(), b)
    check(sig[0].status == "perso", "SL e TP nella stessa candela: conta lo SL")

    # 5) due TP + pareggio dopo il primo TP: il secondo chiude a pareggio
    b = bars_from(flat + ramp(2000, 2011, 20) + ramp(2011, 1985, 30) + [1985] * 10)
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010 TP 2020", None)], S(be_on_tp1=True, be_offset_points=10), b)
    check(sig[0].status == "vinto" and abs(sig[0].points - 1000) < 1, "TP1 + pareggio sul secondo (all'entrata del canale)",
          sig[0].points)
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010 TP 2020", None)],
                  S(be_on_tp1=True, be_offset_points=10, be_price="program"), b)
    check(sig[0].status == "vinto" and abs(sig[0].points - (1000 + 10)) < 1, "TP1 + pareggio sul secondo (programma + margine)",
          sig[0].points)
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010 TP 2020", None)], S(be_on_tp1=False), b)
    check(abs(sig[0].points - (1000 - 1000)) < 1, "senza pareggio il secondo prende lo SL", sig[0].points)
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010 TP 2020", None)], S(multi_tp_mode="first"), b)
    check(abs(sig[0].points - 1000) < 1, "solo primo TP", sig[0].points)

    # 6) "chiudete" del canale a metà strada
    b = bars_from(flat + ramp(2000, 2005, 10) + ramp(2005, 1980, 30))
    sig, msgs, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010", None), (T0 + 600, "Close all now", 1)], S(), b)
    check(sig[0].status == "vinto" and 400 < sig[0].points < 520, "chiusura del canale prima dello SL", sig[0].points)
    check(msgs[1].note == "gestione", "messaggio di gestione riconosciuto")
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010", None), (T0 + 600, "Close all now", 1)], S(follow_close=False), b)
    check(sig[0].status == "perso", "'chiudete' non seguito se disattivato")

    # 7) chiusura parziale 50% poi SL
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010", None), (T0 + 600, "chiudete metà", 1)], S(), b)
    check(sig[0].status in ("perso", "vinto") and -600 < sig[0].points < -200, "metà chiusa in guadagno, metà allo SL",
          sig[0].points)

    # 8) doppioni: tre messaggi uguali = un solo segnale
    b = bars_from(flat + ramp(2000, 2012, 30) + [2012] * 30)
    sig, msgs, st, _ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010", None),
                            (T0 + 20, "BUY GOLD 2000 SL 1990 TP 2010", None),
                            (T0 + 45, "🔥 buy gold 2000\nsl 1990\ntp 2010", None)], S(), b)
    check(len(sig) == 1 and st["duplicates"] == 2 and msgs[1].note == "doppio: ignorato", "doppioni ignorati nel Radar",
          (len(sig), st["duplicates"]))
    sig, _, st, _ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010", None),
                         (T0 + 20, "BUY GOLD 2000 SL 1990 TP 2010", None)], S(ignore_duplicates=False), b)
    check(len(sig) == 2, "protezione spenta: contati due volte")

    # 9) fascia di entrata
    b = bars_from([2004.0] * 10 + ramp(2004, 2001, 3) + ramp(2001, 2012, 20) + [2012] * 20)
    s_zone = S(zone_wait=True, zone_wait_seconds=300)
    sig, *_ = run([(T0, "BUY GOLD 2000-2002 SL 1990 TP 2010", None)], s_zone, b)
    check(sig[0].status == "vinto" and abs(sig[0].entry_p - 2002) < 1e-6, "rientra nella fascia: entra al bordo",
          (sig[0].status, sig[0].entry_p))
    b = bars_from([2004.0] * 40 + ramp(2004, 2012, 20))
    sig, *_ = run([(T0, "BUY GOLD 2000-2002 SL 1990 TP 2010", None)], S(zone_wait=True, zone_wait_seconds=60), b)
    check(sig[0].status.startswith("ignorato") and "fascia" in sig[0].status, "non rientra: segnale ignorato", sig[0].status)
    # prezzo già migliore del segnale: entra subito (BUY più basso / SELL più alto), mai oltre lo SL
    b = bars_from([1996.0] * 40 + ramp(1996, 2015, 20) + [2015] * 10)
    zs = S(zone_wait=True, zone_wait_seconds=60, zone_margin_points=300)
    sig, *_ = run([(T0, "BUY GOLD 2010-2012 SL 1990 TP 2014", None)], zs, b)
    check(sig[0].status == "vinto" and abs(sig[0].entry_p - 1996) < 0.01, "BUY più basso della fascia: entra subito",
          (sig[0].status, sig[0].entry_p))
    sig, *_ = run([(T0, "SELL GOLD 2010-2012 SL 2030 TP 1990", None)], zs, b)
    check(sig[0].status.startswith("ignorato"), "SELL più basso della fascia: aspetta e salta", sig[0].status)
    sig, *_ = run([(T0, "BUY GOLD 2010-2012 SL 1998 TP 2014", None)], zs, b)
    check(sig[0].status.startswith("ignorato"), "BUY oltre lo SL: non entra", sig[0].status)
    b = bars_from([2024.0] * 40 + ramp(2024, 2000, 20) + [2000] * 10)
    sig, *_ = run([(T0, "SELL GOLD 2010-2012 SL 2030 TP 2005", None)], zs, b)
    check(sig[0].status == "vinto" and abs(sig[0].entry_p - 2024) < 0.01, "SELL più alto della fascia: entra subito",
          (sig[0].status, sig[0].entry_p))

    # troppo vicino allo Stop Loss: non entra (copia e Radar uguali)
    b = bars_from([2003.0] * 40 + ramp(2003, 2015, 20) + [2015] * 10)
    sig, *_ = run([(T0, "BUY GOLD NOW SL 2000 TP 2012", None)], S(min_sl_distance_pips=40, zone_wait_seconds=0), b)
    check(sig[0].status == "ignorato: troppo vicino allo Stop Loss", "BUY a 30 pips dallo SL: non entra", sig[0].status)
    sig, *_ = run([(T0, "BUY GOLD NOW SL 2000 TP 2012", None)], S(min_sl_distance_pips=20, zone_wait_seconds=0), b)
    check(sig[0].status == "vinto", "distanza minima 20 pips: entra", sig[0].status)
    b = bars_from([2003.0] * 15 + ramp(2003, 2015, 20) + [2015] * 10)
    sig, *_ = run([(T0, "BUY GOLD NOW SL 2000 TP 2014", None)], S(min_sl_distance_pips=40, zone_wait_seconds=1800), b)
    check(sig[0].status == "vinto" and abs(sig[0].entry_p - 2004) < 0.01,
          "il prezzo si allontana dallo SL entro il tempo: entra a 40 pips", (sig[0].status, sig[0].entry_p))
    b = bars_from([1997.0] * 40 + ramp(1997, 1985, 20) + [1985] * 10)
    sig, *_ = run([(T0, "SELL GOLD NOW SL 2000 TP 1988", None)], S(min_sl_distance_pips=40, zone_wait_seconds=0), b)
    check(sig[0].status == "ignorato: troppo vicino allo Stop Loss", "SELL a 30 pips dallo SL: non entra", sig[0].status)

    # messaggi del canale arrivati PRIMA dell'entrata (in attesa del prezzo): non toccano l'operazione
    b = bars_from([2008.0] * 20 + ramp(2008, 2002, 6) + ramp(2002, 2012, 20) + [2012] * 20)
    zs = S(zone_wait=True, zone_wait_seconds=3600, zone_margin_points=50, min_sl_distance_pips=0)
    sig, msgs, st, _ = run([(T0, "BUY GOLD NOW 2002 SL 1990 TP 2010", None), (T0 + 1, "chiudete metà", 1),
                            (T0 + 2, "chiudete tutto", 1)], zs, b)
    check(sig[0].entry_t and all(t >= sig[0].entry_t for t, _p in sig[0].exits) and sig[0].exit_reason == "TP"
          and abs(sig[0].points - (2010 - sig[0].entry_p) / 0.01) < 1,
          "messaggi prima dell'entrata ignorati: l'operazione arriva al TP intera",
          (sig[0].entry_t, sig[0].exits, sig[0].exit_reason, sig[0].points))
    # entrata immediata: i messaggi dello stesso istante valgono ancora (come prima)
    b = bars_from([2002.0] * 20 + ramp(2002, 2012, 20) + [2012] * 20)
    sig, *_ = run([(T0, "BUY GOLD NOW 2002 SL 1990 TP 2010", None), (T0 + 300, "chiudete metà", 1)], zs, b)
    check(len(sig[0].exits) == 2, "dopo l'entrata il messaggio vale", sig[0].exits)
    # ordine limit: «chiudete» prima dell'esecuzione lo cancella
    b = bars_from([2005.0] * 15 + ramp(2005, 1999, 10) + ramp(1999, 2012, 20))
    sig, *_ = run([(T0, "BUY LIMIT GOLD 2000 SL 1990 TP 2010", None), (T0 + 60, "chiudete", 1)], S(), b)
    check(sig[0].status == "ordine mai eseguito", "limit cancellato da «chiudete» prima dell'esecuzione", sig[0].status)

    # spread massimo (come la copia vera): con lo spread troppo alto aspetta; se non scende, salta il segnale
    wide = [(t, o, h, l_, c, 80) for (t, o, h, l_, c, *_r) in bars_from([2000.0] * 25)]
    narrow = [(t, o, h, l_, c, 20) for (t, o, h, l_, c, *_r) in bars_from([2000.0] * 5 + ramp(2000, 2012, 20) + [2012] * 10,
                                                                         T0 + 15 * 60)]
    b = wide[:-10] + narrow
    sig, *_ = run([(T0, "BUY GOLD NOW SL 1990 TP 2010", None)], S(max_spread_points=50, zone_wait_seconds=3600,
                                                                     min_sl_distance_pips=0), b)
    check(sig[0].status == "vinto" and sig[0].entry_t >= T0 + 15 * 60, "spread alto: aspetta che scenda ed entra",
          (sig[0].status, sig[0].entry_t - T0 if sig[0].entry_t else None))
    sig, *_ = run([(T0, "BUY GOLD NOW SL 1990 TP 2010", None)], S(max_spread_points=50, zone_wait_seconds=300,
                                                                     min_sl_distance_pips=0), b)
    check(sig[0].status == "ignorato: spread troppo alto", "spread alto oltre il tempo di attesa: segnale saltato",
          sig[0].status)
    sig, *_ = run([(T0, "BUY GOLD NOW SL 1990 TP 2010", None)], S(max_spread_points=0, min_sl_distance_pips=0), b)
    check(sig[0].entry_t and sig[0].entry_t < T0 + 60, "spread massimo 0 = nessun limite", sig[0].entry_t)

    # un solo prezzo (BUY NOW 2002): aspetta che il prezzo torni vicino, come la copia vera
    b = bars_from([2008.0] * 10 + ramp(2008, 2002, 4) + ramp(2002, 2012, 20) + [2012] * 20)
    sig, *_ = run([(T0, "BUY GOLD NOW 2002 SL 1990 TP 2010", None)], S(zone_wait=True, zone_wait_seconds=600,
                                                                        zone_margin_points=50), b)
    check(sig[0].status == "vinto" and abs(sig[0].entry_p - 2002.5) < 1e-6, "un solo prezzo: entra quando ci arriva",
          (sig[0].status, sig[0].entry_p))
    b = bars_from([2008.0] * 40 + ramp(2008, 2012, 20))
    sig, *_ = run([(T0, "BUY GOLD NOW 2002 SL 1990 TP 2010", None)], S(zone_wait=True, zone_wait_seconds=60,
                                                                        zone_margin_points=50), b)
    check(sig[0].status == "ignorato: prezzo lontano da quello del segnale", "un solo prezzo lontano: ignorato",
          sig[0].status)
    sig, *_ = run([(T0, "BUY GOLD NOW 2002 SL 1990 TP 2010", None)], S(zone_wait=False), b)
    check(sig[0].status == "vinto" and abs(sig[0].entry_p - 2008) < 0.01, "opzione spenta: entra subito come prima",
          (sig[0].status, sig[0].entry_p))
    # due segnali nello stesso istante con prezzi diversi: ognuno entra al suo prezzo
    b = bars_from([2008.0] * 10 + ramp(2008, 2003, 5) + [2003.0] * 5 + ramp(2003, 1999, 5) + ramp(1999, 2015, 20))
    sig, *_ = run([(T0, "BUY GOLD NOW 2003 SL 1990 TP 2012", None), (T0, "BUY GOLD NOW 1999 SL 1990 TP 2012", None)],
                  S(zone_wait=True, zone_wait_seconds=1800, zone_margin_points=30), b)
    check(len(sig) == 2 and abs(sig[0].entry_p - 2003.3) < 0.01 and abs(sig[1].entry_p - 1999.3) < 0.01
          and sig[0].entry_t < sig[1].entry_t, "stesso istante, prezzi diversi: due entrate diverse",
          [(x.status, x.entry_p, x.entry_t) for x in sig])

    # 10) ordine limit: eseguito solo se il prezzo ci arriva
    b = bars_from([2005.0] * 15 + ramp(2005, 1999, 10) + ramp(1999, 2012, 20))
    sig, *_ = run([(T0, "BUY LIMIT GOLD 2000 SL 1990 TP 2010", None)], S(), b)
    check(sig[0].status == "vinto" and sig[0].entry_p == 2000, "limit eseguito quando il prezzo scende", sig[0].status)
    b = bars_from([2005.0] * 15 + ramp(2005, 2012, 20))
    sig, *_ = run([(T0, "BUY LIMIT GOLD 2000 SL 1990 TP 2010", None)], S(pending_expiry_min=10), b)
    check(sig[0].status == "ordine mai eseguito", "limit mai raggiunto", sig[0].status)

    # 11) gestione in risposta: vale solo per quel segnale
    b = bars_from(flat + ramp(2000, 2006, 10) + ramp(2006, 1980, 30))
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2050", None),
                   (T0 + 60, "BUY GOLD 2001 SL 1991 TP 2050", None),
                   (T0 + 600, "SL a pareggio", 1)], S(ignore_duplicates=False), b)
    check(sig[0].status == "pareggio" and sig[0].exit_reason == "Pareggio" and sig[1].status == "perso",
          "pareggio solo sul segnale a cui risponde", (sig[0].status, sig[1].status))

    # 11b) pareggio ESATTAMENTE all'entrata scritta dal canale (2000), anche se la copia è entrata a 2003 o a 1997
    cl = radar.channel_be_level
    check(cl("buy", 2003, 2000, 1990, S()) == (2000, ""), "pareggio: l'entrata scritta (entrato più su)")
    check(cl("buy", 1997, 2000, 1990, S())[0] == 2000, "pareggio: l'entrata scritta anche se entrato più giù")
    check(cl("sell", 1997, 2000, 2010, S())[0] == 2000 and cl("sell", 2003, 2000, 2010, S())[0] == 2000,
          "SELL: l'entrata scritta")
    check(cl("buy", 2000.3, 2000, 1990, S())[0] == 2000, "BUY entrato allo spread: l'entrata scritta, senza spread")
    for kw, args, word in ((dict(be_price="program"), (2003, 2000, 1990), "programma"),
                           (dict(reverse=True), (2003, 2000, 1990), "invertiti"),
                           ({}, (2003, None, 1990), "non ha scritto"),
                           ({}, (2003, 1985, 1990), "oltre lo SL"),
                           ({}, (2003, 2030, 1990), "troppo lontana")):
        b0, why = cl("buy", *args, S(**kw))
        check(b0 is None and word in why, f"pareggio all'entrata del programma: {word}", (b0, why))
    check(cl("buy", 2003, 2001, None, S())[0] == 2001, "senza SL scritto: entrata vicina accettata")
    b = bars_from([2003.0] * 15 + ramp(2003, 2006, 5) + [2006.0] * 10 + ramp(2006, 2001.5, 10)
                  + ramp(2001.5, 2021, 30) + [2021.0] * 5)
    msgs = [(T0, "BUY GOLD 2000 SL 1990 TP 2020", None), (T0 + 900, "SL a pareggio", 1)]
    sig, *_ = run(msgs, S(), b)
    check(abs(sig[0].entry_p - 2003) < 0.01 and sig[0].status == "vinto" and sig[0].exit_reason == "TP"
          and abs(sig[0].points - 1700) < 1, "pareggio all'entrata scritta: il calo a 2001,5 non chiude, poi TP",
          (sig[0].entry_p, sig[0].status, sig[0].exit_reason, sig[0].points))
    sig, *_ = run(msgs, S(be_price="program"), b)
    check(sig[0].exit_reason == "Pareggio" and abs(sig[0].points - 10) < 1,
          "pareggio al prezzo del programma (2003 + margine): chiuso a pareggio", (sig[0].exit_reason, sig[0].points))
    b = bars_from([2003.0] * 15 + ramp(2003, 2006, 5) + [2006.0] * 10 + ramp(2006, 1985, 20) + [1985.0] * 5)
    sig, *_ = run(msgs, S(), b)
    check(sig[0].exit_reason == "Pareggio" and abs(sig[0].points + 300) < 1,
          "poi scende sotto: chiude esattamente all'entrata scritta (2000), come il canale",
          (sig[0].exit_reason, sig[0].points))
    b = bars_from([2003.0] * 15 + ramp(2003, 1999.5, 5) + [1999.5] * 10 + ramp(1999.5, 1985, 20) + [1985.0] * 5)
    sig, *_ = run(msgs, S(), b)
    old, *_ = run(msgs, S(be_price="program"), b)
    check(sig[0].exit_reason == old[0].exit_reason == "SL",
          "prezzo già sotto tutte e due le entrate: MetaTrader non sposta lo SL, resta quello del segnale",
          (sig[0].exit_reason, sig[0].points, old[0].exit_reason))
    check("be_price" in radar.SIM_KEYS, "il Radar rifà i conti se cambia l'impostazione")
    # pareggio AUTOMATICO dopo il TP1: anche lui all'entrata del canale (il calo a 2001,5 non chiude la seconda)
    b = bars_from([2003.0] * 15 + ramp(2003, 2011, 10) + ramp(2011, 2001.5, 15) + ramp(2001.5, 2021, 30)
                  + [2021.0] * 5)
    msgs2 = [(T0, "BUY GOLD 2000 SL 1990 TP 2010 TP 2020", None)]
    sig, *_ = run(msgs2, S(be_on_tp1=True), b)
    check(sig[0].exit_reason == "TP" and abs(sig[0].points - (700 + 1700)) < 1,
          "TP1 + pareggio automatico all'entrata del canale: la seconda arriva al TP2", (sig[0].exit_reason, sig[0].points))
    sig, *_ = run(msgs2, S(be_on_tp1=True, be_price="program"), b)
    check(sig[0].exit_reason == "TP + pareggio" and abs(sig[0].points - (700 + 10)) < 1,
          "con «entrata del programma»: la seconda chiude a pareggio", (sig[0].exit_reason, sig[0].points))
    # pareggio dopo X punti: all'entrata del canale
    b = bars_from([2003.0] * 15 + ramp(2003, 2007, 10) + ramp(2007, 2001.5, 10) + ramp(2001.5, 2021, 30)
                  + [2021.0] * 5)
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2020", None)], S(be_on_tp1=False, be_after_points=300), b)
    check(sig[0].exit_reason == "TP", "pareggio dopo X punti all'entrata del canale: arriva al TP", sig[0].exit_reason)
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2020", None)],
                  S(be_on_tp1=False, be_after_points=300, be_price="program"), b)
    check(sig[0].exit_reason == "Pareggio", "con «entrata del programma»: pareggio", sig[0].exit_reason)
    # entrato MEGLIO del canale (1997): lo SL va comunque all'entrata del canale (2000) e chiude con il canale
    b = bars_from([1997.0] * 15 + ramp(1997, 2006, 10) + ramp(2006, 1999.5, 10) + ramp(1999.5, 2021, 30)
                  + [2021.0] * 5)
    a1, *_ = run(msgs, S(), b)
    a2, *_ = run(msgs, S(be_price="program"), b)
    check(a1[0].exit_reason == "Pareggio" and abs(a1[0].points - 300) < 1 and a2[0].exit_reason == "TP",
          "entrato più giù del canale: pareggio a 2000 come il canale (+300 punti)", (a1[0].exit_reason, a1[0].points))

    # 12) segnale senza SL ignorato (impostazione predefinita) / con SL predefinito
    b = bars_from(flat + ramp(2000, 2012, 30))
    sig, *_ = run([(T0, "BUY GOLD 2000 TP 2010", None)], S(), b)
    check(sig[0].status == "ignorato: senza Stop Loss", "senza SL: ignorato", sig[0].status)
    sig, *_ = run([(T0, "BUY GOLD 2000 TP 2010", None)], S(no_sl_mode="default", default_sl_points=500), b)
    check(sig[0].status == "vinto", "senza SL: SL predefinito", sig[0].status)

    # 13) ancora aperto alla fine dei dati
    b = bars_from(flat + ramp(2000, 2004, 20))
    sig, _, st, _ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2050", None)], S(), b)
    check(sig[0].status == "aperto" and st["open"] == 1 and sig[0].points > 0, "operazione ancora aperta")

    # 14) mancano i prezzi
    sig, _, st, _ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010", None)], S(), [])
    check(sig[0].status == "senza prezzi" and st["no_data"] == 1, "prezzi non disponibili")

    # 15) statistiche: serie di perdite e drawdown
    msgs, path = [], [2000.0] * 5
    for k in range(4):
        msgs.append((T0 + k * 3600, f"BUY GOLD 2000 SL {1990 - k * 0.01:.2f} TP 2010", None))
    b = bars_from([2000.0] * 10 + ramp(2000, 1985, 20) + ramp(1985, 2000, 20) + [2000] * 200)
    b = []
    for k in range(4):
        start = T0 + k * 3600 - 300
        b += bars_from([2000.0] * 6 + ramp(2000, 1985, 20) + ramp(1985, 2000, 20), start)
    b.sort()
    sig, _, st, eq = run(msgs, S(), b)
    check(st["losses"] == 4 and st["worst_streak"] == 4 and abs(st["max_drawdown"] + sum(x.points for x in sig)) < 1 and 4000 < st["max_drawdown"] < 4010, "serie peggiore e drawdown",
          (st["losses"], st["worst_streak"], st["max_drawdown"]))
    check(len(eq) == 4 and abs(eq[-1][1] - sum(x.points for x in sig)) < 1, "curva dei risultati")

    # 16) filtri delle impostazioni
    b = bars_from(flat + ramp(2000, 2012, 30))
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010", None)], S(direction_filter="sell"), b)
    check(sig[0].status == "ignorato: solo SELL", "filtro direzione", sig[0].status)
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010", None)], S(blocked_symbols="XAUUSD"), b)
    check(sig[0].status == "ignorato: simbolo bloccato", "simbolo bloccato", sig[0].status)

    # 17) ora del broker
    winter = 1_763_640_000          # novembre
    summer = 1_752_000_000          # luglio
    check(radar.server_offset(winter, 7200) == 7200 and radar.server_offset(summer, 7200) == 10800, "ora legale del broker")
    check(radar.server_offset(summer, 0) == 0, "broker in UTC")
    check(radar.measure_offset(1_763_640_000 + 7200 + 3, 1_763_640_000, None) == 7200, "misura differenza oraria")
    check(radar.measure_offset(1_763_000_000, 1_763_640_000, 10800) == 10800, "mercato chiuso: usa l'ultima misura")

    # 18) report salvato e riletto
    sig, msgs, st, eq = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010", None)], S(), bars_from(flat + ramp(2000, 2012, 30)))
    rep = radar.Report(-100, "Canale", 30, "oggi", sig, msgs, st, eq)
    radar.save_report(rep)
    back = radar.load_report(-100)
    check(back and back.signals[0].status == "vinto" and back.stats["wins"] == 1, "report salvato e riletto")

    # 19) spread: i BUY comprano all'ask, i SELL chiudono all'ask
    b = bars_from(flat + ramp(2000, 2012, 30) + [2012] * 30)
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010", None)], S(), b, spread=0.30)
    check(abs(sig[0].entry_p - 2000.30) < 0.01 and abs(sig[0].points - 970) < 1, "spread sull'entrata BUY",
          (sig[0].entry_p, sig[0].points))
    b = bars_from(flat + ramp(2000, 2009.8, 20) + [2009.8] * 20)
    sig, *_ = run([(T0, "SELL GOLD 2000 SL 2010 TP 1990", None)], S(), b, spread=0.30)
    check(sig[0].status == "perso", "SELL: lo SL scatta sull'ask (bid + spread)", sig[0].status)
    sig, *_ = run([(T0, "SELL GOLD 2000 SL 2010 TP 1990", None)], S(), b, spread=0.0)
    check(sig[0].status == "aperto", "senza spread lo stesso SELL resterebbe aperto", sig[0].status)

    # 20) entrata al secondo esatto del messaggio (dentro la candela al minuto)
    b = bars_from(flat + [2000.0]) + [(T0 + 60, 2000.0, 2006.1, 1999.9, 2006.0)] + bars_from([2006.0] * 40, T0 + 120)
    sig, *_ = run([(T0 + 90, "BUY GOLD 2000 SL 1990 TP 2050", None)], S(), b)
    # (a 31 secondi sul percorso della candela apertura → minimo → massimo → chiusura: 1999,9 + 6,2 × 0,55)
    check(abs(sig[0].entry_p - 2003.31) < 0.01 and sig[0].entry_t == T0 + 91, "entrata al secondo (1 s dopo il messaggio)",
          (sig[0].entry_p, sig[0].entry_t))

    # 20b) il resto del minuto dell'entrata conta già per SL e TP (come la copia vera)
    b = bars_from(flat) + [(T0, 2000.0, 2012.0, 1999.9, 2011.0)] + bars_from([2005.0] * 30, T0 + 60)
    sig, *_ = run([(T0 + 5, "BUY GOLD 2000 SL 1990 TP 2010", None)], S(), b)
    check(sig[0].status == "vinto" and sig[0].exit_reason == "TP" and sig[0].exit_t >= sig[0].entry_t,
          "TP preso nello stesso minuto dell'entrata", (sig[0].status, sig[0].exit_reason, sig[0].exit_t, sig[0].entry_t))
    # due copie dello stesso canale a 5 secondi (a cavallo del minuto): stesso risultato
    b = bars_from(flat) + [(T0, 2000.0, 2000.1, 1999.9, 2000.0), (T0 + 60, 2000.0, 2001.0, 1989.0, 2000.0)] \
        + bars_from([2000.0] * 30, T0 + 120)
    a1, *_ = run([(T0 + 56, "BUY GOLD 2000 SL 1990 TP 2010", None)], S(), b)
    a2, *_ = run([(T0 + 61, "BUY GOLD 2000 SL 1990 TP 2010", None)], S(), b)
    check(a1[0].status == a2[0].status == "perso" and a1[0].exit_reason == a2[0].exit_reason == "SL",
          "copia 5 secondi dopo (minuto dopo): stesso SL, come la copia vera", (a1[0].status, a2[0].status))
    # ordine limit eseguito a metà candela e TP nello stesso minuto
    b = bars_from([2003.0] * 15) + [(T0 + 300, 2003.0, 2011.0, 1999.0, 2010.5)] + bars_from([2005.0] * 30, T0 + 360)
    sig, *_ = run([(T0, "BUY LIMIT GOLD 2000 SL 1990 TP 2010", None)], S(), b)
    check(sig[0].status == "vinto" and sig[0].entry_p == 2000 and sig[0].exit_reason == "TP",
          "limit eseguito e TP preso nello stesso minuto", (sig[0].status, sig[0].entry_p, sig[0].exit_reason))
    # ordine limit con apertura già oltre il prezzo: eseguito all'apertura, la candela conta tutta
    b = bars_from([2003.0] * 15) + [(T0 + 300, 1999.0, 2011.0, 1998.5, 2010.5)] + bars_from([2005.0] * 30, T0 + 360)
    sig, *_ = run([(T0, "BUY LIMIT GOLD 2000 SL 1990 TP 2010", None)], S(), b)
    check(sig[0].status == "vinto" and sig[0].entry_p == 1999.0, "limit eseguito all'apertura (salto)",
          (sig[0].status, sig[0].entry_p))

    # 20c) segnale in ritardo: il prezzo ha già superato il primo TP quando arriva il messaggio
    b = bars_from([2012.0] * 40 + ramp(2012, 1985, 30) + [1985.0] * 10)
    late_msg = [(T0, "BUY GOLD 2000 SL 1990 TP 2010 TP 2015 TP 2020", None)]
    sig, *_ = run(late_msg, S(zone_wait_seconds=0), b)
    check(sig[0].status == "ignorato: prezzo già oltre il primo TP (segnale in ritardo)", "in ritardo: non entra",
          sig[0].status)
    sig, *_ = run(late_msg, S(zone_wait_seconds=0, skip_past_tp1=False), b)
    check(sig[0].status == "perso" and sig[0].n_pos == 2 and sig[0].exit_reason == "SL",
          "opzione spenta: la posizione del TP già superato non si apre (MetaTrader), le altre prendono lo SL "
          "(niente «TP preso» finto con pareggio)", (sig[0].status, sig[0].n_pos, sig[0].exit_reason))
    b = bars_from([2025.0] * 40 + ramp(2025, 1985, 30) + [1985.0] * 10)
    sig, *_ = run(late_msg, S(zone_wait_seconds=0, skip_past_tp1=False), b)
    check(sig[0].status.startswith("ignorato: prezzo già oltre il TP"), "tutti i TP già superati: MetaTrader rifiuta",
          sig[0].status)
    b = bars_from([2012.0] * 15 + ramp(2012, 2006, 10) + ramp(2006, 2030, 30) + [2030.0] * 5)
    sig, *_ = run(late_msg, S(zone_wait_seconds=1800), b)
    check(sig[0].status == "vinto" and sig[0].entry_p < 2010, "torna prima del primo TP entro l'attesa: entra",
          (sig[0].status, sig[0].entry_p))
    # attesa del prezzo: il TP toccato PRIMA che il prezzo rientri nella fascia non conta (prima contava)
    zs = S(zone_wait=True, zone_wait_seconds=1800, zone_margin_points=300)
    b = bars_from([2006.0] * 12) + [(T0 + 120, 2006.0, 2010.5, 2002.0, 2002.5)] + bars_from(
        [2002.5] * 3 + ramp(2002.5, 1985, 20) + [1985.0] * 5, T0 + 180)
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010", None)], zs, b)
    check(sig[0].status == "perso" and abs(sig[0].entry_p - 2003) < 0.01,
          "attesa del prezzo: entra quando il prezzo scende a 2003 e il TP toccato prima non conta",
          (sig[0].status, sig[0].entry_p, sig[0].exit_reason))
    # segnale con la pubblicità in fondo: letto e simulato
    b = bars_from(flat + ramp(2000, 2012, 30) + [2012] * 10)
    sig, *_ = run([(T0, "XAUUSD BUY \n\nENTRY 2000 - 1997\nSL 1985\nTP 2005\nTP 2010\n    \n"
                        "⭐️ Deposit $300 get FREE VIP:\n👉 https://puvip.co/VvQz2e", None)], S(), b)
    check(len(sig) == 1 and sig[0].status == "vinto", "segnale con una riga pubblicitaria: letto", [x.status for x in sig])

    # 21) salto oltre il TP: chiude al prezzo (migliore) di apertura
    b = bars_from(flat + [2000.0] * 5) + [(T0 + 300, 2015.0, 2016.0, 2014.0, 2015.0)] + bars_from([2015.0] * 5, T0 + 360)
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010", None)], S(), b)
    check(sig[0].status == "vinto" and abs(sig[0].points - 1500) < 1, "salto oltre il TP", sig[0].points)

    # 22) un'operazione lunga viene seguita fino alla chiusura (non si ferma dopo 5 giorni)
    long_path = [2000.0] * 10 + [2001.0] * (8 * 1440) + ramp(2001, 2012, 30)
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010", None)], S(), bars_from(long_path))
    check(sig[0].status == "vinto" and sig[0].exit_t > T0 + 7 * 86400, "operazione di 8 giorni seguita fino al TP")

    # 23) verifica automatica dell'ora del broker
    bars = bars_from([2000 + 0.5 * i for i in range(600)])
    msgs = [{"id": k, "t": T0 + k * 1800 - 3600, "utc": 0, "text": f"BUY GOLD {2000 + 0.5 * (10 + k * 30):.2f} SL 1900 TP 2900",
             "reply_to": None} for k in range(1, 8)]
    check(radar.calibrate_offset(msgs, S(), lambda r: "XAUUSD", lambda sym: bars) == 3600, "ora del broker corretta di +1 h")
    msgs_ok = [dict(m, t=m["t"] + 3600) for m in msgs]
    check(radar.calibrate_offset(msgs_ok, S(), lambda r: "XAUUSD", lambda sym: bars) == 0, "ora giusta: nessuna correzione")

    # 24) valore di un punto (contratti standard)
    vp = radar.value_per_point
    check(vp("XAUUSD.m", 0.01, 2000) == 1.0 and abs(vp("EURUSD", 0.00001, 1.08) - 1.0) < 1e-9, "valore punto oro/EURUSD")
    check(abs(vp("USDJPY", 0.001, 150) - 100 / 150) < 1e-9 and vp("US30", 0.1, 39000) is None and
          vp("EURGBP", 0.00001, 0.85) is None, "valore punto USDJPY, indici e cross")

    # 25) doppioni: stessa regola della copia vera
    b = bars_from(flat + ramp(2000, 2012, 30) + [2012] * 30)
    sig, msgs, st, _ = run([(T0, "BUY 2000 SL 1990 TP 2010", None), (T0 + 10, "BUY GOLD 2000 SL 1990 TP 2010", None),
                            (T0 + 20, "BUY GOLD 2000 SL 1990 TP 2010", None)], S(), b)
    check(len(sig) == 1 and st["duplicates"] == 1 and msgs[0].note == "simbolo non riconosciuto",
          "segnale senza simbolo non conta per i doppi (come la copia)", (len(sig), st["duplicates"]))
    sig, msgs, st, _ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2050", None), (T0 + 300, "chiudete metà", 1),
                            (T0 + 320, "chiudete metà", 1)], S(), b)
    check(st["duplicates"] == 1 and msgs[2].note == "doppio: ignorato" and len(sig[0].exits) == 1,
          "'chiudete metà' ripetuto: una sola chiusura", (st["duplicates"], sig[0].exits))
    sig, msgs, st, _ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010", None), (T0 + 11 * 60, "BUY GOLD 2000 SL 1990 TP 2010", None)],
                           S(), b)
    check(len(sig) == 2 and st["duplicates"] == 0, "oltre la finestra di 10 minuti: segnale nuovo")
    # stesso segnale riscritto (stessi valori): doppio anche nel Radar; valori diversi: segnale nuovo
    sig, msgs, st, _ = run([(T0, "BUY GOLD 2000-2003 SL 1990 TP 2010 TP 2020", None),
                            (T0, "BUY GOLD 2003-2000 SL 1990 TP 2020 TP 2010", None),
                            (T0, "📢 Gold buy 2000/2003\nSL: 1990\nTP1: 2010\nTP2: 2020", None),
                            (T0, "BUY GOLD 1996 SL 1990 TP 2010 TP 2020", None),
                            (T0 + 1, "BUY GOLD 2000 SL 1985 TP 2010", None),
                            (T0 + 1, "BUY GOLD 2000-2003 SL 1990 TP 2012 TP 2020", None),
                            (T0 + 100, "SELL GOLD 2000 SL 2010 TP 1990", None),
                            (T0 + 20 * 60, "BUY GOLD 2000-2003 SL 1990 TP 2010 TP 2020", None)], S(), b)
    check(st["duplicates"] == 2 and [m.note for m in msgs] == ["segnale", "doppio: ignorato", "doppio: ignorato",
                                                               "segnale", "segnale", "segnale", "segnale", "segnale"],
          "doppio solo con gli stessi valori; entrata, SL o TP diversi: segnale nuovo", [m.note for m in msgs])

    # le risposte vengono salvate nel risultato (servono per rifare le simulazioni con gli stessi dati)
    sig, msgs, st, _ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2050", None), (T0 + 300, "chiudete metà", 1)], S(), b)
    check(msgs[0].reply_to is None and msgs[1].reply_to == 1, "risposta salvata nel messaggio", [m.reply_to for m in msgs])
    old = {"msg_id": 1, "t": T0, "text": "x", "reading": "y", "note": "", "edited": False}
    check(radar.RMessage(**old).reply_to is None, "risultati salvati prima (senza risposta) si leggono ancora")

    # 26) dentro lo stesso minuto: candela ribassista (massimo prima del minimo) → prima il TP
    b = bars_from(flat + [2000.0]) + [(T0 + 60, 2000.5, 2015, 1985, 2000)] + bars_from([2000] * 5, T0 + 120)
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010", None)], S(), b)
    check(sig[0].status == "vinto", "candela ribassista: il massimo (TP) arriva prima del minimo (SL)", sig[0].status)

    # 27) pareggio dopo il TP1 nello stesso minuto
    b = bars_from(flat + [2000.0]) + [(T0 + 60, 2000.5, 2011, 1995, 1996)] + bars_from([1996] * 30, T0 + 120)
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010 TP 2030", None)], S(be_on_tp1=True, be_offset_points=10), b)
    check(sig[0].status == "vinto" and abs(sig[0].points - 1000) < 1, "TP1 e pareggio (all'entrata) nella stessa candela",
          sig[0].points)

    # 28) spread storico minuto per minuto (dal ponte aggiornato)
    b = [x + (50,) for x in bars_from(flat + ramp(2000, 2012, 30) + [2012] * 30)]
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010", None)], S(), b, spread=0.10)
    check(abs(sig[0].entry_p - 2000.5) < 0.01, "spread storico della candela al posto di quello di riserva", sig[0].entry_p)

    # 29) swap e commissioni
    wed = dt.datetime(2025, 11, 12, 10, tzinfo=dt.timezone.utc).timestamp()      # mercoledì
    check(radar._nights(wed - 2 * 86400, wed - 86400, 3) == 1, "lunedì → martedì: una notte di swap")
    check(radar._nights(wed - 3 * 86400, wed - 2 * 86400, 3) == 0, "domenica → lunedì: nessuno swap")
    check(radar._nights(wed, wed + 86400, 3) == 3, "swap triplo del mercoledì")
    check(radar._nights(wed + 2 * 86400, wed + 5 * 86400, 3) == 1, "venerdì → lunedì: una sola notte")
    check(radar._nights(wed, wed + 3600, 3) == 0, "nessuna notte nello stesso giorno")
    spec = {"vpp_acc": 0.9, "swap_long": -20.0, "swap_short": 5.0, "swap_mode": 1, "swap3": 3}
    long_path = [2000.0] * 10 + [2001.0] * (3 * 1440) + ramp(2001, 2012, 30)
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010", None)], S(), bars_from(long_path), spec=spec)
    nights = radar._nights(sig[0].entry_t, sig[0].exit_t, 3)
    check(nights == 2 and abs(sig[0].swap_lot - (-20 * 0.9 * nights)) < 1e-6, "swap delle notti tenute aperte",
          (nights, sig[0].swap_lot))
    m = radar.money_of(sig[0], 0.1, None, commission=7.0)
    check(abs(m - (sig[0].points * 0.9 * 0.1 + sig[0].swap_lot * 0.1 - 7.0 * 0.1)) < 1e-9, "denaro = prezzo + swap − commissioni", m)

    # 30) limiti di posizioni aperte delle impostazioni (come la copia vera)
    b = bars_from(flat + [2000.0] * 30 + ramp(2000, 2040, 60))
    sig, _, st, _ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2030", None), (T0 + 300, "SELL EURUSD 1.08 SL 1.09 TP 1.07", None),
                         (T0 + 600, "BUY GOLD 2000 SL 1985 TP 2035", None)], S(max_open_trades=1), b)
    check(sig[2].status == "ignorato: troppe posizioni aperte" and st["limited"] >= 1, "limite posizioni aperte",
          [x.status for x in sig])
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010 TP 2020 TP 2030", None)], S(max_open_trades=2), b)
    check(sig[0].n_pos == 2, "TP in eccesso tagliati come nella copia", sig[0].n_pos)
    # «usa solo i primi N TP»: come la copia vera
    five = "BUY GOLD 2000 SL 1990 TP 2005 TP 2010 TP 2015 TP 2020 TP 2030"
    room = dict(max_open_trades=10, max_trades_per_symbol=10)        # senza il limite di posizioni per strumento
    sig, *_ = run([(T0, five, None)], S(max_tps=3, **room), b)
    check(sig[0].n_pos == 3 and sig[0].status == "vinto", "Radar: solo i primi 3 TP", (sig[0].n_pos, sig[0].status))
    sig, *_ = run([(T0, five, None)], S(max_tps=0, **room), b)
    check(sig[0].n_pos == 5, "Radar: «tutti» (0) = tutti i TP, come prima", sig[0].n_pos)
    sig, *_ = run([(T0, five, None)], S(max_tps=4, **room), b)
    check(sig[0].n_pos == 4, "Radar: solo i primi 4 TP", sig[0].n_pos)
    sig, *_ = run([(T0, five, None)], S(max_tps=2, multi_tp_mode="last"), b)
    check(sig[0].n_pos == 1 and abs(sig[0].points - 1000) < 1, "Radar: primi 2 TP + «solo l'ultimo» = TP2 (2010)",
          (sig[0].n_pos, sig[0].points))
    # «Tp 2005» del canale dopo il segnale: le 3 posizioni NON finiscono tutte al TP1 (come la copia vera)
    three = "BUY GOLD 2000 SL 1990 TP 2005 TP 2010 TP 2015"
    sig, *_ = run([(T0, three, None), (T0 + 60, "Tp 2005", 1)], S(), b)
    check(sig[0].n_pos == 3 and abs(sig[0].points - 3000) < 1, "Radar: «Tp 2005» ripetuto non mette tutti i TP al primo",
          (sig[0].n_pos, sig[0].points))
    sig, *_ = run([(T0, three, None), (T0 + 60, "nuovo TP 2025", 1)], S(), b)
    check(abs(sig[0].points - (500 + 1000 + 2500)) < 1, "Radar: TP nuovo senza numero solo sull'ultimo", sig[0].points)
    sig, *_ = run([(T0, three, None), (T0 + 60, "TP2 a 2012", 1)], S(), b)
    check(abs(sig[0].points - (500 + 1200 + 1500)) < 1, "Radar: «TP2 a 2012» solo sul TP2", sig[0].points)
    sig, *_ = run([(T0, five, None)], S(tp_pick=[2], **room), b)
    check(sig[0].n_pos == 1 and abs(sig[0].points - 1000) < 1, "Radar: «TP da copiare» = solo il TP2", sig[0].points)
    sig, *_ = run([(T0, five, None)], S(tp_pick=[1, 3], **room), b)
    check(sig[0].n_pos == 2 and abs(sig[0].points - 2000) < 1, "Radar: TP1 e TP3", sig[0].points)
    sig, *_ = run([(T0, five, None), (T0 + 60, "TP2 a 2012", 1)], S(tp_pick=[2, 3], **room), b)
    check(abs(sig[0].points - (1200 + 1500)) < 1, "Radar: TP2 e TP3 scelti, «TP2 a 2012» sposta il TP2", sig[0].points)
    base_sig = radar.settings_sig(S())
    check("max_tps" not in base_sig and "tp_pick" not in base_sig and radar.settings_sig(S(max_tps=0)) == base_sig
          and radar.settings_sig(S(tp_pick=[2])) != base_sig
          and radar.settings_sig(S(max_tps=3)) != base_sig,
          "le analisi già fatte restano valide con «tutti i TP»; con un numero il Radar rifà i conti")

    # 31) ordine pendente senza scadenza (0 = mai, come la copia)
    b = bars_from([2005.0] * 15 + [2005.0] * 2880 + ramp(2005, 1999, 10) + ramp(1999, 2012, 20))
    sig, *_ = run([(T0, "BUY LIMIT GOLD 2000 SL 1990 TP 2010", None)], S(pending_expiry_min=0), b)
    check(sig[0].status == "vinto", "limit eseguito dopo 2 giorni (nessuna scadenza)", sig[0].status)

    # 32) chiusura del canale al prezzo del momento (non del minuto dopo)
    b = bars_from(flat + [2000.0] * 9 + [2000.0]) + [(T0 + 600, 2000, 2008.1, 1999.9, 2008)] + bars_from([2008] * 5, T0 + 660)
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2050", None), (T0 + 605, "Close all now", 1)], S(), b)
    check(sig[0].status == "vinto" and abs(sig[0].exit_p - (2000 + 8 * 6 / 60)) < 0.02, "chiusura al prezzo del messaggio",
          sig[0].exit_p)

    # trailing stop (come nella copia vera): oltre X punti di guadagno lo SL segue il prezzo
    b = bars_from(flat + ramp(2000, 2015, 30) + ramp(2015, 1985, 40) + [1985] * 10)
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2030", None)], S(), b)
    check(sig[0].status == "perso", "senza trailing: torna giù e prende lo SL", sig[0].points)
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2030", None)], S(trailing_points=500), b)
    check(sig[0].status == "vinto" and 900 < sig[0].points < 1050 and sig[0].exit_reason == "Trailing stop",
          "con trailing a 500 punti: chiude a circa +1000 (5 $ sotto il massimo)", (sig[0].points, sig[0].exit_reason))
    b = bars_from(flat + ramp(2000, 1985, 30) + ramp(1985, 2015, 40) + [2015] * 10)
    sig, *_ = run([(T0, "SELL GOLD 2000 SL 2010 TP 1970", None)], S(trailing_points=500), b)
    check(sig[0].status == "vinto" and 900 < sig[0].points < 1050, "trailing anche per i SELL", sig[0].points)
    b = bars_from(flat + ramp(2000, 2003, 10) + ramp(2003, 1985, 20) + [1985] * 5)
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2030", None)], S(trailing_points=500), b)
    check(sig[0].status == "perso" and sig[0].exit_reason == "SL", "trailing non ancora attivo: SL normale",
          (sig[0].status, sig[0].exit_reason))
    # Stop Loss più largo e Take Profit anticipato (come il ponte di MetaTrader)
    b = bars_from(flat + ramp(2000, 1988, 15) + ramp(1988, 2012, 30) + [2012] * 10)
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010", None)], S(), b)
    check(sig[0].status == "perso", "SL del segnale: preso", sig[0].points)
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010", None)], S(sl_adjust_points=500), b)
    check(sig[0].status == "vinto" and abs(sig[0].points - 1000) < 1, "SL più largo di 500 punti: arriva al TP",
          sig[0].points)
    b = bars_from(flat + ramp(2000, 2009, 30) + ramp(2009, 1985, 30))
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010", None)], S(tp_adjust_points=200), b)
    check(sig[0].status == "vinto" and abs(sig[0].points - 800) < 1, "TP anticipato di 200 punti: preso a 2008",
          sig[0].points)
    sd = dict(DEFAULTS)
    check("trailing" not in radar.settings_sig(sd) and "trailing" in radar.settings_sig(dict(sd, trailing_points=500)),
          "trailing spento: le analisi già salvate non risultano «impostazioni cambiate»")
    check("trailing_points" in radar.SIM_KEYS and "trailing_step_points" in radar.SIM_KEYS,
          "il trailing conta nella firma delle impostazioni del Radar")
    # ---- nuovo TP, nuovo SL con i controlli della copia vera
    b = bars_from(flat + ramp(2000, 2006, 30) + ramp(2006, 1985, 30) + [1985] * 5)
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010", None)], S(), b)
    check(sig[0].status == "perso", "senza nuovo TP: non arriva al TP e prende lo SL")
    sig, rm, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010", None), (T0 + 300, "Sposta il TP a 2005", 1)], S(), b)
    check(sig[0].status == "vinto" and abs(sig[0].points - 500) < 1 and rm[1].note == "gestione",
          "«sposta il TP a 2005»: preso a 2005", (sig[0].status, sig[0].points))
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010", None), (T0 + 300, "Sposta il TP a 2005", 1)],
                  S(follow_move_tp=False), b)
    check(sig[0].status == "perso", "«nuovo TP» spento: come prima")
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010", None), (T0 + 300, "Move TP to 1995", 1)], S(), b)
    check(sig[0].status == "perso", "TP sotto il prezzo su un BUY: ignorato (come la copia vera)")
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010", None), (T0 + 300, "Move SL to 2003", 1)], S(), b)
    check(sig[0].status == "perso" and abs(sig[0].points + 1000) < 1, "SL sopra il prezzo su un BUY: ignorato",
          sig[0].points)
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010", None), (T0 + 1500, "SL : 2002", 1)], S(), b)
    check(abs(sig[0].points - 200) < 1, "«SL : 2002» da solo: nuovo SL in guadagno", sig[0].points)
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010 TP 2020", None), (T0 + 300, "TP1 a 2005", 1)], S(), b)
    check(sig[0].status in ("perso", "pareggio", "vinto") and any(e[0] == "tp" or "tp" in str(e) for e in sig[0].exits)
          or sig[0].points > -2000, "«TP1 a 2005»: solo la prima posizione", sig[0].exits)
    # ---- entrata in più (come la copia vera)
    b = bars_from(flat + ramp(2000, 1996, 20) + ramp(1996, 2012, 40) + [2012] * 5)
    msgs = [(T0, "BUY GOLD 2000 SL 1990 TP 2010", None), (T0 + 120, "Aggiungete un'entrata a 1997", None)]
    sig, rm, *_ = run(msgs, S(), b)
    check(len(sig) == 1, "«aggiungi un'entrata»: di base spento")
    sig, rm, st, _ = run(msgs, S(follow_add_entry=True), b)
    child = [x for x in sig if x.parent is not None]
    check(len(child) == 1 and child[0].parent == 1 and child[0].otype == "limit" and child[0].status == "vinto"
          and child[0].sl == 1990 and child[0].tps == [2010.0] and abs(child[0].entry_p - 1997) < 0.2
          and rm[1].note == "entrata in più", "entrata in più: ordine a 1997, stesso SL e TP, al TP",
          [(x.otype, x.status, x.entry_p, x.sl, x.tps) for x in child])
    check(st["executed"] == 2 and abs(sum(x.points for x in sig) - (1000 + 1300)) < 30, "conta nei risultati",
          [x.points for x in sig])
    two = msgs + [(T0 + 180, "Add entry at 1996.5", None)]
    sig, *_ = run(two, S(follow_add_entry=True), b)
    check(len([x for x in sig if x.parent]) == 1, "al massimo 1 entrata in più (di base)")
    sig, *_ = run(two, S(follow_add_entry=True, add_entry_max=3), b)
    check(len([x for x in sig if x.parent]) == 2, "con «al massimo 3»: anche la seconda")
    sig, rm, *_ = run([msgs[0], (T0 + 120, "Add entry at 1985", None)], S(follow_add_entry=True), b)
    check(not [x for x in sig if x.parent] and "oltre lo Stop Loss" in rm[1].note, "entrata oltre lo SL: mai", rm[1].note)
    sig, rm, *_ = run([msgs[0], (T0 + 120, "Add sell at 1997", None)], S(follow_add_entry=True), b)
    check(not [x for x in sig if x.parent], "entrata nella direzione opposta: mai")
    sig, rm, *_ = run([msgs[0], (T0 + 120, "ho aggiunto una nuova entrata a 1997 e ho fatto 50€!", None)],
                      S(follow_add_entry=True), b)
    check(not [x for x in sig if x.parent] and rm[1].reading.startswith("Ignorato"), "racconto: nessuna entrata",
          rm[1].reading)
    sig, *_ = run([msgs[0], (T0 + 120, "Aggiungete un'entrata a 1997", None), (T0 + 600, "Close all", 1)],
                  S(follow_add_entry=True), b)
    check(sig[0].exit_reason == "Chiuso dal canale" and [x.status for x in sig if x.parent] == ["ordine mai eseguito"],
          "«chiudete» prima che il prezzo arrivi: l'ordine dell'entrata in più viene cancellato",
          [(x.status, x.exit_reason, x.exit_t) for x in sig])
    sig, *_ = run([msgs[0], (T0 + 120, "Aggiungete un'entrata a 1997", None), (T0 + 1800, "Close all", 1)],
                  S(follow_add_entry=True), b)
    check(all(x.exit_reason == "Chiuso dal canale" for x in sig) and len(sig) == 2,
          "«chiudete» vale anche per l'entrata in più già aperta", [(x.status, x.exit_reason) for x in sig])
    b2 = bars_from(flat + ramp(2000, 1985, 20) + [1985] * 30)
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2010", None), (T0 + 1500, "Aggiungete un'entrata a 1991", None)],
                  S(follow_add_entry=True), b2)
    check([x.status for x in sig if x.parent] == ["ignorato: il segnale di partenza non era aperto"],
          "segnale già chiuso: nessuna entrata in più")
    # segnale di partenza chiuso prima che il prezzo arrivi all'entrata in più: l'ordine si cancella
    b3 = bars_from(flat + ramp(2000, 2007, 15) + [2007] * 30 + ramp(2007, 1995, 60) + [1995] * 30)
    sig, *_ = run([(T0, "BUY GOLD 2000 SL 1990 TP 2006", None), (T0 + 120, "Aggiungete un'entrata a 1997", None)],
                  S(follow_add_entry=True), b3)
    check(sig[0].status == "vinto" and [x.status for x in sig if x.parent] == ["ordine mai eseguito"],
          "segnale chiuso al TP: l'entrata in più non si apre più tardi «a sorpresa»", [(x.status, x.parent) for x in sig])
    # TP in pips: distanza dal prezzo di entrata vero
    b4 = bars_from(flat + ramp(2000, 1985, 30) + [1985] * 10)
    sig, *_ = run([(T0, "Gold Sell Now @ 2000 - 2005\nSl: 2010\nTP: 100/200PIPS", None)], S(multi_tp_mode="first"), b4)
    check(sig[0].status == "vinto" and abs(sig[0].points - 1000) < 30, "«TP: 100/200PIPS»: chiusa a +100 pips",
          (sig[0].status, sig[0].points))
    # ---- protezione: i riepiloghi dei risultati non diventano segnali
    sig, *_ = run([(T0, "Today's results\nXAUUSD BUY: +150 pips\nXAUUSD SELL: +80 pips", None)], S(), b)
    check(not sig, "riepilogo dei risultati: nessun segnale nel Radar")
    # analisi e preferenze tenute in memoria: si vedono subito le versioni nuove salvate
    rep = radar.Report(-42, "Cache", 30, "01/01/2026 10:00", [], [], {"x": 1}, [])
    radar.save_report(rep)
    check(radar.load_report(-42).stats == {"x": 1}, "analisi letta")
    check(radar.load_report(-42) is radar.load_report(-42), "riletta dalla memoria se il file non cambia")
    rep.stats = {"x": 2}
    radar.save_report(rep)
    check(radar.load_report(-42).stats == {"x": 2}, "dopo il salvataggio si vede l'analisi nuova")
    radar.save_prefs(lot=0.07)
    check(radar.prefs()["lot"] == 0.07, "preferenze lette")
    radar.save_prefs(lot=0.25)
    check(radar.prefs()["lot"] == 0.25, "preferenze cambiate: si vedono subito")
    pp = radar.prefs()
    pp["lot"] = 99
    check(radar.prefs()["lot"] == 0.25, "le preferenze in memoria non si cambiano per sbaglio")
    check(radar.load_report(-43) is None, "canale mai analizzato: niente")
    # verifica dell'ora: veloce anche con un anno di candele (prima rifaceva l'elenco dei tempi a ogni segnale)
    big = [(T0 + i * 60, 2000.0, 2000.5, 1999.5, 2000.0) for i in range(300000)]
    msgs = [{"id": i, "t": T0 + i * 3000, "utc": T0 + i * 3000, "text": "BUY GOLD 2000 SL 1990 TP 2010"}
            for i in range(300)]
    import time as _t
    t1 = _t.time()
    radar.calibrate_offset(msgs, S(), lambda raw: "XAUUSD", lambda sym: big)
    check(_t.time() - t1 < 5, "verifica dell'ora veloce con un anno di prezzi", _t.time() - t1)
    print(f"TUTTI I {len(PASSED)} TEST DEL RADAR (SIMULAZIONE) SUPERATI")


if __name__ == "__main__":
    main()
