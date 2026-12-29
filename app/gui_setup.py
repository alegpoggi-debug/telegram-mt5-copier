"""Le pagine «Setup» e «Tecnica di Mo» delle Impostazioni, e il cambio veloce dalla schermata principale (3.95)."""
from __future__ import annotations

import datetime as dt
import html
import re
import threading

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QInputDialog, QLineEdit, QMenu, QMessageBox, QPlainTextEdit, QVBoxLayout, QWidget)

from .gui import AMBER, BG, BORDER, FAINT, GOLD_DK, GREEN, MUTED, RED, SURFACE, TEXT, _btn, _busy, _card, _label, _pill
from .setups import changes
from .study import DO


def esc(x) -> str:
    return html.escape(str(x), False)


def clear(lay):
    while lay.count():
        it = lay.takeAt(0)
        if it.widget() is not None:
            it.widget().hide()
            it.widget().deleteLater()
        elif it.layout() is not None:
            clear(it.layout())


def in_engine(engine, fn):
    """Esegue nel thread del motore: i trade aperti si toccano solo da lì."""
    async def job():
        return fn()
    if engine.loop is not None and engine.loop.is_running():
        return engine.call(job(), timeout=20)
    return fn()


def choose(parent, engine, i: int, who: str = "mo") -> bool:
    """Cambia setup dal Mac: fa vedere cosa diventa diverso e chiede conferma."""
    ss = engine.setups
    r = ss.row(i) if i else None
    d = ss.diff(i, who)
    rows = d[:14] + ([f"…e altre {len(d) - 14} cose"] if len(d) > 14 else [])
    box = QMessageBox(parent)
    box.setWindowTitle("Cambia setup")
    box.setTextFormat(Qt.RichText)
    box.setText(f"<b>{esc(r['name']) if r else 'Lo stesso setup di Mo'}</b>{' per achustle' if who == 'hustle' else ''}<br><br>"
                + ("<br>".join(rows) or "Non cambia niente: sono uguali."))
    yes = box.addButton("Sì, cambia", QMessageBox.AcceptRole)
    box.addButton("Annulla", QMessageBox.RejectRole)
    box.exec()
    if box.clickedButton() is not yes:
        return False
    said = _busy(lambda: in_engine(engine, lambda: ss.use(i, who)))
    engine.ui.on_log(re.sub(r"<[^>]+>", "", said.split("\n")[-1]), "info")
    return True


def menu(parent, engine, button):
    """Il menu della schermata principale."""
    m, ss = QMenu(parent), engine.setups
    two = ss.now()["two"]
    if two:
        m.addSection("Per Mo")
    for r in ss.view():
        a = m.addAction(r["name"])
        a.setCheckable(True)
        a.setChecked(r["mo"])
        if not r["mo"]:
            a.triggered.connect(lambda _c=False, i=r["id"]: choose(parent, engine, i))
    if two:
        m.addSection("Per achustle")
        for i, name, on in [(0, "Lo stesso di Mo", ss.hustle is None)] + [(r["id"], r["name"], r["hustle"]) for r in ss.view()]:
            a = m.addAction(name)
            a.setCheckable(True)
            a.setChecked(on)
            if not on:
                a.triggered.connect(lambda _c=False, i=i: choose(parent, engine, i, "hustle"))
    m.addSeparator()
    m.addAction("Crea e modifica…", lambda: parent.open_settings("Setup"))
    m.exec(button.mapToGlobal(button.rect().bottomLeft()))


