"""Test completi senza Telegram e senza MetaTrader: simula l'EA con lo stesso protocollo a file
e verifica lettura dei messaggi, tutte le impostazioni, gestione automatica e pulsanti.

Eseguire con:  python -m tests.test_offline
"""
import asyncio
import collections
import datetime as dt
import time
import json
import os
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp())
import app.config as config  # noqa: E402

config.DATA_DIR = TMP / "data"
config.DATA_DIR.mkdir()
import app.engine as engine_mod  # noqa: E402

engine_mod.DATA_DIR = config.DATA_DIR
from app.bridge import _parse_kv  # noqa: E402
from app.settings import DEFAULTS  # noqa: E402

SYMS = {"XAUUSD.m": (0.01, 2, 2000.0), "EURUSD.m": (0.00001, 5, 1.08), "US30.cash": (0.1, 1, 39000.0),
        "GBPUSD.m": (0.00001, 5, 1.27)}
PASSED = []


def check(cond, name, detail=""):
    if not cond:
        raise AssertionError(f"FALLITO: {name} {detail}")
    PASSED.append(name)


class FakeEA:
    def __init__(self, d: Path):
        self.dir = d / "TGBridge"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.positions, self.orders = {}, {}
        self.next_ticket = 1000
        self.trade_mode = 0
        self.equity = 10000.0
        self.price = {k: v[2] for k, v in SYMS.items()}     # bid
        self.spread = {}            # spread per simbolo, in prezzo (ask = bid + spread); di base nessuno
        self.received = []
        self.quotes = False         # risponde al prezzo attuale (QUOTE) solo dove serve: le altre prove come prima
        (self.dir / "symbols.txt").write_text("\r\n".join(SYMS) + "\r\n")

    def opens(self, since=0):
        return [c for c in self.received[since:] if c["action"] == "OPEN"]

    def write_state(self):
        lines = [f"account|123456|{self.trade_mode}|10000.00|{self.equity:.2f}|EUR|9000.00|Demo-Server", "time|x"]
        used = set()
        for t, p in self.positions.items():
            used.add(p["symbol"])
            pc = self.price[p["symbol"]] + (0 if p["side"] == "BUY" else self.spread.get(p["symbol"], 0))  # BUY bid, SELL ask
            lines.append(f"pos|{t}|{p['symbol']}|{0 if p['side'] == 'BUY' else 1}|{p['volume']}|{p['price']}|{p['sl']}|{p['tp']}|0.00|{p['magic']}|{p['comment']}|{pc}")
        for t, o in self.orders.items():
            used.add(o["symbol"])
            lines.append(f"ord|{t}|{o['symbol']}|ORDER_TYPE_{o['side']}_{o['otype']}|{o['volume']}|{o['price']}|{o['sl']}|{o['tp']}|{o['magic']}|{o['comment']}")
        for s in used:
            pt, dg, _ = SYMS[s]
            lines.append(f"sym|{s}|{pt}|{dg}|{self.price[s]}|{self.price[s] + self.spread.get(s, 0)}")
        tmp = self.dir / "state.tmp"
        tmp.write_text("\r\n".join(lines) + "\r\n")
        os.replace(tmp, self.dir / "state.txt")

    async def run(self):
        while True:
            for f in sorted(self.dir.glob("cmd_*.txt")):
                kv = _parse_kv(f.read_text())
                f.unlink()
                self.received.append(kv)
                res = self.handle(kv)
                cid = f.name[4:-4]
                tmp = self.dir / f"rtmp_{cid}"
                tmp.write_text("\r\n".join(f"{k}={v}" for k, v in res.items()) + "\r\n")
                os.replace(tmp, self.dir / f"res_{cid}.txt")
            self.write_state()
            await asyncio.sleep(0.03)

    def handle(self, kv):
        a = kv["action"]
        if a == "OPEN":
            sym = kv["symbol"]
            pt = SYMS[sym][0]
            buy = kv["side"] == "BUY"
            price = self.price[sym] if kv["otype"] == "MARKET" else float(kv["price"])
            if kv["otype"] == "MARKET" and buy:
                price = round(price + self.spread.get(sym, 0), 5)      # i BUY si comprano all'ask
            if kv["otype"] == "MARKET" and float(kv["max_dist"]) > 0 and float(kv["entry_ref"]) > 0 \
                    and abs(price - float(kv["entry_ref"])) > float(kv["max_dist"]) * pt:
                return {"ok": 0, "msg": "troppo lontano", "retcode": 0}
            sl, tp = float(kv["sl"]), float(kv["tp"])
            if sl <= 0 and float(kv["sl_points"]) > 0:
                sl = price - float(kv["sl_points"]) * pt if buy else price + float(kv["sl_points"]) * pt
            if tp <= 0 and float(kv["tp_points"]) > 0:
                tp = price + float(kv["tp_points"]) * pt if buy else price - float(kv["tp_points"]) * pt
            if sl > 0 and float(kv["sl_adj"]):
                sl = sl - float(kv["sl_adj"]) * pt if buy else sl + float(kv["sl_adj"]) * pt
            if tp > 0 and float(kv["tp_adj"]):
                tp = tp - float(kv["tp_adj"]) * pt if buy else tp + float(kv["tp_adj"]) * pt
            vol = float(kv["volume"])
            if vol <= 0:
                vol = min(0.05, float(kv["max_lot"]))  # finto calcolo da rischio
            t = self.next_ticket
            self.next_ticket += 1
            rec = dict(symbol=sym, side=kv["side"], otype=kv["otype"], volume=round(vol, 2), price=price,
                       sl=round(sl, 5), tp=round(tp, 5), magic=int(kv["magic"]), comment=kv["comment"])
            (self.positions if kv["otype"] == "MARKET" else self.orders)[t] = rec
            return {"ok": 1, "ticket": t, "retcode": 10009, "msg": "done", "price": price, "volume": rec["volume"]}
        if a == "MODIFY":
            t = int(kv["ticket"])
            p = self.positions.get(t) or self.orders.get(t)
            if p is None:
                return {"ok": 0, "msg": "non trovato"}
            if float(kv["sl"]) >= 0:
                p["sl"] = round(float(kv["sl"]), 5)
            if float(kv["tp"]) >= 0:
                p["tp"] = round(float(kv["tp"]), 5)
            return {"ok": 1, "ticket": t, "retcode": 10009, "msg": "done"}
        if a == "CLOSE":
            t, v = int(kv["ticket"]), float(kv["volume"])
            if v <= 0:
                self.positions.pop(t)
            else:
                self.positions[t]["volume"] = round(self.positions[t]["volume"] - round(v, 2), 2)
            return {"ok": 1, "ticket": t, "retcode": 10009, "msg": "done"}
        if a == "CANCEL":
            self.orders.pop(int(kv["ticket"]), None)
            return {"ok": 1, "ticket": kv["ticket"], "retcode": 10009, "msg": "done"}
        if a == "QUOTE" and self.quotes:
            sym = kv["symbol"]
            return {"ok": 1, "price": self.price[sym], "msg": f"ask:{self.price[sym]} point:{SYMS[sym][0]}"}
        return {"ok": 0, "msg": "?"}


