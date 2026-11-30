"""Test di «Canali insieme»: i gruppi di canali che lavorano meglio insieme.
QT_QPA_PLATFORM=offscreen python -m tests.test_combo
"""
import os
import random
import sys
import tempfile
import time
import types
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
TMP = Path(tempfile.mkdtemp())
os.environ["TGMT5_DATA"] = str(TMP / "data")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app import combo, radar  # noqa: E402
from app.settings import SettingsStore  # noqa: E402

PASSED = []
DAY = 86400
T0 = 1754006400          # 01/08/2025


def check(cond, name, detail=""):
    if not cond:
        raise AssertionError(f"FALLITO: {name} {detail}")
    PASSED.append(name)
    print("  ✓", name)


def report(cid, name, results, start=T0, every=DAY, days=90):
    """Analisi del Radar finta: un'operazione ogni `every` secondi con i punti di `results`."""
    sigs, msgs = [], []
    for i, pts in enumerate(results):
        t = start + i * every
        st = "vinto" if pts > 0 else ("perso" if pts < 0 else "pareggio")
        sigs.append(radar.RSignal(i, t, "XAUUSD", "buy", "market", 2000.0, None, 1990.0, [2010.0], "BUY", status=st,
                                  points=pts, entry_t=t + 60, exit_t=t + 3600, vpp=1.0, vpp_acc=1.0))
        msgs.append(radar.RMessage(i, t, "BUY", "segnale"))
    rep = radar.Report(cid, name, days, "01/11/2025 10:00", sigs, msgs, {}, [], currency="EUR", usd_to_acc=1.0,
                       precise=True)
    radar.save_report(rep)
    return rep


