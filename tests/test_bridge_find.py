"""Due MetaTrader sul Mac (quello di MetaQuotes e quello del broker): l'app trova quello con il ponte acceso.
python -m tests.test_bridge_find
"""
import os
import sys
import tempfile
import time
from pathlib import Path

HOME = Path(tempfile.mkdtemp())
os.environ["HOME"] = str(HOME)
os.environ["TGMT5_DATA"] = str(HOME / "data")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import mt5_install  # noqa: E402
from app.bridge import find_common_files_dir  # noqa: E402

PASSED = []


def check(cond, name, detail=""):
    if not cond:
        raise AssertionError(f"FALLITO: {name} {detail}")
    PASSED.append(name)
    print("  ✓", name)


def terminal(root: Path):
    common = root / "drive_c/users/user/AppData/Roaming/MetaQuotes/Terminal/Common/Files"
    experts = root / "drive_c/Program Files/MetaTrader 5/MQL5/Experts"
    common.mkdir(parents=True)
    experts.mkdir(parents=True)
    return common, experts


def main():
    sup = HOME / "Library/Application Support"
    old_common, old_exp = terminal(sup / "net.metaquotes.wine.metatrader5")       # il MetaTrader di prima
    new_common, new_exp = terminal(sup / "IC Markets MetaTrader 5")              # quello del broker
    check(find_common_files_dir() == old_common, "nessun ponte acceso: la prima cartella, come prima")

    # «Installa il ponte» lo mette in tutti e due, anche se la cartella del broker ha un nome diverso
    done = mt5_install.install_ea()
    check(old_exp / "TelegramBridge.mq5" in done and new_exp / "TelegramBridge.mq5" in done,
          "ponte installato anche nel MetaTrader del broker", done)

    # il ponte gira nel MetaTrader del broker; quello vecchio ha un file vecchio
    (old_common / "TGBridge").mkdir()
    (old_common / "TGBridge/state.txt").write_text("account|1|0|0|0|EUR|0|MetaQuotes-Demo\r\n")
    os.utime(old_common / "TGBridge/state.txt", (time.time() - 3600, time.time() - 3600))
    (new_common / "TGBridge").mkdir()
    (new_common / "TGBridge/state.txt").write_text("account|2|2|0|0|EUR|0|ICMarkets-Live\r\n")
    check(find_common_files_dir() == new_common, "sceglie il MetaTrader con il ponte acceso adesso")

    # il programma già avviato che guardava il MetaTrader vecchio passa da solo a quello nuovo
    from app.bridge import Bridge
    from app.engine import Engine

    class UI:
        logs = []

        def on_log(self, t, level="info"):
            self.logs.append(t)

        def on_status(self, *a):
            pass
    eng = Engine(UI())
    eng.bridge = Bridge(old_common)
    check(not eng.mt5_connected(), "guardando il MetaTrader vecchio: scollegato")
    eng._follow_bridge()
    check(eng.mt5_connected() and eng.bridge.dir == new_common / "TGBridge",
          "passa da solo al ponte acceso nell'altro MetaTrader", eng.bridge.dir)
    check(any("altra installazione" in t for t in UI.logs), "lo scrive nell'Attività")
    # nessun ponte acceso da nessuna parte: non cambia niente
    os.utime(new_common / "TGBridge/state.txt", (time.time() - 3600, time.time() - 3600))
    eng.bridge = Bridge(old_common)
    eng._follow_bridge()
    check(eng.bridge.dir == old_common / "TGBridge", "nessun ponte acceso: resta dov'era")
    # stato del ponte: quello nuovo (2.10) aggiunge nome, broker, leva, margine; quello vecchio funziona come prima
    from app.bridge import parse_state
    old_st = parse_state("account|7|2|100.00|101.50|EUR|90.00|ICMarkets-Live\r\n")
    check(old_st["account"]["equity"] == 101.5 and "name" not in old_st["account"] and old_st["ea_version"] == 200,
          "ponte vecchio: conto letto come prima", old_st)
    new_st = parse_state("account|7|2|100.00|101.50|EUR|90.00|ICMarkets-Live|Mario Rossi|IC Markets Ltd|500|"
                         "11.50|882.61|1.50\r\nver|210\r\n")
    a = new_st["account"]
    check(a["name"] == "Mario Rossi" and a["company"] == "IC Markets Ltd" and a["leverage"] == 500
          and a["margin"] == 11.5 and a["profit"] == 1.5 and new_st["ea_version"] == 210, "ponte nuovo: nome, leva…", a)
    src = (Path(__file__).resolve().parent.parent / "mt5/TelegramBridge.mq5").read_text()
    check('"SHOT"' in src and "ChartScreenShot" in src and "ACCOUNT_NAME" in src and "ver|211" in src and "ORDER_TIME_EXPIRATION" in src
          and src.count("{") == src.count("}") and src.count("(") == src.count(")"), "il ponte sa fare gli screenshot")
    print(f"TUTTI I {len(PASSED)} TEST DELLA RICERCA DI METATRADER SUPERATI")


if __name__ == "__main__":
    main()
    os._exit(0)
