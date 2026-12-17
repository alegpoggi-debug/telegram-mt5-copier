"""Interfaccia grafica (PySide6): finestra principale + impostazioni essenziali."""
from __future__ import annotations

import datetime as dt
import html
import threading
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRectF, QSize, Qt, QTime, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QDesktopServices, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractButton, QAbstractItemView, QApplication, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFrame,
    QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
    QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSpinBox, QSplitter, QStackedWidget, QTableWidget,
    QTableWidgetItem, QTextEdit, QTimeEdit, QToolButton, QMenu, QVBoxLayout, QWidget,
)

from . import updater
from .bridge import find_common_files_dir
from .mt5_install import install_ea
from .settings import CHANNEL_KEYS

# ----------------------------------------------------------------------------- palette (marmo nero e oro)
BG, SURFACE, SURFACE2, BORDER = "#0f0e0c", "#1b1915", "#262119", "#3d3426"
TEXT, MUTED, FAINT = "#f2ebdf", "#b3a68f", "#7d7262"
GREEN, RED, AMBER, BLUE = "#45c27f", "#e8695e", "#e3ac3e", "#6aa6f0"
GOLD, GOLD_HI, GOLD_DK = "#c9a24f", "#f0d79a", "#dcb867"   # GOLD_DK: l'oro delle scritte (chiaro sul nero)
CARD = "rgba(22, 20, 17, 220)"              # carte leggermente trasparenti: sotto si intravede il marmo
GOLD_LINE = "rgba(201, 162, 79, 115)"
GOLD_GRAD = f"qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #c9a14e, stop:0.45 {GOLD_HI}, stop:1 #a87c2c)"
SERIF = '"Didot", "Bodoni 72", "Playfair Display", "Georgia", serif'

LOG_COLORS = {"msg": "#c9bda8", "ai": BLUE, "trade": GOLD_DK, "ok": GREEN, "warn": AMBER, "error": RED, "info": MUTED}

STYLE = f"""
* {{ font-size: 13px; }}
QWidget {{ color: {TEXT}; background: transparent; }}
QMainWindow, QDialog {{ background: {BG}; }}
QFrame#card {{ background: {CARD}; border: 1px solid {GOLD_LINE}; border-radius: 14px; }}
QFrame#banner {{ background: {SURFACE2}; border: 1px solid {GOLD_LINE}; border-radius: 10px; }}
QLabel#h1 {{ font-family: {SERIF}; font-size: 22px; font-weight: 700; color: {TEXT}; }}
QLabel#h2 {{ font-size: 15px; font-weight: 600; color: {TEXT}; }}
QLabel#section {{ color: {GOLD_DK}; font-size: 11px; font-weight: 700; letter-spacing: 2px; }}
QLabel#muted {{ color: {MUTED}; font-size: 12px; }}
QLabel#pill {{ background: {CARD}; border: 1px solid {GOLD_LINE}; border-radius: 11px; padding: 3px 10px; font-size: 12px; }}
QTextEdit, QPlainTextEdit {{ background: transparent; border: none; }}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QTimeEdit {{
  background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px; padding: 6px 8px; min-height: 18px; }}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QTimeEdit:focus {{ border-color: {GOLD}; }}
QComboBox::drop-down {{ border: none; width: 20px; }}
QComboBox {{ min-width: 190px; }}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{ width: 0px; border: none; }}
QToolButton#tpPick {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px; padding: 6px 8px;
  min-width: 174px; min-height: 18px; text-align: left; }}
QToolButton#tpPick:hover {{ border-color: {GOLD}; }}
QToolButton#tpPick::menu-indicator {{ subcontrol-position: right center; right: 6px; }}
QMenu {{ background: {SURFACE}; border: 1px solid {BORDER}; padding: 4px; }}
QMenu::item {{ padding: 6px 22px 6px 22px; border-radius: 6px; }}
QMenu::item:selected {{ background: {SURFACE2}; }}
QComboBox QAbstractItemView {{ background: {SURFACE}; border: 1px solid {BORDER}; selection-background-color: {SURFACE2};
  selection-color: {TEXT}; }}
QPushButton {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px; padding: 6px 14px; }}
QPushButton:hover {{ border-color: {GOLD}; }}
QPushButton#primary {{ background: {GOLD_GRAD}; border: 1px solid #a37a2a; color: #2a1d05; font-weight: 700; }}
QPushButton#primary:hover {{ border-color: {GOLD_DK}; background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
  stop:0 #d4ad58, stop:0.45 #f4dea0, stop:1 #b68934); }}
QPushButton#danger {{ color: {RED}; border-color: #6e3a33; }}
QPushButton#danger:hover {{ background: #3a1e1a; }}
QPushButton#ghost {{ background: transparent; border: none; color: {MUTED}; padding: 6px 8px; }}
QPushButton#ghost:hover {{ color: {GOLD_DK}; }}
QTableWidget {{ background: transparent; border: none; gridline-color: transparent; selection-background-color: #3b3120;
  selection-color: {TEXT}; alternate-background-color: rgba(38, 33, 25, 150); }}
QFrame#tile {{ background: {CARD}; border: 1px solid {GOLD_LINE}; border-top: 2px solid {GOLD}; border-radius: 14px; }}
QLabel#tileValue {{ font-family: {SERIF}; font-size: 24px; font-weight: 700; color: {TEXT}; }}
QLabel#logo {{ background: {GOLD_GRAD}; color: #2a1d05; border-radius: 8px; font-size: 15px; font-weight: 800; }}
QTableWidget::item {{ padding: 4px; border-bottom: 1px solid {BORDER}; }}
QHeaderView::section {{ background: transparent; color: {GOLD_DK}; border: none; border-bottom: 1px solid {GOLD_LINE};
  padding: 6px 4px; font-size: 11px; font-weight: 700; }}
QListWidget#nav {{ background: transparent; border: none; outline: none; }}
QListWidget#nav::item {{ padding: 9px 12px; border-radius: 8px; color: {MUTED}; margin: 1px 0; }}
QListWidget#nav::item:hover {{ color: {TEXT}; }}
QListWidget#nav::item:selected {{ background: {CARD}; color: {GOLD_DK}; border: 1px solid {GOLD_LINE}; font-weight: 600; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 8px; }}
QScrollBar::handle:vertical {{ background: #5c4c32; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QSplitter::handle {{ background: transparent; width: 12px; }}
QToolTip {{ background: {SURFACE}; color: {TEXT}; border: 1px solid {GOLD_LINE}; }}
QMessageBox {{ background: {BG}; }}
"""

MARBLE_PATH = Path(__file__).resolve().parent / "marble.jpg"


class _Marble(QObject):
    """Solo aspetto: disegna il marmo sotto il contenuto delle finestre. Le pagine dentro la finestra
    principale lo disegnano allineato alla finestra, così il fondo resta continuo."""

    def __init__(self):
        super().__init__()
        self.src = None
        self.cache = {}

    def eventFilter(self, w, e):
        if e.type() == QEvent.Paint:
            try:
                self.paint(w)
            except Exception:       # il fondo non deve mai bloccare l'app
                pass
        return False

    def paint(self, w):
        if self.src is None:
            self.src = QPixmap(str(MARBLE_PATH)) if MARBLE_PATH.exists() else QPixmap()
        if self.src.isNull():
            return
        win = w.window()
        dpr = win.devicePixelRatioF() or 1.0
        key = (win.width(), win.height(), dpr)
        pm = self.cache.get(key)
        if pm is None:
            pm = self.src.scaled(int(win.width() * dpr), int(win.height() * dpr),
                                 Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            pm.setDevicePixelRatio(dpr)
            if len(self.cache) > 6:
                self.cache.clear()
            self.cache[key] = pm
        off = w.mapTo(win, QPoint(0, 0)) if w is not win else QPoint(0, 0)
        ox = (pm.width() / dpr - win.width()) / 2 + off.x()
        oy = (pm.height() / dpr - win.height()) / 2 + off.y()
        p = QPainter(w)
        p.drawPixmap(QPointF(-ox, -oy), pm)
        p.end()


_MARBLE = None


def marble(w):
    """Mette il fondo in marmo a una finestra (solo aspetto)."""
    global _MARBLE
    if _MARBLE is None:
        _MARBLE = _Marble()
    w.installEventFilter(_MARBLE)


class UiBridge(QObject):
    """Riceve gli eventi dal motore (altro thread) e li passa all'interfaccia."""
    log_sig = Signal(str, str)
    status_sig = Signal(dict)
    update_sig = Signal(dict)
    alert_sig = Signal(dict)

    def on_log(self, text, level="info"):
        self.log_sig.emit(text, level)

    def on_alert(self, info):
        self.alert_sig.emit(info)

    def on_status(self, st):
        self.status_sig.emit(st)


# ----------------------------------------------------------------------------- piccoli componenti
class _StayOpenMenu(QMenu):
    """Menu che resta aperto quando spunti una voce (per sceglierne più di una)."""
    def mouseReleaseEvent(self, e):
        a = self.activeAction()
        if a is not None and a.isCheckable() and a.isEnabled():
            a.trigger()
            return
        super().mouseReleaseEvent(e)


class TpPicker(QToolButton):
    """«TP da copiare»: menu a tendina con TP1…TP5 da spuntare (tutti, solo i primi 3, solo il TP2…).
    value() = [] se sono tutti (anche TP6, TP7…), altrimenti i numeri scelti."""
    N = 5

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("tpPick")
        self.setPopupMode(QToolButton.InstantPopup)
        self.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.menu_ = _StayOpenMenu(self)
        self.all_act = QAction("Tutti i TP", self.menu_)
        self.all_act.setCheckable(True)
        self.menu_.addAction(self.all_act)
        self.menu_.addSeparator()
        self.acts = []
        for i in range(1, self.N + 1):
            a = QAction(f"TP{i}", self.menu_)
            a.setCheckable(True)
            a.toggled.connect(self._sync)
            self.menu_.addAction(a)
            self.acts.append(a)
        self.all_act.triggered.connect(self._all)
        self.setMenu(self.menu_)
        self.set_value([])

    def _all(self, _on=True):
        for a in self.acts:
            a.blockSignals(True)
            a.setChecked(True)
            a.blockSignals(False)
        self._sync()

    def _sync(self, *_):
        picked = [i for i, a in enumerate(self.acts, 1) if a.isChecked()]
        if not picked:                       # nessuno spuntato non ha senso: torna a «tutti»
            self._all()
            return
        everything = len(picked) == self.N
        self.all_act.blockSignals(True)
        self.all_act.setChecked(everything)
        self.all_act.blockSignals(False)
        if everything:
            self.setText("Tutti i TP")
        elif len(picked) == 1:
            self.setText(f"Solo il TP{picked[0]}")
        else:
            self.setText("TP " + ", ".join(str(i) for i in picked))

    def value(self) -> list[int]:
        picked = [i for i, a in enumerate(self.acts, 1) if a.isChecked()]
        return [] if len(picked) == self.N else picked

    def set_value(self, pick, max_tps=0):
        pick = [int(x) for x in (pick or []) if str(x).isdigit() and 1 <= int(x) <= self.N]
        if not pick and max_tps:             # impostazione di prima («solo i primi N»)
            pick = list(range(1, min(int(max_tps), self.N) + 1))
        for i, a in enumerate(self.acts, 1):
            a.blockSignals(True)
            a.setChecked(not pick or i in pick)
            a.blockSignals(False)
        self._sync()


class Switch(QAbstractButton):
    """Interruttore on/off minimale."""

    def __init__(self, checked=False, parent=None, color=None):
        super().__init__(parent)
        self.color = color or GOLD
        self.setCheckable(True)
        self.setChecked(bool(checked))
        self.setCursor(Qt.PointingHandCursor)

    def sizeHint(self):
        return QSize(40, 22)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(1, 1, 38, 20)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(self.color if self.isChecked() else BORDER))
        p.drawRoundedRect(r, 10, 10)
        p.setBrush(QColor("#ffffff"))
        x = 20 if self.isChecked() else 3
        p.drawEllipse(QRectF(x, 3, 16, 16))


def _label(text, name=None, wrap=False):
    lbl = QLabel(text)
    if name:
        lbl.setObjectName(name)
    lbl.setWordWrap(wrap)
    return lbl


def _btn(text, slot, kind=None):
    b = QPushButton(text)
    if kind:
        b.setObjectName(kind)
    b.setCursor(Qt.PointingHandCursor)
    b.clicked.connect(slot)
    return b


def _card(margins=16, spacing=10):
    f = QFrame()
    f.setObjectName("card")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(margins, margins, margins, margins)
    lay.setSpacing(spacing)
    return f, lay


def _fit_to_screen(win, w, h):
    """Dimensione desiderata, ma mai più grande dello schermo del Mac."""
    scr = QApplication.primaryScreen()
    if scr is not None:
        g = scr.availableGeometry()
        w, h = min(w, int(g.width() * 0.95)), min(h, int(g.height() * 0.92))
    win.resize(w, h)


def _busy(fn):
    QApplication.setOverrideCursor(Qt.WaitCursor)
    try:
        return fn()
    finally:
        QApplication.restoreOverrideCursor()


def _pill(color, text):
    return f'<span style="color:{color}">●</span>&nbsp; {text}'


