"""Errori trovati controllando tutto il codice (3.79) e «prendete profitto» con livelli e percentuale scelti dall'utente.
python -m tests.test_fixes
"""
import asyncio
import collections
import datetime as dt
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ["TGMT5_CLAUDE"] = "off"
os.environ.setdefault("TGMT5_DATA", tempfile.mkdtemp())
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import claude_reader as CR  # noqa: E402
from app import engine as engine_mod  # noqa: E402
from app import mt5_app  # noqa: E402
from app.parser import parse_message  # noqa: E402
from app.settings import DEFAULTS  # noqa: E402
from tests import test_offline as off  # noqa: E402
from tests.test_offline import FakeEA, UI, msg  # noqa: E402

CID = -555
A = "Gold buy now 2000 - 1997\n\nSL: 1994\n\nTP: 2003\nTP: 2005"
B = "Gold buy now 2010 - 2007\n\nSL: 2004\n\nTP: 2013\nTP: 2015"
PASSED = []


def check(cond, name, detail=""):
    if not cond:
        raise AssertionError(f"FALLITO: {name} {detail}")
    PASSED.append(name)
    print("  ✓", name)


class EA(FakeEA):
    def __init__(self, d):
        super().__init__(d)
        self.refuse = {}                 # azione → quante volte MetaTrader rifiuta

    def handle(self, kv):
        a = kv["action"]
        if self.refuse.get(a, 0) > 0:
            self.refuse[a] -= 1
            return {"ok": 0, "msg": "off quotes", "retcode": 10021}
        if a == "QUOTE":
            p = self.price[kv["symbol"]]
            return {"ok": 1, "price": p, "msg": f"ask:{p} point:{off.SYMS[kv['symbol']][0]}"}
        return super().handle(kv)


class Lab:
    async def start(self):
        d = off.TMP / "Common_fixes/Files"
        self.ea = EA(d)
        self.ea.write_state()
        self.ui = UI()
        e = self.eng = engine_mod.Engine(self.ui)
        e.loop, e.lock, self.mid, self.dir = asyncio.get_running_loop(), asyncio.Lock(), 100, d
        e.settings.update({"mt5_dir": str(d), "dry_run": False})
        e.setup_bridge()
        e.channels = {CID: "GTMoFx"}
        e.recent_ids = {CID: collections.deque(maxlen=50)}
        self.task = asyncio.create_task(self.ea.run())
        return self

    async def refresh(self):
        await asyncio.sleep(0.12)
        self.eng.state = self.eng.bridge.read_state()
        self.eng._track_day()

    async def reset(self, price=2000.0, **kw):
        e = self.eng
        self.ea.positions.clear(), self.ea.orders.clear(), self.ea.refuse.clear(), self.ea.price.update({"XAUUSD.m": price})
        e._seen.clear(), e.waiting.clear(), e._last_modify.clear(), e._closed_here.clear(), e._be_again.clear()
        e._prev_positions = {}
        e.settings.update(dict({k: v for k, v in DEFAULTS.items() if not k.startswith("tg_")}, mt5_dir=str(self.dir),
                               dry_run=False, days=list(range(7)), max_open_trades=20, max_trades_per_symbol=20,
                               max_total_lots=10, zone_wait=False, **kw))
        await self.refresh()

    async def at(self, price):
        self.ea.price["XAUUSD.m"] = price
        await self.refresh()

    async def send(self, text, edit=None):
        if edit is None:
            self.mid += 1
        l0 = len(self.ui.logs)
        await self.eng._handle(msg(edit or self.mid, text), CID, edit is not None)
        await self.refresh()
        return " | ".join(t for _l, t in self.ui.logs[l0:])

    async def tick(self, price=None):
        if price is not None:
            await self.at(price)
        await self.eng._auto_manage()
        await self.refresh()

    def pos(self):
        return sorted(self.eng.my_positions(), key=lambda p: p["ticket"])

    def lots(self):
        return [round(p["volume"], 2) for p in self.pos()]


