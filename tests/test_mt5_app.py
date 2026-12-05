"""MetaTrader che si apre all'avvio e si ripara da solo (operazioni del Mac simulate).
python -m tests.test_mt5_app
"""
import asyncio
import os
import plistlib
import sys
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp())
os.environ["TGMT5_DATA"] = str(TMP / "data")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import mt5_app as K  # noqa: E402
from app.settings import SettingsStore  # noqa: E402

PASSED = []


def check(cond, name, detail=""):
    if not cond:
        raise AssertionError(f"FALLITO: {name} {detail}")
    PASSED.append(name)
    print("  ✓", name)


def make_app(base: Path, name: str, bid: str) -> Path:
    app = base / f"{name}.app"
    (app / "Contents").mkdir(parents=True)
    with open(app / "Contents/Info.plist", "wb") as f:
        plistlib.dump({"CFBundleIdentifier": bid}, f)
    return app


class UI:
    def __init__(self):
        self.logs = []

    def on_log(self, t, level="info"):
        self.logs.append((level, t))


class Notifier:
    def __init__(self):
        self.sent = []

    async def send(self, text, *a, **k):
        self.sent.append(text)
        return True


class Bridge:
    def __init__(self, d):
        self.dir = Path(d)


class Engine:
    def __init__(self):
        self.settings = SettingsStore(Path(tempfile.mkdtemp()) / "settings.json")
        self.ui, self.notifier = UI(), Notifier()
        self.bridge = None


class Mac:
    """MetaTrader finto: aperto/chiuso, apri, chiudi."""

    def __init__(self, apps):
        self.apps, self.running, self.calls = apps, set(), []

    def ops(self):
        return {"find_apps": lambda: list(self.apps), "is_running": lambda a: a in self.running,
                "open_app": self.open, "quit_app": self.quit, "app_for": lambda d: K.app_for(d, self.apps)}

    def open(self, a):
        self.calls.append(("open", a.stem))
        self.running.add(a)
        return True

    def quit(self, a):
        self.calls.append(("quit", a.stem))
        self.running.discard(a)


