"""Test del rilevatore di onestà (dal vivo e nel Radar).
python -m tests.test_honesty
"""
import asyncio
import datetime as dt
import os
import sys
import tempfile
import time
import types
from pathlib import Path

TMP = Path(tempfile.mkdtemp())
os.environ["TGMT5_DATA"] = str(TMP / "data")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import honesty as H  # noqa: E402
from app.radar import RSignal  # noqa: E402
from app.settings import DEFAULTS, for_channel  # noqa: E402

PASSED = []


def check(cond, name, detail=""):
    if not cond:
        raise AssertionError(f"FALLITO: {name} {detail}")
    PASSED.append(name)


def path(t0, prices, step=60):
    return [(t0 + i * step, p, p + 0.3, p - 0.3, p) for i, p in enumerate(prices)]


# ============================================================================ Radar
def test_radar():
    T = 1_000_000
    # gold: sale da 2000 a 2004 e poi scende fino a 1985 (SL 1990 preso), mai arrivato a 2010
    bars = path(T, [2000, 2002, 2004, 2003, 2000, 1996, 1992, 1989, 1986, 1985] + [1985] * 50)
    lost = RSignal(10, T, "XAUUSD", "buy", "market", 2000.0, None, 1990.0, [2010.0, 2020.0], "BUY GOLD 2000",
                   status="perso", entry_t=T, entry_p=2000.0, exit_t=T + 7 * 60)
    won = RSignal(13, T + 5000, "XAUUSD", "sell", "market", 1985.0, None, 1995.0, [1984.0], "SELL GOLD",
                  status="vinto", entry_t=T + 5000, entry_p=1985.0, exit_t=T + 5300)
    msgs = [{"id": 10, "t": T, "utc": T, "text": "BUY GOLD 2000 SL 1990 TP 2010 TP 2020", "edit_utc": T + 3000},
            {"id": 12, "t": T + 900, "utc": T + 900, "text": "TP1 HIT ✅ +100 pips", "reply_to": 10},
            {"id": 13, "t": T + 5000, "utc": T + 5000, "text": "SELL GOLD 1985", "edit_utc": None}]
    parsed = [({"kind": "signal"}, ""), ({"kind": "tp_hit"}, ""), ({"kind": "signal"}, "")]
    # buco 10→12: un messaggio cancellato subito dopo lo SL (uscita a T+420, buco tra T e T+900)
    all_ids = [(10, T), (12, T + 900), (13, T + 5000), (14, T + 5400)]
    h = H.radar_check(all_ids, msgs, parsed, [lost, won], lambda s: bars, {"XAUUSD": 0.2}, lambda u: int(u))
    check(h["deleted"] == 1 and h["del_after_loss"] == 1, "messaggio cancellato dopo uno SL", h)
    check(h["edited_after_loss"] == 1, "segnale perso modificato dopo la fine", h)
    check(len(h["fake_tp"]) == 1 and h["fake_tp"][0]["sl_first"], "«TP1 HIT» falso (aveva preso lo SL)", h["fake_tp"])
    check(h["score"] < 60 and h["verdict"] == "Poco affidabile", "voto basso", h["score"])
    check(any("TP preso" in n for n in h["notes"]), "spiegazione")
    card = H.card_text(h, "Oro <VIP>")
    check("Onestà di «Oro &lt;VIP&gt;»" in card and "🔴" in card, "scheda per Telegram", card)

    # canale onesto: TP annunciato e davvero raggiunto, niente buchi, nessuna modifica
    bars2 = path(T, [2000, 2004, 2008, 2010.5, 2012] + [2012] * 20)
    ok = RSignal(10, T, "XAUUSD", "buy", "market", 2000.0, None, 1990.0, [2010.0], "BUY GOLD 2000",
                 status="vinto", entry_t=T, entry_p=2000.0, exit_t=T + 180)
    msgs2 = [dict(msgs[0], edit_utc=None), dict(msgs[1], id=11)]
    h2 = H.radar_check([(10, T), (11, T + 900)], msgs2, parsed[:2], [ok], lambda s: bars2, {}, lambda u: int(u))
    check(h2["score"] == 100 and h2["verdict"] == "Onesto" and not h2["fake_tp"], "canale onesto: 100/100", h2)
    check(h2["tp_claims"] == 1, "il TP annunciato è stato controllato")
    # TP sfiorato per lo spread: nel dubbio a favore del canale
    bars3 = path(T, [2000, 2004, 2008, 2009.4, 2008] + [2008] * 20)
    h3 = H.radar_check([(10, T), (11, T + 900)], msgs2, parsed[:2], [ok], lambda s: bars3, {"XAUUSD": 0.3},
                       lambda u: int(u))
    check(not h3["fake_tp"], "TP mancato di poco (spread): non è un falso", h3["fake_tp"])
    # «TP2 preso»: controlla il secondo TP
    msgs4 = [msgs2[0], dict(msgs2[1], text="TP2 ✅")]
    ok2 = RSignal(10, T, "XAUUSD", "buy", "market", 2000.0, None, 1990.0, [2010.0, 2030.0], "BUY GOLD 2000",
                  status="vinto", entry_t=T, entry_p=2000.0, exit_t=T + 180)
    h4 = H.radar_check([(10, T), (11, T + 900)], msgs4, parsed[:2], [ok2], lambda s: bars2, {}, lambda u: int(u))
    check(len(h4["fake_tp"]) == 1 and not h4["fake_tp"][0]["sl_first"] and h4["fake_tp"][0]["tp_n"] == 2,
          "«TP2» quando il prezzo era arrivato solo al TP1", h4["fake_tp"])

    # segnali in ritardo: quando arriva il messaggio il prezzo ha già superato il primo TP
    barsL = path(T, [2012] * 200)
    late = [RSignal(20 + i, T + 60 * i, "XAUUSD", "buy", "market", 2000.0, None, 1990.0, [2010.0, 2020.0],
                    "BUY GOLD 2000", status="ignorato: prezzo già oltre il primo TP (segnale in ritardo)")
            for i in range(5)]
    fresh = [RSignal(40 + i, T + 60 * i, "XAUUSD", "buy", "market", 2011.0, None, 2000.0, [2015.0], "BUY GOLD 2011",
                     status="vinto", entry_t=T + 60 * i, entry_p=2011.3, exit_t=T + 60 * i + 600) for i in range(5)]
    hl = H.radar_check([(10, T), (11, T + 900)], msgs2, parsed[:2], late + fresh, lambda s: barsL, {}, lambda u: int(u))
    check(hl["late"] == 5 and hl["late_checked"] == 10 and hl["late_pct"] == 50.0, "segnali in ritardo contati", hl)
    check(hl["score"] <= 75 and any("in ritardo" in n for n in hl["notes"]), "in ritardo: voto più basso e spiegato",
          (hl["score"], hl["notes"]))
    hf = H.radar_check([(10, T), (11, T + 900)], msgs2, parsed[:2], fresh, lambda s: barsL, {}, lambda u: int(u))
    check(hf["late"] == 0 and not any("in ritardo" in n for n in hf["notes"]), "segnali puntuali: nessuna nota", hf)