def main():
    rnd = random.Random(4)
    n = 90
    swing = [rnd.choice((1, -1)) * rnd.randint(200, 600) for _ in range(n)]
    a = [v + 60 for v in swing]                   # A e B: quando uno perde l'altro guadagna
    b = [-v + 60 for v in swing]
    c = [rnd.choice((300, -420)) for _ in range(n)]   # C: perde
    ra, rb, rc = report(-1, "Canale A", a), report(-2, "Canale B", b), report(-3, "Canale C", c)

    # ---- conti giusti su un esempio piccolo
    m = combo.metrics([(0, 10, 100.0), (20, 30, -150.0), (40, 50, 80.0)], 0, 60)
    check(abs(m["total"] - 30) < 1e-9 and abs(m["dd"] - 150) < 1e-9 and m["n"] == 3, "guadagno e calo massimo", m)
    m2 = combo.metrics([(0, 10, 100.0), (5, 30, -100.0), (40, 50, 80.0)], 0, 60)
    check(abs(m2["dd"] - 100) < 1e-9, "il calo segue l'ordine delle chiusure", m2)

    # ---- tre canali
    res = combo.analyze([ra, rb, rc], 0.1)
    check(not res.get("error") and len(res["channels"]) == 3 and len(res["combos"]) == 4, "tutti i gruppi provati (4)",
          (res.get("error"), len(res["combos"])))
    ins = res["picks"]["insieme"]
    check(sorted(ins["names"]) == ["Canale A", "Canale B"], "A + B lavorano meglio insieme", ins["names"])
    sa = next(r for r in res["channels"] if r["names"] == ["Canale A"])
    sb = next(r for r in res["channels"] if r["names"] == ["Canale B"])
    check(ins["dd"] < min(sa["dd"], sb["dd"]) and ins["total"] > max(sa["total"], sb["total"]),
          "insieme: più guadagno e calo più piccolo di ciascuno da solo", (ins["dd"], sa["dd"], sb["dd"]))
    check(abs(ins["total"] - (sa["total"] + sb["total"])) < 1e-6, "il guadagno del gruppo è la somma dei canali")
    check(all("Canale C" not in r["names"] for r in res["picks"].values()), "il canale che perde non è proposto")
    check(res["money"] and abs(sa["total"] - sum(a) * 0.1) < 1e-6, "in euro con il lotto scelto", sa["total"])
    check(combo.explain(res), "spiega perché", combo.explain(res))
    check(res["all"]["names"] == ["Canale A", "Canale B", "Canale C"], "anche tutti insieme")

    # ---- canale analizzato su un periodo molto più corto: escluso e segnalato
    rd = report(-4, "Canale Corto", [100] * 10, start=T0 + 80 * DAY, days=7)
    res = combo.analyze([ra, rb, rd], 0.1)
    check(res["short"] == ["Canale Corto"] and len(res["channels"]) == 2, "periodo corto: escluso e detto", res["short"])
    # ---- canale senza operazioni, un solo canale, nessun canale
    re_ = report(-5, "Canale Vuoto", [])
    res = combo.analyze([ra, rb, re_], 0.1)
    check(res["empty"] == ["Canale Vuoto"] and not res.get("error"), "canale senza operazioni: segnalato")
    check(combo.analyze([ra], 0.1).get("error"), "un canale solo: lo spiega")
    check(combo.analyze([], 0.1).get("error"), "nessun canale: lo spiega")
    # ---- tutti i gruppi perdono: nessuna proposta
    bad1, bad2 = report(-6, "Perde 1", [-100, 50] * 45), report(-7, "Perde 2", [50, -100] * 45)
    res = combo.analyze([bad1, bad2], 0.1)
    check(not res["picks"], "se tutti i gruppi perdono non propone niente", res["picks"])
    # ---- tanti canali (più di 10): scelta passo passo, veloce
    many = [report(-100 - i, f"Canale {i}", [rnd.choice((250, -200)) for _ in range(n)]) for i in range(14)]
    t1 = time.time()
    res = combo.analyze(many + [ra, rb], 0.1)
    check(time.time() - t1 < 20 and res["picks"], "16 canali: risultato in pochi secondi", time.time() - t1)
    check(sorted(res["picks"]["insieme"]["names"])[:2] == ["Canale A", "Canale B"] or
          res["picks"]["insieme"]["score"] >= next(r for r in res["combos"] if sorted(r["names"]) == ["Canale A", "Canale B"])["score"],
          "con tanti canali trova comunque un gruppo buono")
    t1 = time.time()
    combo.analyze([ra, rb, rc] + many[:7], 0.1)          # 10 canali: tutti i 1013 gruppi
    check(time.time() - t1 < 20, "10 canali: tutti i gruppi in pochi secondi", time.time() - t1)

    # ---- pagina dell'app
    app = QApplication.instance() or QApplication([])
    from app import gui
    from app.combo_ui import ComboView
    eng = types.SimpleNamespace(settings=SettingsStore(TMP / "data" / "settings.json"))
    eng.settings.update({"radar_channels": [{"id": -1, "name": "Canale A"}, {"id": -2, "name": "Canale B"},
                                            {"id": -3, "name": "Canale C"}]})
    backs = []
    v = ComboView(eng, 0.1, 0.0, on_back=lambda: backs.append(1))
    v.resize(1100, 900)
    v.show()
    for _ in range(100):
        QTest.qWait(50)
        if v.result is not None:
            break
    check(v.result is not None and "insieme" in v.cards, "pagina: proposta mostrata")
    check(v.table.rowCount() == 3 + 4 and "Canale A (da solo)" in [v.table.item(i, 0).text() for i in range(3)],
          "pagina: tabella con i canali da soli e i gruppi")
    check(len(v.chart.series) >= 2, "pagina: grafico del gruppo e del miglior canale")
    v.grab().save(str(TMP / "canali_insieme.png"))
    v.btn_back.click()
    check(backs == [1], "«← Torna al Radar»")
    eng.settings.update({"radar_channels": [{"id": -1, "name": "Canale A"}]})
    v2 = ComboView(eng, 0.1, 0.0)
    for _ in range(100):
        QTest.qWait(50)
        if v2.result is not None:
            break
    check("almeno 2 canali" in v2.lbl_status.text(), "pagina: un canale solo, lo spiega", v2.lbl_status.text())
    print(f"TUTTI I {len(PASSED)} TEST DI «CANALI INSIEME» SUPERATI")
    print("screenshot:", TMP)
    del gui, app


if __name__ == "__main__":
    main()
    os._exit(0)
