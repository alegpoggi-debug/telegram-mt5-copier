"""Conto cambiato in MetaTrader: guadagno di oggi separato, niente chiusure finte; tolti i pulsanti Demo / Reale (3.77).
python -m tests.test_accounts
"""
import asyncio
import json
import os
import tempfile
from pathlib import Path

from app.settings import SettingsStore
from tests.test_offline import FakeEA, UI

PASSED = []


def check(cond, name, detail=""):
    if not cond:
        raise AssertionError(f"FALLITO: {name} {detail}")
    PASSED.append(name)
    print("  ✓", name)


def store(**saved):
    p = Path(tempfile.mkdtemp()) / "settings.json"
    p.write_text(json.dumps(saved))
    return p


async def main():
    # ---- chi aveva scelto «Demo» non si ritrova ad aprire sul reale
    p = store(account_pick="demo", allow_real=True, fixed_lot=0.05)
    s = SettingsStore(p)
    check(not s["allow_real"] and s.real_locked and s["fixed_lot"] == 0.05, "aveva scelto Demo: il reale resta fermo")
    s.update({"allow_real": True})
    s = SettingsStore(p)
    check(s["allow_real"] and not s.real_locked, "riacceso dall'utente: resta acceso")
    s = SettingsStore(store(account_pick="real", allow_real=True))
    check(s["allow_real"] and not s.real_locked, "aveva scelto Reale: come prima")
    s = SettingsStore(store(allow_real=True))
    check(s["allow_real"] and not s.real_locked, "mai usati i pulsanti: come prima")

    from app.config import DATA_DIR
    from app.engine import Engine
    common = Path(tempfile.mkdtemp()) / "Common" / "Files"
    common.mkdir(parents=True)
    ea = FakeEA(common)
    eng = Engine(UI())
    eng.settings.update({"mt5_dir": str(common), "dry_run": False})
    eng.loop, eng.lock = asyncio.get_running_loop(), asyncio.Lock()
    eng.setup_bridge()

    def look(login, mode, equity):
        ea.login, ea.trade_mode, ea.equity = login, mode, equity
        ea.write_state()
        eng.state = eng.bridge.read_state()
        ch = eng._account_changed()
        eng._track_day()
        return ch, eng.status_snapshot()["today_pl"]

    look("123456", 0, 5000.0)
    check(look("123456", 0, 5100.0) == (False, 100), "oggi sul demo: +100")
    eng._prev_positions, eng.notifier._prev = {1: {}}, {1: {}}
    check(look("0", 0, 0.0)[0] is False and eng._prev_positions, "conto non ancora noto: non cambia niente")
    check(look("777", 2, 300.0) == (True, 0), "sul reale riparte da zero, non -4800")
    check(eng._prev_positions == {} and eng.notifier._prev is None, "niente chiusure finte delle operazioni dell'altro conto")
    check(look("123456", 0, 5150.0) == (True, 150), "di nuovo demo: riprende il suo conto")
    f = DATA_DIR / "day.json"
    f.write_text(json.dumps({"date": json.loads(f.read_text())["date"], "start_equity": 5000.0}))
    check(look("123456", 0, 5150.0) == (False, 150), "file di una versione precedente: non perde l'inizio di oggi")
    print(f"\nTUTTI I {len(PASSED)} TEST DEI CONTI SUPERATI")


if __name__ == "__main__":
    asyncio.run(main())
    os._exit(0)
