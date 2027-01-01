"""Interfaccia grafica (PySide6): finestra principale + impostazioni essenziali."""
from __future__ import annotations

import datetime as dt
import html
import logging
import re
import threading
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRectF, QSize, Qt, QTime, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QDesktopServices, QFont, QImage, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (
    QAbstractButton, QAbstractItemView, QApplication, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFrame, QGridLayout,
    QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
    QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QSpinBox, QSplitter, QStackedWidget, QTableWidget,
    QTableWidgetItem, QTextEdit, QTimeEdit, QToolButton, QMenu, QVBoxLayout, QWidget,
)

from . import pack, updater
from .bridge import find_common_files_dir
from .mt5_install import install_ea
from .plan import MINE, SAME, Blocked, Plan
from .radar import summary as radar_summary
from .story import Story
from .settings import CHANNEL_OWN, TOGETHER, for_channel, own_sets

# ----------------------------------------------------------------------------- palette (crema, nero caldo e oro)
BG, SURFACE, SURFACE2, BORDER = "#f4f0e8", "#fffdf9", "#efe8dc", "#e3d9c9"
TEXT, MUTED, FAINT = "#17140f", "#6e6455", "#a3988a"
GREEN, RED, AMBER, BLUE = "#2e9a5f", "#c9503d", "#b7801a", "#3a6db0"
GOLD, GOLD_HI, GOLD_DK = "#b08a4e", "#d9bb84", "#8c6b33"   # GOLD_DK: l'oro delle scritte
INK = "#17140f"                              # bottoni principali: neri, come le pillole del sito
CARD = SURFACE
GOLD_LINE = BORDER
GOLD_GRAD = f"qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {GOLD_DK}, stop:1 {GOLD_HI})"
HEAD = '"Sora", "Inter", "Helvetica Neue", sans-serif'
SANS = '"Inter", "Helvetica Neue", "Segoe UI", sans-serif'
MONO = '"JetBrains Mono", "Menlo", "Consolas", monospace'
SERIF = HEAD                                 # nome di prima: i titoli ora sono in Sora
GREEN_BG, RED_BG = "#e3f2e9", "#f8e6e2"

LOG_COLORS = {"msg": "#4a4236", "ai": BLUE, "trade": GOLD_DK, "ok": GREEN, "warn": AMBER, "error": RED, "info": MUTED}

FONTS_DIR = Path(__file__).resolve().parent / "fonts"


def load_fonts():
    """I caratteri della finestra (Sora per i titoli, Inter per i testi, JetBrains Mono per numeri e prezzi), dentro
    il programma: liberi (licenza OFL), niente da installare."""
    from PySide6.QtGui import QFontDatabase
    for f in ("Sora.ttf", "Inter.ttf", "JetBrainsMono.ttf"):
        try:
            if (FONTS_DIR / f).exists():
                QFontDatabase.addApplicationFont(str(FONTS_DIR / f))
        except Exception:      # noqa: BLE001 - senza i caratteri si usano quelli del Mac
            pass


STYLE = f"""
* {{ font-family: {SANS}; font-size: 13px; }}
QWidget {{ color: {TEXT}; background: transparent; }}
QMainWindow, QDialog {{ background: {BG}; }}
QFrame#card {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 22px; }}
QFrame#trade {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 20px; }}
QFrame#banner {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 18px; }}
QLabel#h1 {{ font-family: {HEAD}; font-size: 24px; font-weight: 700; color: {TEXT}; }}
QLabel#h2 {{ font-family: {HEAD}; font-size: 16px; font-weight: 600; color: {TEXT}; }}
QLabel#brand {{ font-family: {HEAD}; font-size: 19px; font-weight: 700; color: {TEXT}; }}
QLabel#brandSub {{ font-family: {MONO}; font-size: 10px; letter-spacing: 3px; color: {GOLD_DK}; }}
QLabel#section {{ font-family: {MONO}; color: {GOLD_DK}; font-size: 11px; font-weight: 600; letter-spacing: 2px; }}
QLabel#muted {{ color: {MUTED}; font-size: 12px; }}
QLabel#mono {{ font-family: {MONO}; }}
QLabel#pill {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 12px; padding: 5px 12px;
  font-family: {MONO}; font-size: 11px; }}
QLabel#big {{ font-family: {HEAD}; font-size: 30px; font-weight: 700; }}
QLabel#chip {{ background: {SURFACE2}; border: 1px solid {BORDER}; border-radius: 10px; padding: 3px 10px;
  font-family: {MONO}; font-size: 11px; color: {MUTED}; }}
QLabel#chipOk {{ background: {GREEN_BG}; border: 1px solid #b9dcc6; border-radius: 10px; padding: 3px 10px;
  font-family: {MONO}; font-size: 11px; color: {GREEN}; font-weight: 600; }}
QLabel#buy {{ background: {GREEN_BG}; color: {GREEN}; border-radius: 10px; padding: 3px 10px; font-family: {MONO};
  font-size: 11px; font-weight: 700; }}
QLabel#sell {{ background: {RED_BG}; color: {RED}; border-radius: 10px; padding: 3px 10px; font-family: {MONO};
  font-size: 11px; font-weight: 700; }}
QTextEdit, QPlainTextEdit {{ background: transparent; border: none; }}
QPlainTextEdit {{ background: {SURFACE2}; border: 1px solid {BORDER}; border-radius: 12px; padding: 8px; }}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QTimeEdit {{
  background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 12px; padding: 7px 10px; min-height: 18px; }}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QTimeEdit:focus {{ border-color: {GOLD}; }}
QComboBox::drop-down {{ border: none; width: 20px; }}
QComboBox {{ min-width: 190px; }}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{ width: 8px; border: none; background: transparent; }}
QAbstractSpinBox::up-arrow, QAbstractSpinBox::down-arrow {{ image: none; width: 0px; height: 0px; }}
QToolButton#tpPick {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 12px; padding: 7px 10px;
  min-width: 174px; min-height: 18px; text-align: left; }}
QToolButton#tpPick:hover {{ border-color: {GOLD}; }}
QToolButton#tpPick::menu-indicator {{ subcontrol-position: right center; right: 6px; }}
QMenu {{ background: {SURFACE}; border: 1px solid {BORDER}; padding: 4px; }}
QMenu::item {{ padding: 6px 22px 6px 22px; border-radius: 8px; }}
QMenu::item:selected {{ background: {SURFACE2}; }}
QComboBox QAbstractItemView {{ background: {SURFACE}; border: 1px solid {BORDER}; selection-background-color: {SURFACE2};
  selection-color: {TEXT}; }}
QPushButton {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 16px; padding: 7px 16px; font-weight: 600; }}
QPushButton:hover {{ border-color: {TEXT}; }}
QPushButton#primary {{ background: {INK}; border: 1px solid {INK}; color: #fbf7ef; font-weight: 700; }}
QPushButton#primary:hover {{ background: #2b251c; }}
QPushButton#danger {{ color: {RED}; border-color: #ebc4bb; }}
QPushButton#danger:hover {{ background: {RED_BG}; }}
QPushButton#ghost {{ background: transparent; border: none; color: {MUTED}; padding: 6px 8px; font-weight: 500; }}
QPushButton#ghost:hover {{ color: {TEXT}; }}
QPushButton#folder {{ background: {SURFACE2}; border: 1px solid {BORDER}; border-bottom: none; color: {MUTED}; padding: 9px 16px;
  border-radius: 0px; border-top-left-radius: 12px; border-top-right-radius: 12px; font-weight: 600; }}
QPushButton#folder:hover {{ color: {TEXT}; }}
QPushButton#folder:checked {{ background: {TEXT}; border-color: {TEXT}; color: {BG}; }}
QPushButton#small {{ background: {SURFACE2}; border: 1px solid {BORDER}; border-radius: 11px; padding: 4px 12px;
  font-size: 12px; font-weight: 600; }}
QPushButton#small:hover {{ border-color: {TEXT}; }}
QFrame#segbox {{ background: {SURFACE2}; border: 1px solid {BORDER}; border-radius: 16px; }}
QPushButton#seg {{ background: transparent; border: none; border-radius: 13px; padding: 6px 12px; color: {TEXT}; font-weight: 500; }}
QPushButton#seg:hover {{ background: {BORDER}; }}
QPushButton#seg:checked {{ background: {INK}; color: #fbf7ef; font-weight: 600; }}
QPushButton#who {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 17px; padding: 8px 18px; color: {TEXT}; font-weight: 600; }}
QPushButton#who:hover {{ border-color: {TEXT}; }}
QPushButton#who:checked {{ background: {INK}; border-color: {INK}; color: #fbf7ef; }}
QPushButton#link {{ background: transparent; border: none; color: {GOLD_DK}; padding: 0; font-size: 12px; font-weight: 600; text-align: left; }}
QPushButton#link:hover {{ color: {TEXT}; }}
QPushButton#fold {{ background: transparent; border: none; padding: 0; font-size: 15px; font-weight: 600; color: {TEXT}; text-align: left; }}
QPushButton#smallDanger {{ background: {SURFACE}; border: 1px solid #ebc4bb; border-radius: 11px; padding: 4px 12px;
  font-size: 12px; font-weight: 600; color: {RED}; }}
QTableWidget {{ background: transparent; border: none; gridline-color: transparent; selection-background-color: {SURFACE2};
  selection-color: {TEXT}; alternate-background-color: {BG}; }}
QFrame#tile {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 20px; }}
QLabel#tileValue {{ font-family: {HEAD}; font-size: 24px; font-weight: 700; color: {TEXT}; }}
QLabel#logo {{ background: {INK}; color: {GOLD_HI}; border-radius: 10px; font-family: {HEAD}; font-size: 16px; font-weight: 800; }}
QTableWidget::item {{ padding: 4px; border-bottom: 1px solid {BORDER}; }}
QHeaderView::section {{ background: transparent; color: {GOLD_DK}; border: none; border-bottom: 1px solid {BORDER};
  padding: 6px 4px; font-family: {MONO}; font-size: 11px; }}
QListWidget#nav {{ background: transparent; border: none; outline: none; }}
QListWidget#nav::item {{ padding: 10px 14px; border-radius: 14px; color: {MUTED}; margin: 1px 0; }}
QListWidget#nav::item:hover {{ color: {TEXT}; }}
QListWidget#nav::item:selected {{ background: {INK}; color: #fbf7ef; font-weight: 600; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 8px; }}
QScrollBar::handle:vertical {{ background: #d8ccb8; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QSplitter::handle {{ background: transparent; width: 14px; }}
QToolTip {{ background: {SURFACE}; color: {TEXT}; border: 1px solid {BORDER}; }}
QMessageBox {{ background: {BG}; }}
"""


def marble(_w):
    """Prima disegnava il fondo in marmo nero; ora il fondo è color crema (lo dà lo stile)."""
    return None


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
        self.color = color or INK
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
        p.setBrush(QColor(self.color if self.isChecked() else "#d6cbb9"))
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


# ============================================================================= schede delle operazioni
def _fmt(x, digits=2) -> str:
    try:
        return f"{float(x):.{digits}f}"
    except (TypeError, ValueError):
        return "—"


def _ago(ts: float) -> str:
    s = max(0, int(time.time() - ts))
    if s < 60:
        return "adesso"
    if s < 3600:
        return f"{s // 60} min fa"
    if s < 86400:
        return f"{s // 3600} h fa"
    return f"{s // 86400} g fa"


