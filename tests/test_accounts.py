"""Demo / Reale: le operazioni si aprono solo sul conto scelto, e MetaTrader passa a quel conto (Mac simulato).
python -m tests.test_accounts
"""
import asyncio
import json
import os
from pathlib import Path

from app import accounts as A
from app import mt5_app as K
from app.settings import DEFAULTS
from tests import test_offline as off
from tests.test_offline import FakeEA, UI, msg

PASSED = []
FULL = "Gold buy now 2000 - 1997\n\nSL: 1994\n\nTP: 2003\nTP: 2005"


def check(cond, name, detail=""):
    if not cond:
        raise AssertionError(f"FALLITO: {name} {detail}")
    PASSED.append(name)
    print("  ✓", name)


async def main():
    from app.config import DATA_DIR
    from app.engine import Engine
    common = Path(off.tempfile.mkdtemp()) / "Common" / "Files"
    common.mkdir(parents=True)
    ea = FakeEA(common)
    ea.price["XAUUSD.m"] = 2000.0
    ui = UI()
    eng = Engine(ui)
    base = {k: v for k, v in DEFAULTS.items() if not k.startswith("tg_")}
    base.update({"mt5_dir": str(common), "dry_run": False, "ignore_duplicates": False, "days": list(range(7)), "zone_wait": False,
                 "max_open_trades": 20, "max_trades_per_symbol": 20, "claude_mode": "off"})
    eng.settings.update(base)
    eng.loop, eng.lock = asyncio.get_running_loop(), asyncio.Lock()
    eng.setup_bridge()
    task = asyncio.ensure_future(ea.run())
    cid = -100500
    eng.channels = {cid: "Oro"}
    acc = eng.accounts
    n = [100]

    async def fast(_s):
        await asyncio.sleep(0.12)
    acc.sleep = fast

    async def look():
        """Un giro del ciclo di stato."""
        await asyncio.sleep(0.25)
        eng.state = eng.bridge.read_state()
        changed = acc.observe(eng.state["account"])
        eng._track_day()
        return changed

    async def signal():
        n[0] += 1
        got = len(ea.received)
        await eng._handle(msg(n[0], FULL), cid, False)
        await look()
        return ea.opens(got)

    async def connect(login, mode, equity=10000.0):
        ea.login, ea.trade_mode, ea.equity = login, mode, equity
        ea.positions.clear()
        ea.orders.clear()
        return await look()

    # ---- nessuna scelta: come prima
    await look()
    check(acc.pick == "" and len(await signal()) == 2, "nessuna scelta: vale il conto collegato")
    await connect("777", 2)
    check(not await signal(), "reale senza «Consenti conto reale»: niente, come prima")
    check(json.loads((DATA_DIR / "accounts.json").read_text())["real"]["login"] == "777" and
          acc.known["demo"]["login"] == "123456", "ricorda i numeri dei due conti")
    check("777" not in json.dumps(eng.settings.get()), "il numero del conto non finisce nelle impostazioni")

    # ---- scelto Demo con il reale collegato: non apre, nemmeno se il reale è consentito
    eng.settings.update({"account_pick": "demo", "allow_real": True})
    check(not await signal(), "scelto Demo, collegato il reale: non apre niente")
    check(any("hai scelto Demo" in str(x) for x in ui.logs), "e lo scrive nell'attività")
    await connect("123456", 0)
    check(len(await signal()) == 2, "torna il demo: apre")
    # MetaTrader che sta ancora entrando nel conto (numero 0): non si fida
    await connect("0", 0)
    check(not await signal(), "conto non ancora noto: non apre")
    # il conto cambia proprio mentre sta per aprire
    await connect("123456", 0)
    real_quote = eng._quote

    async def swap(sym):
        ea.login, ea.trade_mode = "777", 2
        await asyncio.sleep(0.25)
        return await real_quote(sym)
    eng._quote = swap
    check(not await signal(), "conto cambiato un attimo prima dell'ordine: non apre")
    eng._quote = real_quote

    # ---- il guadagno di oggi è separato per conto
    (DATA_DIR / "day.json").unlink(missing_ok=True)
    await connect("123456", 0, 5000.0)
    ea.equity = 5100.0
    await look()
    check(eng.status_snapshot()["today_pl"] == 100, "oggi sul demo: +100")
    check(await connect("777", 2, 300.0) is True, "si accorge che il conto è cambiato")
    check(eng.status_snapshot()["today_pl"] == 0, "sul reale riparte da zero, non -4700", eng.day)
    await connect("123456", 0, 5150.0)
    check(eng.status_snapshot()["today_pl"] == 150, "di nuovo demo: riprende il suo conto", eng.day)
    day = json.loads((DATA_DIR / "day.json").read_text())
    (DATA_DIR / "day.json").write_text(json.dumps({"date": day["date"], "start_equity": 5000.0}))   # file della 3.75
    await look()
    check(eng.status_snapshot()["today_pl"] == 150, "file di prima dell'aggiornamento: non perde l'inizio di oggi")

    # ---- il pulsante
    calls = []
    app = Path("/Applications/MetaTrader 5.app")
    goes = {"to": ("777", 2)}

    def close(a):
        calls.append("close")
        return True

    def openl(a, login):
        calls.append(("open", login))
        ea.login, ea.trade_mode = goes["to"]
        return True
    eng.keeper.enabled = True
    eng.keeper.app = lambda: app
    eng.keeper.ops.update(close_gently=close, open_login=openl)
    clock = [0.0]

    def now():
        clock[0] += 1
        return clock[0]
    acc.now = now
    eng.settings.update({"account_pick": "", "allow_real": False})
    await connect("123456", 0)
    check(len(await signal()) == 2, "due posizioni aperte sul demo")
    ok, text = await acc.switch("real")
    check(not ok and "2 operazioni aperte" in text and acc.pick == "" and not calls and not eng.settings["allow_real"] and
          not acc.busy, "con operazioni aperte non cambia niente", text)
    ea.positions.clear()
    await look()
    ok, text = await acc.switch("real")
    check(ok and acc.busy == "real" and acc.pick == "real" and eng.settings["allow_real"], "senza: parte il cambio", text)
    check(not (await acc.switch("demo"))[0], "un cambio alla volta")
    check(not await signal(), "durante il cambio non apre niente")
    await acc.task
    check(calls == ["close", ("open", "777")] and not acc.busy, "chiude e riapre MetaTrader sul conto reale", calls)
    await look()
    check(len(await signal()) == 2, "sul reale scelto: apre")
    # ritorno al demo, ma MetaTrader riparte sul reale
    ea.positions.clear()
    await look()
    goes["to"] = ("777", 2)
    ok, text = await acc.switch("demo")
    await acc.task
    await look()
    check(acc.pick == "demo" and not acc.busy and any("doppio clic" in str(x) for x in ui.logs),
          "MetaTrader resta sul reale: dice di fare doppio clic")
    check(not await signal(), "e intanto sul reale non apre niente")
    await connect("123456", 0)
    check(len(await signal()) == 2, "doppio clic sul demo: riparte da solo")
    # MetaTrader che non si chiude: niente di forzato
    ea.positions.clear()
    await look()
    calls.clear()
    eng.keeper.ops["close_gently"] = lambda a: False
    await acc.switch("real")
    await acc.task
    check(not calls and not acc.busy, "se non si chiude non lo forza e non lo riapre")
    # conto mai visto
    await connect("123456", 0)
    acc.known.pop("real")
    ok, text = await acc.switch("real")
    check(ok and "mai visto" in text and not acc.busy and not calls, "conto mai visto: spiega cosa fare", text)
    ok, text = await acc.switch("demo")
    check(ok and "già collegato" in text and not calls, "già sul conto giusto: MetaTrader non si tocca", text)

    # ---- il guardiano di MetaTrader non si mette in mezzo
    acc.busy, eng.keeper.ever_connected, eng.keeper.down_since = "real", True, 1.0
    await eng.keeper.tick(False)
    check(eng.keeper.down_since is None, "durante il cambio il guardiano aspetta")
    acc.busy = ""
    # ---- comando per il Mac
    seen = []
    old = K.subprocess.run
    K.subprocess.run = lambda a, **k: (seen.append(a), type("R", (), {"returncode": 0, "stdout": ""})())[1]
    try:
        check(K.open_login(app, "777") and seen[-1] == ["open", "-g", str(app), "--args", "/login:777"] and
              not K.open_login(app, "7 --x"), "apre MetaTrader con il numero del conto", seen)
    finally:
        K.subprocess.run = old
    task.cancel()
    print(f"\nTUTTI I {len(PASSED)} TEST DEI CONTI SUPERATI")


if __name__ == "__main__":
    asyncio.run(main())
    os._exit(0)