# ============================================================================ dal vivo
class FakeSettings:
    def __init__(self):
        self.d = dict(DEFAULTS, radar_channels=[{"id": -9, "name": "Solo Radar"}])

    def get(self):
        return dict(self.d)

    def update(self, ch):
        self.d.update(ch)

    def __getitem__(self, k):
        return self.d[k]


class FakeDB:
    def by_message(self, cid, mid):
        return None, None


class FakeEngine:
    def __init__(self):
        self.settings = FakeSettings()
        self.channels = {-5: "Canale Oro"}
        self.db = FakeDB()
        self.logs, self.sent = [], []
        eng = self

        class UI:
            def on_log(self, t, lvl="info"):
                eng.logs.append((t, lvl))

        class N:
            async def send(self, text, s=None, buttons=None):
                eng.sent.append(text)
                return True
        self.ui, self.notifier = UI(), N()

    def settings_for(self, cid):
        return for_channel(self.settings.get(), cid)

    def broker_symbols(self):
        return ["XAUUSD"]


def msg(i, text, ago=3600, reply=None):
    return types.SimpleNamespace(id=i, message=text, reply_to_msg_id=reply,
                                 date=dt.datetime.fromtimestamp(time.time() - ago, dt.timezone.utc))


async def settle(w):
    for _ in range(5):
        for t in list(w.tasks):
            await t
        await asyncio.sleep(0)