class TradeTrack(QWidget):
    """La barra del trade: Stop Loss a sinistra, entrata, TP1…TPn a destra. Si riempie di verde mentre il prezzo va
    verso i TP (di rosso se va verso lo SL); i TP già presi hanno il segno pieno, il pallino è il prezzo di adesso."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(54)
        self.d = None

    def set_data(self, d):
        self.d = d
        self.update()

    def paintEvent(self, _e):
        d = self.d
        if not d:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w = self.width()
        left, right = 10.0, w - 32.0              # a destra resta lo spazio per il prezzo dell'ultimo TP
        y = 16.0
        buy = d["buy"]
        sl, entry, px = d["sl"], d["entry"], d["price"]
        tps = d["tps"]
        far = tps[-1] if tps else (entry + (entry - sl) * 2 if sl else entry * 1.01)
        start = sl if sl else entry - (far - entry) * 0.5
        span = (far - start) if buy else (start - far)
        if span <= 0:
            p.end()
            return

        def x(v):
            t = ((v - start) if buy else (start - v)) / span
            return left + max(0.0, min(1.0, t)) * (right - left)

        # binario
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#ece5d8"))
        p.drawRoundedRect(QRectF(left, y - 5, right - left, 10), 5, 5)
        # tratto SL → entrata: rosa a righe (la zona del rischio)
        xe = x(entry)
        p.setBrush(QColor("#f1d9d2"))
        p.drawRoundedRect(QRectF(left, y - 5, max(0.0, xe - left), 10), 5, 5)
        pen = QPen(QColor("#e6bfb4"), 1.4)
        p.setPen(pen)
        k = left + 4
        while k < xe - 2:
            p.drawLine(QPointF(k, y + 4), QPointF(min(k + 6, xe), y - 4))
            k += 7
        # riempimento fino al prezzo
        xp = x(px)
        p.setPen(Qt.NoPen)
        if (px - entry) * (1 if buy else -1) >= 0:
            grad_col = QColor(GREEN)
            p.setBrush(grad_col)
            p.drawRoundedRect(QRectF(xe, y - 5, max(0.0, xp - xe), 10), 5, 5)
        else:
            p.setBrush(QColor(RED))
            p.drawRoundedRect(QRectF(xp, y - 5, max(0.0, xe - xp), 10), 5, 5)
        # entrate in più in attesa: cerchi vuoti
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(GOLD_DK), 1.6, Qt.DotLine))
        for lv in d.get("waiting", []):
            p.drawEllipse(QPointF(x(lv), y), 5, 5)
        # TP: cerchi (pieni se presi)
        f = QFont("JetBrains Mono")
        f.setPixelSize(10)
        p.setFont(f)
        for i, tp in enumerate(tps, 1):
            xt = x(tp)
            hit = (px - tp) * (1 if buy else -1) >= 0 or i in d.get("hit", ())
            p.setPen(QPen(QColor("#ffffff"), 2))
            p.setBrush(QColor(GREEN if hit else ("#d6cbb9" if i not in d.get("copied", ()) else "#bfb2a0")))
            p.drawEllipse(QPointF(xt, y), 6.5, 6.5)
            p.setPen(QColor(GREEN if hit else MUTED))
            label = f"TP{i}"
            p.drawText(QRectF(xt - 30, y + 12, 60, 14), Qt.AlignCenter, label)
            p.setPen(QColor(FAINT))
            p.drawText(QRectF(xt - 34, y + 25, 68, 14), Qt.AlignCenter, f"{tp:g}")
        # entrata: tacca nera
        p.setPen(QPen(QColor(INK), 3, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(xe, y - 9), QPointF(xe, y + 9))
        p.setPen(QColor(MUTED))
        p.drawText(QRectF(xe - 34, y + 12, 68, 14), Qt.AlignCenter, "Entrata")
        p.setPen(QColor(FAINT))
        p.drawText(QRectF(xe - 34, y + 25, 68, 14), Qt.AlignCenter, f"{entry:g}")
        if sl:
            p.setPen(QColor(MUTED))
            p.drawText(QRectF(left - 4, y + 12, 50, 14), Qt.AlignLeft, "SL")
            p.setPen(QColor(FAINT))
            p.drawText(QRectF(left - 4, y + 25, 60, 14), Qt.AlignLeft, f"{sl:g}")
        # prezzo di adesso
        p.setPen(QPen(QColor("#ffffff"), 2.5))
        p.setBrush(QColor(GREEN if (px - entry) * (1 if buy else -1) >= 0 else RED))
        p.drawEllipse(QPointF(xp, y), 6, 6)
        p.end()


class TradeCard(QFrame):
    """Scheda di un segnale aperto: direzione, risultato in corso, barra SL → entrata → TP, pulsanti."""

    def __init__(self, on_action, on_chart):
        super().__init__()
        self.setObjectName("trade")
        self.on_action, self.on_chart = on_action, on_chart
        self.tickets: list[int] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(8)
        top = QHBoxLayout()
        top.setSpacing(10)
        self.side = _label("BUY", "buy")
        self.sym = _label("XAUUSD", "mono")
        self.sym.setStyleSheet("font-weight: 700; letter-spacing: 1px;")
        self.when = _label("", "muted")
        top.addWidget(self.side)
        top.addWidget(self.sym)
        top.addStretch(1)
        top.addWidget(self.when)
        lay.addLayout(top)
        mid = QHBoxLayout()
        mid.setSpacing(10)
        self.pl = _label("+0.00", "big")
        self.pl_sub = _label("", "muted")
        mid.addWidget(self.pl, 0, Qt.AlignBottom)
        mid.addWidget(self.pl_sub, 1, Qt.AlignBottom)
        lay.addLayout(mid)
        self.track = TradeTrack()
        lay.addWidget(self.track)
        self.chips = QHBoxLayout()
        self.chips.setSpacing(6)
        lay.addLayout(self.chips)
        btns = QHBoxLayout()
        btns.setSpacing(6)
        btns.addStretch(1)
        btns.addWidget(_btn("Grafico", lambda: self.on_chart(self.tickets[0] if self.tickets else None), "small"))
        btns.addWidget(_btn("Pareggio", lambda: self.on_action("breakeven", self.tickets), "small"))
        btns.addWidget(_btn("Chiudi 50%", lambda: self.on_action("close50", self.tickets), "small"))
        btns.addWidget(_btn("Chiudi", lambda: self.on_action("close", self.tickets), "smallDanger"))
        lay.addLayout(btns)

    def mouseDoubleClickEvent(self, _e):
        self.on_chart(self.tickets[0] if self.tickets else None)

    def set_data(self, g, ccy):
        self.tickets = [p["ticket"] for p in g["positions"]]
        buy = g["buy"]
        self.side.setText("BUY" if buy else "SELL")
        self.side.setObjectName("buy" if buy else "sell")
        self.side.setStyleSheet(self.side.styleSheet())
        self.side.style().unpolish(self.side)
        self.side.style().polish(self.side)
        self.sym.setText(g["symbol"])
        self.when.setText(g["when"])
        pl = g["profit"]
        self.pl.setText(f"{pl:+.2f} {ccy}".strip())
        self.pl.setStyleSheet(f"color: {GREEN if pl >= 0 else RED};")
        self.pl_sub.setText(g["sub"])
        self.track.set_data(g["track"])
        while self.chips.count():
            it = self.chips.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        for text, ok in g["chips"]:
            self.chips.addWidget(_label(text, "chipOk" if ok else "chip"))
        self.chips.addStretch(1)


def trade_groups(engine, st) -> list[dict]:
    """Le operazioni aperte raggruppate per segnale (una scheda per segnale), con i livelli per la barra."""
    positions = st.get("positions", []) or []
    orders = st.get("orders", []) or []
    db = getattr(engine, "db", None)
    groups: dict = {}
    for p in positions:
        k = db.key_for(p["ticket"], p.get("comment", "")) if db else None
        groups.setdefault(k if k is not None else f"m{p['ticket']}", {"positions": [], "orders": []})["positions"].append(p)
    for o in orders:
        k = db.key_for(o["ticket"], o.get("comment", "")) if db else None
        if k in groups:
            groups[k]["orders"].append(o)
    out = []
    for k, g in groups.items():
        ps = g["positions"]
        buy = ps[0]["side"].startswith("buy")
        sig = (db.get(k) if db and not str(k).startswith("m") else None) or {}
        vol = sum(p["volume"] for p in ps) or 1.0
        entry = sum(p["price_open"] * p["volume"] for p in ps) / vol
        price = ps[0].get("price_current") or entry
        sls = [p["sl"] for p in ps if p.get("sl")]
        sl = (min(sls) if buy else max(sls)) if sls else (sig.get("sl") or 0)
        sig_tps = [float(x) for x in (sig.get("tps") or []) if isinstance(x, (int, float)) and x]
        pos_tps = sorted({float(p["tp"]) for p in ps if p.get("tp")}, reverse=not buy)
        tps = sorted(set(sig_tps) | set(pos_tps), reverse=not buy) if sig_tps else pos_tps
        tps = [t for t in tps if (t - entry) * (1 if buy else -1) > 0] or pos_tps
        copied = {i for i, t in enumerate(tps, 1) if any(abs(t - x) < 1e-9 for x in pos_tps)}
        hit = set()
        pl = sum(p.get("profit", 0.0) for p in ps)
        try:
            opened = dt.datetime.fromisoformat(sig["time"]).timestamp() if sig.get("time") else None
        except (TypeError, ValueError):
            opened = None
        chan = sig.get("channel") or ""
        when = (_ago(opened) if opened else "") + (f" · {chan}" if chan else "")
        n = len(ps)
        sub = f"{n} {'posizione' if n == 1 else 'posizioni'} · {vol:g} lotti · entrata {entry:g}"
        chips = []
        for i, t in enumerate(tps, 1):
            if (price - t) * (1 if buy else -1) >= 0:
                chips.append((f"TP{i} ✓", True))
        nxt = next((t for t in tps if (t - price) * (1 if buy else -1) > 0), None)
        if nxt is not None:
            chips.append((f"al prossimo TP: {abs(nxt - price):g}", False))
        if sl and tps:
            risk = abs(entry - sl)
            if risk > 0:
                chips.append((f"R:R 1:{abs(tps[-1] - entry) / risk:.1f}", False))
        if sl and (sl - entry) * (1 if buy else -1) >= 0:
            chips.append(("zero rischio", True))
        waiting = [o["price"] for o in g["orders"]]
        if waiting:
            chips.append((f"{len(waiting)} in attesa", False))
        out.append({"key": k, "buy": buy, "symbol": ps[0]["symbol"], "positions": ps, "profit": pl, "when": when,
                    "sub": sub, "chips": chips, "opened": opened or 0,
                    "track": {"buy": buy, "sl": sl, "entry": entry, "price": price, "tps": tps, "copied": copied,
                              "hit": hit, "waiting": waiting}})
    out.sort(key=lambda g: -g["opened"])
    return out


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
        brand = QVBoxLayout()
        brand.setSpacing(0)
        brand.addWidget(_label("TELEGRAM → MT5", "brandSub"))
        brand.addWidget(_label("Copier", "brand"))
        self.lbl_tg, self.lbl_mt5, self.lbl_claude = (_label("", "pill") for _ in range(3))
        self.lbl_mode = _label("", "pill")
        self.btn_pause = _btn("Pausa", self.toggle_pause)
        header = QHBoxLayout()
        header.setSpacing(8)
        header.addWidget(logo)
        header.addSpacing(2)
        header.addLayout(brand)
        header.addSpacing(10)
        for w in (self.lbl_tg, self.lbl_mt5, self.lbl_claude):
            header.addWidget(w)
        header.addStretch(1)
        header.addWidget(self.lbl_mode)
        header.addSpacing(6)
        header.addWidget(self.btn_pause)
        header.addWidget(_btn("Impostazioni", lambda: self.open_settings(None), "primary"))
        load_fonts()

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

        # ---- operazioni aperte: una scheda per segnale, con la barra SL → entrata → TP
        pos_card, pos = _card()
        ph = QHBoxLayout()
        ph.addWidget(_label("OPERAZIONI APERTE", "section"))
        ph.addStretch(1)
        self.live = _label("", "pill")
        ph.addWidget(self.live)
        pos.addLayout(ph)
        self.cards_box = QVBoxLayout()
        self.cards_box.setSpacing(12)
        self.cards_box.addStretch(1)
        cw_cards = QWidget()
        cw_cards.setLayout(self.cards_box)
        self.cards_scroll = QScrollArea()
        self.cards_scroll.setWidgetResizable(True)
        self.cards_scroll.setWidget(cw_cards)
        pos.addWidget(self.cards_scroll, 1)
        self.cards: dict = {}
        self.empty_lbl = _label("Nessuna operazione aperta\n\nQuando GTMoFx manda un segnale, la trovi qui con la sua "
                                "barra: SL, entrata e TP.", "muted", wrap=True)
        self.empty_lbl.setAlignment(Qt.AlignCenter)
        pos.addWidget(self.empty_lbl, 1)
        self.empty_lbl.mouseDoubleClickEvent = lambda _e: self.open_chart(None)
        actions = QHBoxLayout()
        actions.setSpacing(6)
        actions.addWidget(_label("Tutte", "muted"))
        actions.addStretch(1)
        actions.addWidget(_btn("Pareggio", lambda: self.do_button("breakeven", None)))
        actions.addWidget(_btn("Chiudi 50%", lambda: self.do_button("close", None, 50)))
        actions.addWidget(_btn("Chiudi tutto", lambda: self.do_button("close", None, 100), "danger"))
        pos.addLayout(actions)

        split = QSplitter(Qt.Horizontal)
        split.addWidget(pos_card)
        split.addWidget(act_card)
        split.setSizes([760, 460])
        split.setChildrenCollapsible(False)
        split.setHandleWidth(14)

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
                self.add_log(f"Copia del canale «{info.get('name', '')}» in pausa (per riprendere scrivi «riprendi» al bot)",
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
        col, txt = st.get("claude") or ("off", "")
        self.lbl_claude.setText(_pill({"ok": GREEN, "warn": AMBER}.get(col, FAINT), "Claude"))
        self.lbl_claude.setToolTip(txt)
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

        self._update_cards(st)

    def _update_cards(self, st):
        try:
            groups = trade_groups(self.engine, st)
        except Exception:       # noqa: BLE001 - la scheda non deve mai bloccare la finestra
            groups = []
        ccy = ((st.get("account") or {}).get("currency") or "")
        keep = set()
        for i, g in enumerate(groups):
            card = self.cards.get(g["key"])
            if card is None:
                card = TradeCard(self._card_action, self.open_chart)
                self.cards[g["key"]] = card
            self.cards_box.insertWidget(i, card)
            card.set_data(g, ccy)
            keep.add(g["key"])
        for k in [k for k in self.cards if k not in keep]:
            self.cards.pop(k).deleteLater()
        n_ord = len(st.get("orders", []) or [])
        self.live.setText(_pill(GREEN, f"{len(groups)} {'segnale' if len(groups) == 1 else 'segnali'}"
                                + (f" · {n_ord} in attesa" if n_ord else "")) if groups else _pill(FAINT, "in attesa"))
        self.empty_lbl.setVisible(not groups)
        self.cards_scroll.setVisible(bool(groups))

    def _card_action(self, action, tickets):
        if not tickets:
            return
        if action == "close" and QMessageBox.question(self, "Conferma", f"Chiudere le {len(tickets)} posizioni di "
                                                      "questo segnale?") != QMessageBox.Yes:
            return
        kind, pct = {"close": ("close", 100), "close50": ("close", 50), "breakeven": ("breakeven", 100)}[action]
        self.do_button(kind, list(tickets), pct)

    def open_chart(self, ticket=None, _col=0):
        """Doppio clic su una scheda (o «Grafico»): apre il grafico con entrata, uscita, SL e TP."""
        from .chart import ChartWindow
        ChartWindow.show_for(self, self.engine, int(ticket) if ticket else None)

    def do_button(self, action, tickets=None, percent=100):
        if tickets is None and action == "close" and percent >= 100:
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
                self.engine.call(self.engine.tg_close(), timeout=3)
        except Exception:
            pass
        super().closeEvent(e)


# ============================================================================= impostazioni
class ChannelRow(QFrame):
    """Riga di un canale: si clicca ovunque per sceglierlo."""

    def __init__(self, cid, name, checked, on_change, on_trash=None):
        super().__init__()
        self.cid, self.name = cid, name
        self.setCursor(Qt.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(14)
        self.lbl = QLabel(name)
        self.lbl.setTextFormat(Qt.PlainText)
        self.switch = Switch(checked)
        self.switch.setToolTip("Copia: il programma esegue i segnali di questo canale")
        self.trash = QPushButton("🗑")        # toglie il canale dall'elenco
        self.trash.setCursor(Qt.PointingHandCursor)
        self.trash.setFixedWidth(28)
        self.trash.setToolTip("Togli questo canale dall'elenco")
        self.trash.setStyleSheet(f"QPushButton {{ background: transparent; border: none; padding: 2px; font-size: 13px;"
                                 f" color: {FAINT}; }} QPushButton:hover {{ color: {RED}; }}")
        if on_trash:
            self.trash.clicked.connect(lambda: on_trash(self))
        lay.addWidget(self.lbl)
        lay.addWidget(self.trash)
        lay.addStretch(1)
        lay.addWidget(self.switch)
        self.switch.toggled.connect(lambda _c: (self._paint(), on_change()))
        self._paint()

    def _paint(self):
        on = self.switch.isChecked()
        self.setStyleSheet(f"ChannelRow {{ background: {SURFACE2 if on else 'transparent'}; border-radius: 12px; }}"
                           f"QLabel {{ color: {TEXT if on else MUTED}; font-weight: {600 if on else 400}; }}")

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


class DiaryRow(QFrame):
    """Un messaggio del diario: che tipo è, cosa ha scritto il canale, cosa ha fatto il programma, «Giusto» / «Sbagliato» con la correzione."""

    def __init__(self, e, result, on_judge):
        super().__init__()
        from .diary import reason, results, tag
        self.e, self.on_judge = e, on_judge
        kind, name = tag(e)
        past, quiet = bool(e.get("past")), kind in ("update", "vip", "chat")
        color = {"signal": GOLD_DK, "order": GREEN, "vip": AMBER}.get(kind, FAINT)
        self.setObjectName("diaryRow")
        self.setStyleSheet(f"QFrame#diaryRow {{ background: {BG}; border: 1px solid {BORDER}; border-left: 3px solid {color}; border-radius: 10px; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 12)
        lay.setSpacing(6)
        top = QHBoxLayout()
        self.lbl_kind = _label("", "muted")
        self.lbl_kind.setTextFormat(Qt.RichText)
        when = dt.datetime.fromtimestamp(e["t"]).strftime("%d/%m · %H:%M" if past else "%H:%M") + (" · modificato" if e.get("edited") else "")
        self.lbl_kind.setText(f'{when}&nbsp;&nbsp; <span style="color:{color}"><b>{html.escape(name)}</b></span>')
        top.addWidget(self.lbl_kind)
        top.addStretch(1)
        self.b_ok = _btn("Giusto", lambda: self._vote(True), "small")
        self.b_no = _btn("Sbagliato", self._open_note, "small")
        top.addWidget(self.b_ok)
        top.addWidget(self.b_no)
        lay.addLayout(top)

        def line(text, col=TEXT):
            t = _label("", wrap=True)
            t.setTextFormat(Qt.RichText)
            t.setTextInteractionFlags(Qt.TextSelectableByMouse)
            t.setText(f'<span style="color:{col}">{text}</span>')
            lay.addWidget(t)
            return t
        said = "\n".join(x.strip() for x in e["text"].splitlines() if x.strip())
        line(html.escape("«" + said + "»", False).replace("\n", " · " if kind == "signal" else "<br>"))
        did = [html.escape(x, False) for x in results(e)]
        self.lbl_did = line(f'<span style="color:{MUTED}">{"Avrebbe fatto" if past else "Ha fatto"}</span><br>' + "<br>".join(
            f"<b>→ {x}</b>" if i == 0 and not x.startswith("Niente") else f"→ {x}" for i, x in enumerate(did))) if did and (not quiet or did != ["Niente"]) else None
        small = []
        if reason(e):
            small.append("Perché: " + html.escape(reason(e), False))
        if e.get("trades") and (not quiet or self.lbl_did is not None):
            small.append("Era aperto: " + html.escape(" · ".join(e["trades"]), False))
        if small:
            line("<br>".join(small), MUTED)
        if result and not quiet:
            line("Finito: " + html.escape(result, False), RED if result.startswith("-") else GREEN)
        rad = e.get("radar")
        if rad:
            told = past and len(e.get("did") or []) > 1          # com'è finita con le tue impostazioni è già scritto sopra
            line(("Solo il prezzo, senza contare il pareggio: " if told else "Il prezzo dopo il segnale: ") + html.escape(rad["text"], False),
                 MUTED if told else GREEN if rad["tp"] else RED if rad["sl"] else MUTED)
        self.note_box = QWidget()
        nb = QHBoxLayout(self.note_box)
        nb.setContentsMargins(0, 4, 0, 0)
        self.note = QLineEdit(e.get("note") or "")
        self.note.setPlaceholderText("Cosa doveva fare?")
        self.note.returnPressed.connect(lambda: self._vote(False))
        nb.addWidget(self.note, 1)
        b = _btn("Solo nota", lambda: self._vote(False, False), "small")
        b.setToolTip("Resta scritta in «Copia per Claude», ma Claude non la segue nei messaggi nuovi.")
        nb.addWidget(b)
        b = _btn("Insegna a Claude", lambda: self._vote(False), "primary")
        b.setToolTip("Claude la segue da adesso, a ogni messaggio.")
        nb.addWidget(b)
        lay.addWidget(self.note_box)
        self.note_box.setVisible(e.get("ok") is False)
        self._paint()

    def editing(self) -> bool:
        return not self.note_box.isHidden() and self.note.text().strip() != (self.e.get("note") or "")

    def _open_note(self):
        self.note_box.show()
        self.note.setFocus()
        self.e["ok"] = False
        self._paint()

    def _vote(self, ok, teach=True):
        self.e["ok"], self.e["note"] = ok, "" if ok else self.note.text().strip()
        self.note_box.setVisible(not ok)
        self._paint()
        self.on_judge(self.e["id"], ok, self.e["note"], teach)

    def _paint(self):
        for b, on, col in ((self.b_ok, self.e.get("ok") is True, GREEN), (self.b_no, self.e.get("ok") is False, RED)):
            b.setStyleSheet(f"color: {col}; border-color: {col};" if on else "")


class Seg(QFrame):
    """Le scelte una accanto all'altra, tutte in vista: un clic e vale."""
    picked = Signal(object)

    def __init__(self):
        super().__init__()
        self.setObjectName("segbox")
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(3, 3, 3, 3)
        self.lay.setSpacing(2)
        self.rows, self.btns = None, {}

    def show_rows(self, rows: list, now):
        if rows != self.rows:
            self.rows = list(rows)
            while self.lay.count():
                old = self.lay.takeAt(0).widget()
                old.hide()
                old.deleteLater()
            self.btns = {}
            for v, text in rows:
                b = _btn(text, lambda _c=False, v=v: self._hit(v), "seg")
                b.setCheckable(True)
                self.btns[v] = b
                self.lay.addWidget(b)
        self.now = now
        for v, b in self.btns.items():
            b.setChecked(v == now)

    def _hit(self, v):
        for x, b in self.btns.items():
            b.setChecked(x == self.now)         # lo accende la pagina, quando è salvato davvero
        if v != self.now:
            self.picked.emit(v)