def main():
    apps_dir = TMP / "Applications"
    mq = make_app(apps_dir, "MetaTrader 5", "net.metaquotes.wine.metatrader5")
    ic = make_app(apps_dir, "IC Markets MetaTrader 5", "com.icmarkets.mt5")
    sup = TMP / "Library/Application Support"
    br_mq = sup / "net.metaquotes.wine.metatrader5/drive_c/users/u/AppData/Roaming/MetaQuotes/Terminal/Common/Files/TGBridge"
    br_ic = sup / "IC Markets MetaTrader 5/drive_c/users/u/AppData/Roaming/MetaQuotes/Terminal/Common/Files/TGBridge"
    check(K.prefix_of(br_mq).name == "net.metaquotes.wine.metatrader5", "cartella di MetaTrader dal ponte")
    check(K.app_for(br_mq, [mq, ic]) == mq, "MetaTrader di MetaQuotes riconosciuto dall'id dell'app")
    check(K.app_for(br_ic, [mq, ic]) == ic, "MetaTrader del broker riconosciuto dal nome")
    check(K.app_for(None, [ic]) == ic and K.app_for(None, [mq, ic]) is None, "una sola app: è quella; due: non indovino")

    clock = [1000.0]
    eng = Engine()
    eng.bridge = Bridge(br_ic)
    mac = Mac([mq, ic])
    k = K.Keeper(eng, now=lambda: clock[0])
    k.enabled = True
    k.ops = mac.ops()

    def run(connected, secs=1):
        for _ in range(int(secs)):
            clock[0] += 1
            asyncio.run(k.tick(connected))

    # 1) avvio: MetaTrader chiuso → lo apro (quello del broker, dove c'è il ponte), una volta sola
    run(False, 2)
    check(not mac.calls, "non apre subito: aspetta qualche secondo che il ponte risponda")
    run(False, 5)
    check(mac.calls == [("open", "IC Markets MetaTrader 5")], "all'avvio apre il MetaTrader giusto", mac.calls)
    run(False, 30)
    check(len(mac.calls) == 1, "all'avvio lo apre una volta sola")
    run(True, 2)
    check(eng.settings.get()["mt5_app"] == str(ic), "si ricorda quale MetaTrader usa", eng.settings.get()["mt5_app"])
    check(not eng.notifier.sent, "avvio normale: nessun messaggio")

    # 2) si chiude: dopo 1 minuto lo riapro e lo scrivo; quando torna lo dico
    mac.running.discard(ic)
    mac.calls.clear()
    run(False, 50)
    check(not mac.calls, "chiuso da meno di un minuto: aspetto (magari lo stai riavviando tu)")
    run(False, 15)
    check(mac.calls == [("open", "IC Markets MetaTrader 5")] and "si era chiuso" in eng.notifier.sent[-1],
          "chiuso: riaperto e avvisato su Telegram", (mac.calls, eng.notifier.sent))
    run(True, 1)
    check("di nuovo collegato" in eng.notifier.sent[-1], "tornato: te lo dice", eng.notifier.sent)

    # 3) bloccato: aperto ma il ponte non risponde → dopo 3 minuti lo riavvio
    mac.calls.clear()
    n = len(eng.notifier.sent)
    run(False, 120)
    check(not mac.calls, "aperto ma senza risposta da 2 minuti: aspetto ancora")
    run(False, 70)
    check(mac.calls == [("quit", "IC Markets MetaTrader 5"), ("open", "IC Markets MetaTrader 5")]
          and "bloccato" in eng.notifier.sent[-1], "bloccato: chiuso e riaperto", (mac.calls, eng.notifier.sent[n:]))
    run(True, 1)

    # 4) al massimo 3 volte all'ora, poi si ferma e avvisa
    mac.calls.clear()
    run(False, 3600)
    opens = [c for c in mac.calls if c[0] == "open"]
    check(len(opens) == 1 and any("Ho provato 3 volte" in t for t in eng.notifier.sent),
          "non lo riavvia all'infinito: 3 volte in un'ora (con le 2 di prima), poi avvisa", mac.calls)
    n = len(mac.calls)
    run(False, 600)
    check(len(mac.calls) == n, "dopo l'avviso non insiste")

    # 5) opzioni spente: non apre e non ripara
    eng2 = Engine()
    eng2.bridge = Bridge(br_ic)
    eng2.settings.update({"mt5_auto_open": False, "mt5_self_repair": False})
    mac2 = Mac([mq, ic])
    k2 = K.Keeper(eng2, now=lambda: clock[0])
    k2.enabled, k2.ops = True, mac2.ops()
    for _ in range(10):
        clock[0] += 1
        asyncio.run(k2.tick(False))
    asyncio.run(k2.tick(True))
    mac2.running.clear()
    for _ in range(400):
        clock[0] += 1
        asyncio.run(k2.tick(False))
    check(not mac2.calls, "opzioni spente: non tocca MetaTrader", mac2.calls)

    # 6) già aperto all'avvio: non lo riapre
    eng3 = Engine()
    eng3.bridge = Bridge(br_mq)
    mac3 = Mac([mq, ic])
    mac3.running.add(mq)
    k3 = K.Keeper(eng3, now=lambda: clock[0])
    k3.enabled, k3.ops = True, mac3.ops()
    for _ in range(20):
        clock[0] += 1
        asyncio.run(k3.tick(False))
    check(not mac3.calls, "già aperto all'avvio: non lo apre di nuovo")
    check(not K.Keeper(eng3).enabled or sys.platform == "darwin", "fuori dal Mac resta spento")
    print(f"TUTTI I {len(PASSED)} TEST DI METATRADER AUTOMATICO SUPERATI")


if __name__ == "__main__":
    main()
