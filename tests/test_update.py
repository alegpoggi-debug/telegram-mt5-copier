"""Test dell'aggiornamento: l'app si riapre da sola, si chiude subito, e l'icona del Mac si aggiorna.
python -m tests.test_update
"""
import os
import subprocess
import sys
import tempfile
import textwrap
import time
from pathlib import Path

TMP = Path(tempfile.mkdtemp())
os.environ["TGMT5_DATA"] = str(TMP / "data")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import mac_icon, updater  # noqa: E402

PASSED = []


def check(cond, name, detail=""):
    if not cond:
        raise AssertionError(f"FALLITO: {name} {detail}")
    PASSED.append(name)
    print("  ✓", name)


def main():
    # ---- 1) dopo «Aggiorna ora» l'app si riapre SOLO quando la vecchia si è chiusa davvero
    old = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(4)"])      # la vecchia app che si chiude piano
    marker = TMP / "riaperta.txt"
    fake_main = TMP / "main_finto.py"
    fake_main.write_text(f"import time; open({str(marker)!r}, 'w').write(str(time.time()))")
    t0 = time.time()
    cmd = updater.restart_command(old.pid, None, sys.executable, str(fake_main), darwin=False)
    subprocess.Popen(["/bin/sh", "-c", cmd], start_new_session=True)
    old.wait()
    closed = time.time()
    for _ in range(100):
        if marker.exists() and marker.read_text():
            break
        time.sleep(0.1)
    check(marker.exists(), "l'app si riapre da sola")
    opened = float(marker.read_text())
    check(opened >= closed - 0.05, "si riapre solo dopo che la vecchia si è chiusa", (opened - t0, closed - t0))
    check(opened - closed < 4, "e subito dopo (pochi secondi)", opened - closed)
    mac = updater.restart_command(123, "/Applications/Telegram MT5 Copier.app", "py", "m.py", darwin=True)
    check(mac.endswith('/usr/bin/open "/Applications/Telegram MT5 Copier.app"') and "kill -0 123" in mac
          and "kill -9 123" in mac, "sul Mac riapre l'app (e se la vecchia resta bloccata la chiude)", mac)

    # ---- 2) l'app si chiude subito anche se l'assistente di Telegram è in ascolto (fino a 25 secondi)
    prog = TMP / "chiusura.py"
    prog.write_text(textwrap.dedent(f"""
        import asyncio, os, sys, time, atexit
        os.environ["TGMT5_DATA"] = {str(TMP / "data2")!r}
        sys.path.insert(0, {str(ROOT)!r})
        import main
        atexit.register(lambda: open({str(TMP / "atexit.txt")!r}, "w").write("ok"))
        async def ascolto():
            await asyncio.to_thread(time.sleep, 25)      # come getUpdates del bot
        loop = asyncio.new_event_loop()
        loop.run_until_complete(asyncio.wait([loop.create_task(ascolto())], timeout=0.3))
        main.quit_now(0)
    """))
    t0 = time.time()
    r = subprocess.run([sys.executable, str(prog)], capture_output=True, timeout=60)
    took = time.time() - t0
    check(r.returncode == 0 and took < 10, "chiusura immediata (non aspetta l'assistente)", (round(took, 1), r.stderr[-300:]))
    check((TMP / "atexit.txt").exists(), "alla chiusura fa comunque le pulizie (registro, calcoli in corso)")

    # ---- 3) icona del Mac aggiornata senza reinstallare l'app
    app = TMP / "Applications" / "Telegram MT5 Copier.app"
    res = app / "Contents" / "Resources"
    res.mkdir(parents=True)
    (res / "AppIcon.icns").write_bytes(b"icona vecchia")
    png = TMP / "icon.png"
    png.write_bytes(b"\x89PNG icona nuova D")
    calls = []

    def fake_run(cmd, timeout=30):
        calls.append(cmd[0])
        if cmd[0].endswith("sips"):
            Path(cmd[cmd.index("--out") + 1]).write_bytes(b"icns di " + Path(cmd[4]).read_bytes())
            return subprocess.CompletedProcess(cmd, 0, b"", b"")
        if cmd[0].endswith("osascript"):
            script = " ".join(cmd)
            ok = "setIcon:img" in script and str(app) in script and str(png) in script
            return subprocess.CompletedProcess(cmd, 0, b"true" if ok else b"false", b"")
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    check(mac_icon.refresh(str(app), png, fake_run, platform="linux") == "non serve (non è l'app per Mac)",
          "fuori dal Mac non fa niente")
    out = mac_icon.refresh(str(app), png, fake_run, platform="darwin")
    check(out.startswith("aggiornata") and "AppIcon.icns" in out and "icona personalizzata" in out,
          "icona nuova messa nell'app (pacchetto e icona personalizzata)", out)
    check((res / "AppIcon.icns").read_bytes() == b"icns di \x89PNG icona nuova D", "AppIcon.icns sostituita")
    check(not (res / "AppIcon.new.icns").exists(), "nessun file temporaneo lasciato nell'app")
    check(calls.count("/usr/bin/killall") == 1, "il Dock si ridisegna una volta con l'icona nuova", calls)
    n = len(calls)
    check(mac_icon.refresh(str(app), png, fake_run, platform="darwin") == "già aggiornata" and len(calls) == n,
          "agli avvii successivi non rifà niente")
    png.write_bytes(b"\x89PNG icona ancora diversa")
    check(mac_icon.refresh(str(app), png, fake_run, platform="darwin").startswith("aggiornata"),
          "con un'icona nuova (aggiornamento) la rimette")

    def broken(cmd, timeout=30):
        calls.append(cmd[0])
        if cmd[0].endswith("killall"):
            return subprocess.CompletedProcess(cmd, 0, b"", b"")
        return subprocess.CompletedProcess(cmd, 1, b"", b"permesso negato")
    png.write_bytes(b"\x89PNG terza icona")
    n = len(calls)
    out = mac_icon.refresh(str(app), png, broken, platform="darwin")
    check(out.startswith("non riuscita") and "/usr/bin/killall" not in calls[n:], "se non riesce: nessun danno", out)
    check(mac_icon.refresh(str(app), png, fake_run, platform="darwin").startswith("aggiornata"),
          "e ci riprova al prossimo avvio")

    def crash(cmd, timeout=30):
        raise OSError("comando mancante")
    png.write_bytes(b"\x89PNG quarta icona")
    check(mac_icon.refresh(str(app), png, crash, platform="darwin").startswith("non riuscita"),
          "comandi del Mac mancanti: nessun errore")
    check(mac_icon.refresh(str(TMP / "nessuna.app"), png, fake_run, platform="darwin").startswith("non serve"),
          "app non trovata: nessun errore")
    print(f"TUTTI I {len(PASSED)} TEST DELL'AGGIORNAMENTO SUPERATI")


if __name__ == "__main__":
    main()