class TallPage(QWidget):
    """Pagina con tanti testi che vanno a capo: prende l'altezza che serve davvero, così le schede non si schiacciano."""

    def event(self, e):
        out = super().event(e)
        if e.type() in (QEvent.Resize, QEvent.LayoutRequest) and self.layout() is not None:
            h = self.layout().heightForWidth(self.width())
            if h > 0 and h != self.minimumHeight():
                self.setMinimumHeight(h)
        return out


class CalmCombo(QComboBox):
    """Un menu con la sua freccina, che non cambia se ci passi sopra scorrendo la pagina."""

    def paintEvent(self, e):
        super().paintEvent(e)
        g = QPainter(self)
        g.setRenderHint(QPainter.Antialiasing)
        g.setPen(QPen(QColor(MUTED if self.isEnabled() else BORDER), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        x, y = self.width() - 18, self.height() / 2
        g.drawPolyline(QPolygonF([QPointF(x - 4, y - 2), QPointF(x, y + 2.5), QPointF(x + 4, y - 2)]))
        g.end()

    def wheelEvent(self, e):
        e.ignore()


class CalmSpin(QDoubleSpinBox):
    def wheelEvent(self, e):
        e.ignore()


class CalmInt(QSpinBox):
    def wheelEvent(self, e):
        e.ignore()


class SettingsDialog(QDialog):
    claude_done = Signal(bool, str)
    diary_done = Signal(dict)
    radar_done = Signal(int)
    rule_ready = Signal(dict)
    PAGES = ["Il mio piano", "Trading", "Telegram", "MetaTrader", "Claude", "Prova un messaggio", "Notifiche", "iPhone"]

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
        self.folder = None                     # cartella aperta in Trading: None = Base, altrimenti l'id del canale (testo)
        self.open_folds: set = set()           # gruppi aperti in «Altre impostazioni»
        self._drafts: dict = {}                # cartella → modifiche non ancora salvate
        self._ref: dict = {}                   # valori della cartella del canale prima di toccarla

        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        self.nav.setFixedWidth(180)
        self.stack = QStackedWidget()
        for name, page in (("Il mio piano", self._page_plan()), ("Trading", self._page_trading()), ("Telegram", self._page_telegram()), ("MetaTrader", self._page_mt5()),
                           ("Claude", self._page_claude()),
                           ("Prova un messaggio", self._page_test()),
                           ("Notifiche", self._page_notify()), ("iPhone", self._page_iphone())):
            QListWidgetItem("Altre impostazioni" if name == "Trading" else name, self.nav)
            self.stack.addWidget(self._scroll(page))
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

        self.bottom = QWidget()
        bottom = QHBoxLayout(self.bottom)
        bottom.setContentsMargins(0, 0, 0, 0)
        bottom.addStretch(1)
        bottom.addWidget(_btn("Annulla", self.reject))
        bottom.addWidget(_btn("Salva", self.save, "primary"))
        right = QVBoxLayout()
        right.setContentsMargins(6, 14, 18, 14)
        right.addWidget(self.stack, 1)
        right.addWidget(self.bottom)
        right.addWidget(self.plan_bar)
        self._go(idx)

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.addLayout(left)
        root.addLayout(right, 1)

    def has_unsaved(self) -> bool:
        """Modifiche non ancora salvate (pagina Trading, cartella di MetaTrader, codici di Telegram)."""
        vals = self.base_values()
        if any(self.s.get(k) != v for k, v in vals.items()) or self.channel_changes():
            return True
        if self.ed_mt5_dir.text().strip() != (self.s.get("mt5_dir") or ""):
            return True
        api_id, api_hash = self.ed_api_id.text().strip(), self.ed_api_hash.text().strip()
        return bool(api_id) and (api_id, api_hash) != (str(self.s.get("tg_api_id") or ""), self.s.get("tg_api_hash") or "")

    def go_back(self):
        """«← Indietro»: se ci sono modifiche non salvate chiede cosa fare."""
        if not self._leave_rule():
            return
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
        if hasattr(self, "bottom"):
            self.plan_bar.setVisible(self.PAGES[i] == "Il mio piano")
            self.bottom.setVisible(self.PAGES[i] != "Il mio piano")      # lì ogni scelta vale subito: un «Salva» confonderebbe
        if self.PAGES[i] == "Il mio piano":
            self._plan_draw()
        if self.PAGES[i] == "Telegram" and self.engine.tg_authorized and not self._loaded_chats:
            self._loaded_chats = True
            self.load_channels(quiet=True)

    def _page(self, title, subtitle):
        w = TallPage() if title == "Il mio piano" else QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(4, 4, 8, 4)
        lay.setSpacing(12)
        if title == "Trading":
            title = "Altre impostazioni"
        lay.addWidget(_label(title, "h1"))
        lay.addWidget(_label(subtitle, "muted", wrap=True))
        lay.addSpacing(4)
        return w, lay

    def _own_row(self, lay, show, title, desc, control):
        """Riga di una cosa che si sceglie in «Il mio piano»: qui si vede solo se ha un valore che nel piano non c'è."""
        box = QWidget()
        bl = QVBoxLayout(box)
        bl.setContentsMargins(0, 0, 0, 0)
        self._row(bl, title, desc, control)
        lay.addWidget(box)
        box.setVisible(bool(show))

    def _fold(self, lay, key: str, title: str, now: str):
        """Un gruppo di impostazioni chiuso: si vede il nome e com'è adesso, si apre con un clic."""
        c, out = _card(spacing=4)
        head, says = _btn("", lambda: self._fold_toggle(key), "fold"), _label(now, "muted", wrap=True)
        out.addWidget(head)
        out.addWidget(says)
        wrap = QWidget()
        inner = QVBoxLayout(wrap)
        inner.setContentsMargins(0, 12, 0, 0)
        inner.setSpacing(14)
        out.addWidget(wrap)
        lay.addWidget(c)
        self.folds[key] = {"card": c, "head": head, "wrap": wrap, "title": title}
        self._fold_show(key)
        return c, inner

    def _fold_show(self, key):
        f, on = self.folds[key], key in self.open_folds
        f["head"].setText(("▾" if on else "▸") + "  " + f["title"])
        f["wrap"].setVisible(on)

    def _fold_toggle(self, key):
        self.open_folds ^= {key}
        self._fold_show(key)

    def _folds_now(self, s) -> dict:
        """Com'è adesso ogni gruppo, in una riga."""
        n2 = lambda x: f"{x:.2f}".replace(".", ",")      # noqa: E731
        lot = {"fixed": f"{n2(s['fixed_lot'])} lotti fissi", "risk_percent": f"rischio {s['risk_percent']:g}% del saldo"}.get(s["lot_mode"], f"rischio {s['risk_money']:g} a segnale")
        wait = f"aspetta il prezzo del segnale fino a {s['zone_wait_seconds'] // 60} minuti" if s["zone_wait"] and s["zone_wait_seconds"] >= 60 else \
            f"aspetta il prezzo del segnale fino a {s['zone_wait_seconds']} secondi" if s["zone_wait"] else "entra subito"
        side = {"buy": " · solo BUY", "sell": " · solo SELL"}.get(s["direction_filter"], "")
        return {"mode": ("Modalità prova: non apre niente" if s["dry_run"] else "Apre operazioni vere") + (" · conto reale permesso" if s["allow_real"] else " · solo conto demo"),
                "size": f"{lot} · mai più di {n2(s['max_lot_per_trade'])} a operazione · al massimo {s['max_open_trades']} aperte insieme",
                "signals": ("I doppioni si saltano" if s["ignore_duplicates"] else "I doppioni si eseguono") + " · senza Stop Loss: " + {
                    "ignore": "non entra", "default": "mette il tuo SL", "none": "entra lo stesso"}.get(s["no_sl_mode"], ""),
                "enter": wait[:1].upper() + wait[1:] + (f" · spread massimo {s['max_spread_points']} punti" if s["max_spread_points"] else " · nessun limite di spread") + side,
                "stop": ("Trailing stop a " + str(s["trailing_points"]) + " punti" if s["trailing_points"] else "Trailing stop spento") + " · pareggio " + (
                    "all'entrata del canale" if s["be_price"] == "channel" else "all'entrata del programma"),
                "parts": ("Ordini in più verso lo SL: " + (f"fino a {s['scale_in_count']}" if s["scale_in"] else "no")) + " · chiude le peggiori da solo: " + {
                    "back": "quando il prezzo torna lì", "tp1": "al TP1"}.get(s["close_top_mode"], "no"),
                "msgs": "Nuovo SL: " + ("sì" if s["follow_move_sl"] else "no") + " · nuovo TP: " + ("sì" if s["follow_move_tp"] else "no")}

    def _row(self, lay, title, desc, control):
        """Riga impostazione: titolo + spiegazione a sinistra, comando a destra."""
        r = QHBoxLayout()
        r.setSpacing(16)
        txt = QVBoxLayout()
        txt.setSpacing(2)
        txt.addWidget(_label(title, wrap=title.startswith("<span>")))       # le regole scritte a parole possono essere lunghe
        if desc:
            txt.addWidget(_label(desc, "muted", wrap=True))
        r.addLayout(txt, 1)
        if isinstance(control, QHBoxLayout):
            r.addLayout(control)
        else:
            r.addWidget(control, 0, Qt.AlignRight | Qt.AlignVCenter)
        lay.addLayout(r)

    # ------------------------------------------------------------ il mio piano (4.07)
    GROUPS = (("Quando arriva un segnale", (("tps", "Quali TP copio", ""),)),
              ("Quando il prezzo si muove", (("tp1", "Tocca il TP1", "Cosa faccio con le altre operazioni. Pareggio = lo Stop Loss va al prezzo di entrata, così non ci perdi."),
                                             ("back", "Va contro e poi torna alle prime entrate", ""))),
              ("Quando il canale scrive", (("half", "«Take some profits»", "Se dice quanto, per esempio «close half», chiudo quanto dice lui."),
                                           ("worst", "«Close worst entries»", "Le peggiori sono quelle entrate al prezzo meno buono. Se hanno tutte lo stesso prezzo non chiudo niente."),
                                           ("say", "«Set breakeven»", ""),
                                           ("close", "«Close all»", ""),
                                           ("add", "«Adding more entries»", ""))))
    STEPS = tuple((k, t) for _g, rows in GROUPS for k, t, _h in rows)

    def _page_plan(self):
        w, lay = self._page("Il mio piano", "Scegli cosa deve fare il programma: un clic e vale subito. Le righe con → sono un esempio, con un trade finto.")
        box = QWidget()
        self.plan_tabs = QHBoxLayout(box)                # per chi sto scegliendo
        self.plan_tabs.setContentsMargins(0, 0, 0, 0)
        self.plan_tabs.setSpacing(8)
        lay.addWidget(box)
        self.lbl_plan_for = _label("", "muted", wrap=True)
        lay.addWidget(self.lbl_plan_for)
        self.plan_rows = {}
        for title, rows in self.GROUPS:
            c, l1 = _card(spacing=18)
            l1.addWidget(_label(title, "h2"))
            if rows[0][0] == "tps":
                l1.addWidget(self._lot_line())
            for step, name, hint in rows:
                l1.addWidget(self._plan_line(step, name, hint))
            lay.addWidget(c)

        c, l1 = _card(spacing=12)
        self.rules_card = c
        l1.addWidget(_label("LE TUE REGOLE", "section"))
        l1.addWidget(_label("Vuoi una cosa che qui sopra non c'è? Scrivila a parole tue. Claude ti fa vedere cosa ha capito, e vale solo dopo il tuo sì.", "muted", wrap=True))
        self.rule_in = QPlainTextEdit()
        self.rule_in.setPlaceholderText("Esempio: dopo le 20 non aprire niente")
        self.rule_in.setFixedHeight(76)
        self.rule_in.setTabChangesFocus(True)
        self.rule_in.setStyleSheet(f"background:{BG}; border:1px solid {BORDER}; border-radius:8px; padding:6px;")
        l1.addWidget(self.rule_in)
        row = QHBoxLayout()
        row.addWidget(_label("Vale per", "muted"))
        self.rule_for = CalmCombo()
        row.addWidget(self.rule_for)
        self.lbl_rule = _label("", "muted", wrap=True)
        self.lbl_rule.setTextFormat(Qt.RichText)
        row.addWidget(self.lbl_rule, 1)
        self.btn_rule = _btn("Manda a Claude", self.rule_send, "primary")
        row.addWidget(self.btn_rule)
        l1.addLayout(row)
        self.rule_card = QFrame()
        self.rule_card.setStyleSheet(f"QFrame {{ background:{BG}; border-radius:10px; }}")
        l2 = QVBoxLayout(self.rule_card)
        l2.setContentsMargins(14, 12, 14, 12)
        l2.addWidget(_label("HO CAPITO COSÌ", "section"))
        self.lbl_plan = _label("", wrap=True)
        self.lbl_plan.setTextFormat(Qt.RichText)
        l2.addWidget(self.lbl_plan)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(_btn("Annulla", self.rule_cancel))
        row.addWidget(_btn("Sì, va bene", self.rule_yes, "primary"))
        l2.addLayout(row)
        l1.addWidget(self.rule_card)
        self.rule_card.hide()
        box = QWidget()
        self.plan_rules_box = QVBoxLayout(box)
        self.plan_rules_box.setContentsMargins(0, 0, 0, 0)
        self.plan_rules_box.setSpacing(10)
        l1.addWidget(box)
        lay.addWidget(c)

        c, l3 = _card(spacing=8)
        self.btn_story = _btn("▸  Guarda un trade d'esempio dall'inizio alla fine", self._story_toggle, "ghost")
        l3.addWidget(self.btn_story, 0, Qt.AlignLeft)
        self.story_wrap = QWidget()
        l4 = QVBoxLayout(self.story_wrap)
        l4.setContentsMargins(0, 0, 0, 0)
        self.story_tabs = QHBoxLayout()
        self.story_tabs.setSpacing(6)
        l4.addLayout(self.story_tabs)
        self.lbl_story = _label("", wrap=True)
        self.lbl_story.setTextFormat(Qt.RichText)
        l4.addWidget(self.lbl_story)
        l3.addWidget(self.story_wrap)
        self.story_wrap.hide()
        lay.addWidget(c)
        lay.addStretch(1)

        self.plan_bar = QWidget()                            # resta in vista anche scorrendo
        bar = QHBoxLayout(self.plan_bar)
        bar.setContentsMargins(0, 0, 0, 0)
        self.plan_msg = _label("", "muted", wrap=True)
        bar.addWidget(self.plan_msg, 1)
        self.plan_undo = _btn("Annulla la scelta", self._plan_undo)
        self.plan_undo.hide()
        bar.addWidget(self.plan_undo)
        self.plan_fid, self.plan_btns = None, {}
        self.rule_sw, self._plan_last, self._plan_cols, self._plan_sig = {}, None, None, None
        self._story_for, self._story_btns, self._story_html = None, {}, None
        self._rule_data, self._rule_busy = None, False
        self.rule_ready.connect(self._rule_got)
        self._plan_draw()
        self._rules_timer = QTimer(self)             # una regola può arrivare anche dal bot
        self._rules_timer.timeout.connect(self._rules_draw)
        self._rules_timer.start(2000)
        return w

    def _channels(self) -> dict:
        return {str(c["id"]): " ".join(str(c["name"]).split()) for c in self.engine.settings["tg_channels"]}

    def _plan_head(self, name: str) -> tuple:
        """Il titolo di una scelta e, a destra, se è solo di quel canale («Torna come tutti»)."""
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        row = QHBoxLayout()
        row.addWidget(_label(f"<b>{html.escape(name, False)}</b>", wrap=True), 1)
        own = _btn("Solo suo · torna come tutti", lambda: None, "link")
        row.addWidget(own)
        lay.addLayout(row)
        return box, lay, own

    def _lot_line(self) -> QWidget:
        box, lay, self.lot_own = self._plan_head("Quanto metto in ogni operazione")
        self.lot_own.clicked.connect(lambda: self._plan_drop(self.plan_fid, "fixed_lot"))
        row = QHBoxLayout()
        row.setSpacing(6)
        self.plan_lot = CalmSpin()
        self.plan_lot.setRange(0.01, 100)
        self.plan_lot.setDecimals(2)
        self.plan_lot.setSingleStep(0.01)
        self.plan_lot.setSuffix(" lotti")
        _clean_spin(self.plan_lot, 120)
        self.plan_lot.editingFinished.connect(lambda: self._plan_lot(self.plan_fid, self.plan_lot.value()))
        less, more = (_btn(t, lambda _c=False, d=d: self._plan_lot(self.plan_fid, max(0.01, self.plan_lot.value() + d)), "small") for t, d in (("−", -0.01), ("+", 0.01)))
        for b in (less, more):
            b.setFixedSize(34, 30)
        self.lot_row = QWidget()
        self.lot_row.setLayout(row)
        row.setContentsMargins(0, 0, 0, 0)
        for x in (less, self.plan_lot, more):
            row.addWidget(x)
        row.addStretch(1)
        lay.addWidget(self.lot_row)
        self.lbl_lot = _label("", "muted", wrap=True)
        lay.addWidget(self.lbl_lot)
        return box

    def _plan_line(self, step: str, name: str, hint: str) -> QWidget:
        """Una scelta: titolo, bottoni, e sotto cosa succede davvero con un trade d'esempio."""
        box, lay, own = self._plan_head(name)
        own.clicked.connect(lambda: self._plan_choose(step, self.plan_fid, SAME))
        if hint:
            lay.addWidget(_label(hint, "muted", wrap=True))
        seg = Seg()
        seg.picked.connect(lambda v: self._plan_choose(step, self.plan_fid, v))
        lay.addWidget(seg, 0, Qt.AlignLeft)
        row = self.plan_rows[step] = {"box": box, "seg": seg, "own": own}
        if step == "half":
            row["more"] = QWidget()
            m = QHBoxLayout(row["more"])
            m.setContentsMargins(0, 2, 0, 2)
            m.setSpacing(8)
            m.addWidget(_label("Quanto"))
            row["pct"] = CalmInt()
            row["pct"].setRange(1, 100)
            row["pct"].setSuffix(" %")
            _clean_spin(row["pct"], 76)
            row["pct"].editingFinished.connect(lambda: self._plan_take(percent=row["pct"].value()))
            m.addWidget(row["pct"])
            m.addSpacing(10)
            m.addWidget(_label("Se lo riscrive"))
            row["again"] = Seg()
            row["again"].picked.connect(lambda v: self._plan_take(again=v))
            m.addWidget(row["again"])
            m.addStretch(1)
            lay.addWidget(row["more"])
        row["what"] = _label("", "muted", wrap=True)
        row["what"].setTextFormat(Qt.RichText)
        lay.addWidget(row["what"])
        row["others"] = _btn("", lambda: self._plan_open(row["first"]), "link")      # in «Tutti i canali»: chi fa diverso
        lay.addWidget(row["others"], 0, Qt.AlignLeft)
        return box

    def _plan_open(self, fid):
        """Per chi sto scegliendo: tutti i canali, o uno solo. La pagina resta questa."""
        self.plan_fid = fid
        self.rule_for.setCurrentIndex(max(0, self.rule_for.findData(fid)))
        self._plan_draw()

    def _plan_heads(self, cols: dict):
        """I canali tra cui scegliere, in alto."""
        while self.plan_tabs.count():
            old = self.plan_tabs.takeAt(0).widget()
            if old is not None:
                old.hide()
                old.deleteLater()
        self.plan_btns = {}
        for fid, name in cols.items():
            b = _btn((name if len(name) <= 22 else name[:21] + "…").replace("&", "&&"), lambda _c=False, f=fid: self._plan_open(f), "who")
            b.setCheckable(True)
            b.setToolTip(html.escape(name))
            self.plan_btns[fid] = b
            self.plan_tabs.addWidget(b)
        self.plan_tabs.addStretch(1)
        self.rule_for.clear()
        for fid, name in cols.items():
            self.rule_for.addItem(name if len(name) <= 30 else name[:29] + "…", fid)

    def _plan(self, fid) -> Plan:
        return Plan(self.engine, fid, self._plan_cols.get(fid, "") if fid is not None else "")

    def _plan_state(self):
        rows = [(r["id"], self.engine.rules.is_on(r), r.get("done")) for r in self.engine.rules.rows]
        return self.engine.rules.ver, rows, {k: v for k, v in self.engine.settings.get().items() if k not in ("channel_avatars",)}

    def _rules_draw(self):
        """Ogni due secondi: se qualcosa è cambiato da un'altra parte (bot, app, altre impostazioni) la pagina si aggiorna da sola."""
        if self.plan_lot.hasFocus() or self.plan_rows["half"]["pct"].hasFocus() or self._plan_state() == self._plan_sig:
            return
        self._plan_draw()

    def _plan_draw(self):
        self._plan_sig = self._plan_state()
        cols = {None: "Tutti i canali", **self._channels()}
        if cols != self._plan_cols:
            self._plan_cols = cols
            self._plan_heads(cols)
        if self.plan_fid not in cols:
            self.plan_fid = None
        fid, e = self.plan_fid, lambda x: html.escape(x, False).replace("\n", "<br>")      # noqa: E731
        plans = {f: self._plan(f) for f in cols}
        vals = {f: p.values() for f, p in plans.items()}
        p, opts = plans[fid], plans[fid].options()
        try:
            tale = p.tell()
        except Exception:      # noqa: BLE001 - è solo una spiegazione: le scelte devono restare usabili
            logging.getLogger(__name__).exception("il mio piano")
            tale = {}
        for f, b in self.plan_btns.items():
            b.setChecked(f == fid)
        n = sum(not p.same(k) for k in self.plan_rows) if fid is not None else 0
        self.lbl_plan_for.setText("Quello che scegli qui vale per tutti i canali, tranne dove un canale ha una scelta sua." if fid is None else
                                  f"Quello che scegli qui vale solo per {cols[fid]}. " + (
                                      "Adesso fa tutto come gli altri." if not n else ("Una scelta è solo sua" if n == 1 else f"{n} scelte sono solo sue") + ", il resto è come per tutti."))
        lots = {f: x.s["fixed_lot"] if x.s["lot_mode"] == "fixed" else None for f, x in plans.items()}
        fixed = lots[fid] is not None
        self.lot_row.setVisible(fixed)
        self.plan_lot.blockSignals(True)
        self.plan_lot.setValue(float(p.s["fixed_lot"]))
        self.plan_lot.blockSignals(False)
        self.lot_own.setVisible(fid is not None and "fixed_lot" in p.mine)
        apart = [f"{cols[f]}: " + (f"{v:.2f}".replace(".", ",") if v else "calcolato") for f, v in lots.items() if fid is None and f is not None and v != lots[None]]
        self.lbl_lot.setText(" · ".join(([] if fixed else ["Il lotto lo calcola il programma dal rischio: si cambia in «Altre impostazioni → Quanto rischio»."]) + apart))
        self.lbl_lot.setVisible(bool(self.lbl_lot.text()))
        for step, row in self.plan_rows.items():
            now = vals[fid][step]
            row["seg"].show_rows(opts[step] + ([(MINE, "A modo tuo")] if now == MINE else []), now)
            row["own"].setVisible(fid is not None and not p.same(step))
            row["what"].setText((e(p.own_way(step)) + " " if now == MINE else "") + (e("→ " + tale[step]) if tale.get(step) and now != "no" else ""))
            row["what"].setVisible(bool(row["what"].text()))
            diff = [f for f in cols if f is not None and fid is None and not plans[f].same(step) and (vals[f][step] != now or now == MINE)]
            row["others"].setVisible(bool(diff))
            if diff:
                row["first"] = diff[0]
                row["others"].setText(" · ".join(f"{cols[f]}: {dict(plans[f].options()[step]).get(vals[f][step], 'a modo suo')}" for f in diff).replace("&", "&&") + "  ›")
        row, again = self.plan_rows["half"], int(p.s["take_again_min"])
        row["more"].setVisible(vals[fid]["half"] == "pct")
        row["pct"].blockSignals(True)
        row["pct"].setValue(int(p.s["take_percent"]))
        row["pct"].blockSignals(False)
        row["again"].show_rows([(0, "Lo rifaccio"), (again or 10, f"Solo dopo {again or 10} minuti")], again)
        self._rules_list(plans)
        self._story_draw()

    def _rules_list(self, plans: dict):
        """Le regole a parole: prima quelle per tutti, poi quelle di ogni canale, una sotto l'altra."""
        while self.plan_rules_box.count():
            old = self.plan_rules_box.takeAt(0).widget()
            if old is not None:
                old.hide()
                old.deleteLater()
        self.rule_sw = {}

        def line(text, hint, *side):
            box = QWidget()
            bl = QVBoxLayout(box)
            bl.setContentsMargins(0, 0, 0, 0)
            r = QHBoxLayout()
            for x in side:
                r.addWidget(x)
            self._row(bl, f"<span>{html.escape(text, False)}</span>", hint and f"<span>{html.escape(hint, False)}</span>", r)
            self.plan_rules_box.addWidget(box)
        for fid, p in plans.items():
            rest, n = p.rest()
            others = p.others()
            if not (rest or others or n) and fid is not None:
                continue
            self.plan_rules_box.addWidget(_label(html.escape("Per tutti i canali" if fid is None else f"Solo {self._plan_cols[fid]}", False), "h2"))
            for r in rest:
                sw = Switch(r["on"])
                sw.toggled.connect(lambda on, i=r["id"]: self._rule_do(lambda: self.engine.rules.switch(i, on)))
                self.rule_sw[r["id"]] = sw
                line(r["text"], r["hint"], _btn("Togli", lambda _c=False, r=r: self.rule_remove(r), "ghost"), sw)
            if fid is None:
                if others:
                    self.plan_rules_box.addWidget(_label("Altre impostazioni diverse da quelle di serie: " + html.escape("; ".join(t for _k, t in others), False) + ".", "muted", wrap=True))
            else:
                for k, t in others:
                    line(t, "", _btn("Come tutti", lambda _c=False, f=fid, k=k: self._plan_drop(f, k), "ghost"))
            if n:
                self.plan_rules_box.addWidget(_label("1 regola è già nelle scelte qui sopra." if n == 1 else f"{n} regole sono già nelle scelte qui sopra.", "muted", wrap=True))
            elif not rest and not others:
                self.plan_rules_box.addWidget(_label("Ancora nessuna.", "muted"))

    def _plan_choose(self, step, fid, v):
        p = self._plan(fid)
        try:
            p.choose(step, v)
        except Blocked as x:
            self._plan_draw()
            self.plan_msg.setText(_pill(AMBER, html.escape(str(x), False)))
            return
        both = " Anche l'altra scelta sul pareggio: vanno insieme." if v == SAME and step in ("tp1", "say") else ""
        self._plan_apply(p, f"{dict(self.STEPS)[step]} → {'come tutti' if v == SAME else dict(p.options()[step]).get(v, '')}.{both}")

    def _plan_lot(self, fid, v):
        p = self._plan(fid)
        p.lot(v)
        if p.changed:
            self._plan_apply(p, f"{v:.2f} lotti.".replace(".", ",", 1))

    def _plan_take(self, **kw):
        p = self._plan(self.plan_fid)
        p.take(**kw)
        if p.changed:
            self._plan_apply(p, "«take some profits».")

    def _plan_drop(self, fid, k):
        p = self._plan(fid)
        p.drop(k)
        self._plan_apply(p, "torna come tutti.")

    def _plan_apply(self, p, what: str):
        if not p.changed:
            self._plan_draw()
            return
        old = self.engine.settings.get()
        if not p.save():
            self._plan_draw()
            self.plan_msg.setText(_pill(AMBER, "In quel momento è cambiato qualcos'altro: rifai la scelta."))
            return
        self._plan_last = p
        self._plan_sync(p, old)
        self.plan_msg.setText(_pill(GREEN, "Salvato. " + html.escape(self._plan_cols.get(p.cid if p.cid is None else str(p.cid), ""), False) + ": " + what))
        self.plan_undo.show()

    def _plan_undo(self):
        old, p = self.engine.settings.get(), self._plan_last
        self.plan_undo.hide()
        if p is None or not p.undo():
            self.plan_msg.setText(_pill(AMBER, "Intanto è cambiato altro: rimetti la scelta a mano."))
            return
        self._plan_last = None
        self._plan_sync(p, old)
        self.plan_msg.setText(_pill(GREEN, "Annullato: è tornato come prima."))

    def _plan_sync(self, p, old: dict):
        """Le impostazioni sono già salvate: si aggiornano questa pagina e «Altre impostazioni»."""
        new = self.engine.settings.get()
        if p.cid is not None:
            fid = str(p.cid)
            a, b = (old["channel_sets"].get(fid) or {}), (new["channel_sets"].get(fid) or {})
            sets = {k: b.get(k) for k in {*a, *b} if a.get(k) != b.get(k) or (k in a) != (k in b)}
            if sets and fid in dict(self._folders()):
                if self.folder != fid:
                    self._keep()
                    self.folder = fid
                    self._rebuild()
                self._applied(fid, sets, old)
                return
            self.s["channel_sets"] = new["channel_sets"]
        elif new != old:
            self._applied(None, {}, old)
            return
        self._plan_draw()

    # ---- un trade raccontato per intero
    def _story_toggle(self):
        self.story_wrap.setVisible(self.story_wrap.isHidden())
        self.btn_story.setText(("▸" if self.story_wrap.isHidden() else "▾") + "  Guarda un trade d'esempio dall'inizio alla fine")
        self._story_draw()

    def story_open(self, fid):
        self._story_for = fid
        self._story_draw()

    def _story_draw(self):
        if self.story_wrap.isHidden():
            return
        chans = self._channels()
        if self._story_for not in chans:
            self._story_for = next(iter(chans), None)
        if chans != {f: b.toolTip() for f, b in self._story_btns.items()}:
            while self.story_tabs.count():
                old = self.story_tabs.takeAt(0).widget()
                if old is not None:
                    old.hide()
                    old.deleteLater()
            self._story_btns = {}
            for fid, name in chans.items() if len(chans) > 1 else ():
                b = _btn((name if len(name) <= 22 else name[:21] + "…").replace("&", "&&"), lambda _c=False, f=fid: self.story_open(f), "folder")
                b.setCheckable(True)
                b.setToolTip(name)
                self._story_btns[fid] = b
                self.story_tabs.addWidget(b)
            self.story_tabs.addStretch(1)
        for fid, b in self._story_btns.items():
            b.setChecked(fid == self._story_for)
        cid = None if self._story_for is None else int(self._story_for)
        try:
            tale = Story(self.engine, cid, chans.get(self._story_for, "")).tell()
        except Exception:      # noqa: BLE001 - è solo una spiegazione: la pagina deve aprirsi lo stesso
            logging.getLogger(__name__).exception("cosa farebbe")
            tale = [("", [("", "Non riesco a mostrarlo con queste impostazioni.")])]
        e = lambda x: html.escape(x, False)      # noqa: E731
        text = "".join(f'<p style="margin:14px 0 4px 0; color:{MUTED}; font-size:11px;"><b>{e(title)}</b></p>' + "".join(
            '<p style="margin:0 0 8px 0;">' + (f"<b>{e(when)}</b><br>" if when else "") + f"→ {e(what)}</p>" for when, what in rows) for title, rows in tale)
        if text != self._story_html:
            self._story_html = text
            self.lbl_story.setText(text)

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
        head.addWidget(_btn("Aggiorna elenco", lambda: self.load_channels(quiet=False), "ghost"))
        ch.addLayout(head)
        ch.addWidget(_label("Accendi «Copia» sui canali da seguire (GTMoFx e achustle VIP): il programma esegue i loro segnali con le "
                            "impostazioni della pagina Trading. 🗑 toglie un canale dall'elenco. Le scelte si salvano "
                            "subito.", "muted", wrap=True))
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
        for t in ("COPIA",):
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

    def _add_channel_row(self, cid, name, checked):
        if any(r.cid == cid for r in self.rows):
            return
        row = ChannelRow(cid, name, checked, self._channels_changed, self.trash_channel)
        self.rows.append(row)
        self.rows_box.addWidget(row)
        self.lbl_no_rows.hide()
        self._apply_filter(row)

    def _checked_channels(self):
        return [{"id": r.cid, "name": r.name} for r in self.rows if r.isChecked()]

    def _channels_changed(self):
        """Salva subito i canali scelti e li mette in ascolto."""
        chans = self._checked_channels()
        self.engine.settings.update({"tg_channels": chans})
        self.s["tg_channels"] = chans
        self._folders_changed()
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
        """Cestino: toglie il canale dall'elenco (se era in Copia, lo spegne)."""
        if r.isChecked():
            if QMessageBox.question(self, "Togli canale", f"«{r.name}» è in Copia.\n\n"
                                    "Toglierlo dall'elenco? Smetterà di essere copiato.") != QMessageBox.Yes:
                return
            r.switch.setChecked(False)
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
        s = self._view()
        one = self.folder is not None
        self._be_n = s.get("be_tp_n", 1)
        w, lay = self._page("Trading", "Di solito non serve toccarle. Apri un gruppo per cambiarlo, poi premi «Salva».")
        self.folds, now = {}, self._folds_now(s)
        lay.addWidget(self._folder_box(s))

        # modalità
        c1, l1 = self._fold(lay, "mode", "Prova o soldi veri", now["mode"])
        self.sw_dry = Switch(s["dry_run"])
        self._row(l1, "Modalità prova", "Legge i segnali e mostra cosa farebbe, senza aprire ordini.", self.sw_dry)
        self.sw_real = Switch(s["allow_real"])
        self._row(l1, "Consenti conto reale", "Se disattivato, sul conto reale non viene aperto nulla.", self.sw_real)
        if one:
            c1.setParent(w)
            c1.hide()                          # valgono per tutto il conto: si vedono solo nella Base

        # dimensione
        c2, l2 = self._fold(lay, "size", "Quanto rischio", now["size"])
        self.cb_lot_mode = CalmCombo()
        for v, t in (("fixed", "Lotto fisso"), ("risk_percent", "% del saldo"), ("risk_money", "Importo fisso")):
            self.cb_lot_mode.addItem(t, v)
        self._lot_vals = {"fixed": s["fixed_lot"], "risk_percent": s["risk_percent"], "risk_money": s["risk_money"]}
        self.sp_lot = CalmSpin()
        _clean_spin(self.sp_lot)
        self._lot_mode = s["lot_mode"] if s["lot_mode"] in self._lot_vals else "fixed"
        self.cb_lot_mode.setCurrentIndex(self.cb_lot_mode.findData(self._lot_mode))
        self._apply_lot_mode(self._lot_mode)
        self.cb_lot_mode.currentIndexChanged.connect(lambda _i: self._lot_mode_changed())
        self._row(l2, "Calcolo del lotto", "Lotto fisso per ogni posizione, oppure rischio per segnale "
                  "(calcolato sullo Stop Loss).", self.cb_lot_mode)
        self.lbl_lot_title = _label("")
        self.lbl_lot_desc = _label("", "muted", wrap=True)
        self.lot_wrap = QWidget()
        r = QHBoxLayout(self.lot_wrap)
        r.setContentsMargins(0, 0, 0, 0)
        t = QVBoxLayout()
        t.setSpacing(2)
        t.addWidget(self.lbl_lot_title)
        t.addWidget(self.lbl_lot_desc)
        r.addLayout(t, 1)
        r.addWidget(self.sp_lot, 0, Qt.AlignRight | Qt.AlignVCenter)
        l2.addWidget(self.lot_wrap)
        self._update_lot_labels()
        self.sp_maxlot = CalmSpin()
        self.sp_maxlot.setRange(0.01, 100)
        self.sp_maxlot.setDecimals(2)
        self.sp_maxlot.setSingleStep(0.01)
        self.sp_maxlot.setValue(s["max_lot_per_trade"])
        _clean_spin(self.sp_maxlot)
        self._row(l2, "Lotto massimo", "Limite di sicurezza per ogni posizione.", self.sp_maxlot)
        self.sp_maxpos = CalmInt()
        self.sp_maxpos.setRange(1, 100)
        self.sp_maxpos.setValue(s["max_open_trades"])
        _clean_spin(self.sp_maxpos)
        if one:
            self.sp_maxpos.setParent(w)
            self.sp_maxpos.hide()
        else:
            self._row(l2, "Posizioni aperte al massimo", "Aperte insieme, nello stesso momento, contando tutti i canali. È l'unico limite: oltre "
                      "questo numero non ne apre altre finché non se ne chiude una.", self.sp_maxpos)

        # segnali
        c3, l3 = self._fold(lay, "signals", "Segnali doppi o senza Stop Loss", now["signals"])
        self.cb_tp = CalmCombo()
        tp_opts = [("split", "Una posizione per ogni TP"), ("first", "Solo il primo TP"), ("last", "Solo l'ultimo TP")]
        if s["multi_tp_mode"] == "index":
            tp_opts.append(("index", f"Solo il TP n° {s['tp_index']}"))
        for v, t in tp_opts:
            self.cb_tp.addItem(t, v)
        self.cb_tp.setCurrentIndex(max(0, self.cb_tp.findData(s["multi_tp_mode"])))
        self._own_row(l3, s["multi_tp_mode"] != "split", "Segnali con più TP", "Con «una posizione per ogni TP» il lotto si applica a ciascuna posizione.", self.cb_tp)
        self.tp_pick = TpPicker()
        self.tp_pick.set_value(s.get("tp_pick"), s.get("max_tps"))
        self._own_row(l3, s["max_tps"] or list(s["tp_pick"] or []) not in ([], [1], [1, 2], [1, 2, 3]), "TP da copiare", "Spunta quali TP del segnale copiare: tutti, solo i primi 3, solo il TP2… "
                  "Se il segnale non ha nessuno dei TP scelti si usa il suo ultimo TP.", self.tp_pick)
        self.cb_nosl = CalmCombo()
        for v, t in (("ignore", "Ignora il segnale"), ("default", "Usa uno SL predefinito"), ("none", "Apri senza SL")):
            self.cb_nosl.addItem(t, v)
        self.cb_nosl.setCurrentIndex(max(0, self.cb_nosl.findData(s["no_sl_mode"])))
        self.sw_dup = Switch(s["ignore_duplicates"])
        self._row(l3, "Ignora i messaggi doppi", "Se un segnale o un'istruzione arriva due volte per errore, vale una "
                  "volta sola. Se Mo lo ripete apposta («ne apro un altro») Claude lo capisce e lo esegue.", self.sw_dup)
        self.sp_dup = CalmInt()
        self.sp_dup.setRange(1, 1440)
        self.sp_dup.setSuffix(" minuti")
        self.sp_dup.setValue(s["duplicate_window_min"])
        _clean_spin(self.sp_dup)
        self.dup_wrap = QWidget()
        dw = QVBoxLayout(self.dup_wrap)
        dw.setContentsMargins(0, 0, 0, 0)
        self._row(dw, "Considera doppi entro", "Vale quando Claude non si pronuncia: un messaggio uguale arrivato dopo questo tempo è nuovo.", self.sp_dup)
        l3.addWidget(self.dup_wrap)
        self.sw_dup.toggled.connect(self.dup_wrap.setVisible)
        self.dup_wrap.setVisible(s["ignore_duplicates"])
        self._row(l3, "Segnali senza Stop Loss", None, self.cb_nosl)
        self.sp_slpts = CalmInt()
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

        # entrata: prezzo del segnale, Stop Loss, spread
        c6, l6 = self._fold(lay, "enter", "Quando entrare", now["enter"])
        self.sw_zone = Switch(s["zone_wait"])
        self._row(l6, "Aspetta il prezzo del segnale", "Se il prezzo è scappato aspetta che torni; se non torna in tempo lascia perdere. Se è già migliore entra subito.", self.sw_zone)
        self.sp_zone_sec = CalmInt()
        self.sp_zone_sec.setRange(0, 7200)
        self.sp_zone_sec.setSuffix(" secondi")
        self.sp_zone_sec.setValue(s["zone_wait_seconds"])
        _clean_spin(self.sp_zone_sec)
        self.sp_zone_margin = CalmInt()
        self.sp_zone_margin.setRange(0, 100000)
        self.sp_zone_margin.setSuffix(" punti")
        self.sp_zone_margin.setValue(s["zone_margin_points"])
        _clean_spin(self.sp_zone_margin)
        self.zone_wrap = QWidget()
        zw = QVBoxLayout(self.zone_wrap)
        zw.setContentsMargins(0, 0, 0, 0)
        zw.setSpacing(14)
        self._row(zw, "Tempo massimo di attesa", "Quanto aspettare che il prezzo rientri. 0 = non aspetta.", self.sp_zone_sec)
        self._row(zw, "Margine", "Di quanto può essere peggiore del prezzo del segnale. 100 punti = 1 dollaro.",
                  self.sp_zone_margin)
        l6.addWidget(self.zone_wrap)
        self.sw_zone.toggled.connect(self.zone_wrap.setVisible)
        self.zone_wrap.setVisible(s["zone_wait"])
        self.sw_late = Switch(s["skip_past_tp1"])
        self._row(l6, "Non entrare oltre il primo TP", "Se il prezzo ha già passato il TP1 il segnale è arrivato tardi: aspetta che torni, o lascia perdere.", self.sw_late)
        self.sp_sl_min = CalmInt()
        self.sp_sl_min.setRange(0, 100000)
        self.sp_sl_min.setSuffix(" pips")
        self.sp_sl_min.setValue(s["min_sl_distance_pips"])
        _clean_spin(self.sp_sl_min)
        self._row(l6, "Distanza minima dallo Stop Loss", "Non entra se il prezzo è già così vicino allo Stop Loss. 10 pips = 1 dollaro. 0 = spento.", self.sp_sl_min)
        self.sp_spread = CalmInt()
        self.sp_spread.setRange(0, 100000)
        self.sp_spread.setSuffix(" punti")
        self.sp_spread.setValue(s["max_spread_points"])
        _clean_spin(self.sp_spread)
        self._row(l6, "Spread massimo", "Con lo spread più alto non entra (aspetta come sopra). 0 = nessun limite.",
                  self.sp_spread)
        self.sp_sl_adj = CalmInt()
        self.sp_sl_adj.setRange(-100000, 100000)
        self.sp_sl_adj.setSuffix(" punti")
        self.sp_sl_adj.setValue(s["sl_adjust_points"])
        _clean_spin(self.sp_sl_adj)
        self._row(l6, "Stop Loss più largo di", "Sposta lo Stop Loss del segnale più lontano dall'entrata (oro: 100 "
                  "punti = 1 dollaro). Negativo = più vicino. 0 = come il segnale.", self.sp_sl_adj)
        self.sp_tp_adj = CalmInt()
        self.sp_tp_adj.setRange(-100000, 100000)
        self.sp_tp_adj.setSuffix(" punti")
        self.sp_tp_adj.setValue(s["tp_adjust_points"])
        _clean_spin(self.sp_tp_adj)
        self._row(l6, "Take Profit anticipato di", "Avvicina il Take Profit all'entrata di questi punti. Negativo = più "
                  "lontano. 0 = come il segnale.", self.sp_tp_adj)
        self.cb_dir = CalmCombo()
        for v, t in (("both", "BUY e SELL"), ("buy", "Solo BUY"), ("sell", "Solo SELL")):
            self.cb_dir.addItem(t, v)
        self.cb_dir.setCurrentIndex(max(0, self.cb_dir.findData(s["direction_filter"])))
        self._row(l6, "Direzione", "Copia tutti i segnali, oppure solo i BUY o solo i SELL.", self.cb_dir)

        # gestione
        c4, l4 = self._fold(lay, "stop", "Pareggio e Stop Loss", now["stop"])
        # un pareggio solo per volta (3.73)
        self.cb_be = CalmCombo()
        for v, t in (("channel", "Quando lo dice il canale"), ("tp1", "Da solo al TP1"), ("tp2", "Da solo al TP2"),
                     ("points", "Da solo dopo X punti"), ("off", "Mai")):
            self.cb_be.addItem(t, v)
        mode = ("tp2" if int(s.get("be_tp_n") or 1) > 1 else "tp1") if s["be_on_tp1"] else \
            "points" if s["be_after_points"] else "channel" if s["follow_breakeven"] else "off"
        self.cb_be.setCurrentIndex(self.cb_be.findData(mode))
        self._own_row(l4, mode in ("tp2", "points"), "Pareggio: quando", "Ne vale uno solo. Con «Quando lo dice il canale» segue Mo e non fa niente da solo. "
                  "Con «Da solo…» lo mette lui a quel punto e ignora i «set breakeven» del canale.", self.cb_be)
        self.sp_be_after = CalmInt()
        self.sp_be_after.setRange(1, 1000000)
        self.sp_be_after.setSuffix(" punti")
        self.sp_be_after.setValue(s["be_after_points"] or 300)
        _clean_spin(self.sp_be_after)
        self.be_pts_wrap = QWidget()
        bw = QVBoxLayout(self.be_pts_wrap)
        bw.setContentsMargins(0, 0, 0, 0)
        self._row(bw, "Dopo quanti punti", "Oro: 100 punti = 1 dollaro.", self.sp_be_after)
        l4.addWidget(self.be_pts_wrap)
        self.be_pts_wrap.setVisible(mode == "points")
        self.cb_be.currentIndexChanged.connect(lambda _i: self.be_pts_wrap.setVisible(self.cb_be.currentData() == "points"))
        self.cb_be_price = CalmCombo()
        for v, t in (("channel", "All'entrata scritta dal canale (consigliato)"),
                     ("program", "Al prezzo in cui è entrato il programma")):
            self.cb_be_price.addItem(t, v)
        self.cb_be_price.setCurrentIndex(max(0, self.cb_be_price.findData(s["be_price"])))
        self._row(l4, "Pareggio: dove va lo SL", "Al prezzo scritto dal canale, oppure a quello in cui sei entrato davvero tu.",
                  self.cb_be_price)
        self.sp_be_off = CalmInt()
        self.sp_be_off.setRange(-10000, 10000)
        self.sp_be_off.setSuffix(" punti")
        self.sp_be_off.setValue(s["be_offset_points"])
        _clean_spin(self.sp_be_off)
        self._row(l4, "Margine del pareggio", "Qualche punto sopra la tua entrata, per coprire spread e commissioni. Vale quando il canale non ha scritto il prezzo.", self.sp_be_off)
        self.sp_trail = CalmInt()
        self.sp_trail.setRange(0, 1000000)
        self.sp_trail.setSuffix(" punti")
        self.sp_trail.setValue(s["trailing_points"])
        _clean_spin(self.sp_trail)
        self._row(l4, "Trailing stop", "Lo Stop Loss segue il prezzo a questa distanza, solo in guadagno. 100 punti = 1 dollaro. 0 = spento.", self.sp_trail)
        self.cb_tphit = CalmCombo()
        for v, t in (("nothing", "Non fare nulla"), ("breakeven", "SL a pareggio"), ("partial", "Chiudi una parte"),
                     ("partial_be", "Chiudi una parte e SL a pareggio")):
            self.cb_tphit.addItem(t, v)
        self.cb_tphit.setCurrentIndex(max(0, self.cb_tphit.findData(s["tp_hit_action"])))
        self._row(l4, "Messaggio «TP raggiunto»", "Cosa fa quando il canale scrive che un TP è stato preso.", self.cb_tphit)
        self.sp_tphit_pct = CalmInt()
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

        # gestione del rischio (3.68): entrate in più e chiusura delle entrate più alte
        c8, l8 = self._fold(lay, "parts", "Entrate in più e chiusure a pezzi", now["parts"])
        self.sw_add_entry = Switch(s["follow_add_entry"])
        self._own_row(l8, False, "Aggiungi un'entrata quando lo dice il canale", "Quando Mo scrive che sta aggiungendo entrate («placed my "
                  "last entries here»), entra anche lui con lo SL del segnale, anche se Mo non lo ripete. Una sola per segnale, "
                  "e solo se il prezzo è migliore della prima entrata. Da solo non lo fa mai.", self.sw_add_entry)
        self.sp_zadd_lot = CalmInt()
        self.sp_zadd_lot.setRange(10, 100)
        self.sp_zadd_lot.setSuffix(" %")
        self.sp_zadd_lot.setValue(int(s.get("zone_add_lot_pct", 50)))
        _clean_spin(self.sp_zadd_lot)
        self.cb_zadd_tp = CalmCombo()
        for v, t in ((1, "TP1"), (2, "TP2")):
            self.cb_zadd_tp.addItem(t, v)
        self.cb_zadd_tp.setCurrentIndex(max(0, self.cb_zadd_tp.findData(int(s.get("zone_add_tp") or 1))))
        self.add_wrap = QWidget()
        aw = QVBoxLayout(self.add_wrap)
        aw.setContentsMargins(0, 0, 0, 0)
        aw.setSpacing(14)
        self._row(aw, "Entrata aggiunta: il suo lotto", "Se nel piano ne aggiungi 1 piccola. In % del lotto della prima entrata: 50 = metà. Minimo 0,01.", self.sp_zadd_lot)
        self._row(aw, "Entrata aggiunta: il suo TP", "Una posizione sola, con questo TP del segnale.", self.cb_zadd_tp)
        l8.addWidget(self.add_wrap)
        self.add_wrap.setVisible(s["follow_add_entry"])
        self.sw_add_entry.toggled.connect(self.add_wrap.setVisible)
        self.sw_scale = Switch(s.get("scale_in", False))
        self._row(l8, "Mette ordini in più verso lo Stop Loss", "Se il prezzo va contro entri anche più in basso. Quelli non presi si cancellano al TP1.", self.sw_scale)
        self.sp_scale_n = CalmInt()
        self.sp_scale_n.setRange(1, 5)
        self.sp_scale_n.setValue(int(s.get("scale_in_count", 2)))
        _clean_spin(self.sp_scale_n)
        self.sp_scale_pts = CalmInt()
        self.sp_scale_pts.setRange(0, 100000)
        self.sp_scale_pts.setSuffix(" punti")
        self.sp_scale_pts.setValue(int(s.get("scale_in_sl_points", 300)))
        _clean_spin(self.sp_scale_pts)
        self.sp_scale_lot = CalmInt()
        self.sp_scale_lot.setRange(10, 200)
        self.sp_scale_lot.setSuffix(" %")
        self.sp_scale_lot.setValue(int(s.get("scale_in_lot_pct", 100)))
        _clean_spin(self.sp_scale_lot)
        self.scale_wrap = QWidget()
        sw_l = QVBoxLayout(self.scale_wrap)
        sw_l.setContentsMargins(0, 0, 0, 0)
        sw_l.setSpacing(14)
        self._row(sw_l, "Quante entrate in più", "Al massimo per ogni segnale, divise in parti uguali fino al livello "
                  "qui sotto.", self.sp_scale_n)
        self._row(sw_l, "L'ultima a quanti punti dallo SL", "Oro: 100 punti = 1 dollaro. 300 = l'ultima entrata 3 $ "
                  "prima dello Stop Loss.", self.sp_scale_pts)
        self._row(sw_l, "Lotto di ogni entrata in più", "In % del lotto della prima entrata: 100 = uguale, 50 = metà.",
                  self.sp_scale_lot)
        l8.addWidget(self.scale_wrap)
        self.scale_wrap.setVisible(self.sw_scale.isChecked())
        self.sw_scale.toggled.connect(self.scale_wrap.setVisible)
        self.cb_top = CalmCombo()
        for v, t in (("off", "Mai da solo"), ("back", "Quando il prezzo torna lì"), ("tp1", "Al TP1")):
            self.cb_top.addItem(t, v)
        self.cb_top.setCurrentIndex(max(0, self.cb_top.findData(s.get("close_top_mode", "off"))))
        self._row(l8, "Chiude le entrate peggiori da solo", "Anche se il canale non lo scrive. «Quando il prezzo torna lì» le chiude a circa zero.", self.cb_top)
        self.sw_close_worst = Switch(s.get("follow_close_worst", False))
        self._own_row(l8, False, "Segui «chiudete le entrate peggiori» del canale", "Quando GTMoFx scrive «close worst/top "
                  "entries»: chiude le tue entrate più alte, con la stessa regola (solo se sono a livelli diversi).",
                  self.sw_close_worst)

        self.sw_partial = Switch(s["follow_partial"])
        self._own_row(l8, False, "Segui «prendete profitto» del canale", "Lo fa sempre, anche in perdita. Se il canale dice quanto "
                  "(«chiudete metà») chiude quello, partendo dalle entrate peggiori; se non lo dice, quanto scegli qui sotto. "
                  "Spento: non chiude niente, ma il pareggio o il nuovo SL dello stesso messaggio seguono le loro "
                  "impostazioni.", self.sw_partial)

        def spin(lo, hi, value, suffix=""):
            sp = CalmInt()
            sp.setRange(lo, hi)
            sp.setSuffix(suffix)
            sp.setValue(int(value))
            _clean_spin(sp)
            return sp
        self.sp_take_lv = spin(1, 10, s["take_levels"])
        self.sp_take_pct = spin(1, 100, s["take_percent"], " %")
        self.sp_take_min = spin(0, 240, s["take_again_min"], " minuti")
        self.cb_take_tp = CalmCombo()
        for v, t in (("far", "Il più lontano"), ("near", "Il più vicino")):
            self.cb_take_tp.addItem(t, v)
        self.cb_take_tp.setCurrentIndex(max(0, self.cb_take_tp.findData(s["take_tp_first"])))
        self.take_wrap = QWidget()
        tk = QVBoxLayout(self.take_wrap)
        tk.setContentsMargins(0, 0, 0, 0)
        tk.setSpacing(14)
        self._row(tk, "Quanti prezzi chiudere ogni volta", "Con entrate a prezzi diversi: 1 = chiude solo quelle al prezzo peggiore, 2 = anche quelle dopo. "
                  "Vale per «take profits» e «close worst entries».", self.sp_take_lv)
        self._own_row(tk, False, "«Take profits»: percentuale da togliere", "Se sono tutte allo stesso livello: quanto chiude ogni volta. 100 = tutto.",
                  self.sp_take_pct)
        self._row(tk, "«Take profits»: quale chiude prima", "Le operazioni da 0,01 non si dividono: ne chiude una intera. Quella col TP…", self.cb_take_tp)
        self._row(tk, "«Take profits» riscritto: dopo quanto lo rifà", "0 = lo rifà ogni volta che il canale lo scrive.", self.sp_take_min)
        l8.addWidget(self.take_wrap)
        self.take_wrap.setVisible(s["follow_partial"])
        self.sw_partial.toggled.connect(self.take_wrap.setVisible)

        # istruzioni del canale e protezione
        c7, l7 = self._fold(lay, "msgs", "Nuovo SL e nuovo TP dal canale", now["msgs"])
        self.sw_move_sl = Switch(s["follow_move_sl"])
        self._row(l7, "Segui «sposta lo SL a …»", "Quando il canale scrive un nuovo Stop Loss, lo sposta.",
                  self.sw_move_sl)
        self.sw_move_tp = Switch(s["follow_move_tp"])
        self._row(l7, "Segui «sposta il TP a …»", "Quando il canale scrive un nuovo Take Profit, lo sposta.", self.sw_move_tp)
        self.sw_protect = Switch(s["protect_chatter"])
        self._row(l7, "Protezione dai messaggi che non sono istruzioni", "Racconti, domande, risultati e pubblicità non fanno partire niente. Lasciala accesa.", self.sw_protect)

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
        self.lot_wrap.setVisible(self._lot_mode != "fixed")      # il lotto fisso si sceglie nel piano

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
            "be_on_tp1": self.cb_be.currentData() in ("tp1", "tp2"),
            "be_tp_n": {"tp1": 1, "tp2": 2}.get(self.cb_be.currentData(), self._be_n),
            "follow_breakeven": self.cb_be.currentData() == "channel",
            "be_price": self.cb_be_price.currentData(),
            "skip_past_tp1": self.sw_late.isChecked(),
            "follow_move_sl": self.sw_move_sl.isChecked(),
            "follow_move_tp": self.sw_move_tp.isChecked(),
            "follow_partial": self.sw_partial.isChecked(),
            "take_levels": self.sp_take_lv.value(),
            "take_percent": self.sp_take_pct.value(),
            "take_tp_first": self.cb_take_tp.currentData(),
            "take_again_min": self.sp_take_min.value(),
            "follow_add_entry": self.sw_add_entry.isChecked(),
            "protect_chatter": self.sw_protect.isChecked(),
            "be_after_points": self.sp_be_after.value() if self.cb_be.currentData() == "points" else 0,
            "be_offset_points": self.sp_be_off.value(),
            "tp_hit_action": self.cb_tphit.currentData(),
            "tp_hit_partial_percent": self.sp_tphit_pct.value(),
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
            "claude_mode": self.cb_claude.currentData(),
            "claude_timeout": self.sp_claude.value(),
            "claude_risk": self.cb_risk.currentData(),
            "claude_risk_pct": round(self.sp_risk.value(), 1),
            "claude_risk_about": self.ed_risk.text().strip()[:300],
            "zone_add_lot_pct": self.sp_zadd_lot.value(),
            "zone_add_tp": self.cb_zadd_tp.currentData(),
            "scale_in": self.sw_scale.isChecked(),
            "scale_in_count": self.sp_scale_n.value(),
            "scale_in_sl_points": self.sp_scale_pts.value(),
            "scale_in_lot_pct": self.sp_scale_lot.value(),
            "close_top_mode": self.cb_top.currentData(),
            "follow_close_worst": self.sw_close_worst.isChecked(),
        }

    # ------------------------------------------------------------ cartelle: Base e una per canale
    def _folders(self) -> list:
        return [(None, "Tutti i canali")] + [(str(c["id"]), str(c["name"])) for c in self.s["tg_channels"]]

    def _folder_name(self, fid=None) -> str:
        return " ".join(dict(self._folders()).get(self.folder if fid is None else fid, "Tutti i canali").split())

    def _base(self) -> dict:
        """La Base com'è adesso, con le modifiche non ancora salvate."""
        return dict(self.s, **self._drafts.get(None, {}))

    def _saved(self) -> dict:
        return self._base() if self.folder is None else for_channel(self._base(), self.folder)

    def _view(self) -> dict:
        return dict(self._saved(), **self._drafts.get(self.folder, {}))

    def _keep(self):
        """Mette da parte le modifiche della cartella aperta, prima di aprirne un'altra."""
        vals, old = self.trading_values(), self.s if self.folder is None else self._ref
        self._drafts[self.folder] = {k: v for k, v in vals.items() if v != old.get(k) and (self.folder is None or k in CHANNEL_OWN)}

    def base_values(self) -> dict:
        """I valori della Base, qualunque cartella sia aperta."""
        vals = self.trading_values()
        base = self._base()
        return vals if self.folder is None else {k: base.get(k) if k in CHANNEL_OWN else v for k, v in vals.items()}

    def channel_changes(self) -> dict:
        """Canale → modifiche non ancora salvate della sua cartella."""
        if self.folder is not None:
            self._keep()
        return {f: d for f, d in self._drafts.items() if f is not None and d}

    def _rebuild(self):
        """Ridisegna la pagina Trading con la cartella aperta."""
        area = self.stack.widget(self.PAGES.index("Trading"))
        y = area.verticalScrollBar().value()
        old = area.takeWidget()
        area.setWidget(self._page_trading())
        old.deleteLater()
        if self.folder is not None:                 # da qui in poi conta solo quello che tocchi tu
            saved = self._saved()
            self._ref = dict(self.trading_values(), **{k: saved.get(k) for k in self._drafts.get(self.folder, {})})
        QTimer.singleShot(0, lambda: area.verticalScrollBar().setValue(y))

    def open_folder(self, fid):
        if fid != self.folder:
            self._keep()
            self.folder = fid
        self._rebuild()

    def _folders_changed(self):
        """Canali scelti cambiati: cambiano anche le cartelle. Le impostazioni di un canale tolto restano salvate."""
        self._keep()
        if self.folder not in dict(self._folders()):
            self.folder = None
        self._rebuild()

    def _folder_box(self, s) -> QWidget:
        box = QWidget()
        out = QVBoxLayout(box)
        out.setContentsMargins(0, 0, 0, 0)
        out.setSpacing(0)
        tabs = QHBoxLayout()
        tabs.setContentsMargins(14, 0, 14, 0)
        tabs.setSpacing(6)
        self.folder_btns = {}
        for fid, name in self._folders():
            name = " ".join(name.split())
            b = _btn("📁  " + (name if len(name) <= 22 else name[:21] + "…").replace("&", "&&"), lambda _c=False, f=fid: self.open_folder(f), "folder")
            b.setCheckable(True)
            b.setChecked(fid == self.folder)
            b.setToolTip(html.escape(name))
            self.folder_btns[fid] = b
            tabs.addWidget(b)
        tabs.addStretch(1)
        out.addLayout(tabs)
        c, lay = _card(spacing=10)
        if self.folder is None:
            text = "Valgono per tutti i canali." if len(self.folder_btns) > 1 else "Valgono per tutti i canali. Le cartelle dei canali compaiono quando ne scegli uno in Telegram."
        else:
            own = [f"{n}: <b>{html.escape(v, False)}</b>" for n, _a, v in pack.changes(self._base(), self._saved())]
            text = f"Solo per <b>{html.escape(self._folder_name(), False)}</b>. " + ("Diverso dagli altri: " + " · ".join(own) + "." if own else
                                                                             "Per adesso è tutto come per gli altri: quello che cambi qui vale solo per lui.")
            n = sum(str(r.get("cid")) == self.folder for r in self.engine.rules.rows)
            if n:
                text += f"<br>Regole solo sue: {n}. Le accendi e le spegni in «Il mio piano»."
        lbl = _label(text, wrap=True)
        lbl.setTextFormat(Qt.RichText)
        self.lbl_folder = lbl
        lay.addWidget(lbl)
        row = QHBoxLayout()
        row.addWidget(_btn("Incolla impostazioni", self.pack_paste, "primary"))
        copy = _btn("Copia per Claude", self.pack_copy)
        copy.setToolTip("Copia le istruzioni da incollare in una chat con Claude: scrivi cosa vuoi e lui ti dà il testo da incollare qui")
        row.addWidget(copy)
        row.addStretch(1)
        if self.folder is not None and self.folder in self.s["channel_sets"]:
            row.addWidget(_btn("Torna come tutti", self.folder_reset, "ghost"))
        lay.addLayout(row)
        self.lbl_pack = _label("", "muted", wrap=True)
        self.lbl_pack.setTextFormat(Qt.RichText)
        self.lbl_pack.hide()
        lay.addWidget(self.lbl_pack)
        out.addWidget(c)
        return box

    def _pack_says(self, text: str, color=None):
        self.lbl_pack.setText(_pill(color, text) if color else text)
        self.lbl_pack.show()

    def pack_copy(self):
        cid = None if self.folder is None else int(self.folder)
        QApplication.clipboard().setText(pack.guide(self.engine, cid, self._folder_name()))
        self._pack_says("Copiato. Incollalo in una chat con Claude e scrivi in fondo cosa vuoi. Poi copia la sua risposta e premi «Incolla impostazioni».", GREEN)

    def pack_paste(self):
        """Legge gli appunti, fa vedere cosa cambia e dopo il sì lo salva subito nella cartella aperta."""
        cid, name = None if self.folder is None else int(self.folder), self._folder_name()
        try:
            p = self.engine.call(pack.plan(self.engine, QApplication.clipboard().text(), cid, name), timeout=20)
        except Exception as e:      # noqa: BLE001
            p = {"say": f"Non ha funzionato, non ho cambiato niente. {e}"}
        if "say" in p:
            self._pack_says(html.escape(p["say"], False), AMBER)
            return
        where = f"solo per {html.escape(name, False)}" if cid is not None else "per tutti i canali"
        if QMessageBox.question(self, "Incolla impostazioni", f"<b>Cambio questo, {where}:</b><br><br>" + "<br>".join(p["lines"])
                                + "".join(f"<br><br>ℹ️ {x}" for x in p["notes"]) + "<br><br>Va bene?") != QMessageBox.Yes:
            self._pack_says("Non ho cambiato niente.")
            return
        old = self.engine.settings.get()
        if not pack.confirm(self.engine, p["data"]):
            self._pack_says("Nel frattempo le impostazioni sono cambiate: premi di nuovo «Incolla impostazioni».", AMBER)
            return
        self._applied(cid, p["data"]["sets"], old)
        self._pack_says("Fatto, vale da subito.", GREEN)

    def _applied(self, cid, sets, old: dict):
        """Impostazioni cambiate e già salvate da un'altra parte (incollate, o dal piano): la pagina Trading le mostra."""
        if cid is not None:                          # quello che ha incollato vince sulle modifiche a mano non salvate della stessa cartella
            self._keep()
            done = self._with_groups(sets)
            self._drafts[self.folder] = {k: v for k, v in self._drafts[self.folder].items() if k not in done}
            self.s["channel_sets"] = self.engine.settings["channel_sets"]
            self._rebuild()
        else:
            self._took({k: v for k, v in self.engine.settings.get().items() if v != old.get(k)})
            self._keep()
            self._rebuild()
        self._plan_draw()

    def folder_reset(self):
        name = self._folder_name()
        if QMessageBox.question(self, "Torna come tutti", f"Tolgo le impostazioni diverse di {name}? Da adesso segue in tutto «Tutti i canali».\n\n"
                                                            "Le regole restano: si tolgono in «Il mio piano».") != QMessageBox.Yes:
            return
        self.engine.settings.set_channel(self.folder, {})
        self.s["channel_sets"] = self.engine.settings["channel_sets"]
        self._ref, self._drafts[self.folder] = {}, {}
        self._rebuild()
        self._pack_says("Fatto: adesso è tutto come per gli altri.", GREEN)

    @staticmethod
    def _with_groups(keys) -> set:
        return set(keys).union(*(g for g in TOGETHER if g & set(keys)))

    # ------------------------------------------------------------ regole scritte a parole
    def rule_remove(self, r):
        r = next((x for x in self.engine.rules.view() if x["id"] == r["id"]), None)
        if r is None:
            return
        if QMessageBox.question(self, "Togli regola", f"Tolgo questa regola?\n\n{r['text']}" + (f"\n\nTorna: {r['base']}" if r["base"] else "")) == QMessageBox.Yes:
            self._rule_do(lambda: self.engine.rules.remove(r["id"]))

    def _rule_do(self, fn):
        """Accende, spegne o toglie: se cambia un'impostazione si aggiorna anche la pagina Trading."""
        old = self.engine.settings.get()
        fn()
        self._took({k: v for k, v in self.engine.settings.get().items() if v != old.get(k)})
        QTimer.singleShot(0, self._plan_draw)        # non mentre si sta ancora premendo l'interruttore

    def rule_send(self):
        text = self.rule_in.toPlainText().strip()
        if not text or self._rule_busy:
            return
        self._rule_busy = True
        self.rule_cancel()
        fid = self.rule_for.currentData()
        cid, name = (None, "") if fid is None else (int(fid), self._plan_cols[fid])
        self.btn_rule.setEnabled(False)
        self.lbl_rule.setText("Claude sta leggendo…")

        def work():
            try:
                p = self.engine.call(self.engine.rules.plan(text, cid, name), timeout=90)
            except Exception as e:      # noqa: BLE001
                p = {"say": f"Non ha funzionato, non ho cambiato niente. {e}"}
            try:
                self.rule_ready.emit(p)
            except RuntimeError:        # la pagina è già stata chiusa
                pass
        threading.Thread(target=work, daemon=True).start()

    def _rule_got(self, p):
        self._rule_busy = False
        self.btn_rule.setEnabled(True)
        if "say" in p:                  # «capo» lo dice solo il bot
            say = re.sub(r",\s*capo\b", "", re.sub(r"^\s*capo\s*[,:]?\s*", "", p["say"], flags=re.I), flags=re.I)
            self.lbl_rule.setText(html.escape(say[:1].upper() + say[1:], False))
            return
        self.lbl_rule.setText("")
        self._rule_data = p["data"]
        who = p["data"].get("name") or "Tutti i canali"
        self.lbl_plan.setText("<br>".join([f"Vale per: <b>{html.escape(who, False)}</b>"] + p["lines"] + [f"ℹ️ {x}" for x in p["notes"]]))
        self.rule_card.show()

    def rule_cancel(self):
        self._rule_data = None
        self.rule_card.hide()
        self.lbl_rule.setText("")

    def rule_yes(self):
        data = self._rule_data
        if data is None:
            return
        old = self.engine.settings.get()
        said = self.engine.rules.confirm(data)
        self.rule_cancel()
        if not said.startswith("✅"):
            self.lbl_rule.setText("Nel frattempo le impostazioni sono cambiate: premi di nuovo «Manda a Claude».")
            return
        self.rule_in.clear()
        self.lbl_rule.setText(_pill(GREEN, "Fatto, vale da subito."))
        new = self.engine.settings.get()
        if data.get("cid") is not None and data["sets"] and str(data["cid"]) in dict(self._folders()):
            self._keep()
            self.folder = str(data["cid"])
            self._rebuild()
            self._applied(self.folder, data["sets"], old)
        else:
            self._took({k: v for k, v in new.items() if v != old.get(k) and k != "channel_sets"})
        self._plan_draw()

    def _took(self, sets: dict):
        """Impostazioni appena cambiate a parole: la pagina Trading si aggiorna, senza perdere quello che stavi modificando lì."""
        if not sets:
            return
        self._keep()
        done = self._with_groups(sets)
        self._drafts[None] = {k: v for k, v in self._drafts.get(None, {}).items() if k not in done}
        self.s = dict(self.s, **sets)
        self._rebuild()

    def _leave_rule(self) -> bool:
        """Si può uscire? Se c'è una frase non ancora confermata lo chiede."""
        if self._rule_data is None and not self._rule_busy and not self.rule_in.toPlainText().strip():
            return True
        if QMessageBox.question(self, "Regola non confermata", "In «Il mio piano» hai scritto una regola che non è ancora stata confermata.\n\n"
                                "Uscire lo stesso? La frase si perde.") == QMessageBox.Yes:
            return True
        self.nav.setCurrentRow(self.PAGES.index("Il mio piano"))
        self.stack.widget(0).ensureWidgetVisible(self.rules_card, 0, 40)
        return False

    # ------------------------------------------------------------ prova messaggio
    # ------------------------------------------------------------ notifiche su Telegram
    # ------------------------------------------------------------ app per iPhone
    IPA = "https://github.com/alegpoggi-debug/telegram-mt5-copier/releases/tag/iphone"

    def _page_iphone(self):
        w, lay = self._page("iPhone", "Il grafico dell'oro, i messaggi di Mo e Claude in un'app sola. Il lavoro lo fa sempre questo Mac: "
                                      "deve restare acceso con il programma aperto.")
        ph = self.engine.iphone
        c1, l1 = _card(spacing=12)
        self.sw_iphone = Switch(ph.on)
        self._row(l1, "Usa l'app per iPhone", "Il Mac risponde solo al telefono che colleghi tu. Tutto quello che passa è cifrato.", self.sw_iphone)
        self.lbl_iphone = _label("", "muted", wrap=True)
        l1.addWidget(self.lbl_iphone)
        lay.addWidget(c1)

        c2, l2 = _card(spacing=10)
        l2.addWidget(_label("COLLEGA IL TELEFONO", "section"))
        l2.addWidget(_label("1. Scarica il file dell'app e installalo sull'iPhone o sull'iPad (con AltStore o Sideloadly, gratis con il tuo Apple ID)<br>"
                            "2. Telefono e Mac sullo stesso Wi-Fi<br>"
                            "3. Premi «Mostra il codice», inquadralo con la <b>Fotocamera</b> dell'iPhone e tocca «Apri in Copier»<br>"
                            "Se il Mac chiede di accettare i collegamenti in arrivo, premi <b>Consenti</b>.", "muted", wrap=True))
        row = QHBoxLayout()
        row.addWidget(_btn("Scarica l'app", lambda: QDesktopServices.openUrl(QUrl(self.IPA)), "ghost"))
        self.btn_qr = _btn("Mostra il codice", self.iphone_code, "primary")
        row.addWidget(self.btn_qr)
        row.addStretch(1)
        self.btn_unpair = _btn("Scollega i telefoni", self.iphone_unpair, "danger")
        row.addWidget(self.btn_unpair)
        l2.addLayout(row)
        self.lbl_qr = QLabel()
        self.lbl_qr.setAlignment(Qt.AlignCenter)
        self.lbl_qr.hide()
        l2.addWidget(self.lbl_qr)
        self.lbl_qr_note = _label("Il codice vale come una chiave: chi lo inquadra può vedere e chiudere i tuoi trade. Non mandarlo a nessuno.",
                                  "muted", wrap=True)
        self.lbl_qr_note.hide()
        l2.addWidget(self.lbl_qr_note)
        lay.addWidget(c2)

        c3, l3 = _card(spacing=8)
        l3.addWidget(_label("FUORI CASA", "section"))
        l3.addWidget(_label("Installa <b>Tailscale</b> (gratis) sul Mac e sull'iPhone con lo stesso account: crea una rete privata tra i due. "
                            "Poi apri l'app una volta in casa: impara da sola la strada nuova.", "muted", wrap=True))
        lay.addWidget(c3)
        lay.addStretch(1)
        self.sw_iphone.toggled.connect(self.iphone_switch)
        self._iphone_timer = QTimer(self)
        self._iphone_timer.timeout.connect(self._iphone_refresh)
        self._iphone_timer.start(2000)
        self._iphone_refresh()
        return w

    def _iphone_refresh(self):
        ph = self.engine.iphone
        self.btn_qr.setEnabled(ph.on)
        self.btn_unpair.setEnabled(ph.on)
        if not ph.on:
            self.lbl_iphone.setText(f"⚠️ Non parte: {ph.error}" if ph.error else "Spenta.")
            self.lbl_qr.hide()
            self.lbl_qr_note.hide()
            self.btn_qr.setText("Mostra il codice")
        elif not ph.seen:
            self.lbl_iphone.setText("Accesa: aspetto il telefono.")
        elif time.time() - ph.seen < 10:
            self.lbl_iphone.setText("🟢 Telefono collegato adesso.")
        else:
            self.lbl_iphone.setText(f"Accesa. Ultima volta che l'hai aperta: {time.strftime('%d/%m alle %H:%M', time.localtime(ph.seen))}.")

    def iphone_switch(self, on: bool):
        ph = self.engine.iphone
        if on:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                ok = ph.start()
            finally:
                QApplication.restoreOverrideCursor()
            if not ok:
                self.sw_iphone.blockSignals(True)
                self.sw_iphone.setChecked(False)
                self.sw_iphone.blockSignals(False)
                on = False
        else:
            ph.stop()
        self.engine.settings.update({"iphone": on})
        self.s["iphone"] = on
        self._iphone_refresh()

    def iphone_code(self):
        """Mostra (o nasconde) il QR che collega il telefono."""
        if not self.lbl_qr.isHidden():
            self.lbl_qr.hide()
            self.lbl_qr_note.hide()
            self.btn_qr.setText("Mostra il codice")
            return
        from .qrcodegen import QrCode
        qr = QrCode.encode_text(self.engine.iphone.link(), QrCode.Ecc.LOW)
        n, k = qr.get_size() + 8, 10
        img = QImage(n * k, n * k, QImage.Format_RGB32)
        img.fill(QColor("#ffffff"))
        p = QPainter(img)
        for y in range(qr.get_size()):
            for x in range(qr.get_size()):
                if qr.get_module(x, y):
                    p.fillRect((x + 4) * k, (y + 4) * k, k, k, QColor("#000000"))
        p.end()
        pix = QPixmap.fromImage(img.scaled(640, 640, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        pix.setDevicePixelRatio(2)
        self.lbl_qr.setPixmap(pix)
        self.lbl_qr.show()
        self.lbl_qr_note.show()
        self.btn_qr.setText("Nascondi il codice")

    def iphone_unpair(self):
        if QMessageBox.question(self, "Scollega i telefoni", "I telefoni collegati finora non potranno più entrare.\n"
                                "Per usare di nuovo l'app inquadrerai il codice nuovo. Continuo?") != QMessageBox.Yes:
            return
        self.engine.iphone.renew()
        self.lbl_qr.hide()
        self.lbl_qr_note.hide()
        self.btn_qr.setText("Mostra il codice")
        self._iphone_refresh()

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
        self.sw_n_buddy = Switch(s.get("buddy", True))
        self._row(l2, "Claude è il tuo assistente", "Ti racconta a parole cosa ha fatto (aperto, spostato lo SL, chiuso, com'è andata "
                  "oggi) e risponde quando gli scrivi. Capisce anche ordini come «se arrivo a +50 chiudi tutto»: prima ti chiede "
                  "conferma. Claude non vede quanti soldi hai: le cifre le aggiunge il programma.", self.sw_n_buddy)
        self.sw_n_chat = Switch(s.get("notify_chat", True))
        self._row(l2, "Rispondi quando gli scrivi", "Scrivi al bot come in una chat: «com'è andata oggi?», "
                  "«fammi vedere l'ultima operazione», «operazioni aperte», «chiudi tutto», «pausa»… "
                  "Per chiudere o mettere in pausa chiede sempre conferma con un pulsante.", self.sw_n_chat)
        for sw in (self.sw_n_open, self.sw_n_close, self.sw_n_sum, self.sw_n_chat, self.sw_n_streak,
                   self.sw_n_video, self.sw_n_buddy):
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
        vals = {"buddy": self.sw_n_buddy.isChecked(), "notify_open": self.sw_n_open.isChecked(), "notify_close": self.sw_n_close.isChecked(),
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

    # ------------------------------------------------------------ Claude
    def _page_claude(self):
        s = self.s
        w, lay = self._page("Claude", "Opus legge i messaggi dei canali e le tue regole. Sonnet parla con te. Ognuno sa cosa ha fatto l'altro. Tutto con il tuo abbonamento, niente crediti API.")
        c1, l1 = _card(spacing=14)
        l1.addWidget(_label("STATO", "section"))
        self.lbl_claude_state = _label("", "h2", wrap=True)
        l1.addWidget(self.lbl_claude_state)
        row = QHBoxLayout()
        self.lbl_claude_probe = _label("Tre messaggi di esempio: vedi se funziona e in quanto risponde. Non apre niente.",
                                       "muted", wrap=True)
        row.addWidget(self.lbl_claude_probe, 1)
        self.btn_claude_probe = _btn("Prova adesso", self.claude_probe, "primary")
        row.addWidget(self.btn_claude_probe)
        l1.addLayout(row)
        lay.addWidget(c1)
        c2, l2 = _card(spacing=14)
        l2.addWidget(_label("COME LAVORA", "section"))
        self.cb_claude = CalmCombo()
        for v, t in (("on", "Sempre: decide lui"), ("watch", "Solo a guardare"), ("off", "Spento")):
            self.cb_claude.addItem(t, v)
        self.cb_claude.setCurrentIndex(max(0, self.cb_claude.findData(s.get("claude_mode", "on"))))
        self._row(l2, "Claude legge i messaggi", "«Sempre»: ogni messaggio aspetta la sua risposta, anche i segnali. «Solo a "
                  "guardare»: scrive nell'Attività cosa farebbe, ma decide il programma.", self.cb_claude)
        self.sp_claude = CalmInt()
        self.sp_claude.setRange(3, 60)
        self.sp_claude.setSuffix(" secondi")
        self.sp_claude.setValue(int(s.get("claude_timeout", 15)))
        _clean_spin(self.sp_claude)
        self._row(l2, "Quanto aspettarlo al massimo", "Se non risponde in tempo legge il programma, così il segnale non si "
                  "perde.", self.sp_claude)
        lay.addWidget(c2)
        self._risk_card(lay)
        c3, l3 = _card(spacing=10)
        l3.addWidget(_label("SE NON È COLLEGATO", "section"))
        help_ = _label("1. Apri il Terminale e installa Claude Code: <b>curl -fsSL https://claude.ai/install.sh | bash</b><br>"
                       "2. Scrivi <b>claude</b> e accedi con il tuo abbonamento.<br>3. Torna qui e premi «Prova adesso».<br><br>"
                       "Claude vede solo i messaggi del canale e le operazioni aperte di quel canale (lotti, prezzi, guadagno): "
                       "mai numero di conto, nome, saldo o password. Con la gestione del rischio vede anche delle percentuali del conto; se è il tuo assistente, quello che scrivi al bot. Usa i limiti del tuo piano, gli stessi delle altre app di Claude.",
                       "muted", wrap=True)
        help_.setTextFormat(Qt.RichText)
        help_.setTextInteractionFlags(Qt.TextSelectableByMouse)
        l3.addWidget(help_)
        lay.addWidget(c3)
        self._diary_cards(lay)
        lay.addStretch(1)
        self._claude_timer = QTimer(self)
        self._claude_timer.setInterval(2000)
        self._claude_timer.timeout.connect(self._claude_refresh)
        self._claude_timer.start()
        self.claude_done.connect(self._claude_probed)
        self._claude_refresh()
        return w

    # ---- gestione del rischio di Claude (sperimentale, vedi risk.py)
    def _risk_card(self, lay):
        s = self.s
        c, l = _card(spacing=14)
        l.addWidget(_label("GESTIONE DEL RISCHIO · SPERIMENTALE", "section"))
        self.cb_risk = CalmCombo()
        for v, t in (("off", "Spenta"), ("watch", "Solo a guardare"), ("on", "Accesa")):
            self.cb_risk.addItem(t, v)
        self.cb_risk.setCurrentIndex(max(0, self.cb_risk.findData(s["claude_risk"])))
        self._row(l, "Claude gestisce il rischio", "Per ogni segnale sceglie quali TP seguire, con quanti lotti e quanto "
                  "chiudere se Mo non lo dice. Il pareggio si mette solo quando lo scrive Mo. «Solo a guardare»: scrive nell'Attività cosa farebbe, ma "
                  "valgono le tue impostazioni.", self.cb_risk)
        self.risk_wrap = QWidget()
        w = QVBoxLayout(self.risk_wrap)
        w.setContentsMargins(0, 0, 0, 0)
        w.setSpacing(14)
        self.sp_risk = CalmSpin()
        self.sp_risk.setRange(0.1, 20)
        self.sp_risk.setDecimals(1)
        self.sp_risk.setSingleStep(0.5)
        self.sp_risk.setSuffix(" % del conto")
        self.sp_risk.setValue(float(s["claude_risk_pct"]))
        _clean_spin(self.sp_risk)
        self._row(w, "Quanto puoi perdere in un trade", "Quanti soldi perdi, al massimo, se quel trade prende lo SL. Sotto lo vedi "
                  "in soldi. Claude può rischiare di meno, mai di più. Se poi Mo allontana lo SL, puoi perdere di più.", self.sp_risk)
        self.ed_risk = QLineEdit(s["claude_risk_about"])
        self.ed_risk.setMaxLength(300)
        self.ed_risk.setPlaceholderText("Es. sono prudente, preferisco i TP vicini, dopo due perdite vacci piano")
        w.addWidget(_label("Come sei tu (se vuoi)"))
        w.addWidget(self.ed_risk)
        self.lbl_risk = _label("", "muted", wrap=True)
        w.addWidget(self.lbl_risk)
        l.addWidget(self.risk_wrap)
        lay.addWidget(c)
        self.cb_risk.currentIndexChanged.connect(lambda _i: self._risk_refresh())
        self.sp_risk.valueChanged.connect(lambda _v: self._risk_refresh())
        self._risk_refresh()

    def _risk_refresh(self):
        self.risk_wrap.setVisible(self.cb_risk.currentData() != "off")
        self.lbl_risk.setText(self.engine.risk.hint(self.sp_risk.value()) + (
            " Con «Accesa» lotto per posizione, TP da copiare e quanto chiudere li decide Claude; il lotto "
            "massimo e le posizioni aperte al massimo restano i tuoi." if self.cb_risk.currentData() == "on" else ""))

    # ---- diario (temporaneo, vedi diary.py)
    def _diary_cards(self, lay):
        c, cl = _card(spacing=10)
        head = QHBoxLayout()
        head.addWidget(_label("COSA GLI HAI INSEGNATO", "section"))
        head.addStretch(1)
        cl.addLayout(head)
        self.lbl_rules = _label("", "muted", wrap=True)
        cl.addWidget(self.lbl_rules)
        self.taught_box = QVBoxLayout()
        self.taught_box.setSpacing(6)
        cl.addLayout(self.taught_box)
        lay.addWidget(c)
        c, cl = _card(spacing=10)
        head = QHBoxLayout()
        head.addWidget(_label("DIARIO", "section"))
        head.addStretch(1)
        self.cb_day = CalmCombo()
        self.cb_day.currentIndexChanged.connect(lambda _i: self._diary_show(reset=True))
        head.addWidget(self.cb_day)
        head.addWidget(_btn("Copia per Claude", self.diary_copy))
        cl.addLayout(head)
        self.lbl_diary = _label("Cosa ha scritto il canale e cosa ha fatto il programma. Con «Sbagliato» scrivi cosa doveva "
                                "fare: «Insegna a Claude» vale dal messaggio dopo, «Solo nota» no.", "muted", wrap=True)
        cl.addWidget(self.lbl_diary)
        self.sw_diary = Switch(False)
        self.sw_diary.toggled.connect(lambda _on: self._diary_show(reset=True))
        self._row(cl, "Solo segnali, modifiche e azioni", None, self.sw_diary)
        self.lbl_radar = _label("", wrap=True)
        self.lbl_radar.setTextFormat(Qt.RichText)
        self.lbl_radar.setToolTip("Cosa ha fatto l'oro dopo ogni segnale del canale, anche quelli non copiati. Senza spread.")
        cl.addWidget(self.lbl_radar)
        # messaggi di prima, riletti per prova (replay.py)
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        self.cb_past = CalmCombo()
        for n in (20, 50, 100, 500):
            self.cb_past.addItem(f"Ultimi {n}", n)
        self.cb_past.setCurrentIndex(3)
        self.btn_past = _btn("Rivedi", self.past_toggle, "primary")
        h.addWidget(self.cb_past)
        h.addWidget(self.btn_past)
        self._row(cl, "Rivedi i messaggi di prima", "Claude rilegge gli ultimi messaggi del canale come se arrivassero adesso. "
                  "È solo una prova: non apre e non chiude niente. Usa i limiti del tuo piano Claude, ma saluti e «booom» li salta.", w)
        self.lbl_past = _label("", "muted", wrap=True)
        self.lbl_past.hide()
        cl.addWidget(self.lbl_past)
        self._past_on = False
        self.diary_box = QVBoxLayout()
        self.diary_box.setSpacing(8)
        cl.addLayout(self.diary_box)
        self.btn_diary_more = _btn("Mostra altri", self._diary_more, "ghost")
        cl.addWidget(self.btn_diary_more, 0, Qt.AlignCenter)
        lay.addWidget(c)
        self.diary_rows: list = []
        self._diary_n, self._diary_seen, self._diary_res, self._diary_t = 40, None, {}, 0.0
        self.diary_done.connect(self._diary_got)
        self.radar_done.connect(self._radar_got)
        self._rules_show()
        self._diary_tick()

    def _rules_show(self):
        while self.taught_box.count():
            w = self.taught_box.takeAt(0).widget()
            if w:
                w.deleteLater()
        rules = self.engine.diary.rules
        self.lbl_rules.setText("Claude le segue a ogni messaggio. Puoi cambiarle qui; se svuoti la riga la regola si toglie."
                               if rules else "Ancora niente. Nasce dal diario qui sotto, quando segni «Sbagliato».")
        for i, r in enumerate(rules):
            w = QWidget()
            h = QHBoxLayout(w)
            h.setContentsMargins(0, 0, 0, 0)
            ed = QLineEdit(r["text"])
            ed.setCursorPosition(0)
            ed.setToolTip("Nata dal messaggio: " + r.get("about", ""))
            ed.editingFinished.connect(lambda i=i, ed=ed: self._rule_changed(i, ed.text()))
            h.addWidget(_label(f"{i + 1}.", "muted"))
            h.addWidget(ed, 1)
            h.addWidget(_btn("Togli", lambda _c=False, i=i: self._rule_changed(i, ""), "small"))
            self.taught_box.addWidget(w)

    def _rule_changed(self, i, text):
        rules = self.engine.diary.rules
        if i < len(rules) and rules[i]["text"] != " ".join(text.split()):
            self.engine.diary.set_rule(i, text)
            QTimer.singleShot(0, self._rules_show)

    def _diary_judge(self, eid, ok, note, teach=True):
        self.engine.diary.judge(eid, ok, note, teach)
        self._rules_show()
        if not ok and note:
            self.lbl_diary.setText(_pill(GREEN, "Imparato: vale dal prossimo messaggio." if teach else "Segnato: lo trovo in «Copia per Claude»."))

    def _diary_tick(self):
        """Ogni 2 secondi: giorni nuovi e messaggi nuovi (mai mentre stai scrivendo una correzione)."""
        from .diary import PAST
        self._past_tick()
        self._radar_go()
        dy = self.engine.diary
        seen = (len(dy.entries), dy.entries[-1]["id"] if dy.entries else 0, len(dy.past), dy.past[-1]["id"] if dy.past else 0,
                self.engine.replay.running)
        if seen == self._diary_seen or any(r.editing() for r in self.diary_rows):
            return
        self._diary_seen = seen
        cur, days = self.cb_day.currentData(), self.engine.diary.days()
        self.cb_day.blockSignals(True)
        self.cb_day.clear()
        today = dt.date.today()
        for d in days or [today.isoformat()]:
            ago = (today - dt.date.fromisoformat(d)).days
            self.cb_day.addItem({0: "Oggi", 1: "Ieri"}.get(ago, dt.date.fromisoformat(d).strftime("%d/%m")), d)
        if dy.past or self.engine.replay.running:
            self.cb_day.addItem("Messaggi di prima", PAST)
        self.cb_day.setCurrentIndex(max(0, self.cb_day.findData(cur)))
        self.cb_day.blockSignals(False)
        self._diary_show()

    def past_toggle(self):
        rp = self.engine.replay
        if rp.running:
            rp.stop()
            self.lbl_past.setText("Mi fermo dopo questo messaggio…")
            return
        why = rp.start(self.cb_past.currentData())
        if why:
            self.lbl_past.setText(_pill(AMBER, why))
            self.lbl_past.show()
            return
        self._past_on, self._diary_seen = True, None
        self.sw_diary.setChecked(True)                 # solo segnali, modifiche e azioni; spegnendolo si vede tutto
        self._diary_tick()
        from .diary import PAST
        self.cb_day.setCurrentIndex(self.cb_day.findData(PAST))

    def _past_tick(self):
        rp = self.engine.replay
        self.btn_past.setText("Ferma" if rp.running else "Rivedi")
        self.cb_past.setEnabled(not rp.running)
        if rp.running:
            left = max(1, round(rp.left * 3.5 / 60))
            self.lbl_past.setText(f"Sto rileggendo: {rp.done} di {rp.total} · circa {left} min")
            self.lbl_past.show()
        elif self._past_on:
            self._past_on = False
            self.lbl_past.setText(_pill(AMBER, html.escape(rp.error)) if rp.error else
                                  _pill(GREEN, f"Riletti {rp.done} messaggi. Segna quelli sbagliati e scrivi cosa doveva fare, "
                                               "poi premi di nuovo «Rivedi» per vedere se ha imparato."
                                               + (f" Per {rp.blind} segnali MetaTrader non mi ha dato il grafico: lì valgono i TP scritti dal canale." if rp.blind else "")))
            self.lbl_past.show()

    def _diary_more(self):
        self._diary_n += 40
        self._diary_show()

    def _diary_show(self, reset=False):
        if reset:
            self._diary_n = 40
        for r in self.diary_rows:
            r.deleteLater()
        self.diary_rows = []
        while self.diary_box.count():
            w = self.diary_box.takeAt(0).widget()
            if w:
                w.deleteLater()
        items = self.engine.diary.of_day(self.cb_day.currentData() or "", self.sw_diary.isChecked())
        text = radar_summary(items)
        self.lbl_radar.setText(f'<span style="color:{MUTED}">Radar</span>&nbsp; {text}')
        self.lbl_radar.setVisible(bool(text))
        for e in items[:self._diary_n]:
            row = DiaryRow(e, self._diary_res.get(str(e.get("key"))), self._diary_judge)
            self.diary_box.addWidget(row)
            self.diary_rows.append(row)
        if not items:
            self.diary_box.addWidget(_label("Ancora nessun messaggio.", "muted"))
        self.btn_diary_more.setVisible(len(items) > self._diary_n)
        if items and time.time() - self._diary_t > 20 and self.engine.mt5_connected():     # com'è finito ogni segnale
            self._diary_t = time.time()

            def work():
                try:
                    res = self.engine.call(self.engine.diary_results(12), timeout=20)
                    self.diary_done.emit(res)
                except Exception:       # noqa: BLE001 - senza risultati il diario si legge lo stesso
                    pass
            threading.Thread(target=work, daemon=True).start()

    def _radar_go(self):
        """Guarda sul grafico i segnali del giorno che si vede (in sottofondo, solo quelli non ancora finiti)."""
        rd, eng = self.engine.radar, self.engine
        day = self.cb_day.currentData() or ""
        if rd.busy or eng.replay.running or eng.loop is None or not eng.loop.is_running() or not eng.mt5_connected():
            return
        items = rd.todo(eng.diary.of_day(day))
        if not items:
            return

        def work():
            try:
                self.radar_done.emit(eng.call(rd.fill(items), timeout=300))
            except Exception:       # noqa: BLE001 - senza radar il diario si legge lo stesso
                pass
        threading.Thread(target=work, daemon=True).start()

    def _radar_got(self, n):
        if n and not any(r.editing() for r in self.diary_rows):
            self._diary_show()

    def _diary_got(self, res):
        if res != self._diary_res:
            self._diary_res = res
            if not any(r.editing() for r in self.diary_rows):
                self._diary_show()

    def diary_copy(self):
        QApplication.clipboard().setText(self.engine.diary.export(self.cb_day.currentData() or "", self._diary_res))
        self.lbl_diary.setText(_pill(GREEN, "Copiato: incollalo nella chat con Claude."))

    def _claude_refresh(self):
        self._diary_tick()
        col, text = self.engine.claude.status(self.engine.settings.get())
        self.lbl_claude_state.setText(_pill({"ok": GREEN, "warn": AMBER}.get(col, FAINT), html.escape(text)))

    def claude_probe(self):
        self.btn_claude_probe.setEnabled(False)
        self.lbl_claude_probe.setText("Sto provando… (la prima volta può volerci mezzo minuto)")

        def work():
            try:
                ok, text = self.engine.lab().probe()
                if ok:
                    self.engine.claude.pause_until = 0.0       # ora funziona: riparte subito anche quello vero
            except Exception as e:      # noqa: BLE001
                ok, text = False, f"Non ha funzionato: {e}"
            finally:
                self.engine._close_lab()
            try:
                self.claude_done.emit(ok, text)
            except RuntimeError:        # la pagina è già stata chiusa
                pass
        threading.Thread(target=work, daemon=True).start()

    def _claude_probed(self, ok, text):
        self.btn_claude_probe.setEnabled(True)
        self.lbl_claude_probe.setText(_pill(GREEN if ok else RED, html.escape(text)))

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
        vals.update(self.trading_values())             # quelle della cartella aperta in Trading
        return vals

    def run_test(self):
        text = self.test_in.toPlainText().strip()
        if not text:
            self.test_out.setText("Il riquadro è vuoto: quello in grigio è solo un esempio. Incolla o scrivi un messaggio e premi «Analizza».")
            return
        self.test_out.setText("Un attimo, lo sta leggendo…")
        QApplication.processEvents()
        try:
            out = _busy(lambda: self.engine.test_message(text, self.current_values(), cid=int(self.folder) if self.folder else None))
            self.test_out.setText(out if self.folder is None else f"Con le impostazioni di {self._folder_name()}:\n{out}")
        except Exception as e:
            self.test_out.setText(f"Errore: {e}")

    # ------------------------------------------------------------ salva
    def save(self):
        if not self._leave_rule():
            return
        vals, folders = self.base_values(), self.channel_changes()
        if self.ed_api_id.text().strip():
            vals["tg_api_id"] = self.ed_api_id.text().strip()
            vals["tg_api_hash"] = self.ed_api_hash.text().strip()
        vals["tg_channels"] = self._checked_channels()
        vals["mt5_dir"] = self.ed_mt5_dir.text().strip()
        if vals["allow_real"] and not self.s["allow_real"] and not vals["dry_run"]:
            if QMessageBox.question(self, "Conto reale", "Hai attivato le operazioni sul conto REALE. Confermi?") != QMessageBox.Yes:
                return
        if self.engine.tg_authorized and not vals["tg_channels"]:
            if QMessageBox.question(self, "Nessun canale",
                                    "Non hai attivato nessun canale: il programma non riceverà segnali.\n\n"
                                    "Chiudere lo stesso?") != QMessageBox.Yes:
                self.nav.setCurrentRow(self.PAGES.index("Telegram"))
                return
        old = self.s
        # solo quello che è cambiato qui: intanto scrivendo al bot potresti aver cambiato altro, e non va rimesso com'era
        self.engine.settings.update({k: v for k, v in vals.items() if k not in old or v != old[k]})
        for fid, d in folders.items():
            now = self.engine.settings.get()
            self.engine.settings.set_channel(fid, own_sets(now, now["channel_sets"].get(fid) or {}, d))
        if vals["mt5_dir"] != old["mt5_dir"]:
            self.engine.setup_bridge()
        try:
            if (vals.get("tg_api_id"), vals.get("tg_api_hash")) != (old["tg_api_id"], old["tg_api_hash"]) or \
                    vals["tg_channels"] != old["tg_channels"]:
                self.engine.call(self.engine.start_telegram(), timeout=30)
        except Exception as e:
            QMessageBox.warning(self, "Telegram", f"Impostazioni salvate, ma Telegram non si è collegato:\n{e}")
        self.accept()