# ============================================================================= finestra principale
class MainWindow(QMainWindow):
    def __init__(self, ui: UiBridge, engine):
        super().__init__()
        self.engine = engine
        self.ui = ui
        self.last_status = {}
        self.setWindowTitle(f"Telegram MT5 Copier  ·  v{updater.local_version()}")
        self.setStyleSheet(STYLE)
        marble(self)
        self.setMinimumSize(900, 560)
        if hasattr(engine, "assistant"):       # foto dei grafici per il bot di Telegram
            from .chart import ChartPhotos
            engine.assistant.renderer = self._photos = ChartPhotos()
        _fit_to_screen(self, 1240, 780)

        # ---- intestazione
        logo = QLabel()
        logo.setFixedSize(32, 32)
        icon_path = Path(__file__).resolve().parent / "icon.png"
        pm = QPixmap(str(icon_path)) if icon_path.exists() else QPixmap()
        if not pm.isNull():
            pm.setDevicePixelRatio(2.0)
            logo.setPixmap(pm.scaled(64, 64, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            logo.setText("C")
            logo.setObjectName("logo")
            logo.setAlignment(Qt.AlignCenter)
        title = _label("Copier", "h1")
        self.lbl_tg, self.lbl_mt5 = (_label("", "pill") for _ in range(2))
        self.lbl_mode = _label("", "pill")
        self.btn_pause = _btn("Pausa", self.toggle_pause)
        header = QHBoxLayout()
        header.setSpacing(8)
        header.addWidget(logo)
        header.addSpacing(2)
        header.addWidget(title)
        header.addSpacing(10)
        for w in (self.lbl_tg, self.lbl_mt5):
            header.addWidget(w)
        header.addStretch(1)
        header.addWidget(self.lbl_mode)
        header.addSpacing(6)
        header.addWidget(self.btn_pause)
        header.addWidget(_btn("Impostazioni", lambda: self.open_settings(None), "primary"))

        # ---- avvisi (configurazione / aggiornamento)
        self.setup_box = QFrame()
        self.setup_box.setObjectName("banner")
        sb = QHBoxLayout(self.setup_box)
        sb.setContentsMargins(14, 10, 10, 10)
        self.setup_lbl = _label("", wrap=True)
        self.setup_lbl.setTextFormat(Qt.RichText)
        sb.addWidget(self.setup_lbl, 1)
        sb.addWidget(_btn("Collega Telegram", lambda: self.open_settings("Telegram")))
        sb.addWidget(_btn("Collega MetaTrader", lambda: self.open_settings("MetaTrader")))

        self.update_box = QFrame()
        self.update_box.setObjectName("banner")
        ub = QHBoxLayout(self.update_box)
        ub.setContentsMargins(14, 10, 10, 10)
        self.update_lbl = _label("", wrap=True)
        ub.addWidget(self.update_lbl, 1)
        ub.addWidget(_btn("Aggiorna ora", self.do_update, "primary"))
        self.update_box.hide()

        # ---- riquadri riassuntivi: conto, oggi, operazioni aperte, profitto in corso
        tiles = QHBoxLayout()
        tiles.setSpacing(12)

        def tile(title_text):
            f = QFrame()
            f.setObjectName("tile")
            lay = QVBoxLayout(f)
            lay.setContentsMargins(16, 12, 16, 12)
            lay.setSpacing(2)
            lay.addWidget(_label(title_text, "section"))
            val = _label("—", "tileValue")
            sub = _label("", "muted")
            lay.addWidget(val)
            lay.addWidget(sub)
            tiles.addWidget(f, 1)
            return val, sub
        self.lbl_equity, self.lbl_acc = tile("CONTO")
        self.lbl_pl, self.lbl_pl_sub = tile("OGGI")
        self.lbl_npos, self.lbl_npos_sub = tile("OPERAZIONI APERTE")
        self.lbl_float, self.lbl_float_sub = tile("PROFITTO IN CORSO")
        self.lbl_acc.setText("MetaTrader non collegato")
        self.lbl_pl_sub.setText("dall'inizio della giornata")
        self.lbl_npos.setText("0")
        self.lbl_float_sub.setText("delle operazioni aperte")

        # ---- attività
        act_card, act = _card()
        row = QHBoxLayout()
        row.addWidget(_label("ATTIVITÀ", "section"))
        row.addStretch(1)
        row.addWidget(_btn("Prova un messaggio", lambda: self.open_settings("Prova un messaggio"), "ghost"))
        act.addLayout(row)
        self.log = QTextEdit(readOnly=True)
        act.addWidget(self.log, 1)

        # ---- operazioni aperte
        pos_card, pos = _card()
        pos.addWidget(_label("OPERAZIONI APERTE", "section"))
        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(["TICKET", "SIMBOLO", "TIPO", "LOTTI", "APERTURA", "SL", "TP", "PROFITTO"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setFocusPolicy(Qt.NoFocus)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setDefaultSectionSize(38)
        self.table.cellDoubleClicked.connect(self.open_chart)
        pos.addWidget(self.table, 1)
        self.empty_lbl = _label("Nessuna operazione aperta\n\nQuando arriva un segnale da un canale in Copia, la trovi qui.",
                                "muted", wrap=True)
        self.empty_lbl.setAlignment(Qt.AlignCenter)
        pos.addWidget(self.empty_lbl, 1)
        self.empty_lbl.mouseDoubleClickEvent = lambda _e: self.open_chart(-1)
        actions = QHBoxLayout()
        actions.setSpacing(6)
        actions.addWidget(_label("Selezionate", "muted"))
        actions.addWidget(_btn("Chiudi", lambda: self.do_button("close", True, 100)))
        actions.addWidget(_btn("Chiudi 50%", lambda: self.do_button("close", True, 50)))
        actions.addWidget(_btn("Pareggio", lambda: self.do_button("breakeven", True)))
        actions.addStretch(1)
        actions.addWidget(_label("Tutte", "muted"))
        actions.addWidget(_btn("Pareggio", lambda: self.do_button("breakeven", False)))
        actions.addWidget(_btn("Chiudi 50%", lambda: self.do_button("close", False, 50)))
        actions.addWidget(_btn("Chiudi tutto", lambda: self.do_button("close", False, 100), "danger"))
        pos.addLayout(actions)

        split = QSplitter(Qt.Horizontal)
        split.addWidget(act_card)
        split.addWidget(pos_card)
        split.setSizes([520, 700])
        split.setChildrenCollapsible(False)

        root = QVBoxLayout()
        root.setContentsMargins(18, 14, 18, 18)
        root.setSpacing(12)
        root.addLayout(header)
        root.addLayout(tiles)
        root.addWidget(self.setup_box)
        root.addWidget(self.update_box)
        root.addWidget(split, 1)
        cw = QWidget()
        cw.setLayout(root)
        # pagine dentro un'unica finestra: la schermata principale e, al suo posto, le Impostazioni
        self.home = cw
        self.pages = QStackedWidget()
        self.pages.addWidget(cw)
        self.setCentralWidget(self.pages)
        self.settings_view = None

        ui.log_sig.connect(self.add_log)
        ui.status_sig.connect(self.update_status)
        ui.update_sig.connect(self.show_update)
        ui.alert_sig.connect(self.show_alert)
        threading.Thread(target=self._update_loop, daemon=True).start()
        self.update_status({})

    # ------------------------------------------------------------------ slot
    def show_alert(self, info):
        """Avviso importante del motore (es. 3 SL di fila): finestra che non blocca il programma."""
        box = QMessageBox(self)
        box.setWindowTitle(info.get("title", "Avviso"))
        box.setIcon(QMessageBox.Warning)
        box.setText(info.get("text", ""))
        box.setWindowModality(Qt.NonModal)
        stop = None
        if info.get("kind") == "streak" and info.get("cid") is not None:
            stop = box.addButton("⏸ Smetti di copiarlo", QMessageBox.AcceptRole)
            box.addButton("Continua", QMessageBox.RejectRole)
        else:
            box.addButton(QMessageBox.Ok)

        def done(btn):
            if stop is not None and btn is stop:
                from . import streak as ST
                ST.pause_channel(self.engine, info["cid"], "3 SL di fila")
                self.add_log(f"Copia del canale «{info.get('name', '')}» in pausa (⚙ accanto al canale per riprendere)",
                             "warn")
        box.buttonClicked.connect(done)
        box.setAttribute(Qt.WA_DeleteOnClose)
        box.show()

    def add_log(self, text, level):
        now = dt.datetime.now().strftime("%H:%M")
        safe = html.escape(text).replace("\n", "<br>")
        col = LOG_COLORS.get(level, TEXT)
        if level == "msg":          # messaggio del canale: in evidenza, con il testo in chiaro
            self.log.append(f'<div style="margin-top:8px"><span style="color:{BLUE}">●</span>&nbsp;'
                            f'<span style="color:{FAINT}">{now}</span>&nbsp;&nbsp;<span style="color:{TEXT}">{safe}</span></div>')
        else:
            self.log.append(f'<div style="margin-bottom:3px"><span style="color:{col}">●</span>&nbsp;'
                            f'<span style="color:{FAINT}">{now}</span>&nbsp;&nbsp;<span style="color:{col}">{safe}</span></div>')

    def update_status(self, st):
        self.last_status = st
        tg_ok, mt_ok = st.get("telegram"), st.get("mt5")
        if tg_ok:
            n = len(st.get("channels", []))
            self.lbl_tg.setText(_pill(GREEN, f"Telegram · {n} {'canale' if n == 1 else 'canali'}"))
        elif st.get("telegram_authorized"):
            self.lbl_tg.setText(_pill(AMBER, "Telegram · nessun canale"))
        else:
            self.lbl_tg.setText(_pill(RED, "Telegram"))
        self.lbl_mt5.setText(_pill(GREEN if mt_ok else RED, "MetaTrader"))
        acc = st.get("account")
        if acc and mt_ok:
            kind = {0: "Demo", 1: "Contest", 2: "Reale"}.get(acc["trade_mode"], "?")
            self.lbl_equity.setText(f"{acc['equity']:,.2f} {acc['currency']}".replace(",", "\u202f"))
            self.lbl_acc.setText(f"{kind} {acc['login']} · saldo {acc['balance']:.2f} {acc['currency']}")
            self.lbl_acc.setToolTip(f"Saldo {acc['balance']:.2f} · Equity {acc['equity']:.2f} {acc['currency']}")
        else:
            self.lbl_equity.setText("—")
            self.lbl_acc.setText("MetaTrader non collegato")
        pl = st.get("today_pl")
        if pl is None:
            self.lbl_pl.setText("—")
            self.lbl_pl.setStyleSheet("")
        else:
            self.lbl_pl.setText(f"{pl:+.2f}")
            self.lbl_pl.setStyleSheet(f"color: {GREEN if pl >= 0 else RED};")
        pos, ords = st.get("positions", []), st.get("orders", [])
        self.lbl_npos.setText(str(len(pos) + len(ords)))
        self.lbl_npos_sub.setText(f"{len(pos)} {'posizione' if len(pos) == 1 else 'posizioni'} · {len(ords)} "
                                  f"{'ordine' if len(ords) == 1 else 'ordini'} in attesa")
        if pos:
            fl = sum(p.get("profit", 0.0) for p in pos)
            self.lbl_float.setText(f"{fl:+.2f}")
            self.lbl_float.setStyleSheet(f"color: {GREEN if fl >= 0 else RED};")
        else:
            self.lbl_float.setText("—")
            self.lbl_float.setStyleSheet("")
        if st.get("paused"):
            self.lbl_mode.setText(_pill(RED, "In pausa"))
        elif st.get("dry_run", True):
            self.lbl_mode.setText(_pill(AMBER, "Modalità prova"))
        else:
            self.lbl_mode.setText(_pill(GREEN, "Attivo"))
        self.btn_pause.setText("Riprendi" if st.get("paused") else "Pausa")

        steps = [
            (st.get("telegram_authorized"), "Accedi a Telegram"),
            (bool(st.get("channels")), "Scegli i canali"),
            (st.get("mt5_found"), "Trova MetaTrader"),
            (mt_ok, "Avvia il ponte"),
        ]
        if all(ok for ok, _ in steps):
            self.setup_box.hide()
        else:
            self.setup_box.show()
            parts = [f'<span style="color:{GREEN if ok else FAINT}">{"✓" if ok else "○"}</span>&nbsp;{t}'
                     for ok, t in steps]
            self.setup_lbl.setText("<b>Configurazione</b>&nbsp;&nbsp;&nbsp;" + "&nbsp;&nbsp;&nbsp;&nbsp;".join(parts))

        rows = st.get("positions", []) + [dict(o, side=o["type"].replace("ORDER_TYPE_", "").lower(), price_open=o["price"],
                                                price_current=0, profit=0) for o in st.get("orders", [])]
        selected = {self.table.item(i.row(), 0).text() for i in self.table.selectionModel().selectedRows()
                    if self.table.item(i.row(), 0)}
        self.table.setRowCount(len(rows))
        for r, p in enumerate(rows):
            vals = [p["ticket"], p["symbol"], p["side"].upper(), p["volume"], p["price_open"], p["sl"] or "–",
                    p["tp"] or "–", f"{p['profit']:+.2f}"]
            for c, v in enumerate(vals):
                item = QTableWidgetItem(str(v))
                if c == 7:
                    item.setForeground(QColor(GREEN if p["profit"] >= 0 else RED))
                    f = item.font()
                    f.setBold(True)
                    item.setFont(f)
                if c == 2:
                    buy = p["side"].startswith("buy")
                    item.setForeground(QColor(GREEN if buy else RED))
                    item.setBackground(QColor("#173322" if buy else "#3a1e1a"))
                    item.setTextAlignment(Qt.AlignCenter)
                    f = item.font()
                    f.setBold(True)
                    item.setFont(f)
                self.table.setItem(r, c, item)
            if str(p["ticket"]) in selected:
                self.table.selectRow(r)
        self.empty_lbl.setVisible(not rows)
        self.table.setVisible(bool(rows))

    def open_chart(self, row, _col=0):
        """Doppio clic su un'operazione: apre il grafico con entrata, uscita, SL e TP."""
        from .chart import ChartWindow
        item = self.table.item(row, 0) if row >= 0 else None
        ChartWindow.show_for(self, self.engine, int(item.text()) if item else None)

    def selected_tickets(self):
        return sorted({int(self.table.item(i.row(), 0).text()) for i in self.table.selectionModel().selectedRows()})

    def do_button(self, action, only_selected, percent=100):
        tickets = self.selected_tickets() if only_selected else None
        if only_selected and not tickets:
            QMessageBox.information(self, "Nessuna selezione", "Seleziona prima una o più righe nella tabella.")
            return
        if not only_selected and action == "close" and percent >= 100:
            if QMessageBox.question(self, "Conferma", "Chiudere TUTTE le posizioni e cancellare gli ordini pendenti?") != QMessageBox.Yes:
                return
        try:
            res = _busy(lambda: self.engine.call(self.engine.button(action, tickets, percent)))
        except Exception as e:
            res = [f"errore: {e}"]
        for r in res:
            self.add_log(f"→ {r}", "trade")

    # ------------------------------------------------------------ aggiornamenti
    def _update_loop(self):
        time.sleep(5)
        while True:
            try:
                info = updater.check()
                if info:
                    self.ui.update_sig.emit(info)
            except Exception:
                pass  # senza internet o GitHub non raggiungibile: riprova più tardi
            time.sleep(6 * 3600)

    def show_update(self, info):
        self.pending_update = info
        notes = html.escape(info.get("notes") or "").replace("\n", "<br>")
        self.update_lbl.setText(f"<b>Aggiornamento disponibile · versione {info['version']}</b>"
                                f"{'<br><span style=color:' + MUTED + '>' + notes + '</span>' if notes else ''}")
        self.update_box.show()

    def do_update(self):
        if QMessageBox.question(self, "Aggiorna",
                                "Installare l'aggiornamento? L'app si riavvierà da sola in pochi secondi.\n"
                                "Le operazioni aperte restano aperte su MetaTrader.") != QMessageBox.Yes:
            return
        try:
            version = _busy(updater.apply)
        except Exception as e:
            QMessageBox.critical(self, "Aggiornamento", f"Aggiornamento non riuscito, l'app resta com'era:\n{e}")
            return
        QMessageBox.information(self, "Aggiornamento", f"Aggiornato alla versione {version}. L'app ora si riavvia.")
        updater.restart()
        QApplication.quit()

    def toggle_pause(self):
        new = not self.engine.settings["paused"]
        self.engine.settings.update({"paused": new})
        self.add_log("In pausa: i nuovi segnali vengono ignorati, la gestione delle operazioni continua." if new
                     else "Ripreso.", "warn" if new else "ok")
        self.update_status(dict(self.last_status, paused=new))

    def open_settings(self, page):
        """Le Impostazioni si aprono dentro la finestra dell'app (con «← Indietro»), non in una finestra nuova."""
        v = self.settings_view
        if v is None:
            v = SettingsDialog(self, self.engine, page, embedded=True)
            v.finished.connect(lambda _r, w=v: self._close_settings(w))
            self.settings_view = v
            self.pages.addWidget(v)
        elif page in SettingsDialog.PAGES:
            v.nav.setCurrentRow(SettingsDialog.PAGES.index(page))
        self.pages.setCurrentWidget(v)
        v.show()
        return v

    def _close_settings(self, v):
        if self.settings_view is v:
            self.settings_view = None
        self.pages.setCurrentWidget(self.home)
        self.pages.removeWidget(v)
        v.deleteLater()
        if self.last_status:
            self.update_status(self.last_status)

    def closeEvent(self, e):
        try:
            if self.engine.tg is not None:
                self.engine.call(self.engine.tg.disconnect(), timeout=3)
        except Exception:
            pass
        super().closeEvent(e)


# ============================================================================= impostazioni
class ChannelRow(QFrame):
    """Riga di un canale: si clicca ovunque per sceglierlo."""

    def __init__(self, cid, name, checked, on_change, radar=False, on_radar=None, on_gear=None, custom=False,
                 on_trash=None, on_boost=None):
        super().__init__()
        self.cid, self.name = cid, name
        self.setCursor(Qt.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(14)
        self.lbl = QLabel(name)
        self.lbl.setTextFormat(Qt.PlainText)
        self.switch = Switch(checked)
        self.switch.setToolTip("Copia: il programma esegue i segnali di questo canale")
        self.radar = Switch(radar, color=BLUE)
        self.radar.setToolTip("Radar: osserva il canale senza copiarlo")
        self.trash = QPushButton("🗑")        # toglie il canale dall'elenco
        self.trash.setCursor(Qt.PointingHandCursor)
        self.trash.setFixedWidth(28)
        self.trash.setToolTip("Togli questo canale dall'elenco")
        self.trash.setStyleSheet(f"QPushButton {{ background: transparent; border: none; padding: 2px; font-size: 13px;"
                                 f" color: {FAINT}; }} QPushButton:hover {{ color: {RED}; }}")
        if on_trash:
            self.trash.clicked.connect(lambda: on_trash(self))
        self.gear = QPushButton("⚙")
        self.gear.setCursor(Qt.PointingHandCursor)
        self.gear.setFixedWidth(30)
        if on_gear:
            self.gear.clicked.connect(lambda: on_gear(self))
        self.boost = QPushButton("⚡")         # Radar + «Migliora impostazioni» in un clic
        self.boost.setCursor(Qt.PointingHandCursor)
        self.boost.setFixedWidth(30)
        self.boost.setToolTip("Analizza e migliora: guarda col Radar quanto avrebbe guadagnato questo canale e cerca "
                              "le impostazioni migliori (non apre operazioni; scegli tu se applicarle)")
        self.boost.setStyleSheet(f"QPushButton {{ background: transparent; border: none; padding: 2px; font-size: 14px;"
                                 f" color: {GOLD}; }} QPushButton:hover {{ color: {TEXT}; }}")
        if on_boost:
            self.boost.clicked.connect(lambda: on_boost(self))
        else:
            self.boost.hide()
        lay.addWidget(self.lbl)
        lay.addWidget(self.trash)
        lay.addStretch(1)
        lay.addWidget(self.boost)
        lay.addWidget(self.gear)
        lay.addWidget(self.radar)
        lay.addWidget(self.switch)
        self.set_custom(custom)
        self.switch.toggled.connect(lambda _c: (self._paint(), on_change()))
        self.radar.toggled.connect(lambda _c: on_radar and on_radar())
        self._paint()

    def set_custom(self, custom):
        """⚙ blu = questo canale ha impostazioni personalizzate."""
        self.custom = bool(custom)
        self.gear.setToolTip("Impostazioni personalizzate di questo canale" if custom else
                             "Impostazioni di questo canale (ora usa quelle generali)")
        self.gear.setStyleSheet(f"QPushButton {{ background: transparent; border: none; padding: 2px; font-size: 15px;"
                                f" color: {BLUE if custom else FAINT}; }} QPushButton:hover {{ color: {TEXT}; }}")

    def _paint(self):
        on = self.switch.isChecked()
        self.setStyleSheet(f"ChannelRow {{ background: {SURFACE2 if on else 'transparent'}; border-radius: 8px; }}"
                           f"QLabel {{ color: {TEXT if on else MUTED}; }}")

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.switch.toggle()
        super().mouseReleaseEvent(e)

    def isChecked(self):
        return self.switch.isChecked()


def _clean_spin(sp, width=130):
    sp.setFixedWidth(width)
    sp.setAlignment(Qt.AlignRight)
    return sp


class ChannelSettingsDialog(QDialog):
    """Impostazioni di un solo canale: ogni voce usa quella generale finché non la personalizzi."""

    LOT_KEYS = {"fixed": "fixed_lot", "risk_percent": "risk_percent", "risk_money": "risk_money"}

    def __init__(self, parent, engine, cid, name, general=None):
        super().__init__(parent)
        self.engine, self.cid = engine, cid
        self.setWindowTitle(f"Impostazioni · {name}")
        self.setStyleSheet(STYLE)
        marble(self)
        self.general = dict(general or engine.settings.get())
        self.general.pop("channel_overrides", None)
        saved = engine.settings.get()
        self.over = dict((saved.get("channel_overrides") or {}).get(str(cid)) or {})
        eff = dict(self.general)
        eff.update({k: v for k, v in self.over.items() if k in CHANNEL_KEYS})
        self.items = []          # (chiavi, switch, contenitore, leggi, scrivi)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(12)
        lay.addWidget(_label(name, "h1"))
        lay.addWidget(_label("Accendi «Personalizza» solo sulle voci che vuoi diverse per questo canale: le altre "
                             "seguono le impostazioni generali (pagina Trading). Valgono per la copia e per il Radar.",
                             "muted", wrap=True))
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 0, 6, 0)
        bl.setSpacing(12)

        # copia in pausa (es. dopo l'avviso «3 SL di fila»): si salva subito
        c, cl = _card(spacing=12)
        cl.addWidget(_label("COPIA", "section"))
        paused = (saved.get("paused_channels") or {}).get(str(cid))
        self.sw_pause = Switch(bool(paused))
        r = QHBoxLayout()
        r.setSpacing(16)
        txt = QVBoxLayout()
        txt.setSpacing(2)
        txt.addWidget(_label("Copia in pausa"))
        txt.addWidget(_label("Non apro segnali nuovi di questo canale; le operazioni già aperte continuano a essere "
                             "gestite e il Radar lo osserva lo stesso." +
                             (f" In pausa dal {paused.get('since', '')[:10]}." if isinstance(paused, dict) else ""),
                             "muted", wrap=True))
        r.addLayout(txt, 1)
        r.addWidget(self.sw_pause, 0, Qt.AlignRight | Qt.AlignVCenter)
        cl.addLayout(r)
        self.sw_pause.toggled.connect(self._pause_changed)
        bl.addWidget(c)

        # dimensione
        c, cl = _card(spacing=12)
        cl.addWidget(_label("DIMENSIONE", "section"))
        cb_mode = QComboBox()
        for v, t in (("fixed", "Lotto fisso"), ("risk_percent", "% del saldo"), ("risk_money", "Importo fisso")):
            cb_mode.addItem(t, v)
        sp_val = QDoubleSpinBox()
        _clean_spin(sp_val, 110)
        lot_box = QHBoxLayout()
        lot_box.addWidget(cb_mode)
        lot_box.addWidget(sp_val)
        vals = {m: eff[k] for m, k in self.LOT_KEYS.items()}

        def lot_mode(m, src=None):
            _t, _d, lo, hi, dec, step, suf = SettingsDialog.LOT_SPEC[m]
            sp_val.setDecimals(dec)
            sp_val.setRange(lo, hi)
            sp_val.setSingleStep(step)
            sp_val.setSuffix(suf)
            sp_val.setValue(float((src or vals)[m]))

        def lot_get():
            m = cb_mode.currentData()
            return {"lot_mode": m, self.LOT_KEYS[m]: round(sp_val.value(), 4)}

        def lot_set(src):
            for m, k in self.LOT_KEYS.items():
                vals[m] = src[k]
            m = src["lot_mode"] if src["lot_mode"] in self.LOT_KEYS else "fixed"
            cb_mode.blockSignals(True)
            cb_mode.setCurrentIndex(cb_mode.findData(m))
            cb_mode.blockSignals(False)
            lot_mode(m)

        cb_mode.currentIndexChanged.connect(lambda _i: lot_mode(cb_mode.currentData()))
        self._item(cl, "Lotto", None,
                   ["lot_mode", "fixed_lot", "risk_percent", "risk_money"], lot_box, lot_get, lot_set, eff)
        bl.addWidget(c)

        # segnali
        c, cl = _card(spacing=12)
        cl.addWidget(_label("SEGNALI", "section"))
        self._combo(cl, "Segnali con più TP", None, "multi_tp_mode",
                    [("split", "Una posizione per ogni TP"), ("first", "Solo il primo TP"), ("last", "Solo l'ultimo TP")]
                    + ([("index", f"Solo il TP n° {eff['tp_index']}")] if "index" in
                       (eff["multi_tp_mode"], self.general["multi_tp_mode"]) else []), eff)
        picker = TpPicker()
        self._item(cl, "TP da copiare", "Tutti, solo i primi 3, solo il TP2…", ["tp_pick", "max_tps"], picker,
                   lambda: {"tp_pick": picker.value(), "max_tps": 0},
                   lambda src: picker.set_value(src.get("tp_pick"), src.get("max_tps")), eff)
        self._combo(cl, "Segnali senza Stop Loss", None, "no_sl_mode",
                    [("ignore", "Ignora il segnale"), ("default", "Usa uno SL predefinito"), ("none", "Apri senza SL")], eff)
        self._spin(cl, "SL predefinito", "Se usi «SL predefinito».", "default_sl_points",
                   1, 1000000, " punti", eff)
        self._combo(cl, "Direzione", None, "direction_filter",
                    [("both", "BUY e SELL"), ("buy", "Solo BUY"), ("sell", "Solo SELL")], eff)
        bl.addWidget(c)

        # entrata
        c, cl = _card(spacing=12)
        cl.addWidget(_label("ENTRATA", "section"))
        self._switch(cl, "Aspetta il prezzo del segnale", None, "zone_wait", eff)
        self._spin(cl, "Tempo massimo di attesa", None, "zone_wait_seconds", 0, 7200, " secondi", eff)
        self._spin(cl, "Margine", "Quanto può essere lontano il prezzo da quello del segnale.", "zone_margin_points",
                   0, 100000, " punti", eff)
        self._switch(cl, "Non entrare oltre il primo TP", "Segnale in ritardo: il prezzo ha già superato il primo TP.",
                     "skip_past_tp1", eff)
        self._spin(cl, "Distanza minima dallo Stop Loss", None, "min_sl_distance_pips", 0, 100000, " pips", eff)
        self._spin(cl, "Stop Loss più largo di", "Negativo = più vicino. 0 = come il segnale.", "sl_adjust_points",
                   -100000, 100000, " punti", eff)
        self._spin(cl, "Take Profit anticipato di", "Negativo = più lontano. 0 = come il segnale.", "tp_adjust_points",
                   -100000, 100000, " punti", eff)
        bl.addWidget(c)

        # gestione
        c, cl = _card(spacing=12)
        cl.addWidget(_label("GESTIONE", "section"))
        self._switch(cl, "Pareggio dopo il primo TP", None, "be_on_tp1", eff)
        self._switch(cl, "Segui il pareggio del canale", None, "follow_breakeven", eff)
        self._combo(cl, "Pareggio: dove va lo SL", None, "be_price",
                    [("channel", "All'entrata scritta dal canale"), ("program", "Al prezzo del programma")], eff)
        self._spin(cl, "Pareggio automatico dopo", "0 = no.", "be_after_points", 0, 1000000, " punti", eff)
        self._spin(cl, "Margine del pareggio", "Solo per il pareggio al prezzo del programma.", "be_offset_points",
                   -10000, 10000, " punti", eff)
        self._spin(cl, "Trailing stop", "0 = no.", "trailing_points", 0, 1000000, " punti", eff)
        self._combo(cl, "Messaggio «TP raggiunto»", None, "tp_hit_action",
                    [("nothing", "Non fare nulla"), ("breakeven", "SL a pareggio"), ("partial", "Chiudi una parte"),
                     ("partial_be", "Chiudi una parte e SL a pareggio")], eff)
        self._spin(cl, "Quanto chiudere al «TP raggiunto»", None, "tp_hit_partial_percent", 1, 99, " %", eff)
        bl.addWidget(c)

        # messaggi del canale
        c, cl = _card(spacing=12)
        cl.addWidget(_label("MESSAGGI DEL CANALE", "section"))
        self._switch(cl, "Segui «sposta lo SL a …»", None, "follow_move_sl", eff)
        self._switch(cl, "Segui «sposta il TP a …»", None, "follow_move_tp", eff)
        self._switch(cl, "Segui «aggiungi un'entrata a …»", None, "follow_add_entry", eff)
        self._spin(cl, "Entrate in più al massimo per segnale", None, "add_entry_max", 1, 10, "", eff)
        self._switch(cl, "Protezione dai messaggi che non sono istruzioni", None, "protect_chatter", eff)
        bl.addWidget(c)
        bl.addStretch(1)

        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setWidget(body)
        lay.addWidget(sc, 1)
        bottom = QHBoxLayout()
        bottom.addWidget(_btn("Usa tutte le generali", self.reset, "ghost"))
        bottom.addStretch(1)
        bottom.addWidget(_btn("Annulla", self.reject))
        bottom.addWidget(_btn("Salva", self.save, "primary"))
        lay.addLayout(bottom)
        self.setMinimumSize(560, 480)
        _fit_to_screen(self, 640, 760)

    # ---------------------------------------------------------------- voci
    def _item(self, lay, title, desc, keys, control, get, put, eff):
        r = QHBoxLayout()
        r.setSpacing(12)
        txt = QVBoxLayout()
        txt.setSpacing(2)
        txt.addWidget(_label(title))
        if desc:
            txt.addWidget(_label(desc, "muted", wrap=True))
        r.addLayout(txt, 1)
        box = QWidget()
        bl = QHBoxLayout(box)
        bl.setContentsMargins(0, 0, 0, 0)
        if isinstance(control, QHBoxLayout):
            bl.addLayout(control)
        else:
            bl.addWidget(control)
        r.addWidget(box, 0, Qt.AlignRight | Qt.AlignVCenter)
        sw = Switch(any(k in self.over for k in keys), color=BLUE)
        sw.setToolTip("Personalizza per questo canale")
        cap = _label("Personalizza", "muted")
        cap.setFixedWidth(78)
        r.addWidget(cap)
        r.addWidget(sw)
        lay.addLayout(r)
        put(eff)

        def toggled(on):
            box.setEnabled(on)
            if not on:
                put(self.general)        # torna a mostrare il valore generale
        sw.toggled.connect(toggled)
        box.setEnabled(sw.isChecked())
        self.items.append((keys, sw, box, get, put))

    def _combo(self, lay, title, desc, key, options, eff):
        cb = QComboBox()
        for v, t in options:
            cb.addItem(t, v)
        self._item(lay, title, desc, [key], cb, lambda: {key: cb.currentData()},
                   lambda src: cb.setCurrentIndex(max(0, cb.findData(src[key]))), eff)

    def _spin(self, lay, title, desc, key, lo, hi, suffix, eff, special=None):
        sp = QSpinBox()
        sp.setRange(lo, hi)
        sp.setSuffix(suffix)
        if special:
            sp.setSpecialValueText(special)     # al valore minimo (es. 0 = «tutti»)
        _clean_spin(sp, 130)
        self._item(lay, title, desc, [key], sp, lambda: {key: sp.value()}, lambda src: sp.setValue(int(src[key])), eff)

    def _pause_changed(self, on):
        from . import streak as ST
        if on:
            ST.pause_channel(self.engine, self.cid, "dall'app")
        else:
            ST.resume_channel(self.engine, self.cid)

    def _switch(self, lay, title, desc, key, eff):
        w = Switch(False)
        self._item(lay, title, desc, [key], w, lambda: {key: w.isChecked()}, lambda src: w.setChecked(bool(src[key])), eff)

    # ---------------------------------------------------------------- salva
    def reset(self):
        for _keys, sw, *_ in self.items:
            sw.setChecked(False)

    def values(self) -> dict:
        out = {}
        for _keys, sw, _box, get, _put in self.items:
            if sw.isChecked():
                out.update(get())
        return out

    def save(self):
        all_over = dict(self.engine.settings.get().get("channel_overrides") or {})
        managed = {k for keys, *_ in self.items for k in keys}
        # le personalizzazioni che questa finestra non mostra (es. «TP n° 2» scelto da «Migliora impostazioni») restano
        mine = {k: v for k, v in self.over.items() if k not in managed}
        mine.update(self.values())
        if mine:
            all_over[str(self.cid)] = mine
        else:
            all_over.pop(str(self.cid), None)
        self.engine.settings.update({"channel_overrides": all_over})
        self.accept()


class SettingsDialog(QDialog):
    PAGES = ["Telegram", "MetaTrader", "Trading", "Prova un messaggio", "Notifiche", "Radar", "Lettore AI"]

    def __init__(self, parent, engine, start_page=None, embedded=False):
        super().__init__(parent)
        self.engine = engine
        self.embedded = embedded
        self.setWindowTitle("Impostazioni")
        self.setStyleSheet(STYLE)
        marble(self)
        if embedded:
            self.setWindowFlags(Qt.Widget)     # pagina dentro la finestra dell'app, con «← Indietro»
        else:
            self.setMinimumSize(760, 520)
            _fit_to_screen(self, 940, 660)
        self.s = engine.settings.get()
        self.rows: list[ChannelRow] = []
        self._loaded_chats = False

        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        self.nav.setFixedWidth(180)
        self.stack = QStackedWidget()
        for name, page in (("Telegram", self._page_telegram()), ("MetaTrader", self._page_mt5()),
                           ("Trading", self._page_trading()), ("Prova un messaggio", self._page_test()),
                           ("Notifiche", self._page_notify())):
            QListWidgetItem(name, self.nav)
            self.stack.addWidget(self._scroll(page))
        from .radar_ui import RadarPanel
        self.radar = RadarPanel(engine)
        QListWidgetItem("Radar", self.nav)
        self.stack.addWidget(self.radar)
        QListWidgetItem("Lettore AI", self.nav)             # in fondo al menu
        self.stack.addWidget(self._scroll(self._page_ai()))
        self._ai_timer = QTimer(self)
        self._ai_timer.setInterval(3000)
        self._ai_timer.timeout.connect(lambda: self._ai_refresh() if self.PAGES[self.stack.currentIndex()] ==
                                       "Lettore AI" else None)
        self._ai_timer.start()
        self.nav.currentRowChanged.connect(self._go)
        idx = self.PAGES.index(start_page) if start_page in self.PAGES else 0
        self.nav.setCurrentRow(idx)

        left = QVBoxLayout()
        left.setContentsMargins(14, 18, 6, 14)
        if embedded:
            self.btn_back = _btn("←  Indietro", self.go_back, "ghost")
            self.btn_back.setToolTip("Torna alla schermata principale")
            left.addWidget(self.btn_back, 0, Qt.AlignLeft)
            left.addSpacing(4)
        left.addWidget(_label("Impostazioni", "h2"))
        left.addSpacing(10)
        left.addWidget(self.nav, 1)
        left.addWidget(_label(f"Versione {updater.local_version()}", "muted"))

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        bottom.addWidget(_btn("Annulla", self.reject))
        bottom.addWidget(_btn("Salva", self.save, "primary"))
        right = QVBoxLayout()
        right.setContentsMargins(6, 14, 18, 14)
        right.addWidget(self.stack, 1)
        right.addLayout(bottom)

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.addLayout(left)
        root.addLayout(right, 1)

    def has_unsaved(self) -> bool:
        """Modifiche non ancora salvate (pagina Trading, cartella di MetaTrader, codici di Telegram)."""
        vals = self.trading_values()
        if any(self.s.get(k) != v for k, v in vals.items()):
            return True
        if self.ed_mt5_dir.text().strip() != (self.s.get("mt5_dir") or ""):
            return True
        if self._ai_key_changed():
            return True
        api_id, api_hash = self.ed_api_id.text().strip(), self.ed_api_hash.text().strip()
        return bool(api_id) and (api_id, api_hash) != (str(self.s.get("tg_api_id") or ""), self.s.get("tg_api_hash") or "")

    def go_back(self):
        """«← Indietro»: se ci sono modifiche non salvate chiede cosa fare."""
        if self.has_unsaved():
            r = QMessageBox.question(self, "Modifiche non salvate", "Hai modificato delle impostazioni senza salvarle.\n\n"
                                     "Vuoi salvarle prima di tornare indietro?",
                                     QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Save)
            if r == QMessageBox.Save:
                self.save()
                return
            if r != QMessageBox.Discard:
                return
        self.reject()

    def _scroll(self, page):
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setWidget(page)
        return sc

    def _go(self, i):
        self.stack.setCurrentIndex(i)
        if self.PAGES[i] == "Radar":
            self.radar.reload_channels()
            win = self.window()
            _fit_to_screen(win, max(win.width(), 1240), max(win.height(), 820))
        if self.PAGES[i] == "Lettore AI":
            self._ai_refresh()
        if self.PAGES[i] == "Telegram" and self.engine.tg_authorized and not self._loaded_chats:
            self._loaded_chats = True
            self.load_channels(quiet=True)

    def _page(self, title, subtitle):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(4, 4, 8, 4)
        lay.setSpacing(12)
        lay.addWidget(_label(title, "h1"))
        lay.addWidget(_label(subtitle, "muted", wrap=True))
        lay.addSpacing(4)
        return w, lay

    def _row(self, lay, title, desc, control):
        """Riga impostazione: titolo + spiegazione a sinistra, comando a destra."""
        r = QHBoxLayout()
        r.setSpacing(16)
        txt = QVBoxLayout()
        txt.setSpacing(2)
        txt.addWidget(_label(title))
        if desc:
            txt.addWidget(_label(desc, "muted", wrap=True))
        r.addLayout(txt, 1)
        if isinstance(control, QHBoxLayout):
            r.addLayout(control)
        else:
            r.addWidget(control, 0, Qt.AlignRight | Qt.AlignVCenter)
        lay.addLayout(r)

    # ------------------------------------------------------------ Telegram
    def _page_telegram(self):
        w, lay = self._page("Telegram", "Collega il tuo account e scegli i canali da cui copiare i segnali.")

        acc_card, acc = _card()
        acc.addWidget(_label("ACCOUNT", "section"))
        self.lbl_tg_user = _label("Non collegato", "h2")
        self.btn_logout = _btn("Esci", self.tg_logout)
        top = QHBoxLayout()
        top.addWidget(self.lbl_tg_user, 1)
        top.addWidget(self.btn_logout)
        acc.addLayout(top)

        self.login_box = QWidget()
        lb = QVBoxLayout(self.login_box)
        lb.setContentsMargins(0, 0, 0, 0)
        lb.setSpacing(8)
        lb.addWidget(_label("Servono due codici gratuiti di Telegram (api_id e api_hash): si ottengono su "
                            "my.telegram.org → API development tools.", "muted", wrap=True))
        self.ed_api_id = QLineEdit(str(self.s["tg_api_id"]))
        self.ed_api_id.setPlaceholderText("api_id")
        self.ed_api_hash = QLineEdit(self.s["tg_api_hash"])
        self.ed_api_hash.setPlaceholderText("api_hash")
        codes = QHBoxLayout()
        codes.addWidget(self.ed_api_id, 1)
        codes.addWidget(self.ed_api_hash, 2)
        lb.addLayout(codes)
        btns = QHBoxLayout()
        btns.addWidget(_btn("Apri my.telegram.org", lambda: QDesktopServices.openUrl(QUrl("https://my.telegram.org/apps")), "ghost"))
        btns.addStretch(1)
        btns.addWidget(_btn("Accedi a Telegram", self.tg_login, "primary"))
        lb.addLayout(btns)
        acc.addWidget(self.login_box)
        lay.addWidget(acc_card)

        ch_card, ch = _card()
        head = QHBoxLayout()
        head.addWidget(_label("CANALI", "section"))
        head.addStretch(1)
        self.btn_restore = _btn("", self.restore_channels, "ghost")
        self.btn_restore.setToolTip("Rimetti nell'elenco i canali che hai tolto con il cestino")
        head.addWidget(self.btn_restore)
        head.addWidget(_btn("Apri Radar", self.open_radar, "ghost"))
        head.addWidget(_btn("Aggiorna elenco", lambda: self.load_channels(quiet=False), "ghost"))
        ch.addLayout(head)
        ch.addWidget(_label("Copia: il programma esegue i segnali (clic sul nome). Radar: osserva soltanto, per vedere "
                            "come sarebbe andato il canale. ⚙: impostazioni solo per quel canale (se non le cambi "
                            "valgono quelle generali della pagina Trading). 🗑: toglie il canale dall'elenco. "
                            "Le scelte si salvano subito.",
                            "muted", wrap=True))
        self.ed_filter = QLineEdit()
        self.ed_filter.setPlaceholderText("Cerca…")
        self.ed_filter.textChanged.connect(self.filter_channels)
        ch.addWidget(self.ed_filter)
        # intestazioni più larghe degli interruttori (così la scritta non si taglia),
        # ma con il centro sempre sopra il proprio interruttore
        cols = QHBoxLayout()
        cols.setContentsMargins(12, 4, 5, 0)
        cols.setSpacing(0)
        cols.addStretch(1)
        self.col_heads = []
        for t in ("RADAR", "COPIA"):
            c = _label(t, "section")
            c.setFixedWidth(54)
            c.setAlignment(Qt.AlignCenter)
            cols.addWidget(c)
            self.col_heads.append(c)
        ch.addLayout(cols)
        self.rows_box = QVBoxLayout()
        self.rows_box.setSpacing(2)
        ch.addLayout(self.rows_box)
        self.lbl_no_rows = _label("Accedi a Telegram per vedere i tuoi canali.", "muted")
        ch.addWidget(self.lbl_no_rows)
        lay.addWidget(ch_card)
        lay.addStretch(1)

        for c in self.s["tg_channels"]:
            self._add_channel_row(c["id"], c["name"], True)
        radar_ids = {c["id"] for c in self.s["radar_channels"]}
        for r in self.rows:
            if r.cid in radar_ids:
                r.radar.blockSignals(True)
                r.radar.setChecked(True)
                r.radar.blockSignals(False)
        for c in self.s["radar_channels"]:
            self._add_channel_row(c["id"], c["name"], False, radar=True)
        try:
            me = self.engine.call(self.engine.tg_me(), timeout=10) if self.engine.tg_authorized else None
        except Exception:
            me = None
        self._set_account(me)
        self._update_restore()
        return w

    def _set_account(self, me):
        if me:
            self.lbl_tg_user.setText(f"Collegato come {me}")
            self.login_box.hide()
            self.btn_logout.show()
        else:
            self.lbl_tg_user.setText("Non collegato")
            self.login_box.show()
            self.btn_logout.hide()

    def _add_channel_row(self, cid, name, checked, radar=False):
        if any(r.cid == cid for r in self.rows):
            return
        row = ChannelRow(cid, name, checked, self._channels_changed, radar, self._radar_changed,
                         self.open_channel_settings, bool(self.s["channel_overrides"].get(str(cid))),
                         self.trash_channel, self.boost_channel)
        self.rows.append(row)
        self.rows_box.addWidget(row)
        self.lbl_no_rows.hide()
        self._apply_filter(row)

    def _checked_channels(self):
        return [{"id": r.cid, "name": r.name} for r in self.rows if r.isChecked()]

    def _radar_list(self):
        """Canali del Radar, mantenendo l'ordine già salvato."""
        on = {r.cid: r.name for r in self.rows if r.radar.isChecked()}
        old = [c for c in self.s["radar_channels"] if c["id"] in on]
        have = {c["id"] for c in old}
        shown = {r.cid for r in self.rows}
        # canali messi nel Radar da Telegram (assistente) mentre questa finestra era aperta: restano
        extra = [c for c in self.engine.settings.get().get("radar_channels", [])
                 if c.get("id") not in shown and c.get("id") not in have]
        return old + [{"id": cid, "name": n} for cid, n in on.items() if cid not in have] + extra

    def _radar_changed(self):
        lst = self._radar_list()
        self.engine.settings.update({"radar_channels": lst})
        self.s["radar_channels"] = lst

    def open_radar(self):
        self.nav.setCurrentRow(self.PAGES.index("Radar"))

    def boost_channel(self, row):
        """⚡ accanto al canale: lo mette nel Radar, lo analizza e cerca le impostazioni migliori."""
        if not row.radar.isChecked():
            row.radar.setChecked(True)            # il Radar osserva soltanto: non copia niente
        self.open_radar()
        self.radar.analyze_and_improve(row.cid)

    def open_channel_settings(self, row):
        dlg = ChannelSettingsDialog(self, self.engine, row.cid, row.name, self.current_values())
        if dlg.exec() == QDialog.Accepted:
            self.s["channel_overrides"] = self.engine.settings.get()["channel_overrides"]
            row.set_custom(bool(self.s["channel_overrides"].get(str(row.cid))))

    def _channels_changed(self):
        """Salva subito i canali scelti e li mette in ascolto."""
        chans = self._checked_channels()
        self.engine.settings.update({"tg_channels": chans})
        self.s["tg_channels"] = chans
        try:
            self.engine.call(self.engine.reload_channels(), timeout=30)
        except Exception:
            pass

    def filter_channels(self, _text=None):
        for r in self.rows:
            self._apply_filter(r)

    def _apply_filter(self, r):
        text = self.ed_filter.text().lower()
        r.setVisible(text in r.name.lower() and r.cid not in self.s["removed_chats"])

    def trash_channel(self, r):
        """Cestino: toglie il canale dall'elenco (se era in Copia o nel Radar, li spegne)."""
        if r.isChecked() or r.radar.isChecked():
            if QMessageBox.question(self, "Togli canale", f"«{r.name}» è in Copia o nel Radar.\n\n"
                                    "Toglierlo dall'elenco? Smetterà di essere copiato e osservato.") != QMessageBox.Yes:
                return
            r.switch.setChecked(False)
            r.radar.setChecked(False)
        removed = self.s["removed_chats"] + [r.cid]
        self.engine.settings.update({"removed_chats": removed})
        self.s["removed_chats"] = removed
        self._apply_filter(r)
        self._update_restore()

    def restore_channels(self):
        self.engine.settings.update({"removed_chats": []})
        self.s["removed_chats"] = []
        self.filter_channels()
        self._update_restore()

    def _update_restore(self):
        n = sum(1 for r in self.rows if r.cid in self.s["removed_chats"])
        self.btn_restore.setText(f"Ripristina tolti ({n})")
        self.btn_restore.setVisible(n > 0)

    def _save_api(self) -> bool:
        api_id, api_hash = self.ed_api_id.text().strip(), self.ed_api_hash.text().strip()
        if not api_id.isdigit() or len(api_hash) < 20:
            QMessageBox.warning(self, "Codici mancanti", "Inserisci prima api_id (solo numeri) e api_hash presi da my.telegram.org.")
            return False
        self.engine.settings.update({"tg_api_id": api_id, "tg_api_hash": api_hash})
        return True

    def tg_login(self):
        if not self._save_api():
            return
        phone, ok = QInputDialog.getText(self, "Accesso a Telegram", "Numero di telefono con prefisso (es. +39 333 1234567):")
        if not ok or not phone.strip():
            return
        try:
            _busy(lambda: self.engine.call(self.engine.tg_send_code(phone)))
        except Exception as e:
            QMessageBox.critical(self, "Errore", f"Invio del codice non riuscito:\n{e}")
            return
        code, ok = QInputDialog.getText(self, "Codice", "Inserisci il codice che hai ricevuto nell'app Telegram:")
        if not ok or not code.strip():
            return
        try:
            res = _busy(lambda: self.engine.call(self.engine.tg_sign_in(code)))
            if res == "password":
                pw, ok = QInputDialog.getText(self, "Verifica in due passaggi",
                                              "Il tuo account ha una password. Inseriscila:", QLineEdit.Password)
                if not ok:
                    return
                res = _busy(lambda: self.engine.call(self.engine.tg_password(pw)))
        except Exception as e:
            QMessageBox.critical(self, "Errore", f"Accesso non riuscito:\n{e}")
            return
        self._set_account(res)
        self._loaded_chats = True
        self.load_channels(quiet=True)
        QMessageBox.information(self, "Collegato", f"Collegato come {res}.\n\nOra clicca sui canali da copiare: "
                                "si attivano subito.")

    def tg_logout(self):
        if QMessageBox.question(self, "Esci", "Scollegare l'account Telegram da questo programma?") == QMessageBox.Yes:
            try:
                _busy(lambda: self.engine.call(self.engine.tg_logout()))
            except Exception:
                pass
            self._set_account(None)

    def load_channels(self, quiet=False):
        if not self.engine.tg_authorized:
            if not quiet:
                QMessageBox.information(self, "Telegram", "Prima accedi a Telegram.")
            return
        try:
            chats = _busy(lambda: self.engine.call(self.engine.tg_list_chats()))
        except Exception as e:
            if not quiet:
                QMessageBox.critical(self, "Errore", f"Impossibile leggere i canali:\n{e}")
            return
        for c in chats:
            self._add_channel_row(c["id"], c["name"], False)
        self._update_restore()

    # ------------------------------------------------------------ MetaTrader
    def _page_mt5(self):
        w, lay = self._page("MetaTrader", "Il ponte è un piccolo programma dentro MetaTrader 5 che esegue gli ordini.")
        st_card, st = _card()
        st.addWidget(_label("STATO", "section"))
        self.lbl_mt5_state = _label("", "h2", wrap=True)
        self.lbl_mt5_detail = _label("", "muted", wrap=True)
        st.addWidget(self.lbl_mt5_state)
        st.addWidget(self.lbl_mt5_detail)
        lay.addWidget(st_card)

        how_card, how = _card()
        how.addWidget(_label("COLLEGAMENTO", "section"))
        steps = [
            "Apri MetaTrader 5 (versione per Mac dal sito metatrader5.com) ed entra nel tuo conto.",
            "Premi «Installa il ponte» qui sotto, poi chiudi e riapri MetaTrader.",
            "In MetaTrader: Navigatore → Expert Advisors → trascina «TelegramBridge» su un grafico.",
            "Nella finestra che si apre spunta «Consenti Algo Trading», premi OK e accendi «Algo Trading» in alto.",
        ]
        for i, s in enumerate(steps, 1):
            r = QHBoxLayout()
            n = _label(str(i), "muted")
            n.setFixedWidth(16)
            r.addWidget(n, 0, Qt.AlignTop)
            r.addWidget(_label(s, wrap=True), 1)
            how.addLayout(r)
        b = QHBoxLayout()
        b.addStretch(1)
        b.addWidget(_btn("Installa il ponte", self.install_bridge, "primary"))
        how.addLayout(b)
        lay.addWidget(how_card)

        auto_card, auto = _card(spacing=14)
        auto.addWidget(_label("APERTURA AUTOMATICA", "section"))
        self.sw_mt5_open = Switch(self.s.get("mt5_auto_open", True))
        self._row(auto, "Apri MetaTrader insieme al programma", "Se all'avvio MetaTrader non è già aperto, lo apro io "
                  "(in secondo piano).", self.sw_mt5_open)
        self.sw_mt5_fix = Switch(self.s.get("mt5_self_repair", True))
        self._row(auto, "Riaprilo se si chiude o si blocca", "Se MetaTrader si chiude lo riapro dopo un minuto; se resta "
                  "bloccato 3 minuti lo riavvio. Ti avviso su Telegram. Al massimo 3 volte all'ora.", self.sw_mt5_fix)
        for sw in (self.sw_mt5_open, self.sw_mt5_fix):
            sw.toggled.connect(lambda _c: self._mt5_prefs())
        lay.addWidget(auto_card)

        adv_card, adv = _card()
        adv.addWidget(_label("CARTELLA DI METATRADER", "section"))
        self.ed_mt5_dir = QLineEdit(self.s["mt5_dir"])
        self.ed_mt5_dir.setPlaceholderText("Trovata automaticamente")
        r = QHBoxLayout()
        r.addWidget(self.ed_mt5_dir, 1)
        r.addWidget(_btn("Trova", self.find_mt5))
        r.addWidget(_btn("Scegli…", self.browse_mt5))
        adv.addLayout(r)
        adv.addWidget(_label("Lascia vuoto: di solito il programma la trova da solo.", "muted", wrap=True))
        lay.addWidget(adv_card)
        lay.addStretch(1)
        self._refresh_mt5_state()
        return w

    def _mt5_prefs(self):
        """Le scelte dell'apertura automatica si salvano subito."""
        vals = {"mt5_auto_open": self.sw_mt5_open.isChecked(), "mt5_self_repair": self.sw_mt5_fix.isChecked()}
        self.engine.settings.update(vals)
        self.s.update(vals)

    def _refresh_mt5_state(self):
        st = self.engine.status_snapshot()
        if st["mt5"]:
            acc = st.get("account") or ((self.engine.bridge.read_state() or {}).get("account") if self.engine.bridge else None) or {}
            self.lbl_mt5_state.setText(f'<span style="color:{GREEN}">●</span> Collegato')
            self.lbl_mt5_detail.setText(f"Conto {acc.get('login')} su {acc.get('server')}")
        elif st["mt5_found"]:
            self.lbl_mt5_state.setText(f'<span style="color:{AMBER}">●</span> Ponte non attivo')
            self.lbl_mt5_detail.setText("MetaTrader è installato ma il ponte non risponde: segui i passaggi qui sotto.")
        else:
            self.lbl_mt5_state.setText(f'<span style="color:{RED}">●</span> MetaTrader non trovato')
            self.lbl_mt5_detail.setText("Installa MetaTrader 5 e aprilo almeno una volta.")

    def install_bridge(self):
        done = install_ea()
        if not done:
            QMessageBox.warning(self, "MetaTrader non trovato",
                                "Non ho trovato MetaTrader 5.\n\nInstallalo (dal sito del broker o metatrader5.com), "
                                "aprilo almeno una volta, poi riprova.")
            return
        self.find_mt5(silent=True)
        QMessageBox.information(self, "Fatto", "Ponte installato.\n\nOra chiudi e riapri MetaTrader e trascina "
                                               "«TelegramBridge» su un grafico.")

    def find_mt5(self, silent=False):
        p = find_common_files_dir()
        if p:
            self.ed_mt5_dir.setText("")
            self.engine.setup_bridge(str(p))
            if not silent:
                QMessageBox.information(self, "Trovato", f"Cartella di MetaTrader trovata:\n{p}")
        elif not silent:
            QMessageBox.warning(self, "Non trovato", "MetaTrader 5 non trovato. Aprilo almeno una volta e riprova.")
        self._refresh_mt5_state()

    def browse_mt5(self):
        d = QFileDialog.getExistingDirectory(self, "Scegli la cartella Common/Files di MetaTrader 5")
        if d:
            self.ed_mt5_dir.setText(d)

    # ------------------------------------------------------------ Trading
    def _page_trading(self):
        s = self.s
        w, lay = self._page("Trading", "Come vengono aperte e gestite le operazioni.")

        # modalità
        c1, l1 = _card(spacing=14)
        l1.addWidget(_label("MODALITÀ", "section"))
        self.sw_dry = Switch(s["dry_run"])
        self._row(l1, "Modalità prova", "Legge i segnali e mostra cosa farebbe, senza aprire ordini.", self.sw_dry)
        self.sw_real = Switch(s["allow_real"])
        self._row(l1, "Consenti conto reale", "Se disattivato, sul conto reale non viene aperto nulla.", self.sw_real)
        lay.addWidget(c1)

        # dimensione
        c2, l2 = _card(spacing=14)
        l2.addWidget(_label("DIMENSIONE", "section"))
        self.cb_lot_mode = QComboBox()
        for v, t in (("fixed", "Lotto fisso"), ("risk_percent", "% del saldo"), ("risk_money", "Importo fisso")):
            self.cb_lot_mode.addItem(t, v)
        self._lot_vals = {"fixed": s["fixed_lot"], "risk_percent": s["risk_percent"], "risk_money": s["risk_money"]}
        self.sp_lot = QDoubleSpinBox()
        _clean_spin(self.sp_lot)
        self._lot_mode = s["lot_mode"] if s["lot_mode"] in self._lot_vals else "fixed"
        self.cb_lot_mode.setCurrentIndex(self.cb_lot_mode.findData(self._lot_mode))
        self._apply_lot_mode(self._lot_mode)
        self.cb_lot_mode.currentIndexChanged.connect(lambda _i: self._lot_mode_changed())
        self._row(l2, "Calcolo del lotto", "Lotto fisso per ogni posizione, oppure rischio per segnale "
                  "(calcolato sullo Stop Loss).", self.cb_lot_mode)
        self.lbl_lot_title = _label("")
        self.lbl_lot_desc = _label("", "muted", wrap=True)
        r = QHBoxLayout()
        t = QVBoxLayout()
        t.setSpacing(2)
        t.addWidget(self.lbl_lot_title)
        t.addWidget(self.lbl_lot_desc)
        r.addLayout(t, 1)
        r.addWidget(self.sp_lot, 0, Qt.AlignRight | Qt.AlignVCenter)
        l2.addLayout(r)
        self._update_lot_labels()
        self.sp_maxlot = QDoubleSpinBox()
        self.sp_maxlot.setRange(0.01, 100)
        self.sp_maxlot.setDecimals(2)
        self.sp_maxlot.setSingleStep(0.01)
        self.sp_maxlot.setValue(s["max_lot_per_trade"])
        _clean_spin(self.sp_maxlot)
        self._row(l2, "Lotto massimo", "Limite di sicurezza per ogni posizione.", self.sp_maxlot)
        self.sp_maxpos = QSpinBox()
        self.sp_maxpos.setRange(1, 100)
        self.sp_maxpos.setValue(s["max_open_trades"])
        _clean_spin(self.sp_maxpos)
        self._row(l2, "Posizioni aperte al massimo", "Oltre questo numero i nuovi segnali vengono ignorati.", self.sp_maxpos)
        lay.addWidget(c2)

        # segnali
        c3, l3 = _card(spacing=14)
        l3.addWidget(_label("SEGNALI", "section"))
        self.cb_tp = QComboBox()
        tp_opts = [("split", "Una posizione per ogni TP"), ("first", "Solo il primo TP"), ("last", "Solo l'ultimo TP")]
        if s["multi_tp_mode"] == "index":
            tp_opts.append(("index", f"Solo il TP n° {s['tp_index']}"))
        for v, t in tp_opts:
            self.cb_tp.addItem(t, v)
        self.cb_tp.setCurrentIndex(max(0, self.cb_tp.findData(s["multi_tp_mode"])))
        self._row(l3, "Segnali con più TP", "Con «una posizione per ogni TP» il lotto si applica a ciascuna posizione.", self.cb_tp)
        self.tp_pick = TpPicker()
        self.tp_pick.set_value(s.get("tp_pick"), s.get("max_tps"))
        self._row(l3, "TP da copiare", "Spunta quali TP del segnale copiare: tutti, solo i primi 3, solo il TP2… "
                  "Se il segnale non ha nessuno dei TP scelti si usa il suo ultimo TP.", self.tp_pick)
        self.cb_nosl = QComboBox()
        for v, t in (("ignore", "Ignora il segnale"), ("default", "Usa uno SL predefinito"), ("none", "Apri senza SL")):
            self.cb_nosl.addItem(t, v)
        self.cb_nosl.setCurrentIndex(max(0, self.cb_nosl.findData(s["no_sl_mode"])))
        self.sw_dup = Switch(s["ignore_duplicates"])
        self._row(l3, "Ignora i messaggi doppi", "Se lo stesso segnale (o lo stesso messaggio di gestione) arriva "
                  "più volte, viene eseguito una sola volta.", self.sw_dup)
        self.sp_dup = QSpinBox()
        self.sp_dup.setRange(1, 1440)
        self.sp_dup.setSuffix(" minuti")
        self.sp_dup.setValue(s["duplicate_window_min"])
        _clean_spin(self.sp_dup)
        self.dup_wrap = QWidget()
        dw = QVBoxLayout(self.dup_wrap)
        dw.setContentsMargins(0, 0, 0, 0)
        self._row(dw, "Considera doppi entro", "Un messaggio uguale arrivato dopo questo tempo vale come nuovo.", self.sp_dup)
        l3.addWidget(self.dup_wrap)
        self.sw_dup.toggled.connect(self.dup_wrap.setVisible)
        self.dup_wrap.setVisible(s["ignore_duplicates"])
        self._row(l3, "Segnali senza Stop Loss", None, self.cb_nosl)
        self.sp_slpts = QSpinBox()
        self.sp_slpts.setRange(1, 1000000)
        self.sp_slpts.setSuffix(" punti")
        self.sp_slpts.setValue(s["default_sl_points"])
        _clean_spin(self.sp_slpts)
        self.slpts_wrap = QWidget()
        sl_l = QVBoxLayout(self.slpts_wrap)
        sl_l.setContentsMargins(0, 0, 0, 0)
        self._row(sl_l, "SL predefinito", "Distanza dal prezzo di entrata. Forex: 10 punti = 1 pip. Oro: 100 punti = 1 dollaro.",
                  self.sp_slpts)
        l3.addWidget(self.slpts_wrap)
        self.cb_nosl.currentIndexChanged.connect(lambda _i: self.slpts_wrap.setVisible(self.cb_nosl.currentData() == "default"))
        self.slpts_wrap.setVisible(s["no_sl_mode"] == "default")
        self.sw_instant = Switch(s.get("instant_entry", True))
        self._row(l3, "«BUY NOW» senza livelli: entra subito", "Il canale scrive solo «GOLD BUY NOW» e manda SL e TP un "
                  "attimo dopo: entra subito con uno SL provvisorio, poi mette SL e TP del canale sulle stesse posizioni. "
                  "Spento: aspetta il segnale completo.", self.sw_instant)
        lay.addWidget(c3)

        # entrata: prezzo del segnale, Stop Loss, spread
        c6, l6 = _card(spacing=14)
        l6.addWidget(_label("ENTRATA", "section"))
        self.sw_zone = Switch(s["zone_wait"])
        self._row(l6, "Aspetta il prezzo del segnale", "Se il prezzo attuale è fuori dalla fascia del segnale (es. "
                  "2345–2350) o lontano dal suo prezzo (es. BUY NOW 2345), aspetta che ci arrivi. Se non arriva in "
                  "tempo, il segnale viene ignorato. Se il prezzo è già migliore (BUY più basso, SELL più alto, "
                  "ma non oltre lo SL) entra subito. Vale anche per il Radar.", self.sw_zone)
        self.sp_zone_sec = QSpinBox()
        self.sp_zone_sec.setRange(0, 7200)
        self.sp_zone_sec.setSuffix(" secondi")
        self.sp_zone_sec.setValue(s["zone_wait_seconds"])
        _clean_spin(self.sp_zone_sec)
        self.sp_zone_margin = QSpinBox()
        self.sp_zone_margin.setRange(0, 100000)
        self.sp_zone_margin.setSuffix(" punti")
        self.sp_zone_margin.setValue(s["zone_margin_points"])
        _clean_spin(self.sp_zone_margin)
        self.zone_wrap = QWidget()
        zw = QVBoxLayout(self.zone_wrap)
        zw.setContentsMargins(0, 0, 0, 0)
        zw.setSpacing(14)
        self._row(zw, "Tempo massimo di attesa", "Quanto aspettare che il prezzo rientri. 0 = non aspetta.", self.sp_zone_sec)
        self._row(zw, "Margine", "Quanto può essere lontano il prezzo dalla fascia o dal prezzo del segnale. "
                  "Oro: 100 punti = 1 dollaro.",
                  self.sp_zone_margin)
        l6.addWidget(self.zone_wrap)
        self.sw_zone.toggled.connect(self.zone_wrap.setVisible)
        self.zone_wrap.setVisible(s["zone_wait"])
        self.sw_late = Switch(s["skip_past_tp1"])
        self._row(l6, "Non entrare oltre il primo TP", "Se quando arriva il segnale il prezzo ha già superato il primo "
                  "TP, il segnale è in ritardo: aspetta che il prezzo torni prima del TP (per il tempo di attesa qui "
                  "sopra), altrimenti lo lascia perdere. Vale anche per il Radar.", self.sw_late)
        self.sp_sl_min = QSpinBox()
        self.sp_sl_min.setRange(0, 100000)
        self.sp_sl_min.setSuffix(" pips")
        self.sp_sl_min.setValue(s["min_sl_distance_pips"])
        _clean_spin(self.sp_sl_min)
        self._row(l6, "Distanza minima dallo Stop Loss", "Non entra se il prezzo è a questa distanza dallo SL o meno "
                  "(o se l'ha già superato). Oro: 1 pip = 10 punti = 0,10 $. 0 = nessun controllo.", self.sp_sl_min)
        self.sp_spread = QSpinBox()
        self.sp_spread.setRange(0, 100000)
        self.sp_spread.setSuffix(" punti")
        self.sp_spread.setValue(s["max_spread_points"])
        _clean_spin(self.sp_spread)
        self._row(l6, "Spread massimo", "Con lo spread più alto non entra (aspetta come sopra). 0 = nessun limite.",
                  self.sp_spread)
        self.sp_sl_adj = QSpinBox()
        self.sp_sl_adj.setRange(-100000, 100000)
        self.sp_sl_adj.setSuffix(" punti")
        self.sp_sl_adj.setValue(s["sl_adjust_points"])
        _clean_spin(self.sp_sl_adj)
        self._row(l6, "Stop Loss più largo di", "Sposta lo Stop Loss del segnale più lontano dall'entrata (oro: 100 "
                  "punti = 1 dollaro). Negativo = più vicino. 0 = come il segnale.", self.sp_sl_adj)
        self.sp_tp_adj = QSpinBox()
        self.sp_tp_adj.setRange(-100000, 100000)
        self.sp_tp_adj.setSuffix(" punti")
        self.sp_tp_adj.setValue(s["tp_adjust_points"])
        _clean_spin(self.sp_tp_adj)
        self._row(l6, "Take Profit anticipato di", "Avvicina il Take Profit all'entrata di questi punti. Negativo = più "
                  "lontano. 0 = come il segnale.", self.sp_tp_adj)
        self.cb_dir = QComboBox()
        for v, t in (("both", "BUY e SELL"), ("buy", "Solo BUY"), ("sell", "Solo SELL")):
            self.cb_dir.addItem(t, v)
        self.cb_dir.setCurrentIndex(max(0, self.cb_dir.findData(s["direction_filter"])))
        self._row(l6, "Direzione", "Copia tutti i segnali, oppure solo i BUY o solo i SELL.", self.cb_dir)
        lay.addWidget(c6)

        # gestione
        c4, l4 = _card(spacing=14)
        l4.addWidget(_label("GESTIONE", "section"))
        self.sw_be = Switch(s["be_on_tp1"])
        self._row(l4, "Pareggio dopo il primo TP", "Quando una posizione di un segnale chiude in TP, "
                  "lo Stop Loss delle altre va a pareggio.", self.sw_be)
        self.sw_follow_be = Switch(s["follow_breakeven"])
        self._row(l4, "Segui il pareggio del canale", "Quando il canale scrive «SL a pareggio» (o «breakeven», «BE»), "
                  "lo Stop Loss va a pareggio.", self.sw_follow_be)
        self.cb_be_price = QComboBox()
        for v, t in (("channel", "All'entrata scritta dal canale (consigliato)"),
                     ("program", "Al prezzo in cui è entrato il programma")):
            self.cb_be_price.addItem(t, v)
        self.cb_be_price.setCurrentIndex(max(0, self.cb_be_price.findData(s["be_price"])))
        self._row(l4, "Pareggio: dove va lo SL", "Come il canale: lo SL va esattamente al prezzo di entrata scritto nel "
                  "segnale, anche se il programma è entrato più su o più giù (per esempio nel margine). Vale per il "
                  "pareggio del canale e per quelli automatici. Se il canale non ha scritto il prezzo si usa quello del "
                  "programma, e il registro dice perché. Il bottone «Pareggio» usa il prezzo del programma.",
                  self.cb_be_price)
        self.sp_be_after = QSpinBox()
        self.sp_be_after.setRange(0, 1000000)
        self.sp_be_after.setSuffix(" punti")
        self.sp_be_after.setValue(s["be_after_points"])
        _clean_spin(self.sp_be_after)
        self._row(l4, "Pareggio automatico dopo", "Quando un'operazione guadagna questi punti, lo Stop Loss va a "
                  "pareggio da solo. 0 = no.", self.sp_be_after)
        self.sp_be_off = QSpinBox()
        self.sp_be_off.setRange(-10000, 10000)
        self.sp_be_off.setSuffix(" punti")
        self.sp_be_off.setValue(s["be_offset_points"])
        _clean_spin(self.sp_be_off)
        self._row(l4, "Margine del pareggio", "Quando il pareggio va al prezzo del programma (bottone «Pareggio», o "
                  "canale senza prezzo scritto): lo Stop Loss va all'entrata più questi punti, per coprire spread e "
                  "commissioni.", self.sp_be_off)
        self.sp_trail = QSpinBox()
        self.sp_trail.setRange(0, 1000000)
        self.sp_trail.setSuffix(" punti")
        self.sp_trail.setValue(s["trailing_points"])
        _clean_spin(self.sp_trail)
        self._row(l4, "Trailing stop", "Quando un'operazione guadagna più di questi punti, lo Stop Loss la segue a "
                  "questa distanza (si sposta solo in guadagno). 0 = no.", self.sp_trail)
        self.cb_tphit = QComboBox()
        for v, t in (("nothing", "Non fare nulla"), ("breakeven", "SL a pareggio"), ("partial", "Chiudi una parte"),
                     ("partial_be", "Chiudi una parte e SL a pareggio")):
            self.cb_tphit.addItem(t, v)
        self.cb_tphit.setCurrentIndex(max(0, self.cb_tphit.findData(s["tp_hit_action"])))
        self._row(l4, "Messaggio «TP raggiunto»", "Cosa fare quando il canale scrive che un TP è stato preso.", self.cb_tphit)
        self.sp_tphit_pct = QSpinBox()
        self.sp_tphit_pct.setRange(1, 99)
        self.sp_tphit_pct.setSuffix(" %")
        self.sp_tphit_pct.setValue(s["tp_hit_partial_percent"])
        _clean_spin(self.sp_tphit_pct)
        self.tphit_wrap = QWidget()
        tw = QVBoxLayout(self.tphit_wrap)
        tw.setContentsMargins(0, 0, 0, 0)
        self._row(tw, "Quanto chiudere al «TP raggiunto»", "Parte dell'operazione da chiudere quando il canale scrive "
                  "che un TP è stato preso.", self.sp_tphit_pct)
        l4.addWidget(self.tphit_wrap)
        self.cb_tphit.currentIndexChanged.connect(
            lambda _i: self.tphit_wrap.setVisible(self.cb_tphit.currentData() in ("partial", "partial_be")))
        self.tphit_wrap.setVisible(s["tp_hit_action"] in ("partial", "partial_be"))
        lay.addWidget(c4)

        # istruzioni del canale e protezione
        c7, l7 = _card(spacing=14)
        l7.addWidget(_label("MESSAGGI DEL CANALE", "section"))
        self.sw_move_sl = Switch(s["follow_move_sl"])
        self._row(l7, "Segui «sposta lo SL a …»", "Quando il canale scrive un nuovo Stop Loss (anche solo «SL: 4990»), "
                  "lo sposta. Solo se è dalla parte giusta del prezzo e non lontanissimo (errori di battitura).",
                  self.sw_move_sl)
        self.sw_move_tp = Switch(s["follow_move_tp"])
        self._row(l7, "Segui «sposta il TP a …»", "Quando il canale scrive un nuovo Take Profit (anche «TP2 a 3660»), "
                  "lo sposta, con gli stessi controlli dello SL.", self.sw_move_tp)
        self.sw_add_entry = Switch(s["follow_add_entry"])
        self._row(l7, "Segui «aggiungi un'entrata a …»", "Apre una posizione in più sul segnale ancora aperto, allo "
                  "stesso SL e TP, al prezzo indicato (subito se il prezzo è lì, altrimenti con un ordine che resta valido "
                  "solo finché il segnale è aperto). Mai oltre lo Stop Loss, mai nella direzione opposta.", self.sw_add_entry)
        self.sp_add_max = QSpinBox()
        self.sp_add_max.setRange(1, 10)
        self.sp_add_max.setValue(s["add_entry_max"])
        _clean_spin(self.sp_add_max)
        self.add_wrap = QWidget()
        aw = QVBoxLayout(self.add_wrap)
        aw.setContentsMargins(0, 0, 0, 0)
        self._row(aw, "Entrate in più al massimo per segnale", "Oltre questo numero le altre richieste del canale "
                  "vengono ignorate.", self.sp_add_max)
        l7.addWidget(self.add_wrap)
        self.add_wrap.setVisible(s["follow_add_entry"])
        self.sw_add_entry.toggled.connect(lambda on: self.add_wrap.setVisible(on))
        self.sw_protect = Switch(s["protect_chatter"])
        self._row(l7, "Protezione dai messaggi che non sono istruzioni", "Commenti e racconti («ho aggiunto un'entrata "
                  "a 3633 e ho fatto…», «I closed…»), domande, riepiloghi dei risultati e pubblicità non diventano mai "
                  "segnali né istruzioni. Consigliato: acceso.", self.sw_protect)
        lay.addWidget(c7)

        # orario
        c5, l5 = _card(spacing=14)
        l5.addWidget(_label("ORARIO", "section"))
        self.sw_hours = Switch(s["hours_enabled"])
        self._row(l5, "Opera solo in un orario", "Fuori orario i nuovi segnali vengono ignorati.", self.sw_hours)
        self.tm_start = QTimeEdit(QTime.fromString(s["hours_start"], "HH:mm"))
        self.tm_end = QTimeEdit(QTime.fromString(s["hours_end"], "HH:mm"))
        for tm in (self.tm_start, self.tm_end):
            tm.setDisplayFormat("HH:mm")
            tm.setFixedWidth(80)
            tm.setAlignment(Qt.AlignCenter)
        times = QHBoxLayout()
        times.addWidget(_label("dalle", "muted"))
        times.addWidget(self.tm_start)
        times.addWidget(_label("alle", "muted"))
        times.addWidget(self.tm_end)
        self.hours_wrap = QWidget()
        hw = QVBoxLayout(self.hours_wrap)
        hw.setContentsMargins(0, 0, 0, 0)
        self._row(hw, "Orario", "Ora del Mac.", times)
        l5.addWidget(self.hours_wrap)
        self.sw_hours.toggled.connect(self.hours_wrap.setVisible)
        self.hours_wrap.setVisible(s["hours_enabled"])
        lay.addWidget(c5)
        lay.addStretch(1)
        return w

    LOT_SPEC = {
        "fixed": ("Lotto per posizione", "Es. 0,01 = micro lotto.", 0.01, 100, 2, 0.01, ""),
        "risk_percent": ("Rischio per segnale", "Percentuale del saldo che si perde se tocca lo Stop Loss.", 0.1, 20, 1, 0.1, " %"),
        "risk_money": ("Rischio per segnale", "Importo nella valuta del conto che si perde se tocca lo Stop Loss.", 1, 1e7, 2, 1, ""),
    }

    def _apply_lot_mode(self, mode):
        _t, _d, lo, hi, dec, step, suf = self.LOT_SPEC[mode]
        self.sp_lot.setDecimals(dec)
        self.sp_lot.setRange(lo, hi)
        self.sp_lot.setSingleStep(step)
        self.sp_lot.setSuffix(suf)
        self.sp_lot.setValue(float(self._lot_vals[mode]))

    def _lot_mode_changed(self):
        self._lot_vals[self._lot_mode] = round(self.sp_lot.value(), 4)
        self._lot_mode = self.cb_lot_mode.currentData()
        self._apply_lot_mode(self._lot_mode)
        self._update_lot_labels()

    def _update_lot_labels(self):
        t, d, *_ = self.LOT_SPEC[self._lot_mode]
        self.lbl_lot_title.setText(t)
        self.lbl_lot_desc.setText(d)

    def trading_values(self) -> dict:
        """Valori della pagina Trading (solo queste chiavi vengono salvate)."""
        self._lot_vals[self._lot_mode] = round(self.sp_lot.value(), 4)
        maxlot, maxpos = round(self.sp_maxlot.value(), 2), self.sp_maxpos.value()
        return {
            "dry_run": self.sw_dry.isChecked(),
            "allow_real": self.sw_real.isChecked(),
            "lot_mode": self._lot_mode,
            "fixed_lot": self._lot_vals["fixed"],
            "risk_percent": self._lot_vals["risk_percent"],
            "risk_money": self._lot_vals["risk_money"],
            "max_lot_per_trade": maxlot,
            "max_open_trades": maxpos,
            "multi_tp_mode": self.cb_tp.currentData(),
            "tp_pick": self.tp_pick.value(),
            "max_tps": 0,                       # ora si sceglie dal menu «TP da copiare»
            "no_sl_mode": self.cb_nosl.currentData(),
            "default_sl_points": self.sp_slpts.value(),
            "instant_entry": self.sw_instant.isChecked(),
            "be_on_tp1": self.sw_be.isChecked(),
            "follow_breakeven": self.sw_follow_be.isChecked(),
            "be_price": self.cb_be_price.currentData(),
            "skip_past_tp1": self.sw_late.isChecked(),
            "follow_move_sl": self.sw_move_sl.isChecked(),
            "follow_move_tp": self.sw_move_tp.isChecked(),
            "follow_add_entry": self.sw_add_entry.isChecked(),
            "add_entry_max": self.sp_add_max.value(),
            "protect_chatter": self.sw_protect.isChecked(),
            "be_after_points": self.sp_be_after.value(),
            "be_offset_points": self.sp_be_off.value(),
            "tp_hit_action": self.cb_tphit.currentData(),
            "tp_hit_partial_percent": self.sp_tphit_pct.value(),
            "hours_enabled": self.sw_hours.isChecked(),
            "hours_start": self.tm_start.time().toString("HH:mm"),
            "hours_end": self.tm_end.time().toString("HH:mm"),
            "ignore_duplicates": self.sw_dup.isChecked(),
            "duplicate_window_min": self.sp_dup.value(),
            "zone_wait": self.sw_zone.isChecked(),
            "zone_wait_seconds": self.sp_zone_sec.value(),
            "min_sl_distance_pips": self.sp_sl_min.value(),
            "zone_margin_points": self.sp_zone_margin.value(),
            "max_spread_points": self.sp_spread.value(),
            "sl_adjust_points": self.sp_sl_adj.value(),
            "tp_adjust_points": self.sp_tp_adj.value(),
            "direction_filter": self.cb_dir.currentData(),
            "trailing_points": self.sp_trail.value(),
        }

    # ------------------------------------------------------------ prova messaggio
    # ------------------------------------------------------------ notifiche su Telegram
    def _page_notify(self):
        s = self.s
        w, lay = self._page("Notifiche", "Ricevi su Telegram un messaggio quando il programma apre o chiude "
                                         "un'operazione, e ogni sera il riepilogo della giornata.")
        c1, l1 = _card(spacing=10)
        l1.addWidget(_label("IL TUO BOT", "section"))
        self.lbl_notify_state = _label("", "h2")
        l1.addWidget(self.lbl_notify_state)
        l1.addWidget(_label(
            "Serve un bot tuo, gratis, così il telefono suona quando arriva un messaggio:\n"
            "1. In Telegram cerca <b>@BotFather</b> (con la spunta blu) e scrivigli /newbot\n"
            "2. Scegli un nome (es. «Il mio Copier») e poi un nome utente che finisce con «bot»\n"
            "3. BotFather ti risponde con un codice tipo 123456789:ABC…: copialo qui sotto e premi «Collega»"
            .replace("\n", "<br>"), "muted", wrap=True))
        row = QHBoxLayout()
        self.ed_bot = QLineEdit(s.get("notify_bot_token", ""))
        self.ed_bot.setPlaceholderText("Codice del bot (da @BotFather)")
        row.addWidget(self.ed_bot, 1)
        row.addWidget(_btn("Apri @BotFather", lambda: QDesktopServices.openUrl(QUrl("https://t.me/BotFather")), "ghost"))
        row.addWidget(_btn("Collega", self.notify_connect, "primary"))
        l1.addLayout(row)
        lay.addWidget(c1)

        c2, l2 = _card(spacing=14)
        l2.addWidget(_label("COSA TI MANDA", "section"))
        self.sw_n_open = Switch(s.get("notify_open", True))
        self._row(l2, "Operazione aperta", "Canale, BUY/SELL, lotti, prezzo, SL e TP, con il messaggio del canale.",
                  self.sw_n_open)
        self.sw_n_close = Switch(s.get("notify_close", True))
        self._row(l2, "Operazione chiusa", "Risultato in euro (con commissioni e swap) e se è andata a TP, SL o pareggio.",
                  self.sw_n_close)
        self.sw_n_sum = Switch(s.get("notify_summary", True))
        self.tm_sum = QTimeEdit(QTime.fromString(s.get("notify_summary_time", "22:00"), "HH:mm"))
        self.tm_sum.setDisplayFormat("HH:mm")
        self.tm_sum.setFixedWidth(80)
        self.tm_sum.setAlignment(Qt.AlignCenter)
        sum_box = QHBoxLayout()
        sum_box.addWidget(_label("alle", "muted"))
        sum_box.addWidget(self.tm_sum)
        sum_box.addWidget(self.sw_n_sum)
        self._row(l2, "Riepilogo della giornata", "Operazioni aperte e chiuse, vinte e perse, guadagno della giornata, "
                  "conto e operazioni ancora aperte con il loro messaggio. Ora del Mac.", sum_box)
        self.sw_n_video = Switch(s.get("notify_summary_format", "text") == "video")
        self._row(l2, "Riepilogo come video", "Al posto del testo, un video animato della giornata (circa 20 secondi, "
                  "con musica): guadagno che conta, curva della giornata, operazioni chiuse, coriandoli se va bene. "
                  "La prima volta installa da solo il componente video. Se non riesce ti arriva il testo.",
                  self.sw_n_video)
        self.sw_n_streak = Switch(s.get("streak_alert", True))
        self._row(l2, "Avviso dopo 3 Stop Loss di fila", "Se un canale prende 3 SL di fila controllo i dati di "
                  "MetaTrader e ti dico il motivo più probabile (ritardo, SL stretti, notizie, mercato agitato, canale "
                  "che sbaglia…), con il pulsante per smettere di copiarlo. Appare anche qui nell'app.",
                  self.sw_n_streak)
        self.sw_n_chat = Switch(s.get("notify_chat", True))
        self._row(l2, "Rispondi quando gli scrivi", "Scrivi al bot come in una chat: «com'è andata oggi?», "
                  "«fammi vedere l'ultima operazione», «operazioni aperte», «chiudi tutto», «pausa»… "
                  "Per chiudere o mettere in pausa chiede sempre conferma con un pulsante.", self.sw_n_chat)
        for sw in (self.sw_n_open, self.sw_n_close, self.sw_n_sum, self.sw_n_chat, self.sw_n_streak,
                   self.sw_n_video):
            sw.toggled.connect(lambda _c: self._notify_prefs())
        self.tm_sum.timeChanged.connect(lambda _t: self._notify_prefs())
        btns = QHBoxLayout()
        btns.addStretch(1)
        self.btn_n_test = _btn("Manda il riepilogo adesso", self.notify_summary_now)
        self.btn_n_off = _btn("Scollega", self.notify_disconnect, "ghost")
        btns.addWidget(self.btn_n_off)
        btns.addWidget(self.btn_n_test)
        l2.addLayout(btns)
        lay.addWidget(c2)
        lay.addStretch(1)
        self._notify_refresh()
        return w

    def _notify_prefs(self):
        """Le scelte delle notifiche si salvano subito."""
        vals = {"notify_open": self.sw_n_open.isChecked(), "notify_close": self.sw_n_close.isChecked(),
                "notify_summary": self.sw_n_sum.isChecked(), "notify_summary_time": self.tm_sum.time().toString("HH:mm"),
                "notify_chat": self.sw_n_chat.isChecked(), "streak_alert": self.sw_n_streak.isChecked(),
                "notify_summary_format": "video" if self.sw_n_video.isChecked() else "text"}
        self.engine.settings.update(vals)
        self.s.update(vals)

    def _notify_refresh(self):
        st = self.engine.settings.get()
        on = bool(st.get("notify_enabled") and st.get("notify_bot_token") and st.get("notify_chat_id"))
        self.lbl_notify_state.setText(_pill(GREEN if on else MUTED, "Notifiche attive" if on else "Non collegato"))
        self.btn_n_test.setEnabled(on)
        self.btn_n_off.setVisible(on)

    def notify_connect(self):
        token = self.ed_bot.text().strip()
        if ":" not in token or len(token) < 20:
            QMessageBox.warning(self, "Codice del bot", "Incolla il codice che ti ha dato @BotFather "
                                "(è fatto così: 123456789:ABC…).")
            return
        try:
            name = _busy(lambda: self.engine.call(self.engine.notifier.connect(token), timeout=40))
        except Exception as e:
            QMessageBox.warning(self, "Notifiche", f"Collegamento non riuscito:\n{e}")
            return
        self.s.update({k: self.engine.settings[k] for k in ("notify_bot_token", "notify_chat_id", "notify_enabled")})
        self._notify_refresh()
        QMessageBox.information(self, "Notifiche", f"Collegato al bot @{name}.\n\nTi ho mandato un messaggio di prova "
                                "su Telegram.")

    def notify_summary_now(self):
        try:
            n = self.engine.notifier
            video = self.engine.settings.get().get("notify_summary_format") == "video"
            ok = _busy(lambda: self.engine.call(n.video_summary(force=True) if video else n.summary(force=True),
                                                timeout=900 if video else 40))
        except Exception as e:
            ok = False
            QMessageBox.warning(self, "Notifiche", f"Riepilogo non inviato:\n{e}")
            return
        if ok:
            QMessageBox.information(self, "Notifiche", "Riepilogo inviato su Telegram.")
        else:
            QMessageBox.warning(self, "Notifiche", "Riepilogo non inviato: controlla che MetaTrader e il bot siano collegati.")

    def notify_disconnect(self):
        if QMessageBox.question(self, "Notifiche", "Smettere di mandare le notifiche su Telegram?") != QMessageBox.Yes:
            return
        vals = {"notify_enabled": False, "notify_chat_id": ""}
        self.engine.settings.update(vals)
        self.s.update(vals)
        self._notify_refresh()

    # ------------------------------------------------------------ Lettore AI
    AI_SITES = {"gemini": "https://aistudio.google.com/app/apikey", "openai": "https://platform.openai.com/api-keys"}

    def _page_ai(self):
        s = self.s
        w, lay = self._page("Lettore AI", "Un'intelligenza artificiale lavora insieme al lettore del programma: rilegge "
                                          "le istruzioni dei canali e i messaggi dubbi, capisce se sono istruzioni vere "
                                          "o solo commenti, cosa fare e su quale operazione. E nel bot di Telegram "
                                          "risponde alle tue domande con tutti i dati del programma. Se non metti "
                                          "nessuna chiave, o se l'AI smette di rispondere, il programma fa da solo come "
                                          "sempre, senza fermarsi.")
        c1, l1 = _card(spacing=10)
        l1.addWidget(_label("LA TUA CHIAVE", "section"))
        self.lbl_ai_state = _label("", "h2", wrap=True)
        l1.addWidget(self.lbl_ai_state)
        self.cb_ai_prov = QComboBox()
        self.cb_ai_prov.addItem("Google Gemini — gratis", "gemini")
        self.cb_ai_prov.addItem("ChatGPT (OpenAI) — a consumo, frazioni di centesimo", "openai")
        self.cb_ai_prov.setCurrentIndex(1 if s.get("ai_provider") == "openai" else 0)
        self.cb_ai_prov.currentIndexChanged.connect(lambda _i: self._ai_steps())
        self._row(l1, "Servizio", "Gemini è gratis (con un limite di richieste al giorno). ChatGPT usa il credito "
                  "del tuo account OpenAI.", self.cb_ai_prov)
        self.lbl_ai_steps = _label("", "muted", wrap=True)
        l1.addWidget(self.lbl_ai_steps)
        row = QHBoxLayout()
        self.ed_ai_key = QLineEdit(s.get("ai_key", ""))
        self.ed_ai_key.setEchoMode(QLineEdit.Password)
        self.ed_ai_key.setPlaceholderText("Incolla qui la chiave")
        row.addWidget(self.ed_ai_key, 1)
        self.btn_ai_show = _btn("Mostra", self._ai_toggle_show, "ghost")
        row.addWidget(self.btn_ai_show)
        row.addWidget(_btn("Apri il sito", lambda: QDesktopServices.openUrl(
            QUrl(self.AI_SITES.get(self.cb_ai_prov.currentData(), self.AI_SITES["gemini"]))), "ghost"))
        row.addWidget(_btn("Collega", self.ai_connect, "primary"))
        l1.addLayout(row)
        lay.addWidget(c1)

        c2, l2 = _card(spacing=12)
        l2.addWidget(_label("COME LAVORA", "section"))
        self.sw_ai = Switch(s.get("ai_enabled", True))
        self.sw_ai.toggled.connect(self._ai_switch)
        self._row(l2, "Usa il Lettore AI sui messaggi dei canali", "Spento, o senza chiave, il programma legge i "
                  "messaggi da solo. Se Google risponde lentamente conviene spegnerlo: le istruzioni non devono "
                  "aspettare.", self.sw_ai)
        l2.addWidget(_label(
            "• <b>Istruzioni</b> («mettete a pareggio», «chiudete metà», «spostate lo SL a…», «chiudete il sell»): "
            "l'AI capisce cosa fare e su quale operazione aperta del canale.<br>"
            "• <b>Messaggi normali</b> (risultati, commenti, domande, analisi, pubblicità, «non chiudete ancora»): "
            "l'AI li riconosce e non viene eseguito niente.<br>"
            "• <b>Segnali completi e chiari</b>: si aprono subito, senza aspettare l'AI (nessun secondo perso).<br>"
            "• <b>Sicurezza</b>: ogni prezzo usato dall'AI deve essere scritto nel messaggio; i limiti, i filtri e le "
            "tue impostazioni valgono sempre.<br>"
            "• <b>Se l'AI non risponde</b> (internet, limite gratuito finito, chiave sbagliata): il programma continua "
            "da solo e l'AI riprende da sola appena torna disponibile.<br>"
            "• <b>Privacy</b>: all'AI arriva solo il testo dei messaggi dei canali copiati e i dati delle operazioni di "
            "quel canale (simbolo, BUY/SELL, prezzi). Niente conto, niente password. La chiave resta su questo Mac.",
            "muted", wrap=True))
        self.sw_ai_bot = Switch(s.get("ai_bot", True))
        self.sw_ai_bot.toggled.connect(self._ai_bot_switch)
        self._row(l2, "Usa l'AI nel bot di Telegram", "Le domande libere e di opinione («conviene ancora questo "
                  "canale?», «perché questo mese perdo?») le ragiona l'AI con tutti i dati del programma. Qui qualche "
                  "secondo di attesa non è un problema. Per chiedere direttamente a lei inizia con «AI,».",
                  self.sw_ai_bot)
        self.lbl_ai_bot = _label("", "muted", wrap=True)
        l2.addWidget(self.lbl_ai_bot)
        l2.addWidget(_label(
            "• <b>Privacy nel bot</b>: all'AI arrivano anche i numeri del conto (saldo, risultati, operazioni, "
            "Radar, impostazioni), ma non il numero del conto, il nome, il server né le password. Con la chiave "
            "gratuita di Google, Google può usare i testi per migliorare i suoi servizi.<br>"
            "• L'AI nel bot risponde e basta: chiudere, mettere a pareggio o cambiare impostazioni lo fai sempre tu "
            "(con conferma).", "muted", wrap=True))
        btns = QHBoxLayout()
        btns.addStretch(1)
        self.btn_ai_off = _btn("Scollega la chiave", self.ai_disconnect, "ghost")
        btns.addWidget(self.btn_ai_off)
        l2.addLayout(btns)
        lay.addWidget(c2)

        c3, l3 = _card(spacing=8)
        l3.addWidget(_label("ULTIME DECISIONI DELL'AI", "section"))
        self.lbl_ai_hist = _label("", "muted", wrap=True)
        self.lbl_ai_hist.setTextInteractionFlags(Qt.TextSelectableByMouse)
        l3.addWidget(self.lbl_ai_hist)
        lay.addWidget(c3)
        lay.addStretch(1)
        self._ai_steps()
        self._ai_refresh()
        return w

    def _ai_steps(self):
        if self.cb_ai_prov.currentData() == "openai":
            txt = ("1. Premi «Apri il sito»: si apre la pagina delle chiavi di OpenAI (entra con il tuo account)<br>"
                   "2. Serve un po' di credito (Settings → Billing): ogni messaggio letto costa una frazione di "
                   "centesimo. L'abbonamento ChatGPT Plus è separato e non vale per le chiavi<br>"
                   "3. Premi «Create new secret key», copia la chiave (inizia con «sk-»), incollala qui sotto e premi "
                   "«Collega»")
        else:
            txt = ("1. Premi «Apri il sito»: si apre Google AI Studio (entra con il tuo account Google, è gratis)<br>"
                   "2. Premi «Create API key» («Crea chiave API») e conferma il progetto proposto<br>"
                   "3. Copia la chiave (inizia con «AIza»), incollala qui sotto e premi «Collega»<br>"
                   "Il limite gratuito è di un certo numero di letture al giorno: l'AI legge solo le istruzioni e i "
                   "messaggi dubbi, e se il limite finisce il programma continua da solo fino al giorno dopo.")
        self.lbl_ai_steps.setText(txt)

    def _ai_toggle_show(self):
        hidden = self.ed_ai_key.echoMode() == QLineEdit.Password
        self.ed_ai_key.setEchoMode(QLineEdit.Normal if hidden else QLineEdit.Password)
        self.btn_ai_show.setText("Nascondi" if hidden else "Mostra")

    def _ai_key_changed(self) -> bool:
        key = self.ed_ai_key.text().strip()
        return bool(key) and (key, self.cb_ai_prov.currentData()) != (self.s.get("ai_key") or "",
                                                                       self.s.get("ai_provider") or "gemini")

    def _ai_refresh(self):
        st = self.engine.settings.get()
        level, text = self.engine.ai.status(st)
        color = {"ok": GREEN, "warn": AMBER}.get(level, MUTED)
        self.lbl_ai_state.setText(_pill(color, html.escape(text)))
        self.btn_ai_off.setVisible(bool(st.get("ai_key")))
        if hasattr(self, "lbl_ai_bot"):
            asst = getattr(self.engine, "assistant", None)
            if not st.get("ai_key"):
                bot = "AI nel bot: serve la chiave (qui sopra)."
            elif not st.get("ai_bot", True):
                bot = "AI nel bot: spenta. Il bot risponde da solo, come sempre."
            elif asst is not None and not asst.active(st):
                bot = "AI nel bot: pronta, ma prima collega il bot in Impostazioni → Notifiche."
            elif self.engine.ai.bot_available(st):
                bot = "AI nel bot: attiva ✓ — scrivi al bot, per esempio «AI, conviene ancora questo canale?»"
            else:
                bot = "AI nel bot: la chiave è stata rifiutata, controllala."
            self.lbl_ai_bot.setText(bot)
        try:
            hist = list(self.engine.ai.history)[-8:][::-1]
        except RuntimeError:                         # il motore l'ha appena aggiornata: riprovo al giro dopo
            return
        if not hist:
            self.lbl_ai_hist.setText("Ancora nessuna. Qui vedi cosa ha deciso l'AI sugli ultimi messaggi "
                                     "(trovi tutto anche in Attività).")
            return
        rows = []
        for h in hist:
            when = dt.datetime.fromtimestamp(h["t"]).strftime("%H:%M")
            txt = " ".join(h["text"].split())
            txt = txt if len(txt) <= 90 else txt[:89] + "…"
            rows.append(f"<b>{when}</b> · {html.escape(h.get('channel') or '')} · «{html.escape(txt)}»<br>"
                        f"&nbsp;&nbsp;→ <b>{html.escape(h.get('reading') or '')}</b> · {html.escape(h['note'])}")
        self.lbl_ai_hist.setText("<br>".join(rows))

    def _ai_switch(self, on):
        self.engine.settings.update({"ai_enabled": bool(on)})
        self.s["ai_enabled"] = bool(on)
        self._ai_refresh()

    def _ai_bot_switch(self, on):
        self.engine.settings.update({"ai_bot": bool(on)})
        self.s["ai_bot"] = bool(on)
        self._ai_refresh()

    def ai_connect(self):
        key = self.ed_ai_key.text().strip()
        prov = self.cb_ai_prov.currentData()
        if len(key) < 20 or " " in key:
            QMessageBox.warning(self, "Lettore AI", "Incolla la chiave intera: "
                                + ("inizia con «sk-»." if prov == "openai" else "inizia con «AIza»."))
            return
        try:
            res = _busy(lambda: self.engine.call(self.engine.ai.test(
                prov, key, reader=bool(self.s.get("ai_enabled", True)), bot=bool(self.s.get("ai_bot", True))),
                timeout=150))
        except Exception as e:
            if QMessageBox.question(self, "Lettore AI", f"Prova non riuscita: {e}\n\nSalvare lo stesso la chiave? "
                                    "Il programma riproverà da solo; intanto legge i messaggi da solo.") \
                    != QMessageBox.Yes:
                return
            res = None
        vals = {"ai_key": key, "ai_provider": prov}
        # gli interruttori restano come li hai messi; se Google adesso è lento, la lettura dei canali si spegne
        # (le istruzioni non devono aspettare), il bot di Telegram invece può usarla lo stesso
        if res and self.engine.ai.reader_slow and self.s.get("ai_enabled", True):
            vals["ai_enabled"] = False
        self.engine.settings.update(vals)
        self.s.update(vals)
        self.sw_ai.blockSignals(True)
        self.sw_ai.setChecked(bool(self.s.get("ai_enabled", True)))
        self.sw_ai.blockSignals(False)
        self._ai_refresh()
        if res:
            QMessageBox.information(self, "Lettore AI", res)

    def ai_disconnect(self):
        if QMessageBox.question(self, "Lettore AI", "Togliere la chiave? Il programma leggerà i messaggi da solo.") \
                != QMessageBox.Yes:
            return
        self.engine.settings.update({"ai_key": ""})
        self.s["ai_key"] = ""
        self.ed_ai_key.clear()
        self._ai_refresh()

    def _page_test(self):
        w, lay = self._page("Prova un messaggio", "Incolla un messaggio del canale: vedi come viene letto e cosa verrebbe "
                                                    "eseguito con le impostazioni attuali. Non viene inviato nulla.")
        c, cl = _card()
        self.test_in = QPlainTextEdit()
        self.test_in.setPlaceholderText("XAUUSD BUY 2350\nSL 2340\nTP1 2355\nTP2 2360")
        self.test_in.setMinimumHeight(120)
        self.test_in.setStyleSheet(f"background:{BG}; border:1px solid {BORDER}; border-radius:8px; padding:6px;")
        cl.addWidget(self.test_in)
        b = QHBoxLayout()
        b.addStretch(1)
        b.addWidget(_btn("Analizza", self.run_test, "primary"))
        cl.addLayout(b)
        self.test_out = _label("", wrap=True)
        self.test_out.setTextInteractionFlags(Qt.TextSelectableByMouse)
        cl.addWidget(self.test_out)
        lay.addWidget(c)
        lay.addStretch(1)
        return w

    def current_values(self) -> dict:
        vals = self.engine.settings.get()
        vals.update(self.trading_values())
        return vals

    def run_test(self):
        text = self.test_in.toPlainText().strip()
        if not text:
            return
        try:
            self.test_out.setText(_busy(lambda: self.engine.test_message(text, self.current_values())))
        except Exception as e:
            self.test_out.setText(f"Errore: {e}")

    # ------------------------------------------------------------ salva
    def save(self):
        vals = self.trading_values()
        if self.ed_api_id.text().strip():
            vals["tg_api_id"] = self.ed_api_id.text().strip()
            vals["tg_api_hash"] = self.ed_api_hash.text().strip()
        vals["tg_channels"] = self._checked_channels()
        vals["radar_channels"] = self._radar_list()
        vals["mt5_dir"] = self.ed_mt5_dir.text().strip()
        if self._ai_key_changed():                   # chiave del Lettore AI incollata ma non ancora collegata
            vals["ai_key"] = self.ed_ai_key.text().strip()
            vals["ai_provider"] = self.cb_ai_prov.currentData()
        # limiti collegati, così non bloccano mai le scelte qui sopra
        if (vals["max_lot_per_trade"], vals["max_open_trades"]) != (self.s["max_lot_per_trade"], self.s["max_open_trades"]):
            vals["max_total_lots"] = max(self.s["max_total_lots"],
                                         round(vals["max_lot_per_trade"] * vals["max_open_trades"], 2))
            vals["max_trades_per_symbol"] = max(self.s["max_trades_per_symbol"], vals["max_open_trades"])
        if vals["allow_real"] and not self.s["allow_real"] and not vals["dry_run"]:
            if QMessageBox.question(self, "Conto reale", "Hai attivato le operazioni sul conto REALE. Confermi?") != QMessageBox.Yes:
                return
        if self.engine.tg_authorized and not vals["tg_channels"]:
            if QMessageBox.question(self, "Nessun canale",
                                    "Non hai attivato nessun canale: il programma non riceverà segnali.\n\n"
                                    "Chiudere lo stesso?") != QMessageBox.Yes:
                self.nav.setCurrentRow(0)
                return
        old = self.s
        self.engine.settings.update(vals)
        if vals["mt5_dir"] != old["mt5_dir"]:
            self.engine.setup_bridge()
        try:
            if (vals.get("tg_api_id"), vals.get("tg_api_hash")) != (old["tg_api_id"], old["tg_api_hash"]) or \
                    vals["tg_channels"] != old["tg_channels"]:
                self.engine.call(self.engine.start_telegram(), timeout=30)
        except Exception as e:
            QMessageBox.warning(self, "Telegram", f"Impostazioni salvate, ma Telegram non si è collegato:\n{e}")
        self.accept()