async def duplicates(L):
    await L.reset()
    await L.send(A)
    await L.send("CLOSE ALL NOW")
    await L.send(B)
    await L.send("CLOSE ALL NOW")
    check(not L.pos(), "«close all» dopo un segnale nuovo: non è un doppione", L.pos())
    await L.reset()
    await L.send(A)
    L.ea.refuse["CLOSE"] = 2
    await L.send("CLOSE ALL NOW")
    check(len(L.pos()) == 2, "«close all» rifiutato da MetaTrader")
    await L.send("CLOSE ALL NOW!!!")
    check(not L.pos(), "… il canale lo ripete: si riprova", L.pos())
    await L.reset(follow_breakeven=True, be_on_tp1=False)
    await L.send(A)
    await L.at(1999.0)
    await L.send("Set breakeven now")
    await L.at(2002.0)
    await L.send("Set breakeven now")
    check([p["sl"] for p in L.pos()] == [2000, 2000], "pareggio impossibile, poi possibile: messo", L.pos())
    await L.reset(fixed_lot=0.1)
    await L.send(A)
    await L.send("Close half now")
    await L.send("Close half now")
    check(L.lots() == [0.05, 0.05], "«close half» già fatto e ripetuto: non chiude un'altra metà", L.lots())
    await L.send(A)
    check(len(L.pos()) == 2, "stesso segnale due volte: aperto una volta sola")
    await L.reset()
    L.ea.refuse["OPEN"] = 2
    await L.send(A)
    await L.send(A)
    check(len(L.pos()) == 2, "segnale rifiutato da MetaTrader e rimandato: si apre", L.pos())
    await L.reset(fixed_lot=0.08, tp_hit_action="partial")
    await L.send(A)
    await L.send("TP1 hit")
    await L.send("TP2 hit")
    check(L.lots() == [0.02, 0.02], "«TP2 hit» dopo «TP1 hit» non è un doppione", L.lots())


async def percent(L):
    for text, want in (("Take some profits, 100% risk free now", None), ("Take some profits now, 150% this week!", None),
                       ("Take some profits now guys! 90% win rate", None), ("Take some profits, +500% so far 🚀", None),
                       ("Take some profits now, already +3% on the account today", None),
                       ("Set breakeven take 80% Profits!!", 80), ("Almost TP4 close 90% profifs set breakeven", 90),
                       ("Take profits 50%", 50), ("Close half now", 50), ("Close 50% of the position", 50),
                       ("chiudete il 30% adesso", 30)):
        r = parse_message(text, dict(DEFAULTS), ["XAUUSD"])
        check(r["kind"] == "partial" and r["percent"] == want, f"quanto chiudere: {text[:45]} → {want}", r)
    mine = parse_message("Take some profits now guys", dict(DEFAULTS), ["XAUUSD"])
    r, _ = CR.to_reading({"a": "close_part", "percent": 50}, "Take some profits now guys", mine)
    check(r["percent"] is None, "percentuale inventata da Claude: tolta")
    r, _ = CR.to_reading({"a": "close_part", "percent": 50}, "Close half now", mine)
    check(r["percent"] == 50, "«half» letto da Claude: 50")
    t = "Gold sell now 4388 - 4391\n\nSL: 4598\n\nTP: 4385\nTP: 4383"
    r, why = CR.to_reading({"a": "open", "side": "sell", "entry": 4388, "entry2": 4391, "sl": 4598, "tps": [4385, 4383]}, t,
                           parse_message(t, dict(DEFAULTS), ["XAUUSD"]))
    check(r is None and "lontano" in why, "SL con errore di battitura (4598): Claude non lo fa passare", (r, why))
    t = "Move TP2 to 2030"
    r, _ = CR.to_reading({"a": "move_tp", "level": 2030}, t, parse_message(t, dict(DEFAULTS), ["XAUUSD"]))
    check(r["tp_n"] == 2, "«Move TP2»: il numero del TP non si perde")
    r, _ = CR.to_reading({"a": "open", "side": "buy", "entry": 10 ** 400, "sl": 1994, "tps": []}, A,
                         dict(mine, kind="none"))
    check(r is None or r["entry"] is None, "numero assurdo da Claude: nessun errore")
    t0 = time.time()
    r = parse_message("Gold buy now\n\nSL: 4413\n\n" + "\n".join(f"TP: {4422 + 2 * i}" for i in range(8)) + "\nTP: open",
                      dict(DEFAULTS), ["XAUUSD"])
    check(time.time() - t0 < 0.5 and len(r["tps"]) == 8, "segnale senza entrata con 8 TP: letto subito", time.time() - t0)