async def run_live():
    eng = FakeEngine()
    w = H.HonestyWatch(eng, TMP / "onesta.json")
    eng.honesty = w
    now = int(time.time())
    prices = {"now": []}

    async def bars_for(sym, utc_from):
        return prices["now"], 0, 0.2
    w.bars_for = bars_for
    sig = "BUY GOLD 2000\nSL 1990\nTP 2010\nTP 2020"

    # segnale cancellato dopo lo SL → avviso
    w.on_new(msg(100, sig), -5)
    check(w.cache[-5][100]["r"]["kind"] == "signal", "segnale ricordato")
    prices["now"] = path(now - 3600, [2000, 1996, 1992, 1989, 1985, 1987])
    w.on_deleted(-5, [100])
    await settle(w)
    check(len(eng.sent) == 1 and "ha cancellato un segnale" in eng.sent[0] and "Stop Loss" in eng.sent[0],
          "cancellato dopo lo SL: avviso", eng.sent)
    check("BUY GOLD 2000" in eng.sent[0], "con il testo originale")
    check(w.recent(-5) and w.recent(-5)[0]["kind"] == "deleted", "salvato nel registro")
    # cancellato ma era andato a TP: niente
    w.on_new(msg(101, sig), -5)
    prices["now"] = path(now - 3600, [2000, 2005, 2011, 2015])
    w.on_deleted(-5, [101])
    await settle(w)
    check(len(eng.sent) == 1, "cancellato un segnale vincente: nessun avviso")
    # messaggio cancellato che non era un segnale: niente
    w.on_new(msg(102, "Buongiorno a tutti!"), -5)
    w.on_deleted(-5, [102, 999])
    await settle(w)
    check(len(eng.sent) == 1, "cancellato un messaggio qualsiasi: nessun avviso")

    # modificato subito dopo l'invio (correzione): niente
    w.on_new(msg(103, sig, ago=30), -5)
    prices["now"] = path(now - 60, [2000, 1985])
    w.on_edit(msg(103, sig.replace("SL 1990", "SL 1980"), ago=30), -5)
    await settle(w)
    check(len(eng.sent) == 1, "correzione nei primi 3 minuti: normale")
    # modificato dopo lo SL: avviso con prima e dopo
    w.on_new(msg(104, sig), -5)
    prices["now"] = path(now - 3600, [2000, 1995, 1988, 1985])
    w.on_edit(msg(104, sig.replace("SL 1990", "SL 1980")), -5)
    await settle(w)
    check(len(eng.sent) == 2 and "ha modificato un segnale" in eng.sent[-1] and "SL 1980" in eng.sent[-1]
          and "SL 1990" in eng.sent[-1], "modificato dopo lo SL: avviso con prima e dopo", eng.sent[-1:])
    # modifica che non cambia i numeri (emoji): niente
    w.on_new(msg(105, sig), -5)
    w.on_edit(msg(105, sig + " 🔥🔥"), -5)
    await settle(w)
    check(len(eng.sent) == 2, "modifica solo estetica: niente")

    # «TP preso» falso (canale solo nel Radar) e vero
    w.on_new(msg(200, sig, ago=3600), -9)
    prices["now"] = path(now - 3600, [2000, 2004, 2007, 2003, 1999])
    w.on_new(msg(201, "TP1 HIT ✅✅", ago=10, reply=200), -9)
    await settle(w)
    check(len(eng.sent) == 3 and "TP1 preso" in eng.sent[-1] and "non ci è mai arrivato" in eng.sent[-1]
          and "Solo Radar" in eng.sent[-1], "«TP preso» falso anche per un canale solo del Radar", eng.sent[-1:])
    prices["now"] = path(now - 3600, [2000, 2004, 2010.6, 2012])
    w.on_new(msg(202, "TP1 HIT ✅✅", ago=5, reply=200), -9)
    await settle(w)
    check(len(eng.sent) == 3, "TP vero: nessun avviso")
    # canale che non osservo: ignorato
    w.on_new(msg(300, sig), -77)
    check(-77 not in w.cache, "canali non osservati: ignorati")
    # spento dalle impostazioni
    eng.settings.update({"honesty_watch": False})
    w.on_new(msg(106, sig), -5)
    check(106 not in w.cache[-5], "rilevatore spento: non fa niente")
    eng.settings.update({"honesty_watch": True})

    # Radar: messaggio solo se il voto è basso e c'è qualcosa di nuovo
    h = {"score": 40, "verdict": "Poco affidabile", "notes": ["x"], "fake_tp": [1, 2], "del_after_loss": 1,
         "edited_after_loss": 0}
    p = TMP / "or.json"
    check(await H.notify_radar(eng, -5, "Canale Oro", h, p), "Radar: voto basso → messaggio")
    check(not await H.notify_radar(eng, -5, "Canale Oro", h, p), "stessa analisi rifatta: niente doppioni")
    check(await H.notify_radar(eng, -5, "Canale Oro", dict(h, fake_tp=[1, 2, 3]), p), "nuovo TP falso: di nuovo")
    check(not await H.notify_radar(eng, -6, "Altro", dict(h, score=90), p), "canale onesto: niente messaggio")


def main():
    test_radar()
    asyncio.run(run_live())
    print(f"TUTTI I {len(PASSED)} TEST DEL RILEVATORE DI ONESTÀ SUPERATI")


if __name__ == "__main__":
    main()