# ============================================================================ scrivere a parole cosa cambiare
class Words(QWidget):
    """Una frase → cosa ha capito Claude → «Sì, va bene». base() = il setup da cambiare, changed(data) = confermato."""
    ready = Signal(dict)

    def __init__(self, engine, base, changed, tip: str):
        super().__init__()
        self.engine, self.base, self.changed, self.hint, self.data, self.busy, self.gen = engine, base, changed, "", None, False, 0
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        self.about = _label("", "muted", wrap=True)
        self.about.hide()
        lay.addWidget(self.about)
        self.text = QPlainTextEdit()
        self.text.setPlaceholderText(tip)
        self.text.setFixedHeight(70)
        self.text.setTabChangesFocus(True)
        self.text.setStyleSheet(f"background:{BG}; border:1px solid {BORDER}; border-radius:8px; padding:6px;")
        lay.addWidget(self.text)
        row = QHBoxLayout()
        self.say = _label("", "muted", wrap=True)
        self.say.setTextFormat(Qt.RichText)
        row.addWidget(self.say, 1)
        self.go = _btn("Manda a Claude", self.send, "primary")
        row.addWidget(self.go, 0, Qt.AlignTop)
        lay.addLayout(row)
        self.plan = QWidget()
        pl = QVBoxLayout(self.plan)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.addWidget(_label("HO CAPITO COSÌ", "section"))
        self.lines = _label("", wrap=True)
        self.lines.setTextFormat(Qt.RichText)
        pl.addWidget(self.lines)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(_btn("Annulla", self.reset))
        row.addWidget(_btn("Sì, va bene", self.yes, "primary"))
        pl.addLayout(row)
        lay.addWidget(self.plan)
        self.plan.hide()
        self.ready.connect(self._got)

    def moment(self, text: str, hint: str):
        """Di quale momento del trade si parla."""
        self.hint = hint
        self.about.setText(text)
        self.about.setVisible(bool(text))
        self.text.setFocus()

    def reset(self):
        self.data = None
        self.plan.hide()
        self.say.setText("")

    def pending(self) -> bool:
        return self.data is not None or self.busy or bool(self.text.toPlainText().strip())

    def send(self):
        text, base = self.text.toPlainText().strip(), self.base()
        if not text or self.busy or base is None:
            return
        self.reset()
        self.busy, self.gen = True, self.gen + 1
        self.go.setEnabled(False)
        self.say.setText("Claude sta leggendo…")
        gen, hint = self.gen, self.hint

        def work():
            try:
                p = self.engine.call(self.engine.rules.plan(text, base, hint), timeout=90)
            except Exception as e:      # noqa: BLE001
                p = {"say": f"Non ha funzionato, non ho cambiato niente. {e}"}
            try:
                self.ready.emit(dict(p, gen=gen))
            except RuntimeError:        # la pagina è già stata chiusa
                pass
        threading.Thread(target=work, daemon=True).start()

    def _got(self, p):
        self.busy = False
        self.go.setEnabled(True)
        if p.get("gen") != self.gen:
            return
        if "say" in p:                  # «capo» lo dice solo il bot
            say = re.sub(r",\s*capo\b", "", re.sub(r"^\s*capo\s*[,:]?\s*", "", p["say"], flags=re.I), flags=re.I)
            self.say.setText(esc(say[:1].upper() + say[1:]))
            return
        self.say.setText("")
        self.data = p["data"]
        self.lines.setText("<br>".join(p["lines"] + [f"ℹ️ {x}" for x in p["notes"]]))
        self.plan.show()

    def yes(self):
        data = self.data
        if data is None:
            return
        self.reset()
        self.text.clear()
        self.moment("", "")
        self.changed(data)
        self.say.setText(_pill(GREEN, "Fatto."))