async def take(L):
    """«Prendete profitto»: livelli e percentuale scelti dall'utente, anche in perdita."""
    async def layers(text, entries=((2000.0, 2), (1998.0, 1), (1996.0, 1)), lot=0.01, **kw):
        await L.reset(fixed_lot=lot, tp_pick=[1, 2], follow_breakeven=True, be_on_tp1=False, **kw)
        await L.send(A)
        if entries:
            base = [dict(p) for p in L.ea.positions.values()]
            L.ea.positions.clear()
            n = 7000 + L.mid * 10
            for price, many in entries:
                for i in range(many):
                    n += 1
                    L.ea.positions[n] = dict(base[i % len(base)], price=price)
        await L.at(1997.0)                         # in perdita sulle entrate alte
        out = await L.send(text)
        return sorted(((p["price_open"], round(p["volume"], 2)) for p in L.pos()), reverse=True), out
    x, out = await layers("Take some profits now")
    check(x == [(1998, 0.01), (1996, 0.01)], "3 livelli, scelto 1: chiude tutto il peggiore, anche in perdita", (x, out))
    x, _ = await layers("Take some profits now", take_levels=2)
    check(x == [(1996, 0.01)], "scelti 2 livelli: toglie i 2 peggiori", x)
    x, _ = await layers("Take some profits now", take_levels=5)
    check(x == [], "scelti più livelli di quelli aperti: chiude tutto", x)
    x, _ = await layers("Close half now", take_levels=3)
    check(x == [(1998, 0.01), (1996, 0.01)], "il canale dice metà: metà dei lotti dal livello peggiore", x)
    x, _ = await layers("Set breakeven take 80% Profits!!")
    check(x == [(1996, 0.01)], "il canale dice 80% con 4 da 0,01: ne chiude 3", x)
    x, _ = await layers("Take some profits now", entries=(), lot=0.1)
    check(x == [(2000, 0.07), (2000, 0.07)], "un livello: 30% da ogni posizione, anche in perdita", x)
    x, _ = await layers("Take some profits now", entries=(), lot=0.1, take_percent=50)
    check(x == [(2000, 0.05), (2000, 0.05)], "percentuale scelta: 50%", x)
    x, _ = await layers("Take some profits now", entries=(), take_percent=100)
    check(x == [], "percentuale 100: chiude tutto", x)
    for pick, keep in (("far", 2003), ("near", 2005)):
        await layers("Take some profits now", entries=(), take_tp_first=pick)
        check([p["tp"] for p in L.pos()] == [keep], f"due da 0,01, TP {pick}: resta quella col TP {keep}", L.pos())
    out = await L.send("Take some profits now")
    check(len(L.pos()) == 1 and "già preso" in out, "ripetuto prima dei minuti scelti: niente", out)
    L.eng.settings.update({"take_again_min": 0})
    out = await L.send("Take some profits now")
    check(len(L.pos()) == 1 and "una sola posizione" in out, "una sola da 0,01: resta aperta", out)
    await layers("Take some profits now", entries=(), lot=0.1, take_again_min=0)
    await L.send("Take some profits now")
    check(sum(L.lots()) < 0.12, "0 minuti: lo rifà ogni volta", L.lots())
    x, _ = await layers("Take some profits now", follow_partial=False)
    check(len(x) == 3 or sum(v for _p, v in x) == 0.04, "spento: non chiude niente", x)
    x, _ = await layers("Close worst entries now", follow_close_worst=True, take_levels=5)
    check(x == [(1996, 0.01)], "«close worst entries» con tanti livelli: ne lascia sempre uno", x)
    # tutte le chiusure sommate non superano mai la quantità, qualunque sia la divisione
    P = lambda t, v, tp: {"ticket": t, "volume": v, "tp": tp, "price_open": 2000}      # noqa: E731
    for vols in ((0.01,) * 5, (0.03, 0.01, 0.02), (0.1, 0.05), (0.07, 0.07, 0.01)):
        items = [P(i, v, 2001 + i) for i, v in enumerate(vols)]
        tot = round(sum(vols) * 100)
        for want in range(1, tot):
            got = L.eng._share(items, want, {})
            if sum(c for _p, c in got) != want or any(c > round(p["volume"] * 100) for p, c in got):
                raise AssertionError((vols, want, got))
    check(True, "divisione dei lotti: sempre esatta")


