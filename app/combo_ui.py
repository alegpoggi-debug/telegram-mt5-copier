"""Pagina «🧩 Canali insieme» del Radar: i gruppi di canali che, copiati insieme, avrebbero funzionato meglio."""
from __future__ import annotations

import datetime as dt
import threading

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QHBoxLayout, QHeaderView, QScrollArea, QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget)

from . import combo, gui, radar
from .optimizer_ui import CompareChart

COLORS = {"insieme": "#3987e5", "guadagno": "#d95926", "tranquilla": "#199e70", "migliore": "#898781"}
TITLES = {"insieme": "★ Lavorano meglio insieme", "guadagno": "💰 Più guadagno", "tranquilla": "😌 Più tranquilla"}


def _money(v, ccy, in_money=True):
    if not in_money:
        return f"{v:+,.0f} punti".replace(",", ".")
    sym = {"EUR": "€", "USD": "$", "GBP": "£"}.get(ccy, ccy)
    return ("+" if v >= 0 else "−") + f"{abs(v):,.0f} {sym}".replace(",", ".")


def reports_for(engine) -> list:
    """Le analisi del Radar di tutti i canali osservati (e di quelli copiati che hanno un'analisi)."""
    s = engine.settings.get()
    ids = [int(c["id"]) for c in s.get("radar_channels", []) if c.get("id") is not None]
    ids += [int(c["id"]) for c in s.get("tg_channels", []) if c.get("id") is not None and int(c["id"]) not in ids]
    return [r for r in (radar.load_report(i) for i in ids) if r is not None]