# ============================================================================ pagina «Setup»
class SetupPage:
    """I setup salvati: usarli, crearli, cambiarli a parole, copiarli, toglierli."""

    def __init__(self, dialog):
        self.d, self.eng, self.ss = dialog, dialog.engine, dialog.engine.setups
        self.widget, lay = dialog._page("Setup", "Ogni setup è un insieme di impostazioni e regole con un nome. Lo cambi da qui, dalla schermata "
                                                 "principale, dal bot (scrivi «setup») o dal telefono.")
        c, self.box = _card(spacing=14)
        lay.addWidget(c)
        row = QHBoxLayout()
        row.addWidget(_btn("Nuovo setup", self.new, "primary"))
        row.addStretch(1)
        lay.addLayout(row)
        self.edit_card, el = _card(spacing=12)
        self.edit_title = _label("", "h2")
        self.edit_rules = _label("", "muted", wrap=True)
        self.edit_rules.setTextFormat(Qt.RichText)
        el.addWidget(self.edit_title)
        el.addWidget(self.edit_rules)
        self.words = Words(self.eng, self._base, self._changed, "Per esempio: usa 0,01 lotti e copia solo il TP1")
        el.addWidget(self.words)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(_btn("Ho finito", self._done))
        el.addLayout(row)
        lay.addWidget(self.edit_card)
        self.edit_card.hide()
        lay.addWidget(_label("Il setup in uso si cambia come sempre, nelle pagine Trading e Regole: quello che cambi resta dentro quel setup. "
                             "Conto reale, modalità prova, canali e rapporto minimo di achustle non cambiano mai con un setup. "
                             "I trade già aperti finiscono con il setup con cui sono nati.", "muted", wrap=True))
        lay.addStretch(1)
        self.editing, self.seen, self.main = None, None, self.ss.main
        self.timer = QTimer(self.widget)           # si può cambiare anche dal bot o dal telefono
        self.timer.timeout.connect(self.draw)
        self.timer.start(1500)
        self.draw()

    def draw(self):
        view, two = self.ss.view(), self.ss.now()["two"]
        if self.ss.main != self.main:
            self.main = self.ss.main
            if self.editing == self.main:
                self._done()
            self.d.took_setup()
        if (view, two) == self.seen:
            return
        self.seen = (view, two)
        clear(self.box)
        self.box.addWidget(_label("I TUOI SETUP", "section"))
        for r in view:
            w = QWidget()
            wl = QHBoxLayout(w)
            wl.setContentsMargins(0, 0, 0, 0)
            wl.setSpacing(12)
            txt = QVBoxLayout()
            txt.setSpacing(2)
            used = "Mo e achustle" if r["mo"] and two and self.ss.hustle is None else " e ".join(
                ["Mo"] * r["mo"] + ["achustle"] * (r["hustle"] and two))
            name = _label(f"<b>{esc(r['name'])}</b>" + (f"&nbsp;&nbsp;{_pill(GREEN, 'in uso' + (f' per {used}' if two else ''))}" if used else ""))
            name.setTextFormat(Qt.RichText)
            txt.addWidget(name)
            txt.addWidget(_label(r["about"].replace(".", ","), "muted", wrap=True))
            wl.addLayout(txt, 1)
            if not r["mo"]:
                wl.addWidget(_btn("Usa per Mo" if two else "Usa", lambda _c=False, i=r["id"]: self.use(i)))
            if two and not r["hustle"] and not (r["mo"] and self.ss.hustle is None):
                wl.addWidget(_btn("Usa per achustle", lambda _c=False, i=0 if r["mo"] else r["id"]: self.use(i, "hustle")))
            more = _btn("⋯", lambda _c=False: None, "ghost")
            more.setToolTip("Modifica, rinomina, copia, togli")
            more.clicked.connect(lambda _c=False, r=r, b=more: self.more(r, b))
            wl.addWidget(more)
            self.box.addWidget(w)

    def use(self, i, who="mo"):
        if self.d.has_unsaved() and who == "mo":
            QMessageBox.information(self.d, "Setup", "Nella pagina Trading hai delle modifiche non salvate: prima premi «Salva» o «Annulla».")
            return
        if choose(self.d, self.eng, i, who):
            self.draw()

    def more(self, r, button):
        m = QMenu(self.d)
        m.addAction("Modifica a parole…", lambda: self.edit(r["id"]))
        m.addAction("Rinomina…", lambda: self.rename(r))
        m.addAction("Fai una copia…", lambda: self.new(r["id"]))
        if not r["mo"] and not r["hustle"]:
            m.addAction("Togli", lambda: self.remove(r))
        m.exec(button.mapToGlobal(button.rect().bottomLeft()))

    def _name(self, title, start="", i=None) -> str | None:
        while True:
            name, ok = QInputDialog.getText(self.d, title, "Nome del setup:", QLineEdit.Normal, start)
            if not ok:
                return None
            bad = self.ss.name_problem(name, i)
            if not bad:
                return name
            QMessageBox.information(self.d, title, bad)
            start = name

    def new(self, copy_of=None):
        i = copy_of if isinstance(copy_of, int) and not isinstance(copy_of, bool) else self.ss.main
        name = self._name("Nuovo setup")
        if name:
            r = self.ss.create(name, self.ss.sets(i), self.ss.rules(i))
            self.draw()
            self.edit(r["id"])

    def rename(self, r):
        name = self._name("Rinomina", r["name"], r["id"])
        if name:
            self.ss.rename(r["id"], name)
            self.draw()

    def remove(self, r):
        if QMessageBox.question(self.d, "Togli setup", f"Tolgo il setup «{r['name']}»? Le impostazioni in uso non cambiano.") == QMessageBox.Yes:
            bad = self.ss.remove(r["id"])
            if bad:
                QMessageBox.information(self.d, "Setup", bad)
            if self.editing == r["id"]:
                self._done()
            self.draw()

    # ---- modificare un setup che non è in uso
    def edit(self, i):
        if i == self.ss.main:                      # quello in uso si cambia nelle pagine di sempre
            self.d.nav.setCurrentRow(self.d.PAGES.index("Regole"))
            return
        self.editing = i
        self.words.reset()
        self._title()
        self.edit_card.show()
        self.words.text.setFocus()

    def _title(self):
        r = self.ss.row(self.editing)
        self.edit_title.setText(f"Modifica «{r['name']}»")
        rows = ["Scrivi cosa vuoi cambiare in questo setup. Quello in uso adesso non si tocca."]
        rows += [f"📏 {esc(self.eng.rules.text(x))}" for x in self.ss.rules(self.editing)]
        self.edit_rules.setText("<br>".join(rows))

    def _base(self):
        i = self.editing
        return {"sets": self.ss.sets(i), "rules": self.ss.rules(i)} if self.ss.row(i) and i != self.ss.main else None

    def _changed(self, data):
        base = self._base()
        if base is None:
            return
        self.ss.edit(self.editing, self.eng.rules.change(base, data))
        self._title()
        self.draw()

    def _done(self):
        self.editing = None
        self.words.reset()
        self.words.text.clear()
        self.edit_card.hide()