class UI:
    def __init__(self):
        self.logs = []

    def on_log(self, t, level="info"):
        self.logs.append((level, t))

    def on_status(self, st):
        self.last = st


def msg(mid, text, reply=None, ago=None):
    m = types.SimpleNamespace(id=mid, message=text, reply_to_msg_id=reply)
    if ago is not None:                     # quanti secondi fa il canale l'ha mandato
        m.date = dt.datetime.fromtimestamp(time.time() - ago, dt.timezone.utc)
    return m


async def main():
    common = TMP / "Common/Files"
    ea = FakeEA(common)
    ea.write_state()
    ui = UI()
    eng = engine_mod.Engine(ui)
    eng.loop = asyncio.get_running_loop()
    eng.lock = asyncio.Lock()
    eng.settings.update({"mt5_dir": str(common), "dry_run": False, "be_on_tp1": True})
    eng.setup_bridge()
    CID = -100
    eng.channels = {CID: "Canale Test", -200: "Altro Canale"}
    eng.recent_ids = {CID: collections.deque(maxlen=50), -200: collections.deque(maxlen=50)}
    asyncio.create_task(ea.run())

    async def refresh():
        await asyncio.sleep(0.12)
        eng.state = eng.bridge.read_state()
        eng._track_day()

    async def send(mid, text, reply=None, cid=CID, edited=False, ago=None):
        await eng._handle(msg(mid, text, reply, ago), cid, edited)
        await refresh()

    async def reset(**kw):
        ea.positions.clear()
        ea.orders.clear()
        base = {k: v for k, v in DEFAULTS.items() if not k.startswith("tg_")}
        base.update({"mt5_dir": str(common), "dry_run": False, "ignore_duplicates": False, "days": list(range(7))})
        base.update(kw)
        eng._seen.clear()
        eng.settings.update(base)
        eng._prev_positions = {}
        await refresh()

    await refresh()
    check(eng.mt5_connected(), "collegamento MT5")

    # ---------------------------------------------------------- simboli
    check(eng.resolve_symbol("XAUUSD") == "XAUUSD.m", "suffisso broker XAUUSD")
    check(eng.resolve_symbol("US30") == "US30.cash", "suffisso broker US30")
    check(eng.resolve_symbol("CADCHF") is None, "simbolo inesistente")

    # ---------------------------------------------------------- 1. segnale con 2 TP, una posizione per TP
    await reset()
    await send(1, "BUY GOLD 2000 SL 1990 TP 2010 TP 2020")
    pos = sorted(eng.my_positions(), key=lambda p: p["tp"])
    check(len(pos) == 2 and [p["tp"] for p in pos] == [2010, 2020], "split per TP", pos)
    check(all(p["volume"] == 0.01 and p["sl"] == 1990 and p["comment"] == "TG#1" for p in pos), "lotto fisso e SL")

    # stesso messaggio ricevuto due volte -> non riapre
    await send(1, "BUY GOLD 2000 SL 1990 TP 2010 TP 2020")
    check(len(eng.my_positions()) == 2, "nessun doppione")

    # ---------------------------------------------------------- 2. SL a pareggio in risposta: all'entrata del canale
    ea.price["XAUUSD.m"] = 2005.0
    await refresh()
    await send(2, "SL a pareggio", reply=1)
    check(all(abs(p["sl"] - 2000.0) < 1e-6 for p in eng.my_positions()), "pareggio: SL esattamente all'entrata scritta",
          eng.my_positions())
    ea.price["XAUUSD.m"] = 2000.0

    # ---------------------------------------------------------- 2b. pareggio ESATTAMENTE all'entrata scritta dal canale
    def bes():
        return sorted(round(p["sl"], 2) for p in eng.my_positions())

    def logged(txt, n=8):
        return any(txt in t for _l, t in ui.logs[-n:])

    async def at(price):
        ea.price["XAUUSD.m"] = price
        await refresh()

    await reset()
    await at(2003.0)                                    # il programma entra 3 $ sopra l'entrata del segnale
    await send(3001, "BUY GOLD 2000 SL 1990 TP 2020")
    check([round(p["price_open"], 2) for p in eng.my_positions()] == [2003.0], "entrato a 2003 (segnale a 2000)")
    await at(2005.0)
    await send(3002, "SL a pareggio", reply=3001)
    check(bes() == [2000.0], "pareggio del canale: SL a 2000 (l'entrata scritta), non a 2003", bes())
    check(logged("SL all'entrata del canale 2000 (il programma era entrato a 2003)"), "scritto nel registro")

    await reset()
    await at(1997.0)                                    # il programma entra 3 $ SOTTO l'entrata del segnale
    await send(3003, "BUY GOLD 2000 SL 1990 TP 2020")
    await at(2005.0)
    await send(3004, "SL a pareggio", reply=3003)
    check(bes() == [2000.0], "entrato più giù: SL comunque all'entrata scritta 2000, come il canale", bes())
    await reset()
    await at(1997.0)
    await send(3005, "BUY GOLD 2000 SL 1990 TP 2020")
    await at(1999.0)                                    # il prezzo è sotto 2000: lì lo SL chiuderebbe subito
    await send(3006, "SL a pareggio", reply=3005)
    check(bes() == [1997.1] and logged("pareggio all'entrata del programma 1997.1"),
          "prezzo sotto l'entrata del canale: entrata del programma, e il registro dice perché", bes())

    await reset()
    await at(1997.0)                                    # SELL entrato 3 $ sotto
    await send(3007, "SELL GOLD 2000 SL 2010 TP 1980")
    await at(1995.0)
    await send(3008, "Breakeven now", reply=3007)
    check(bes() == [2000.0], "SELL: SL all'entrata scritta 2000", bes())

    await reset()
    await at(2003.0)
    await send(3009, "BUY GOLD 2000 SL 1990 TP 2020")
    await at(2008.0)
    await send(3010, "SL a +20 pips", reply=3009)
    check(bes() == [2002.0], "«SL a +20 pips»: 20 pips sopra l'entrata scritta", bes())

    await reset(be_price="program")
    await at(2003.0)
    await send(3011, "BUY GOLD 2000 SL 1990 TP 2020")
    await at(2005.0)
    await send(3012, "SL a pareggio", reply=3011)
    check(bes() == [2003.1] and not logged("entrata del canale"), "impostazione «al prezzo del programma»", bes())

    await reset()
    eng.settings.update({"channel_overrides": {str(CID): {"be_price": "program"}}})
    await at(2003.0)
    await send(3013, "BUY GOLD 2000 SL 1990 TP 2020")
    await at(2005.0)
    await send(3014, "SL a pareggio", reply=3013)
    check(bes() == [2003.1], "impostazione personalizzata per il canale", bes())
    eng.settings.update({"channel_overrides": {str(CID): {"be_channel_price": "fill"}}})   # voce della 3.56-3.58
    await reset()
    eng.settings.update({"channel_overrides": {str(CID): {"be_channel_price": "fill"}}})
    await at(2003.0)
    await send(3015, "BUY GOLD 2000 SL 1990 TP 2020")
    await at(2005.0)
    await send(3016, "SL a pareggio", reply=3015)
    check(bes() == [2000.0], "vecchia personalizzazione (anche di «Migliora impostazioni»): non conta più", bes())
    eng.settings.update({"channel_overrides": {}})

    await reset()
    await at(2003.0)
    await send(3017, "BUY GOLD 2000 SL 1990 TP 2020")
    await at(1999.5)                                    # già sotto tutte e due: MetaTrader rifiuterebbe lo SL
    n0 = len(ea.received)
    await send(3018, "SL a pareggio", reply=3017)
    check(bes() == [1990.0] and len(ea.received) == n0 and logged("pareggio non messo"),
          "prezzo già sotto tutte e due le entrate: niente modifica, il registro dice perché", bes())

    await reset()
    await at(2003.0)
    await send(3019, "BUY GOLD NOW SL 1990 TP 2020")    # il canale non scrive il prezzo
    await at(2005.0)
    await send(3020, "SL a pareggio", reply=3019)
    check(bes() == [2003.1] and logged("il canale non ha scritto il prezzo di entrata"),
          "senza prezzo scritto: entrata del programma + margine, con il motivo", bes())

    await reset(tp_hit_action="partial_be", tp_hit_partial_percent=50, fixed_lot=0.1)
    await at(2003.0)
    await send(3021, "BUY GOLD 2000 SL 1990 TP 2010")
    await at(2009.0)
    await send(3022, "TP1 HIT ✅", reply=3021)
    p = eng.my_positions()
    check(len(p) == 1 and p[0]["volume"] == 0.05 and abs(p[0]["sl"] - 2000.0) < 1e-6,
          "«TP raggiunto»: parziale + pareggio all'entrata scritta", p)

    await reset(follow_add_entry=True)
    await at(2003.0)
    await send(3023, "BUY GOLD 2000 SL 1990 TP 2020")
    await at(2003.4)
    await send(3024, "Aggiungete un'entrata a 2003")
    check(len(eng.my_positions()) == 2, "entrata in più aperta", eng.my_positions())
    await at(2008.0)
    await send(3025, "SL a pareggio", reply=3023)
    check(bes() == [2000.0, 2003.0], "entrata in più: pareggio alla SUA entrata scritta (2003)", bes())

    await reset(be_on_tp1=True)
    await at(2003.0)
    await send(3026, "BUY GOLD 2000 SL 1990 TP 2010 TP 2020")
    await eng._auto_manage()
    tp1 = min(eng.my_positions(), key=lambda x: x["tp"])["ticket"]
    await at(2010.0)
    await eng._auto_manage()
    ea.positions.pop(tp1)
    await refresh()
    await eng._auto_manage()
    await refresh()
    check(bes() == [2000.0] and logged("SL all'entrata del canale 2000"),
          "pareggio AUTOMATICO dopo il TP1: all'entrata scritta dal canale (era il problema)", bes())

    await reset()
    await at(2003.0)
    await send(3027, "BUY GOLD 2000 SL 1990 TP 2020")
    await at(2005.0)
    await eng.button("breakeven")
    await refresh()
    check(bes() == [2003.1], "bottone «pareggio»: all'entrata del programma", bes())
    await send(3028, "SL a pareggio", reply=3027)
    check(bes() == [2000.0], "poi il canale scrive «pareggio»: lo SL passa all'entrata del canale", bes())

    await reset(be_after_points=300, be_on_tp1=False)
    await at(2003.0)
    await send(3029, "BUY GOLD 2000 SL 1990 TP 2050")
    await at(2006.5)
    await eng._auto_manage()
    await refresh()
    check(bes() == [2000.0], "pareggio automatico dopo X punti: all'entrata del canale", bes())
    n0 = len(ea.received)
    eng._last_modify.clear()
    await eng._auto_manage()
    await refresh()
    check(bes() == [2000.0] and len(ea.received) == n0, "e non lo rimette all'entrata del programma al giro dopo")

    # ---------------------------------------------------------- 2b-bis. con lo spread: SL esattamente al prezzo scritto
    # (il BUY si compra all'ask, cioè il prezzo scritto + lo spread: il pareggio NON aggiunge lo spread, va a 2000)
    async def spread_reset(**kw):
        await reset(**kw)
        ea.spread["XAUUSD.m"] = 0.30
        await at(2000.0)                                # bid 2000,00 · ask 2000,30
    await spread_reset()
    await send(3101, "BUY GOLD 2000 SL 1990 TP 2020")
    check([round(p["price_open"], 2) for p in eng.my_positions()] == [2000.3], "con lo spread il BUY entra a 2000,30")
    await at(2004.0)
    await send(3102, "SL a pareggio", reply=3101)
    check(bes() == [2000.0] and logged("SL all'entrata del canale 2000 "),
          "spread: «SL a pareggio» esattamente a 2000, non 2000,30", bes())
    await spread_reset()
    await send(3103, "SELL GOLD 2000 SL 2010 TP 1980")
    await at(1994.0)
    await send(3104, "SL a pareggio", reply=3103)
    check(bes() == [2000.0], "spread: SELL a pareggio esattamente a 2000, non spostato dello spread", bes())
    await spread_reset(tp_hit_action="partial_be", tp_hit_partial_percent=50, fixed_lot=0.1)
    await send(3105, "BUY GOLD 2000 SL 1990 TP 2010")
    await at(2009.0)
    await send(3106, "TP1 HIT ✅", reply=3105)
    check(bes() == [2000.0], "spread: «TP raggiunto» → pareggio esattamente a 2000", bes())
    await spread_reset(be_on_tp1=True)
    await send(3107, "BUY GOLD 2000 SL 1990 TP 2010 TP 2020")
    await eng._auto_manage()
    tp1 = min(eng.my_positions(), key=lambda x: x["tp"])["ticket"]
    await at(2010.0)
    await eng._auto_manage()
    ea.positions.pop(tp1)
    await refresh()
    await eng._auto_manage()
    await refresh()
    check(bes() == [2000.0], "spread: pareggio AUTOMATICO dopo il TP1 esattamente a 2000 (un solo TP rimasto)", bes())
    await spread_reset(be_after_points=300, be_on_tp1=False)
    await send(3109, "BUY GOLD 2000 SL 1990 TP 2050")
    await at(2003.5)
    await eng._auto_manage()
    await refresh()
    check(bes() == [2000.0], "spread: pareggio dopo X punti esattamente a 2000", bes())
    ea.spread.clear()

    # ---------------------------------------------------------- 2c. segnali in ritardo e TP già superati
    ea.quotes = True
    await reset(zone_wait_seconds=0)
    await at(2012.0)                                    # il prezzo ha già superato il primo TP (2010)
    await send(3030, "BUY GOLD 2000 SL 1990 TP 2010 TP 2020")
    check(not eng.my_positions() and logged("già oltre il primo TP 2010: segnale in ritardo"),
          "segnale in ritardo (prezzo oltre il primo TP): non entra", ui.logs[-3:])
    await reset(zone_wait_seconds=0, skip_past_tp1=False)
    await at(2012.0)
    await send(3031, "BUY GOLD 2000 SL 1990 TP 2010 TP 2020")
    check([p["tp"] for p in eng.my_positions()] == [2020] and logged("TP 2010 già superato"),
          "con l'opzione spenta: la posizione del TP già superato non si manda (MetaTrader la rifiuterebbe)",
          eng.my_positions())
    await reset(zone_wait_seconds=0, skip_past_tp1=False)
    await at(2025.0)
    await send(3032, "BUY GOLD 2000 SL 1990 TP 2010 TP 2020")
    check(not eng.my_positions() and logged("prezzo già oltre i TP"), "tutti i TP già superati: niente")
    await reset(zone_wait_seconds=0)
    await at(2004.0)
    await send(3033, "BUY GOLD 2000 SL 1990 TP 2010 TP 2020")
    check(len(eng.my_positions()) == 2, "prezzo prima del primo TP: entra normalmente")
    ea.quotes = False

    # ---------------------------------------------------------- 2d. segnale con la pubblicità in fondo
    await reset()
    await at(2000.0)
    await send(3034, "XAUUSD BUY \n\nENTRY 2000 - 1997\nSL 1985\nTP 2005\nTP 2010\n    \n"
                     "⭐️ Deposit $300 get FREE VIP:\n👉 https://puvip.co/VvQz2e")
    check(len(eng.my_positions()) == 2, "segnale con una riga pubblicitaria in fondo: copiato", ui.logs[-3:])
    await send(3035, "⭐️ Deposit $300 get FREE VIP and get BUY GOLD signals daily:\n👉 https://puvip.co/VvQz2e")
    check(len(eng.my_positions()) == 2, "pubblicità da sola: niente")
    ea.price["XAUUSD.m"] = 2000.0

    # ---------------------------------------------------------- 3. chiusura parziale
    await reset(fixed_lot=0.10)
    await send(10, "SELL EURUSD 1.0800 SL 1.0850 TP 1.0700")
    await send(11, "chiudete metà", reply=10)
    check(eng.my_positions()[0]["volume"] == 0.05, "chiusura 50%", eng.my_positions())
    await send(12, "close 40%", reply=10)
    check(eng.my_positions()[0]["volume"] == 0.03, "chiusura 40%", eng.my_positions())
    await send(13, "Close all now", reply=10)
    check(not eng.my_positions(), "chiusura totale")

    # ---------------------------------------------------------- 4. ripartizione lotto 50,30,20
    await reset(fixed_lot=0.10, lot_split="50,30,20", max_lot_per_trade=1)
    await send(20, "XAUUSD BUY 2000\nSL 1990\nTP1 2005\nTP2 2010\nTP3 2020")
    vols = sorted(p["volume"] for p in eng.my_positions())
    check(vols == [0.02, 0.03, 0.05], "ripartizione 50/30/20", vols)

    # ---------------------------------------------------------- 5. solo primo / ultimo / TP n°2
    for i, (mode, exp) in enumerate((("first", 2005), ("last", 2020), ("index", 2010))):
        await reset(multi_tp_mode=mode, tp_index=2)
        await send(30 + i, "XAUUSD BUY 2000\nSL 1990\nTP1 2005\nTP2 2010\nTP3 2020")
        p = eng.my_positions()
        check(len(p) == 1 and p[0]["tp"] == exp, f"multi TP = {mode}", (p, ui.logs[-4:]))

    # ---------------------------------------------------------- 5b. solo i primi N TP del segnale
    five = "XAUUSD BUY 2000\nSL 1990\nTP1 2005\nTP2 2010\nTP3 2015\nTP4 2020\nTP5 2030"
    await reset(max_tps=3, max_open_trades=10, max_trades_per_symbol=10)
    await send(3201, five)
    check(sorted(p["tp"] for p in eng.my_positions()) == [2005, 2010, 2015], "solo i primi 3 TP: TP1, TP2, TP3",
          eng.my_positions())
    await reset(max_tps=0, max_open_trades=10, max_trades_per_symbol=10)
    await send(3202, five)
    check(len(eng.my_positions()) == 5, "«tutti» (0): tutti e 5 i TP, come prima", eng.my_positions())
    for i, (mode, exp) in enumerate((("last", 2015), ("first", 2005), ("index", 2015))):
        await reset(max_tps=3, multi_tp_mode=mode, tp_index=5)
        await send(3203 + i, five)
        p = eng.my_positions()
        check(len(p) == 1 and p[0]["tp"] == exp, f"primi 3 TP + {mode}: TP {exp}", p)
    # «TP da copiare» dal menu: solo il TP2, oppure TP1 e TP3
    for i, (pick, exp) in enumerate((([2], [2010]), ([1, 3], [2005, 2015]), ([2, 3, 4], [2010, 2015, 2020]),
                                     ([1, 2, 3, 4, 5], [2005, 2010, 2015, 2020, 2030]))):
        await reset(tp_pick=pick, max_open_trades=10, max_trades_per_symbol=10)
        await send(3211 + i, five)
        check(sorted(p["tp"] for p in eng.my_positions()) == exp, f"TP da copiare {pick}", eng.my_positions())
    await reset(tp_pick=[2], max_open_trades=10, max_trades_per_symbol=10)
    await send(3216, "XAUUSD BUY 2000\nSL 1990\nTP 2010")
    check([p["tp"] for p in eng.my_positions()] == [2010], "solo il TP2 ma il segnale ha un TP: usa quello")
    await reset(max_tps=3, max_open_trades=10, max_trades_per_symbol=10)
    await send(3206, "XAUUSD BUY 2000\nSL 1990\nTP 2010")
    check([p["tp"] for p in eng.my_positions()] == [2010], "segnale con un solo TP: come sempre")

    # ---------------------------------------------------------- 5c. «TP 2005» del canale: MAI tutte le posizioni al TP1
    def tps_now():
        return sorted(p["tp"] for p in eng.my_positions())
    await reset(max_open_trades=10, max_trades_per_symbol=10)
    await send(3301, "XAUUSD BUY 2000\nSL 1990\nTP1 2005\nTP2 2010\nTP3 2015")
    check(tps_now() == [2005, 2010, 2015], "una posizione per ogni TP", tps_now())
    await send(3302, "TP 2005")
    check(tps_now() == [2005, 2010, 2015], "«TP 2005» (il TP1 ripetuto): ogni posizione tiene il suo TP", tps_now())
    await send(3303, "Tp 2005 🎯", reply=3301)
    check(tps_now() == [2005, 2010, 2015], "«Tp 2005 🎯» in risposta al segnale: niente TP tutti uguali", tps_now())
    await send(3304, "SL 1992 TP 2005")
    check(tps_now() == [2005, 2010, 2015] and all(p["sl"] == 1992 for p in eng.my_positions()),
          "livelli rimandati dal canale: SL nuovo, TP diversi come prima", eng.my_positions())
    await send(3305, "nuovo TP 2025")
    check(tps_now() == [2005, 2010, 2025], "TP nuovo senza numero: cambia solo l'ultimo TP", tps_now())
    await send(3306, "TP2 a 2012")
    check(tps_now() == [2005, 2012, 2025], "«TP2 a 2012»: solo la posizione del TP2", tps_now())
    tp1 = min(eng.my_positions(), key=lambda p: p["tp"])["ticket"]
    ea.positions.pop(tp1)                                # il TP1 è stato preso
    await refresh()
    await send(3307, "TP2 a 2013")
    check(tps_now() == [2013, 2025], "dopo il TP1 chiuso «TP2 a …» trova ancora la posizione giusta", tps_now())
    await send(3308, "TP1 a 2006")
    check(tps_now() == [2013, 2025], "TP1 già chiuso: «TP1 a …» non tocca gli altri", tps_now())
    await reset(multi_tp_mode="first")
    await send(3309, "XAUUSD BUY 2000\nSL 1990\nTP1 2005\nTP2 2010")
    await send(3310, "nuovo TP 2008")
    check(tps_now() == [2008], "una sola posizione: il nuovo TP del canale si applica come sempre", tps_now())

    # ---------------------------------------------------------- 6. segnale senza SL
    await reset(no_sl_mode="ignore")
    await send(40, "BUY GOLD 2000 TP 2010")
    check(not eng.my_positions(), "senza SL: ignora")
    await reset(no_sl_mode="default", default_sl_points=500)
    await send(41, "BUY GOLD 2000 TP 2010")
    p = eng.my_positions()
    check(len(p) == 1 and abs(p[0]["sl"] - 1995.0) < 1e-6, "senza SL: SL predefinito 500 punti", p)

    # ---------------------------------------------------------- 7. senza TP -> predefinito
    await reset(no_tp_mode="default", default_tp_points=300)
    await send(42, "SELL GOLD 2000 SL 2010")
    p = eng.my_positions()
    check(len(p) == 1 and abs(p[0]["tp"] - 1997.0) < 1e-6, "senza TP: TP predefinito", p)

    # ---------------------------------------------------------- 8. aggiusta SL/TP
    await reset(sl_adjust_points=100, tp_adjust_points=50)
    await send(43, "BUY GOLD 2000 SL 1990 TP 2010")
    p = eng.my_positions()[0]
    check(abs(p["sl"] - 1989.0) < 1e-6 and abs(p["tp"] - 2009.5) < 1e-6, "aggiustamento SL/TP", p)

    # ---------------------------------------------------------- 9. inverti segnali
    await reset(reverse=True, default_sl_points=1000, default_tp_points=1000)
    await send(44, "BUY GOLD 2000 SL 1990 TP 2010")
    p = eng.my_positions()[0]
    check(p["side"] == "sell" and abs(p["sl"] - 2010) < 1e-6 and abs(p["tp"] - 1990) < 1e-6, "segnale invertito", p)

    # ---------------------------------------------------------- 10. filtri
    await reset(direction_filter="sell")
    await send(50, "BUY GOLD 2000 SL 1990 TP 2010")
    check(not eng.my_positions(), "solo SELL")
    await reset(blocked_symbols="XAUUSD")
    await send(51, "BUY GOLD 2000 SL 1990 TP 2010")
    check(not eng.my_positions(), "simbolo bloccato (alias GOLD)")
    await reset(allowed_symbols="EURUSD, GBPUSD")
    await send(52, "BUY GOLD 2000 SL 1990 TP 2010")
    await send(53, "BUY GBPUSD 1.27 SL 1.26 TP 1.28")
    check([p["symbol"] for p in eng.my_positions()] == ["GBPUSD.m"], "simboli ammessi")
    await reset(paused=True)
    await send(54, "BUY GOLD 2000 SL 1990 TP 2010")
    check(not eng.my_positions(), "pausa")
    import datetime as dt
    await reset(days=[d for d in range(7) if d != dt.datetime.now().weekday()])
    await send(55, "BUY GOLD 2000 SL 1990 TP 2010")
    check(not eng.my_positions(), "giorno non attivo")
    now = dt.datetime.now()
    await reset(hours_enabled=True, hours_start=(now + dt.timedelta(hours=1)).strftime("%H:%M"),
          hours_end=(now + dt.timedelta(hours=2)).strftime("%H:%M"))
    await send(56, "BUY GOLD 2000 SL 1990 TP 2010")
    check(not eng.my_positions(), "fuori orario")
    await reset(hours_enabled=True, hours_start=(now - dt.timedelta(minutes=5)).strftime("%H:%M"),
          hours_end=(now + dt.timedelta(minutes=5)).strftime("%H:%M"))
    await send(57, "BUY GOLD 2000 SL 1990 TP 2010")
    check(len(eng.my_positions()) == 1, "dentro l'orario")

    # ---------------------------------------------------------- 11. limiti
    await reset(max_open_trades=3)
    await send(60, "XAUUSD BUY 2000\nSL 1990\nTP1 2005\nTP2 2010\nTP3 2020\nTP4 2030")
    check(len(eng.my_positions()) == 3, "max posizioni aperte (taglia i TP in eccesso)")
    await reset(max_trades_per_symbol=1)
    await send(61, "BUY GOLD 2000 SL 1990 TP 2010 TP 2020")
    await send(62, "BUY EURUSD 1.08 SL 1.07 TP 1.09")
    check(len(eng.my_positions()) == 2, "max per simbolo")
    await reset(fixed_lot=0.5, max_lot_per_trade=0.2)
    await send(63, "BUY GOLD 2000 SL 1990 TP 2010")
    check(eng.my_positions()[0]["volume"] == 0.2, "lotto massimo per posizione")
    await reset(fixed_lot=0.2, max_lot_per_trade=1, max_total_lots=0.3)
    await send(64, "BUY GOLD 2000 SL 1990 TP 2010")
    await send(65, "BUY EURUSD 1.08 SL 1.07 TP 1.09")
    await send(66, "BUY GBPUSD 1.27 SL 1.26 TP 1.28")
    check(sum(p["volume"] for p in eng.my_positions()) <= 0.3 + 1e-9, "lotti totali massimi",
          [p["volume"] for p in eng.my_positions()])

    # ---------------------------------------------------------- 12. rischio
    n0 = len(ea.received)
    await reset(lot_mode="risk_percent", risk_percent=2)
    await send(70, "BUY GOLD 2000 SL 1990 TP 2010 TP 2020")
    o = ea.opens(n0)
    check(len(o) == 2 and all(float(c["risk_money"]) == 100 and float(c["volume"]) == 0 for c in o), "rischio % diviso per TP", o)
    n0 = len(ea.received)
    await reset(lot_mode="risk_money", risk_money=30, lot_split="70,30")
    await send(71, "BUY GOLD 2000 SL 1990 TP 2010 TP 2020")
    check(sorted(float(c["risk_money"]) for c in ea.opens(n0)) == [9.0, 21.0], "importo fisso con ripartizione")

    # ---------------------------------------------------------- 13. perdita / obiettivo giornaliero
    await reset(daily_loss_limit=100)
    ea.equity = 9850
    await refresh()
    eng.day = {"date": "x", "start_equity": 10000}
    await send(72, "BUY GOLD 2000 SL 1990 TP 2010")
    check(not eng.my_positions(), "perdita giornaliera")
    await reset(daily_profit_target=100)
    ea.equity = 10150
    await refresh()
    eng.day = {"date": "x", "start_equity": 10000}
    await send(73, "BUY GOLD 2000 SL 1990 TP 2010")
    check(not eng.my_positions(), "obiettivo giornaliero")
    ea.equity = 10000
    (config.DATA_DIR / "day.json").unlink(missing_ok=True)
    await refresh()

    # ---------------------------------------------------------- 14. conto reale
    await reset()
    ea.trade_mode = 2
    await refresh()
    await send(74, "BUY GOLD 2000 SL 1990 TP 2010")
    check(not eng.my_positions(), "conto reale bloccato")
    await reset(allow_real=True)
    await send(75, "BUY GOLD 2000 SL 1990 TP 2010")
    check(len(eng.my_positions()) == 1, "conto reale permesso")
    ea.trade_mode = 0

    # ---------------------------------------------------------- 15. ordini pendenti, scadenza, cancellazione
    n0 = len(ea.received)
    await reset(pending_expiry_min=60)
    await send(80, "EURUSD SELL LIMIT 1.0900 SL 1.0950 TP 1.0800")
    check(len(eng.my_orders()) == 1 and ea.opens(n0)[0]["expiry_min"] == "60", "ordine limit con scadenza")
    await send(81, "Ordine cancellato", reply=80)
    check(not eng.my_orders(), "cancellazione pendente")
    await reset(order_type_mode="market")
    await send(82, "EURUSD SELL LIMIT 1.0900 SL 1.0950 TP 1.0800")
    check(len(eng.my_positions()) == 1 and not eng.my_orders(), "forza ordini a mercato")
    await reset(order_type_mode="limit")
    await send(83, "BUY GOLD 1995 SL 1990 TP 2010")
    check(len(eng.my_orders()) == 1, "forza ordini pendenti all'entrata")

    # ---------------------------------------------------------- 16. distanza massima dall'entrata
    await reset(max_entry_distance_points=100)
    await send(84, "BUY GOLD 1990 SL 1980 TP 2010")   # prezzo 2000, entrata 1990 = 1000 punti
    check(not eng.my_positions(), "prezzo troppo lontano")
    await send(85, "BUY GOLD 1999.5 SL 1980 TP 2010")
    check(len(eng.my_positions()) == 1, "prezzo vicino all'entrata")

    # ---------------------------------------------------------- 17. aggiornamenti senza risposta
    await reset()
    await send(90, "BUY GOLD 2000 SL 1990 TP 2010")
    await send(91, "BUY EURUSD 1.08 SL 1.07 TP 1.09")
    ea.price.update({"XAUUSD.m": 2005.0, "EURUSD.m": 1.085})
    await refresh()
    await send(92, "SL a pareggio")
    p = {x["symbol"]: x for x in eng.my_positions()}
    check(p["EURUSD.m"]["sl"] == 1.08 and p["XAUUSD.m"]["sl"] == 1990, "senza risposta = ultimo segnale", p)
    ea.price.update({"XAUUSD.m": 2000.0, "EURUSD.m": 1.08})
    await reset(updates_target="all_channel")
    await send(93, "BUY GOLD 2000 SL 1990 TP 2010")
    await send(94, "BUY EURUSD 1.08 SL 1.07 TP 1.09")
    ea.price.update({"XAUUSD.m": 2005.0, "EURUSD.m": 1.085})
    await refresh()
    await send(95, "SL a pareggio")
    check(all(x["sl"] in (2000.0, 1.08) for x in eng.my_positions()), "senza risposta = tutto il canale", eng.my_positions())
    ea.price.update({"XAUUSD.m": 2000.0, "EURUSD.m": 1.08})
    await refresh()
    await send(96, "BUY GOLD 2000 SL 1990 TP 2010", cid=-200)
    await send(97, "Close all now")
    check([x["symbol"] for x in eng.my_positions()] == ["XAUUSD.m"], "non tocca gli altri canali", eng.my_positions())

    # ---------------------------------------------------------- 18. nuovo SL / disattivazioni
    await reset()
    await send(100, "BUY GOLD 2000 SL 1990 TP 2010")
    await send(101, "Nuovo SL a 1995", reply=100)
    check(eng.my_positions()[0]["sl"] == 1995, "nuovo SL dal canale")
    eng.settings.update({"follow_close": False})
    await send(102, "Close all now", reply=100)
    check(len(eng.my_positions()) == 1, "'chiudete' disattivato")

    # ---------------------------------------------------------- 18b. nuovo SL / nuovo TP (con i controlli)
    await reset()
    await send(960, "BUY GOLD 2000 SL 1990 TP 2010 TP 2020")
    await send(961, "SL : 1994")
    check(all(p["sl"] == 1994 for p in eng.my_positions()), "«SL : 1994» da solo: nuovo SL", eng.my_positions())
    await send(962, "Move SL to 2005")
    check(all(p["sl"] == 1994 for p in eng.my_positions()) and any("dalla parte sbagliata" in t for _l, t in ui.logs[-6:]),
          "SL sopra il prezzo su un BUY: ignorato (chiuderebbe subito)", eng.my_positions())
    await send(963, "SL a 199")
    check(all(p["sl"] == 1994 for p in eng.my_positions()) and any("errore di battitura" in t for _l, t in ui.logs[-6:]),
          "SL lontanissimo (errore di battitura): ignorato")
    await send(964, "TP2 a 2030")
    pos = sorted(eng.my_positions(), key=lambda x: x["ticket"])
    check([x["tp"] for x in pos] == [2010, 2030], "«TP2 a 2030»: solo la seconda posizione", pos)
    await send(965, "Sposta il TP a 2025")
    pos = sorted(eng.my_positions(), key=lambda x: x["ticket"])
    check([x["tp"] for x in pos] == [2010, 2025],
          "«sposta il TP a 2025» senza numero: solo l'ultimo TP, il primo tiene il suo", pos)
    await send(966, "Move TP to 1995")
    check(sorted(x["tp"] for x in eng.my_positions()) == [2010, 2025], "TP sotto il prezzo su un BUY: ignorato")
    eng.settings.update({"follow_move_tp": False})
    await send(967, "Sposta il TP a 2040")
    check(sorted(x["tp"] for x in eng.my_positions()) == [2010, 2025], "«nuovo TP» disattivato")
    await send(968, "Ho spostato lo SL a 1996 e ho chiuso in profitto 🔥")
    check(all(p["sl"] == 1994 for p in eng.my_positions()) and any("non è un'istruzione" in t for _l, t in ui.logs[-6:]),
          "racconto di qualcuno: nessuna modifica")

    # ---------------------------------------------------------- 18c. entrata in più
    await reset(fixed_lot=0.02)
    await send(970, "BUY GOLD 2000 SL 1990 TP 2010")
    key = eng.db.key_for(eng.my_positions()[0]["ticket"], eng.my_positions()[0]["comment"])
    n0 = len(ea.received)
    await send(971, "Aggiungete un'entrata a 1998")
    check(not ea.opens(n0), "«aggiungi un'entrata»: di base spento")
    eng.settings.update({"follow_add_entry": True})
    await send(972, "Aggiungete un'entrata a 1998")
    o = ea.opens(n0)
    check(len(o) == 1 and o[0]["side"] == "BUY" and o[0]["otype"] == "LIMIT" and float(o[0]["price"]) == 1998
          and float(o[0]["sl"]) == 1990 and float(o[0]["tp"]) == 2010 and o[0]["comment"] == f"TG#{key}",
          "entrata in più: ordine al prezzo indicato, stesso SL e TP, stesso segnale", o)
    n1 = len(ea.received)
    await send(973, "Aggiungete un'entrata a 1997")
    check(not ea.opens(n1) and any("già al massimo" in t for _l, t in ui.logs[-6:]), "al massimo 1 entrata in più (di base)")
    eng.settings.update({"add_entry_max": 5})
    await send(974, "Add sell at 2001")
    check(not ea.opens(n1) and any("SELL ma il segnale è BUY" in t for _l, t in ui.logs[-6:]), "direzione opposta: mai")
    await send(975, "Add entry at 1985")
    check(not ea.opens(n1) and any("oltre lo Stop Loss" in t for _l, t in ui.logs[-6:]), "entrata oltre lo SL: mai")
    await send(976, "Add entry at 200")
    check(not ea.opens(n1), "prezzo assurdo (errore di battitura): mai")
    await send(977, "ho aggiunto una nuova entrata a 1999 e ho fatto 50€!")
    check(not ea.opens(n1), "«ho aggiunto una nuova entrata… e ho fatto…»: racconto, nessun ordine")
    await send(978, "Add entry at 2000")
    o = ea.opens(n1)
    check(len(o) == 1 and o[0]["otype"] == "MARKET", "entrata al prezzo attuale: subito", o)
    check(len(eng.my_positions()) == 2 and len(eng.my_orders()) == 1, "segnale con 2 posizioni e 1 ordine in più")
    # segnale di partenza chiuso (TP/SL dal broker): l'ordine dell'entrata in più si cancella da solo
    pend = [o["ticket"] for o in eng.my_orders()]
    await eng._auto_manage()
    await refresh()
    check([o["ticket"] for o in eng.my_orders()] == pend, "segnale ancora aperto: l'ordine dell'entrata in più resta")
    await send(979, "Close all", reply=970)
    check(not eng.my_positions() and not eng.my_orders(), "«chiudete» vale anche per le entrate in più")
    await reset(follow_add_entry=True)
    await send(985, "BUY GOLD 2000 SL 1990 TP 2010")
    await send(986, "Aggiungete un'entrata a 1997")
    check(len(eng.my_orders()) == 1, "entrata in più in attesa del prezzo")
    ea.positions.clear()                 # il segnale prende il TP (chiuso dal broker)
    await refresh()
    await eng._auto_manage()
    await refresh()
    check(not eng.my_orders() and any("cancello l'ordine dell'entrata in più" in t for _l, t in ui.logs[-4:]),
          "segnale chiuso: l'ordine dell'entrata in più viene cancellato subito", eng.my_orders())
    await reset(follow_add_entry=True)
    await send(987, "BUY GOLD 2000 SL 1990 LIMIT 1995 TP 2010")
    await send(988, "Aggiungete un'entrata a 1994")
    await eng._auto_manage()
    await refresh()
    check(len(eng.my_orders()) == 2, "segnale ancora in attesa (ordine pendente): l'entrata in più resta", eng.my_orders())
    await reset()
    await send(980, "Aggiungete un'entrata a 1998")
    check(any("nessuna operazione aperta" in t for _l, t in ui.logs[-4:]), "entrata in più senza segnale aperto: niente")

    # ---------------------------------------------------------- 18d. TP in pips e SL sbagliato
    await reset(multi_tp_mode="split")
    await send(990, "Gold Sell Now @ 2000 - 2005\n\nSl: 2010\n\nTP: 100/200PIPS")
    pos = sorted(eng.my_positions(), key=lambda x: -x["tp"])
    check([round(x["tp"], 2) for x in pos] == [1990.0, 1980.0], "«TP: 100/200PIPS»: TP a 10 e 20 dollari dal prezzo", pos)
    await reset()
    await send(991, "Gold Sell Now @ 2000 - 2005\n\nSl: 2210")
    check(not eng.my_positions(), "SL con errore di battitura (210 $): non copiato")
    # ---------------------------------------------------------- 19. TP raggiunto -> azioni
    await reset(tp_hit_action="partial_be", tp_hit_partial_percent=50, fixed_lot=0.1)
    await send(110, "BUY GOLD 2000 SL 1990 TP 2010")
    ea.price["XAUUSD.m"] = 2009.0
    await refresh()
    await send(111, "TP1 HIT ✅", reply=110)
    p = eng.my_positions()[0]
    check(p["volume"] == 0.05 and abs(p["sl"] - 2000.0) < 1e-6, "TP raggiunto: parziale + pareggio", p)
    ea.price["XAUUSD.m"] = 2000.0

    # ---------------------------------------------------------- 20. messaggio modificato
    await reset()
    await send(120, "BUY GOLD 2000 SL 1990 TP 2010 TP 2020")
    await send(120, "BUY GOLD 2000 SL 1985 TP 2012 TP 2025", edited=True)
    p = sorted(eng.my_positions(), key=lambda x: x["tp"])
    check([x["sl"] for x in p] == [1985, 1985] and [x["tp"] for x in p] == [2012, 2025], "modifica da messaggio editato", p)

    # ---------------------------------------------------------- 21. gestione automatica
    await reset(be_on_tp1=True)
    await send(130, "BUY GOLD 2000 SL 1990 TP 2010 TP 2020")
    await eng._auto_manage()
    tp1 = min(eng.my_positions(), key=lambda x: x["tp"])["ticket"]
    ea.price["XAUUSD.m"] = 2010.0
    await refresh()
    await eng._auto_manage()
    ea.positions.pop(tp1)               # chiusa dal broker al TP1
    await refresh()
    await eng._auto_manage()
    await refresh()
    p = eng.my_positions()
    check(len(p) == 1 and abs(p[0]["sl"] - 2000.0) < 1e-6, "TP1 preso → pareggio automatico", p)
    ea.price["XAUUSD.m"] = 2000.0

    await reset(be_after_points=500, be_on_tp1=False)
    await send(131, "BUY GOLD 2000 SL 1990 TP 2050")
    ea.price["XAUUSD.m"] = 2006.0
    await refresh()
    await eng._auto_manage()
    await refresh()
    check(abs(eng.my_positions()[0]["sl"] - 2000.0) < 1e-6, "pareggio dopo X punti")

    await reset(trailing_points=300, trailing_step_points=10, be_on_tp1=False)
    ea.price["XAUUSD.m"] = 2000.0
    await send(132, "BUY GOLD 2000 SL 1990 TP 2050")
    ea.price["XAUUSD.m"] = 2008.0
    await refresh()
    eng._last_modify.clear()
    await eng._auto_manage()
    await refresh()
    check(abs(eng.my_positions()[0]["sl"] - 2005.0) < 1e-6, "trailing stop", eng.my_positions())
    ea.price["XAUUSD.m"] = 2000.0

    # ---------------------------------------------------------- 22. pulsanti
    await reset(fixed_lot=0.1)
    await send(140, "BUY GOLD 2000 SL 1990 TP 2010")
    await send(141, "BUY EURUSD 1.08 SL 1.07 TP 1.09")
    t_eur = [x["ticket"] for x in eng.my_positions() if x["symbol"] == "EURUSD.m"]
    await eng.button("close", t_eur, 50)
    await refresh()
    check({x["symbol"]: x["volume"] for x in eng.my_positions()}["EURUSD.m"] == 0.05, "pulsante chiudi 50% selezionate")
    await eng.button("breakeven", None)
    await refresh()
    check(all(x["sl"] > 1.07 and x["sl"] != 1990 for x in eng.my_positions()), "pulsante pareggio su tutte")
    await eng.button("close", None, 100)
    await refresh()
    check(not eng.my_positions(), "pulsante chiudi tutto")

    # ---------------------------------------------------------- 23. modalità prova
    n0 = len(ea.received)
    await reset(dry_run=True)
    await send(150, "BUY GOLD 2000 SL 1990 TP 2010")
    check(not [c for c in ea.received[n0:] if c["action"] in ("OPEN", "MODIFY", "CLOSE", "CANCEL")],
          "modalità prova: nessun ordine inviato")
    check(any("[PROVA" in t for _, t in ui.logs[-3:]), "modalità prova: mostra cosa farebbe")

    # ---------------------------------------------------------- 24. parole chiave personalizzate + prova messaggio
    s = eng.settings.get()
    s["kw_buy"] += ", ACQUISTARE ORA"
    s["kw_ignore"] = "PROMO"
    s["symbol_aliases"] += "\nLINGOTTO=XAUUSD"
    out = eng.test_message("acquistare ora lingotto 2000 stop loss 1990 obiettivo 2010", dict(s, kw_tp=s["kw_tp"] + ", OBIETTIVO"))
    check("SEGNALE BUY" in out and "XAUUSD" in out and "TP 2010" in out and "Verrebbe inviato" in out, "parole personalizzate", out)
    out = eng.test_message("PROMO: BUY GOLD 2000 SL 1990 TP 2010", s)
    check(out.startswith("Ignorato"), "parole da ignorare", out)

    # ---------------------------------------------------------- 25. messaggi sconosciuti / simbolo mancante
    await reset()
    await send(160, "Buongiorno! Oggi mercati volatili")
    await send(161, "BUY 2000 SL 1990 TP 2010")
    check(not eng.my_positions(), "simbolo mancante → ignorato")
    await reset(default_symbol="XAUUSD")
    await send(162, "BUY 2000 SL 1990 TP 2010")
    check(len(eng.my_positions()) == 1, "simbolo predefinito")

    # ---------------------------------------------------------- 26. segnali in ritardo, messaggi modificati, scadenze
    await reset()
    await send(170, "BUY GOLD 2000 SL 1990 TP 2010", ago=20 * 60)
    check(not eng.my_positions() and any("ritardo" in t for _, t in ui.logs[-3:]),
          "segnale arrivato 20 minuti dopo: non aperto", ui.logs[-2:])
    await send(171, "BUY GOLD 2000 SL 1990 TP 2010", ago=60)
    check(len(eng.my_positions()) == 1, "segnale di 1 minuto fa: aperto")
    await reset(fixed_lot=0.1)
    await send(172, "BUY GOLD 2000 SL 1990 TP 2010", ago=5)
    await send(173, "Close 50% now", reply=172, ago=2)
    check(eng.my_positions()[0]["volume"] == 0.05, "chiusura metà", eng.my_positions())
    await send(173, "Close 50% now guys", reply=172, edited=True, ago=60)
    check(eng.my_positions()[0]["volume"] == 0.05 and any("già stata eseguita" in t for _, t in ui.logs[-3:]),
          "messaggio modificato: la chiusura parziale non si ripete", eng.my_positions())
    await send(174, "Move SL to 1995", reply=172, ago=2)
    check(eng.my_positions()[0]["sl"] == 1995, "nuovo SL")
    ea.price["XAUUSD.m"] = 2004.0
    await refresh()
    await send(174, "SL to BE now", reply=172, edited=True, ago=30)
    check(abs(eng.my_positions()[0]["sl"] - 2000.0) < 1e-6, "modificato in un'istruzione diversa: eseguita",
          eng.my_positions())
    ea.price["XAUUSD.m"] = 2000.0
    await refresh()
    await send(175, "Close all", edited=True, ago=3 * 3600)
    check(len(eng.my_positions()) == 1 and any("modificato dal canale" in t for _, t in ui.logs[-3:]),
          "messaggio di 3 ore fa modificato: non chiude", ui.logs[-2:])
    # «chiudete» arrivato in ritardo: non tocca il segnale aperto dopo
    await reset()
    await send(176, "BUY GOLD 2000 SL 1990 TP 2010", ago=10)
    await send(177, "Close all", ago=40 * 60)
    check(len(eng.my_positions()) == 1 and any("nessuna operazione" in t for _, t in ui.logs[-3:]),
          "istruzione di 40 minuti fa: non chiude il segnale più nuovo", ui.logs[-2:])
    await send(178, "Close all", ago=5)
    check(not eng.my_positions(), "istruzione appena arrivata: chiude")
    # ordine pendente: scaduto → cancellato anche se MetaTrader gli ha tolto la scadenza
    await reset(order_type_mode="as_signal", pending_expiry_min=30)
    await send(179, "BUY LIMIT GOLD 1995 SL 1985 TP 2010", ago=5)
    o = eng.my_orders()
    check(len(o) == 1, "ordine pendente", o)
    k = eng.db.key_for(o[0]["ticket"], o[0]["comment"])
    exp = eng.db.get(k)["expiry"][str(o[0]["ticket"])]
    check(abs(exp - (time.time() + 1800)) < 60, "scadenza ricordata", exp)
    await eng._auto_manage()
    await refresh()
    check(len(eng.my_orders()) == 1, "prima della scadenza resta")
    eng.db.get(k)["expiry"][str(o[0]["ticket"])] = time.time() - 60
    await eng._auto_manage()
    await refresh()
    check(not eng.my_orders(), "dopo la scadenza: cancellato")

    # stato serializzabile per l'interfaccia
    json.dumps(eng.status_snapshot(), default=str)

    print(f"TUTTI I {len(PASSED)} TEST SUPERATI")


if __name__ == "__main__":
    asyncio.run(main())