def daily_curve(trades, start, end):
    ev = sorted((t[1], t[2]) for t in trades if start <= t[0] < end)
    pts, cum, k = [], 0.0, 0
    for d in range(int(start) // 86400 * 86400, int(end) + 86400, 86400):
        while k < len(ev) and ev[k][0] < d + 86400:
            cum += ev[k][1]
            k += 1
        pts.append((d, round(cum, 2)))
    return pts


class ComboView(QWidget):
    """Al posto del Radar, con «← Torna al Radar»."""

    def __init__(self, engine, lot, commission, on_back=None):
        super().__init__()
        self.engine, self.lot, self.commission, self.on_back = engine, lot, commission, on_back
        self.result = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        top = QHBoxLayout()
        self.btn_back = gui._btn("←  Torna al Radar", lambda: self.on_back and self.on_back(), "ghost")
        top.addWidget(self.btn_back)
        top.addWidget(gui._label("Canali insieme", "h1"), 1)
        self.btn_redo = gui._btn("Ricalcola", lambda: self.start())
        top.addWidget(self.btn_redo)
        lay.addLayout(top)
        lay.addWidget(gui._label(
            "Mette insieme le operazioni simulate dal Radar dei canali che osservi e cerca i gruppi che, copiati "
            "insieme, avrebbero guadagnato di più rispetto ai cali (quando uno perde, un altro spesso guadagna). "
            "Usa le analisi già fatte: non scarica niente e non apre nessuna operazione.", "muted", wrap=True))
        self.lbl_status = gui._label("Calcolo…", "h2", wrap=True)
        lay.addWidget(self.lbl_status)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.box = QWidget()
        self.box_lay = QVBoxLayout(self.box)
        self.box_lay.setContentsMargins(0, 0, 6, 0)
        self.box_lay.setSpacing(12)
        self.scroll.setWidget(self.box)
        lay.addWidget(self.scroll, 1)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._poll)
        self._job = None
        QTimer.singleShot(0, self.start)

    def start(self):
        if self._job is not None and self._job.is_alive():
            return
        self._clear()
        self.lbl_status.setText("Calcolo…")
        self.lbl_status.show()
        reps = reports_for(self.engine)
        holder = {}

        def work():
            try:
                holder["res"] = combo.analyze(reps, self.lot, self.commission)
            except Exception as e:     # noqa: BLE001
                holder["err"] = str(e)
        self._holder = holder
        self._job = threading.Thread(target=work, daemon=True)
        self._job.start()
        self._timer.start(100)

    def busy(self):
        return self._job is not None and self._job.is_alive()

    def _poll(self):
        if self.busy():
            return
        self._timer.stop()
        if "err" in self._holder:
            self.lbl_status.setText(f"Calcolo non riuscito: {self._holder['err']}")
            return
        self.show_result(self._holder.get("res") or {})

    def _clear(self):
        while self.box_lay.count():
            it = self.box_lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.deleteLater()
            elif it.layout() is not None:
                self._drop_layout(it.layout())

    def _drop_layout(self, lay):
        while lay.count():
            it = lay.takeAt(0)
            if it.widget() is not None:
                it.widget().deleteLater()
            elif it.layout() is not None:
                self._drop_layout(it.layout())

    def show_result(self, res):
        self.result = res
        self._clear()
        notes = []
        if res.get("short"):
            notes.append("Non considerati perché analizzati su un periodo molto più corto degli altri: "
                         + ", ".join(res["short"]) + " (aggiornali nel Radar con lo stesso periodo).")
        if res.get("empty"):
            notes.append("Senza operazioni simulate: " + ", ".join(res["empty"]) + ".")
        if res.get("error"):
            self.lbl_status.setText(res["error"])
            self.lbl_status.show()
            if notes:
                self.box_lay.addWidget(gui._label("\n".join(notes), "muted", wrap=True))
            self.box_lay.addStretch(1)
            return
        self.lbl_status.hide()
        ccy, money = res["currency"], res["money"]
        a = dt.datetime.fromtimestamp(res["start"], dt.timezone.utc).strftime("%d/%m/%Y")
        b = dt.datetime.fromtimestamp(res["end"], dt.timezone.utc).strftime("%d/%m/%Y")
        n = len(res["channels"])
        info = (f"Periodo comune a tutti i canali: dal {a} al {b} · {n} canali · {len(res['combos'])} gruppi provati"
                + (f" · {self.lot:g} lotti per posizione" if money else ""))
        self.box_lay.addWidget(gui._label(info + ("\n" + "\n".join(notes) if notes else ""), "muted", wrap=True))
        picks = res.get("picks") or {}
        best = res["best_single"]
        if not picks:
            self.box_lay.addWidget(gui._label(
                "Nessun gruppo di canali guadagna in entrambe le metà del periodo: meglio non copiarli insieme. "
                f"Da solo, il canale migliore è «{best['names'][0]}».", "h2", wrap=True))
        # grafico: i gruppi proposti e il miglior canale da solo
        by_id = {c["id"]: c for c in (combo.channel_data(r, self.lot, self.commission) for r in reports_for(self.engine))}
        series = []
        for key, r in list(picks.items()) + [("migliore", best)]:
            tr = [t for i in r["ids"] for t in by_id.get(i, {}).get("trades", [])]
            label = {"insieme": "Insieme", "guadagno": "Più guadagno", "tranquilla": "Più tranquilla"}.get(
                key, f"Da solo: {best['names'][0]}"[:24])
            series.append((label, COLORS[key], daily_curve(tr, res["start"], res["end"])))
        card, cl = gui._card(margins=12)
        cl.addWidget(gui._label("GUADAGNO NEL TEMPO", "section"))
        self.chart = CompareChart()
        self.chart.set_series(series)
        cl.addWidget(self.chart)
        self.box_lay.addWidget(card)
        # le proposte
        row = QHBoxLayout()
        row.setSpacing(10)
        self.cards = {}
        for key in ("insieme", "guadagno", "tranquilla"):
            r = picks.get(key)
            if not r:
                continue
            c, l = gui._card(margins=12, spacing=6)
            l.addWidget(gui._label(TITLES[key], "h2"))
            l.addWidget(gui._label(" + ".join(r["names"]), None, wrap=True))
            l.addWidget(gui._label(f"Guadagno: {_money(r['total'], ccy, money)} (circa {_money(r['per_month'], ccy, money)} "
                                   f"al mese)", None, wrap=True))
            l.addWidget(gui._label(f"Calo massimo: {_money(-r['dd'], ccy, money)}", "muted"))
            l.addWidget(gui._label(f"Mesi in guadagno: {r['pos_months']} su {r['n_months']}", "muted"))
            vs = r["ratio"] / best["ratio"] if best["ratio"] not in (0, float("inf")) and best["ratio"] > 0 else None
            if vs:
                l.addWidget(gui._label(f"Guadagno rispetto al calo: {vs:.1f} volte il miglior canale da solo", "muted",
                                       wrap=True))
            l.addStretch(1)
            self.cards[key] = c
            row.addWidget(c, 1)
        if self.cards:
            self.box_lay.addLayout(row)
        why = combo.explain(res)
        if why:
            self.box_lay.addWidget(gui._label("Perché: " + "; ".join(why) + ".", "muted", wrap=True))
        # tabella: ogni canale da solo e i gruppi migliori
        tcard, tl = gui._card(margins=12)
        tl.addWidget(gui._label("CANALI DA SOLI E GRUPPI MIGLIORI", "section"))
        rows = res["channels"] + res["combos"][:10]
        t = QTableWidget(len(rows), 5)
        t.setHorizontalHeaderLabels(["CANALI", "GUADAGNO", "AL MESE", "CALO MASSIMO", "MESI IN GUADAGNO"])
        for i, r in enumerate(rows):
            vals = [(" + ".join(r["names"]) if len(r["names"]) > 1 else f"{r['names'][0]} (da solo)"),
                    _money(r["total"], ccy, money), _money(r["per_month"], ccy, money), _money(-r["dd"], ccy, money),
                    f"{r['pos_months']} su {r['n_months']}"]
            for j, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if j:
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if j in (1, 2):
                    it.setForeground(QColor(gui.TEXT if r["total"] >= 0 else gui.RED))
                t.setItem(i, j, it)
        t.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for j in range(1, 5):
            t.horizontalHeader().setSectionResizeMode(j, QHeaderView.ResizeToContents)
        t.verticalHeader().hide()
        t.setEditTriggers(QTableWidget.NoEditTriggers)
        t.setMinimumHeight(min(420, 34 * (len(rows) + 1)))
        self.table = t
        tl.addWidget(t)
        self.box_lay.addWidget(tcard)
        self.box_lay.addWidget(gui._label(
            "Sono stime sul passato, con le impostazioni di ogni canale e lo stesso lotto per tutti. Copiando più canali "
            "ci sono più operazioni aperte insieme: controlla «Massimo operazioni aperte» in Impostazioni → Trading. "
            "Per copiarli accendi «Copia» accanto ai canali in Impostazioni → Telegram.", "muted", wrap=True))
        self.box_lay.addStretch(1)