async def waiting(L):
    """Segnale che aspetta il prezzo: «close all», correzioni e pausa lo fermano."""
    async def run(act, sl="1994"):
        await L.reset(2001.5)
        L.eng.settings.update({"zone_wait": True, "zone_wait_seconds": 8, "zone_margin_points": 0})
        n0, l0 = len(L.ea.received), len(L.ui.logs)
        L.mid += 1
        mid = L.mid
        t = asyncio.create_task(L.eng._handle(msg(mid, A.replace("1994", sl)), CID, False))
        await asyncio.sleep(0.9)
        assert not t.done(), [x for _l, x in L.ui.logs[l0:]]
        r = act(mid)
        if asyncio.iscoroutine(r):
            await r
        await L.at(1999.5)
        await asyncio.wait_for(t, 12)
        await L.refresh()
        assert not L.eng._gates and not L.eng.lock.locked()
        return [c for c in L.ea.received[n0:] if c["action"] == "OPEN"]
    o = await run(lambda mid: None)
    check(len(o) == 2, "aspetta il prezzo e poi entra, come sempre")
    o = await run(lambda mid: L.send("Closing all now!"))
    check(not o, "«close all» mentre aspetta: non si apre", o)
    o = await run(lambda mid: L.send(A, edit=mid), sl="1984")
    check({c["sl"] for c in o} == {"1994.0"} and len(o) == 2, "SL corretto dal canale mentre aspetta: usa quello nuovo", o)
    o = await run(lambda mid: L.eng.settings.update({"paused": True}))
    check(not o, "pausa mentre aspetta: non si apre", o)


async def auto(L):
    F = A + "\nTP: 2015"
    await L.reset(be_on_tp1=True, follow_breakeven=False)
    await L.send(F)
    await L.tick(2001.0)
    L.ea.refuse["MODIFY"] = 3
    await L.tick(2003.2)
    check(all(p["sl"] == 1994 for p in L.pos()), "pareggio al TP1 rifiutato da MetaTrader")
    for _ in range(2):                                         # il terzo rifiuto capita al secondo tentativo
        for a in L.eng._be_again.values():
            a["t"] -= 10
        await L.tick()
    check(all(p["sl"] == 2000 for p in L.pos() if p["tp"] > 2003.2) and not L.eng._be_again, "… ci riprova da solo", L.pos())
    await L.reset(be_on_tp1=True, follow_breakeven=False)
    await L.send(F)
    await L.tick(2000.5)
    del L.ea.positions[L.pos()[0]["ticket"]]                   # chiusa a mano, lontano dal TP
    await L.tick()
    check(all(p["sl"] == 1994 for p in L.pos()), "posizione chiusa a mano: non è un TP preso", L.pos())
    # messaggio modificato: ogni posizione segue il SUO TP
    new = A.replace("2003", "2002").replace("2005", "2004") + "\nTP: 2006"
    await L.reset(tp_pick=[1, 2])
    await L.send(F)
    await L.send(new, edit=L.mid)
    check([p["tp"] for p in L.pos()] == [2002, 2004], "TP corretti dal canale, con «TP da copiare» 1 e 2", L.pos())
    await L.reset()
    await L.send(F)
    del L.ea.positions[L.pos()[0]["ticket"]]
    await L.refresh()
    await L.send(new, edit=L.mid)
    check([p["tp"] for p in L.pos()] == [2004, 2006], "… anche se il TP1 è già stato preso", L.pos())
    # «Chiudi 50%» non cancella gli ordini in attesa
    await L.reset(fixed_lot=0.1)
    await L.send(A)
    await L.send("Gold buy limit 1990\n\nSL: 1980\n\nTP: 2003")
    n = len(L.eng.my_orders())
    await L.eng.button("close", None, 50)
    await L.refresh()
    check(n == 1 and len(L.eng.my_orders()) == 1, "«Chiudi 50%»: gli ordini in attesa restano", n)
    # pochi lotti rimasti: meno posizioni, non tutte rifiutate
    await L.reset()
    L.eng.settings.update({"max_total_lots": 0.02})
    r = parse_message(F, dict(DEFAULTS), ["XAUUSD"])
    orders, _why = L.eng.plan_signal(r, L.eng.settings.get())
    check([o["volume"] for o in orders] == [0.01, 0.01], "restano 0,02 lotti e 3 TP: 2 posizioni da 0,01", orders)
    # MetaTrader riavviato (conto ancora 0): le posizioni non si sono chiuse
    L.eng._login, L.eng._settle = "555", 0.0
    L.eng.state = dict(L.eng.state, account=dict(L.eng.state["account"], login="0"))
    L.eng._account_changed()
    check(L.eng._settle > time.monotonic() and L.eng._login == "555", "MetaTrader non ancora nel conto: si aspetta")