# ============================================================================ il trade tipico sul grafico
class Strip(QWidget):
    """Le candele di un trade con i passi numerati, l'entrata, lo SL e i TP."""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(300)
        self.ex, self.steps, self.bars = None, [], []

    def show_trade(self, ex: dict, steps: list[dict]):
        self.ex, self.steps = ex, steps
        end = max([x["t"] for x in steps], default=ex["start"]) + 900
        src = [b for b in ex["bars"] if ex["start"] - 1200 <= b[0] <= end] or ex["bars"]
        n = max(1, -(-len(src) // 110))             # al massimo un centinaio di candele, unendo quelle vicine
        self.bars = [(g[0][0], g[0][1], max(x[2] for x in g), min(x[3] for x in g), g[-1][4]) for g in (src[i:i + n] for i in range(0, len(src), n))]
        self.update()

    def paintEvent(self, _e):
        if not self.bars:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        ex, w, h = self.ex, self.width() - 92.0, self.height() - 26.0
        prices = [b[2] for b in self.bars] + [b[3] for b in self.bars] + [ex["fill"], ex["sl"]] + [x for x in ex["tps"] if x <= max(b[2] for b in self.bars) * 1.002]
        lo, hi = min(prices), max(prices)
        room = (hi - lo) * 0.08 or 1
        lo, hi = lo - room, hi + room

        def y(v):
            return 6 + (hi - v) / (hi - lo) * (h - 12)
        step = w / len(self.bars)

        def x(t):
            i = 0
            for j, b in enumerate(self.bars):
                if b[0] <= t:
                    i = j
            return (i + 0.5) * step
        font = QFont(self.font())
        font.setPixelSize(12)
        p.setFont(font)
        for v, name, col in [(ex["fill"], "Entrata", TEXT), (ex["sl"], "SL", RED)] + [(t, f"TP{i}", GREEN) for i, t in enumerate(ex["tps"], 1)]:
            if not lo <= v <= hi:
                continue
            p.setPen(QPen(QColor(col), 1, Qt.SolidLine if name == "Entrata" else Qt.DashLine))
            p.drawLine(QPointF(0, y(v)), QPointF(w, y(v)))
            p.drawText(QRectF(w + 6, y(v) - 9, 86, 18), Qt.AlignVCenter | Qt.AlignLeft, f"{name} {v:.1f}".replace(".", ","))
        for i, b in enumerate(self.bars):
            c, up = (i + 0.5) * step, b[4] >= b[1]
            col = QColor(GREEN if up else RED)
            p.setPen(QPen(col, 1))
            p.drawLine(QPointF(c, y(b[2])), QPointF(c, y(b[3])))
            top, bot = y(max(b[1], b[4])), y(min(b[1], b[4]))
            p.fillRect(QRectF(c - step * 0.32, top, max(1.0, step * 0.64), max(1.0, bot - top)), col)
        used: list[QPointF] = []
        font.setBold(True)
        p.setFont(font)
        for n, st in enumerate(self.steps, 1):
            c = QPointF(x(st["t"]), y(min(hi, max(lo, st["price"]))))
            while any(abs(c.x() - u.x()) < 20 and abs(c.y() - u.y()) < 20 for u in used) and c.y() > 14:
                c.setY(c.y() - 21)
            used.append(c)
            p.setPen(QPen(QColor(SURFACE), 2))
            p.setBrush(QColor(GOLD_DK if st["said"] else MUTED))
            p.drawEllipse(c, 10, 10)
            p.setPen(QColor(SURFACE))
            p.drawText(QRectF(c.x() - 10, c.y() - 10, 20, 20), Qt.AlignCenter, str(n))
        p.setFont(self.font())
        p.setPen(QColor(FAINT))
        for i in range(0, len(self.bars), max(1, len(self.bars) // 5)):
            p.drawText(QRectF(max(0.0, i * step + step / 2 - 20), h + 4, 60, 18), Qt.AlignLeft, dt.datetime.fromtimestamp(self.bars[i][0]).strftime("%H:%M"))
        p.end()


# ============================================================================ pagina «Tecnica di Mo»
class StudyPage:
    HINT = {"take": "MOMENT HE MEANS: when Mo says to take some profits.", "breakeven": "MOMENT HE MEANS: when Mo says stop at breakeven.",
            "close": "MOMENT HE MEANS: when Mo says to close everything.", "close_worst": "MOMENT HE MEANS: when Mo says to close the worst entries.",
            "add": "MOMENT HE MEANS: when Mo adds an entry.", "move_sl": "MOMENT HE MEANS: when Mo moves the stop.",
            "move_tp": "MOMENT HE MEANS: when Mo moves a target.", "signal": "MOMENT HE MEANS: when a new signal opens (lots, targets, extra entries).",
            "hold": "MOMENT HE MEANS: when Mo says to keep the rest running."}

    def __init__(self, dialog):
        self.d, self.eng, self.st = dialog, dialog.engine, dialog.engine.study
        self.widget, lay = dialog._page("Tecnica di Mo", "Claude legge i messaggi vecchi di Mo insieme al grafico dell'oro e cerca lo schema che segue nei trade. "
                                                         "Poi tu lo correggi e lo salvi come setup. Qui non si apre e non si chiude niente.")
        c, l1 = _card(spacing=12)
        row = QHBoxLayout()
        row.addWidget(_label("Quanto indietro guardo"))
        self.weeks = QComboBox()
        for n, name in ((1, "Ultima settimana"), (2, "Ultime 2 settimane"), (4, "Ultime 4 settimane"), (8, "Ultime 8 settimane")):
            self.weeks.addItem(name, n)
        self.weeks.setCurrentIndex(2)
        row.addWidget(self.weeks)
        row.addStretch(1)
        self.go = _btn("Studia Mo", self.start, "primary")
        row.addWidget(self.go)
        l1.addLayout(row)
        self.state = _label("Servono qualche minuto e un po' del tuo abbonamento Claude: si fa una volta ogni tanto. Intanto i segnali si copiano come sempre.",
                            "muted", wrap=True)
        self.state.setTextFormat(Qt.RichText)
        l1.addWidget(self.state)
        lay.addWidget(c)
        self.found, self.f = _card(spacing=12)
        lay.addWidget(self.found)
        self.trade, t = _card(spacing=12)
        t.addWidget(_label("UN SUO TRADE TIPICO, CON IL TUO SETUP", "section"))
        self.when = _label("", "muted", wrap=True)
        t.addWidget(self.when)
        self.strip = Strip()
        t.addWidget(self.strip)
        self.rows = QVBoxLayout()
        self.rows.setSpacing(12)
        t.addLayout(self.rows)
        self.end = _label("", wrap=True)
        t.addWidget(self.end)
        lay.addWidget(self.trade)
        self.fix, x = _card(spacing=12)
        x.addWidget(_label("COME LO VUOI TU", "section"))
        x.addWidget(_label("Premi «Cambia» su un passo, oppure scrivi qui. L'esempio sopra si rifà subito con la tua modifica.", "muted", wrap=True))
        self.words = Words(self.eng, lambda: self.st.data.get("draft"), self._changed,
                           "Per esempio: qui chiudi le entrate più alte, e se resta un livello solo dividi per due")
        x.addWidget(self.words)
        self.diff = _label("", wrap=True)
        self.diff.setTextFormat(Qt.RichText)
        x.addWidget(self.diff)
        row = QHBoxLayout()
        self.name = QLineEdit("Tecnica Mo")
        self.name.setMaxLength(40)
        row.addWidget(_label("Nome"))
        row.addWidget(self.name, 1)
        row.addWidget(_btn("Salva come setup", lambda: self.keep(False)))
        row.addWidget(_btn("Salva e usa adesso", lambda: self.keep(True), "primary"))
        x.addLayout(row)
        self.saved = _label("", "muted", wrap=True)
        self.saved.setTextFormat(Qt.RichText)
        x.addWidget(self.saved)
        lay.addWidget(self.fix)
        lay.addStretch(1)
        self.ver = None
        self.timer = QTimer(self.widget)
        self.timer.timeout.connect(self.tick)
        self.timer.start(700)
        self.tick()

    def start(self):
        if self.st.running:
            self.st.stop()
            return
        why = self.st.start(self.weeks.currentData())
        if why:
            self.state.setText(_pill(AMBER, esc(why)))
        self.tick()

    def tick(self):
        st = self.st
        if st.running:
            self.state.setText(_pill(AMBER, esc(st.stage)))
        elif st.error and st.ver != self.ver:
            self.state.setText(_pill(RED, esc(st.error)))
        elif st.ver != self.ver and st.data and self.ver is not None:
            self.state.setText(_pill(GREEN, "Ho finito."))
        self.go.setText("Ferma" if st.running else "Studia di nuovo" if st.data else "Studia Mo")
        if st.ver != self.ver and not st.running:
            self.ver = st.ver
            self.draw()

    # ---- quello che ha trovato
    def draw(self):
        d = self.st.data
        for w in (self.found, self.trade, self.fix):
            w.setVisible(bool(d))
        if not d:
            return
        clear(self.f)
        sc, words = d["scheme"], d["words"]
        self.f.addWidget(_label("LO SCHEMA DI MO", "section"))
        when = dt.datetime.fromtimestamp(d["t"]).strftime("%d/%m alle %H:%M")
        if sc["clear"]:
            head = f"Lo segue {'in tutti e' if sc['follow'] == sc['good'] else 'in'} {sc['follow']} trade{'' if sc['follow'] == sc['good'] else ' su ' + str(sc['good'])}"
        elif sc["good"] < 5:
            head = f"Solo {sc['good']} trade utili: troppo pochi per dire che è uno schema"
        else:
            head = f"Uno schema fisso non c'è: solo {sc['follow']} trade su {sc['good']} vanno nello stesso ordine"
        self.f.addWidget(_label(head, "h2", wrap=True))
        lost = sc["trades"] - sc["good"]
        self.f.addWidget(_label(f"Studio del {when}: {sc['trades']} trade guardati, {sc['good']} arrivati almeno al TP1"
                                + (f", {lost} no" if lost else "") + ". Lo schema è contato su quelli arrivati al TP1."
                                + (f" Altri {d['skipped']} li ho saltati: mancavano le candele o il prezzo non è mai arrivato all'entrata." if d.get("skipped") else ""), "muted", wrap=True))
        if words.get("how"):
            self.f.addWidget(_label(esc(words["how"]), wrap=True))
        for title, rows in (("Di solito", sc["usual"]), ("Qualche volta", sc["some"])):
            if not rows:
                continue
            self.f.addWidget(_label(title.upper(), "section"))
            for x in rows:
                gain = f"{abs(x['gain']):g}".replace(".", ",")
                at = (f"dopo circa {x['min']} minuti" if x["min"] else "quasi subito") + f", con il prezzo {gain} dollari {'a favore' if x['gain'] >= 0 else 'contro'}" + (
                    f", dopo il TP{x['tp']}" if x["tp"] else "")
                text = words["steps"].get(x["kind"]) or ""
                lb = _label(f"<b>{esc(DO[x['kind']][:1].upper() + DO[x['kind']][1:])}</b>: in {x['n']} trade su {x['of']}, {at}."
                            + (f"<br><span style='color:{MUTED}'>{esc(text)}</span>" if text else ""), wrap=True)
                lb.setTextFormat(Qt.RichText)
                self.f.addWidget(lb)
        if words.get("odd"):
            self.f.addWidget(_label("ECCEZIONI", "section"))
            for x in words["odd"]:
                self.f.addWidget(_label(esc(x), wrap=True))
        self.draw_trade()

    def draw_trade(self):
        d = self.st.data
        ex, res = d.get("example"), self.st.sim()
        self.trade.setVisible(bool(ex and res))
        clear(self.rows)
        if ex and res:
            day = dt.datetime.fromtimestamp(ex["start"]).strftime("%d/%m alle %H:%M")
            self.when.setText(f"È un trade vero di Mo, del {day}" + ("" if ex.get("typical") else " (nessuno segue tutto lo schema: questo è il più vicino)")
                              + ". Lo rifaccio con il setup che stai preparando.")
            self.strip.show_trade(ex, res["steps"])
            for n, st in enumerate(res["steps"], 1):
                w = QWidget()
                wl = QHBoxLayout(w)
                wl.setContentsMargins(0, 0, 0, 0)
                wl.setSpacing(12)
                clock = dt.datetime.fromtimestamp(st["t"]).strftime("%H:%M")
                said = " ".join(st["said"].split())
                left, price = f"{st['left']:g}".replace(".", ","), f"{st['price']:.1f}".replace(".", ",")
                lb = _label(f"<b>{n}. {esc(st['mine'])}</b><br><span style='color:{MUTED}'>{clock}, oro a {price}"
                            + (f" · Mo: «{esc(said[:120])}{'…' if len(said) > 120 else ''}»" if said else " · da solo")
                            + f" · {'restano ' + left + ' lotti' if st['left'] else 'non resta niente aperto'}</span>", wrap=True)
                lb.setTextFormat(Qt.RichText)
                wl.addWidget(lb, 1)
                if st["kind"] in self.HINT:
                    wl.addWidget(_btn("Cambia", lambda _c=False, n=n, s=st: self.change(n, s)), 0, Qt.AlignTop)
                self.rows.addWidget(w)
            won = f"{res['won']:+.2f}".replace(".", ",")
            self.end.setText(res["skipped"] or f"In questo esempio finirebbe a {won} dollari, senza contare spread e commissioni. È un trade solo: serve a vedere "
                                               "come si comporta il setup, non a dire quanto guadagna.")
        ss = self.eng.setups
        base = d["draft"]
        rows = changes(ss.sets(ss.main), base["sets"])
        have = {self.eng.rules.text(r) for r in self.eng.rules.rows}
        rows += [f"📏 {esc(x)}" for x in map(self.eng.rules.text, base["rules"]) if x not in have]
        self.diff.setText("<b>Cosa cambia rispetto a quello che usi adesso</b><br>" + ("<br>".join(rows) or "Niente: le tue impostazioni seguono già il suo modo di fare."))

    def change(self, n, st):
        self.words.moment(f"Passo {n}: {st['mine']}", self.HINT[st["kind"]] + "\n")

    def _changed(self, data):
        self.st.change(data)
        self.ver = self.st.ver
        self.draw_trade()

    def keep(self, use: bool):
        ss, name = self.eng.setups, self.name.text()
        old = ss.find(name) if ss.name_problem(name) else None
        bad = ss.name_problem(name)
        if bad:
            self.saved.setText(_pill(AMBER, esc(bad + (" Scrivine un altro." if old else ""))))
            return
        if use and self.d.has_unsaved():
            self.saved.setText(_pill(AMBER, "Nella pagina Trading hai delle modifiche non salvate: prima salvale."))
            return
        base = self.st.data["draft"]
        r = ss.create(name, base["sets"], base["rules"])
        self.saved.setText(_pill(GREEN, f"Salvato come «{esc(r['name'])}». Lo trovi in Setup, sul bot e sul telefono."))
        if use and choose(self.d, self.eng, r["id"]):
            self.saved.setText(_pill(GREEN, f"Salvato e in uso: «{esc(r['name'])}»."))
            self.d.setup_page.draw()