def reader():
    alive = []

    class Ses:
        def __init__(self, exe, model, system):
            time.sleep(0.03)
            self.system, self.asked, self.dead = system, 0, False
            alive.append(self)

        def alive(self):
            return not self.dead

        def close(self):
            self.dead = True

        def ask(self, prompt, timeout):
            if "Good morning" in prompt:
                time.sleep(slow[0])
                self.asked += 1
                return "{}"
            raise TimeoutError
    slow, s = [0], dict(DEFAULTS, claude_mode="on", claude_timeout=3)
    mine = parse_message("CLOSE ALL NOW", s, ["XAUUSD"])
    for _ in range(4):
        c = CR.ClaudeReader()
        c.find, c.make = (lambda: "claude"), Ses
        c.read("CLOSE ALL NOW", s, {}, mine)
        c.close()
    time.sleep(0.4)
    check(all(x.dead for x in alive), "chiuso il programma non resta acceso nessun Claude")
    import threading
    slow[0] = 6
    c = CR.ClaudeReader()
    c.find, c.make = (lambda: "claude"), Ses
    threading.Thread(target=c.warm, daemon=True).start()
    time.sleep(0.2)
    t0 = time.time()
    r, note = c.read("CLOSE ALL NOW", s, {}, mine)
    check(r["kind"] == "close" and time.time() - t0 < 3 and "avviando" in note and c.session is not None,
          "Claude si sta avviando: il messaggio non aspetta l'avvio intero", (note, time.time() - t0))
    c.close()


def others(L):
    d = Path(tempfile.mkdtemp())
    for n in ("MetaTrader 5.app", "Telegram MT5 Copier.app"):
        (d / "Applications" / n).mkdir(parents=True)
    home, Path.home = Path.home, staticmethod(lambda: d)
    try:
        found = [a.name for a in mt5_app.find_apps() if d in a.parents]
    finally:
        Path.home = home
    check(found == ["MetaTrader 5.app"], "questo programma non si scambia per MetaTrader", found)
    n = L.eng.notifier
    now = time.time()
    midnight = time.mktime(dt.date.today().timetuple())
    check(abs(n._day_start(now + 7200) - midnight - 7200) < 1, "inizio della giornata nell'ora del broker")
    friday = now - 30 * 3600
    check(n._day_start(friday) > friday, "mercato chiuso: il riepilogo non ripete i trade di venerdì")


async def main():
    L = await Lab().start()
    await duplicates(L)
    await percent(L)
    await take(L)
    await waiting(L)
    await auto(L)
    await asyncio.to_thread(reader)
    others(L)
    print(f"\n{len(PASSED)} prove superate")


if __name__ == "__main__":
    asyncio.run(main())
    os._exit(0)
