"""Video della giornata: il riepilogo serale come un breve video animato (al posto del testo, se lo scegli).

Verticale (720×1280, perfetto sul telefono), circa 23 secondi, con musica leggera:
  1. apertura sul marmo nero con il titolo in oro che brilla;
  2. il guadagno del giorno che conta da zero, con scintille (o braci rosse se è negativo);
  3. la curva del guadagno che si disegna da sola, con il bagliore e il punto che corre;
  4. le operazioni chiuse che entrano una dopo l'altra, verdi e rosse;
  5. l'anello vinte/perse con la percentuale e il canale migliore;
  6. chiusura con i coriandoli se la giornata è positiva, e il conto.
Tutto disegnato dal programma sul Mac (gratis): serve solo il componente video «av», che si installa da solo la prima
volta (circa 30 MB). Se qualcosa non va, arriva il riepilogo scritto come sempre.
"""
from __future__ import annotations

import array
import importlib
import logging
import math
import random
import subprocess
import sys

log = logging.getLogger(__name__)
W, H, FPS = 720, 1280, 30
DURATION = 23.0
GOLD, GOLD_HI, GOLD_LO = (212, 175, 55), (247, 222, 140), (140, 106, 30)
GREEN, RED, WHITE, MUTED = (69, 194, 127), (232, 105, 94), (245, 242, 235), (160, 154, 140)
SCENES = [("intro", 0.0, 2.8), ("counter", 2.6, 6.8), ("curve", 6.6, 11.8), ("trades", 11.6, 16.8),
          ("stats", 16.6, 19.9), ("outro", 19.7, DURATION)]


# ============================================================================ componenti
def installed() -> bool:
    try:
        importlib.import_module("av")
        return True
    except ImportError:
        return False


def install(timeout: float = 600) -> str | None:
    if installed():
        return None
    try:
        r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "av"], capture_output=True, text=True,
                           timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return str(e)
    if r.returncode != 0:
        return (r.stderr or r.stdout or "pip non riuscito").strip().splitlines()[-1][:300]
    importlib.invalidate_caches()
    return None if installed() else "componente video installato ma non caricabile"


# ============================================================================ animazioni
def clamp(x, a=0.0, b=1.0):
    return max(a, min(b, x))


def ease_out(x):
    x = clamp(x)
    return 1 - (1 - x) ** 3


def ease_in_out(x):
    x = clamp(x)
    return 3 * x * x - 2 * x * x * x


def ease_back(x, s=1.7):
    x = clamp(x) - 1
    return 1 + (s + 1) * x ** 3 + s * x ** 2


def money(v: float, ccy: str = "EUR", sign=True) -> str:
    sym = {"EUR": "€", "USD": "$", "GBP": "£"}.get(ccy, ccy)
    s = f"{abs(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{('+' if v >= 0 else '−') if sign else ''}{s} {sym}"


# ============================================================================ disegno
class Painter:
    """Disegna i fotogrammi con Qt (su un'immagine in memoria: funziona anche fuori dalla finestra)."""

    def __init__(self, data: dict, seed: int = 7):
        from PySide6.QtGui import QFont, QImage
        self.d = data
        self.rng = random.Random(seed)
        self.QImage = QImage
        fam = "Helvetica Neue" if sys.platform == "darwin" else ""
        self.font_family = fam
        self.QFont = QFont
        self.bg = self._marble()
        self.vignette = self._vignette()
        pos = data["profit"] >= 0
        self.sparks = [self._spark(pos) for _ in range(70)]
        self.confetti = [self._confetto() for _ in range(160)] if pos else []

    # ---------------------------------------------------------------- sfondi fissi (disegnati una volta)
    def _marble(self):
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
        img = QImage(W + 120, H + 120, QImage.Format_RGB32)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        g = QLinearGradient(0, 0, W, H)
        g.setColorAt(0, QColor(18, 17, 16))
        g.setColorAt(0.5, QColor(10, 10, 10))
        g.setColorAt(1, QColor(22, 20, 17))
        p.fillRect(img.rect(), g)
        rng = random.Random(11)
        for _ in range(9):                                   # nuvole scure del marmo
            cx, cy, r = rng.uniform(0, W), rng.uniform(0, H), rng.uniform(200, 520)
            rg = QRadialGradient(QPointF(cx, cy), r)
            rg.setColorAt(0, QColor(38, 35, 31, 90))
            rg.setColorAt(1, QColor(0, 0, 0, 0))
            p.fillRect(img.rect(), rg)
        for k in range(14):                                  # venature d'oro
            path = QPainterPath()
            x, y = rng.uniform(-60, W + 60), rng.uniform(-60, 0)
            path.moveTo(x, y)
            while y < H + 120:
                nx, ny = x + rng.uniform(-90, 90), y + rng.uniform(80, 200)
                path.cubicTo(x + rng.uniform(-60, 60), y + rng.uniform(20, 60), nx + rng.uniform(-60, 60),
                             ny - rng.uniform(20, 60), nx, ny)
                x, y = nx, ny
            a = rng.randint(10, 32) if k % 3 else rng.randint(40, 75)
            p.setPen(QPen(QColor(*GOLD, a), rng.uniform(0.6, 2.2)))
            p.drawPath(path)
            p.setPen(QPen(QColor(*GOLD_HI, a // 3), rng.uniform(3, 6)))
            p.drawPath(path)
        p.end()
        _ = Qt
        return img

    def _vignette(self):
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QColor, QImage, QPainter, QRadialGradient
        img = QImage(W, H, QImage.Format_ARGB32_Premultiplied)
        img.fill(QColor(0, 0, 0, 0))
        p = QPainter(img)
        rg = QRadialGradient(QPointF(W / 2, H / 2), H * 0.75)
        rg.setColorAt(0.55, QColor(0, 0, 0, 0))
        rg.setColorAt(1, QColor(0, 0, 0, 200))
        p.fillRect(img.rect(), rg)
        p.end()
        return img

    def _spark(self, up):
        r = self.rng
        return {"x": r.uniform(80, W - 80), "y": r.uniform(420, 760), "vx": r.uniform(-40, 40),
                "vy": r.uniform(-260, -90) if up else r.uniform(40, 160), "life": r.uniform(0.8, 2.2),
                "t0": r.uniform(0, 2.6), "size": r.uniform(1.5, 4.5)}

    def _confetto(self):
        r = self.rng
        cols = [GOLD, GOLD_HI, GREEN, WHITE, (230, 120, 160), (110, 170, 240)]
        return {"x": W / 2 + r.uniform(-40, 40), "y": H * 0.42, "vx": r.uniform(-520, 520), "vy": r.uniform(-950, -350),
                "rot": r.uniform(0, 360), "vr": r.uniform(-540, 540), "w": r.uniform(8, 16), "h": r.uniform(4, 9),
                "c": r.choice(cols), "t0": r.uniform(0, 0.35)}

    # ---------------------------------------------------------------- utilità
    def font(self, px, bold=False, spacing=0.0):
        f = self.QFont(self.font_family) if self.font_family else self.QFont()
        f.setPixelSize(int(px))
        f.setBold(bold)
        if spacing:
            f.setLetterSpacing(self.QFont.AbsoluteSpacing, spacing)
        return f

    def text(self, p, s, x, y, px, color, alpha=1.0, bold=False, align="c", spacing=0.0, glow=0):
        from PySide6.QtCore import QRectF, Qt
        from PySide6.QtGui import QColor
        p.setFont(self.font(px, bold, spacing))
        flags = {"c": Qt.AlignHCenter, "l": Qt.AlignLeft, "r": Qt.AlignRight}[align] | Qt.AlignVCenter
        rect = QRectF(x - W, y - px, 2 * W, 2 * px) if align == "c" else (
            QRectF(x, y - px, W, 2 * px) if align == "l" else QRectF(x - W, y - px, W, 2 * px))
        if glow:
            for k in range(glow, 0, -1):                      # bagliore: copie sfumate attorno al testo
                c = QColor(*color, int(26 * alpha))
                p.setPen(c)
                for dx, dy in ((k, 0), (-k, 0), (0, k), (0, -k)):
                    p.drawText(rect.translated(dx * 1.5, dy * 1.5), flags, s)
        p.setPen(QColor(*color, int(255 * clamp(alpha))))
        p.drawText(rect, flags, s)

    def gold_text(self, p, s, y, px, alpha, shine):
        """Testo d'oro con la luce che ci passa sopra."""
        from PySide6.QtCore import QRectF, Qt
        from PySide6.QtGui import QBrush, QColor, QLinearGradient, QPen
        p.setFont(self.font(px, True, 4))
        g = QLinearGradient(0, y - px, 0, y + px)
        g.setColorAt(0, QColor(*GOLD_HI, int(255 * alpha)))
        g.setColorAt(0.55, QColor(*GOLD, int(255 * alpha)))
        g.setColorAt(1, QColor(*GOLD_LO, int(255 * alpha)))
        rect = QRectF(0, y - px, W, 2 * px)
        p.setPen(QPen(QBrush(g), 1))
        p.drawText(rect, Qt.AlignCenter, s)
        if 0 < shine < 1:
            sx = -200 + shine * (W + 400)
            sg = QLinearGradient(sx - 80, 0, sx + 80, 0)
            sg.setColorAt(0, QColor(255, 255, 255, 0))
            sg.setColorAt(0.5, QColor(255, 255, 240, int(200 * alpha)))
            sg.setColorAt(1, QColor(255, 255, 255, 0))
            p.setPen(QPen(QBrush(sg), 1))
            p.drawText(rect, Qt.AlignCenter, s)

    def panel(self, p, x, y, w, h, alpha, radius=26):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor, QLinearGradient, QPen
        g = QLinearGradient(0, y, 0, y + h)
        g.setColorAt(0, QColor(30, 28, 25, int(215 * alpha)))
        g.setColorAt(1, QColor(16, 15, 14, int(225 * alpha)))
        p.setPen(QPen(QColor(*GOLD, int(110 * alpha)), 1.4))
        p.setBrush(g)
        p.drawRoundedRect(QRectF(x, y, w, h), radius, radius)

    # ---------------------------------------------------------------- fotogramma
    def frame(self, t: float):
        from PySide6.QtGui import QColor, QImage, QPainter
        img = QImage(W, H, QImage.Format_RGB32)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        drift = t / DURATION
        p.drawImage(int(-60 + 40 * math.sin(drift * 2.2)), int(-60 * drift), self.bg)   # marmo che si muove piano
        for name, a, b in SCENES:
            if a <= t <= b:
                k = min(ease_in_out((t - a) / 0.35), ease_in_out((b - t) / 0.35)) if name != "outro" else \
                    ease_in_out((t - a) / 0.35)
                getattr(self, "s_" + name)(p, t - a, b - a, k)
        p.drawImage(0, 0, self.vignette)
        if t > DURATION - 0.7:                               # dissolvenza finale
            p.fillRect(img.rect(), QColor(0, 0, 0, int(255 * ease_in_out((t - DURATION + 0.7) / 0.7))))
        if t < 0.5:
            p.fillRect(img.rect(), QColor(0, 0, 0, int(255 * (1 - ease_in_out(t / 0.5)))))
        p.end()
        return img

    # ---------------------------------------------------------------- scene
    def s_intro(self, p, t, dur, k):
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QColor, QPen
        d = self.d
        w = ease_out(t / 1.2) * 420
        p.setPen(QPen(QColor(*GOLD, int(220 * k)), 2))
        p.drawLine(QPointF(W / 2 - w / 2, 560), QPointF(W / 2 + w / 2, 560))
        p.drawLine(QPointF(W / 2 - w / 2, 760), QPointF(W / 2 + w / 2, 760))
        rise = 40 * (1 - ease_out((t - 0.2) / 1.0))
        self.text(p, "IL TUO GIORNO", W / 2, 520 - rise * 0.5, 26, MUTED, k * ease_out((t - 0.5) / 0.8), True,
                  spacing=8)
        self.gold_text(p, "RIEPILOGO", 640 + rise, 78, k * ease_out((t - 0.2) / 0.9), (t - 1.0) / 1.4)
        self.text(p, d["date_label"], W / 2, 720, 30, WHITE, k * ease_out((t - 0.8) / 0.8))

    def s_counter(self, p, t, dur, k):
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QColor, QRadialGradient
        d = self.d
        pos = d["profit"] >= 0
        col = GREEN if pos else RED
        prog = ease_out((t - 0.3) / 2.2)
        val = d["profit"] * prog
        rg = QRadialGradient(QPointF(W / 2, 640), 330)
        rg.setColorAt(0, QColor(*col, int(70 * k * prog)))
        rg.setColorAt(1, QColor(*col, 0))
        p.fillRect(0, 300, W, 700, rg)
        for s in self.sparks:                                # scintille che salgono (o braci che cadono)
            tt = t - 0.4 - s["t0"]
            if 0 < tt < s["life"]:
                f = tt / s["life"]
                x = s["x"] + s["vx"] * tt
                y = s["y"] + s["vy"] * tt
                p.setPen(QColor(0, 0, 0, 0))
                p.setBrush(QColor(*(GOLD_HI if pos else (255, 140, 90)), int(230 * (1 - f) * k)))
                p.drawEllipse(QPointF(x, y), s["size"], s["size"])
        self.text(p, "GUADAGNO DI OGGI" if pos else "RISULTATO DI OGGI", W / 2, 470, 28, MUTED, k, True, spacing=6)
        pop = 1 + 0.12 * math.sin(math.pi * clamp((t - 2.5) / 0.5)) if t > 2.5 else 1.0
        self.text(p, money(val, d["currency"]), W / 2, 640, 96 * pop, col, k, True, glow=6 if t > 2.4 else 3)
        sub = f"{d['closed']} chiuse  ·  {d['wins']} vinte  ·  {d['losses']} perse"
        self.text(p, sub, W / 2, 790, 28, WHITE, k * ease_out((t - 1.6) / 0.8))

    def s_curve(self, p, t, dur, k):
        from PySide6.QtCore import QPointF, QRectF, Qt
        from PySide6.QtGui import QColor, QLinearGradient, QPainterPath, QPen
        d = self.d
        x0, y0, w, h = 60, 380, W - 120, 560
        slide = 60 * (1 - ease_out(t / 0.6))
        self.panel(p, x0, y0 + slide, w, h, k)
        self.text(p, "ANDAMENTO DELLA GIORNATA", W / 2, 320 + slide, 26, GOLD, k, True, spacing=4)
        pts = d["curve"] or [0.0, 0.0]
        if len(pts) < 2:
            pts = [0.0] + pts
        lo, hi = min(pts + [0.0]), max(pts + [0.0])
        if hi - lo < 1e-9:
            hi, lo = hi + 1, lo - 1
        pad = 46
        ix, iy, iw, ih = x0 + pad, y0 + slide + pad + 20, w - 2 * pad, h - 2 * pad - 40

        def P(i, v):
            return QPointF(ix + iw * i / (len(pts) - 1), iy + ih * (1 - (v - lo) / (hi - lo)))
        zy = P(0, 0.0).y()                                   # linea dello zero
        p.setPen(QPen(QColor(*MUTED, int(90 * k)), 1, Qt.DashLine))
        p.drawLine(QPointF(ix, zy), QPointF(ix + iw, zy))
        prog = ease_in_out((t - 0.5) / 3.2)
        n = (len(pts) - 1) * prog
        full = int(n)
        path = QPainterPath(P(0, pts[0]))
        for i in range(1, full + 1):
            path.lineTo(P(i, pts[i]))
        head = P(0, pts[0])
        if full < len(pts) - 1:
            f = n - full
            a, b = P(full, pts[full]), P(full + 1, pts[full + 1])
            head = QPointF(a.x() + (b.x() - a.x()) * f, a.y() + (b.y() - a.y()) * f)
            path.lineTo(head)
        else:
            head = P(len(pts) - 1, pts[-1])
        col = GREEN if pts[-1] >= 0 else RED
        area = QPainterPath(path)
        area.lineTo(QPointF(head.x(), zy))
        area.lineTo(QPointF(ix, zy))
        area.closeSubpath()
        g = QLinearGradient(0, iy, 0, iy + ih)
        g.setColorAt(0, QColor(*col, int(90 * k)))
        g.setColorAt(1, QColor(*col, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(g)
        p.drawPath(area)
        p.setBrush(Qt.NoBrush)
        for wd, al in ((14, 30), (8, 60), (3.2, 255)):       # bagliore della linea
            p.setPen(QPen(QColor(*col, int(al * k)), wd, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPath(path)
        for i in range(1, full + 1):                         # un punto per ogni operazione chiusa
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(*WHITE, int(200 * k)))
            p.drawEllipse(P(i, pts[i]), 4, 4)
        pulse = 1 + 0.35 * math.sin(t * 9)
        p.setBrush(QColor(*col, int(70 * k)))
        p.drawEllipse(head, 16 * pulse, 16 * pulse)
        p.setBrush(QColor(*WHITE, int(255 * k)))
        p.drawEllipse(head, 6, 6)
        self.text(p, money(pts[-1] * prog if len(pts) > 1 else 0, d["currency"]), W / 2, y0 + h + 70 + slide, 44,
                  col, k, True)
        _ = QRectF

    def s_trades(self, p, t, dur, k):
        from PySide6.QtCore import QPointF, QRectF, Qt
        from PySide6.QtGui import QColor
        d = self.d
        self.text(p, "OPERAZIONI CHIUSE", W / 2, 250, 28, GOLD, k, True, spacing=5)
        trades = d["trades"][:7]
        if not trades:
            self.text(p, "Nessuna operazione chiusa oggi", W / 2, 620, 34, WHITE, k * ease_out(t / 0.6))
            return
        top, gap, ch = 320, 18, 104
        for i, tr in enumerate(trades):
            e = ease_back((t - 0.25 - i * 0.32) / 0.6)
            if e <= 0:
                continue
            x = 50 + (1 - e) * (W + 40)
            y = top + i * (ch + gap)
            self.panel(p, x, y, W - 100, ch, k, 20)
            col = GREEN if tr["profit"] >= 0 else RED
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(*col, int(230 * k)))
            p.drawRoundedRect(QRectF(x + 18, y + 30, 86, 44), 12, 12)
            self.text(p, tr["side"].upper(), x + 61, y + 52, 22, (12, 12, 12), k, True)
            self.text(p, tr["symbol"], x + 124, y + 38, 30, WHITE, k, True, align="l")
            self.text(p, tr["channel"][:26], x + 124, y + 74, 21, MUTED, k, align="l")
            self.text(p, money(tr["profit"], d["currency"]), x + W - 124, y + 52, 32, col, k, True, align="r")
            if i == len(trades) - 1 and len(d["trades"]) > 7:
                self.text(p, f"+ altre {len(d['trades']) - 7}", W / 2, y + ch + 40, 24, MUTED, k)
        _ = QPointF

    def s_stats(self, p, t, dur, k):
        from PySide6.QtCore import QRectF, Qt
        from PySide6.QtGui import QColor, QPen
        d = self.d
        closed = max(1, d["wins"] + d["losses"])
        prog = ease_out((t - 0.2) / 1.6)
        r = 190
        rect = QRectF(W / 2 - r, 470 - r, 2 * r, 2 * r)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(60, 56, 50, int(255 * k)), 30, Qt.SolidLine, Qt.FlatCap))
        p.drawArc(rect, 0, 360 * 16)
        win_span = 360 * d["wins"] / closed * prog
        p.setPen(QPen(QColor(*GREEN, int(255 * k)), 30, Qt.SolidLine, Qt.FlatCap))
        p.drawArc(rect, 90 * 16, int(-win_span * 16))
        p.setPen(QPen(QColor(*RED, int(255 * k)), 30, Qt.SolidLine, Qt.FlatCap))
        p.drawArc(rect, int((90 - win_span) * 16), int(-(360 * d["losses"] / closed * prog) * 16))
        wr = 100 * d["wins"] / closed if d["wins"] + d["losses"] else 0
        self.text(p, f"{wr * prog:.0f}%", W / 2, 455, 84, WHITE, k, True)
        self.text(p, "VINTE", W / 2, 530, 24, MUTED, k, True, spacing=6)
        self.text(p, f"{d['wins']} vinte   ·   {d['losses']} perse   ·   {d['open']} ancora aperte", W / 2, 760, 28,
                  WHITE, k * ease_out((t - 0.6) / 0.6))
        if d.get("best_channel"):
            name, val = d["best_channel"]
            self.text(p, "CANALE MIGLIORE", W / 2, 860, 24, GOLD, k * ease_out((t - 1.0) / 0.6), True, spacing=5)
            self.text(p, f"{name[:28]}  {money(val, d['currency'])}", W / 2, 910, 32, WHITE,
                      k * ease_out((t - 1.1) / 0.6), True)

    def s_outro(self, p, t, dur, k):
        from PySide6.QtCore import QPointF, QRectF
        from PySide6.QtGui import QColor
        d = self.d
        pos = d["profit"] >= 0
        for c in self.confetti:                              # coriandoli con la gravità
            tt = t - c["t0"]
            if tt <= 0:
                continue
            x = c["x"] + c["vx"] * tt
            y = c["y"] + c["vy"] * tt + 0.5 * 900 * tt * tt
            if y > H + 40:
                continue
            p.save()
            p.translate(QPointF(x, y))
            p.rotate(c["rot"] + c["vr"] * tt)
            p.setPen(QColor(0, 0, 0, 0))
            p.setBrush(QColor(*c["c"], int(235 * k)))
            p.drawRect(QRectF(-c["w"] / 2, -c["h"] / 2, c["w"], c["h"]))
            p.restore()
        title = ("Grande giornata!" if d["profit"] > 0 else "Giornata in pari") if pos else "Domani si riparte"
        self.gold_text(p, title.upper(), 560, 54 if len(title) < 17 else 46, k * ease_out(t / 0.7), (t - 0.4) / 1.4)
        self.text(p, money(d["profit"], d["currency"]), W / 2, 660, 58, GREEN if pos else RED,
                  k * ease_out((t - 0.3) / 0.6), True, glow=4)
        if d.get("equity") is not None:
            self.text(p, f"Conto: {money(d['equity'], d['currency'], sign=False)}", W / 2, 750, 30, WHITE,
                      k * ease_out((t - 0.6) / 0.6))
        self.text(p, "TELEGRAM MT5 COPIER", W / 2, 1150, 20, MUTED, k * ease_out((t - 0.9) / 0.6), True, spacing=6)


# ============================================================================ musica
def music(seconds: float, rate: int = 22050, profit_pos: bool = True) -> bytes:
    """Base musicale leggera (accordi morbidi + campanello alla fine del contatore). PCM 16 bit mono."""
    n = int(seconds * rate)
    table = [math.sin(2 * math.pi * i / 4096) for i in range(4096)]
    chords = ([[261.6, 329.6, 392.0, 493.9], [220.0, 261.6, 329.6, 392.0], [174.6, 220.0, 261.6, 329.6],
               [196.0, 246.9, 293.7, 392.0]] if profit_pos else
              [[220.0, 261.6, 329.6, 392.0], [174.6, 220.0, 261.6, 329.6], [196.0, 233.1, 293.7, 349.2],
               [164.8, 196.0, 246.9, 293.7]])
    seg = seconds / 8
    out = array.array("h", bytes(2 * n))
    phases = [0.0] * 8
    for i in range(n):
        t = i / rate
        ci = int(t / seg) % len(chords)
        local = (t % seg) / seg
        env = min(1.0, local * 6) * (1 - 0.35 * local)
        v = 0.0
        for j, f in enumerate(chords[ci]):
            for det, slot in ((1.0, j), (1.003, j + 4)):      # due voci leggermente stonate: suono «pad»
                phases[slot] = (phases[slot] + f * det * 4096 / rate) % 4096
                v += table[int(phases[slot])]
        v *= 0.035 * env
        bell = t - 4.9                                       # campanello alla fine del contatore
        if 0 <= bell < 1.6:
            v += 0.22 * math.exp(-bell * 3.2) * (table[int(bell * 1318.5 * 4096) % 4096] +
                                                  0.5 * table[int(bell * 1975.5 * 4096) % 4096])
        fade = min(1.0, t / 1.0, (seconds - t) / 1.2)
        out[i] = int(max(-1.0, min(1.0, v * fade)) * 30000)
    return out.tobytes()


# ============================================================================ video
def render(data: dict, path, fps: int = FPS, seconds: float = DURATION, audio: bool = True) -> str:
    """Crea il video mp4 (h264 + aac). Ritorna il percorso. Da chiamare fuori dal ciclo del programma."""
    import av
    painter = Painter(data)
    with av.open(str(path), "w", options={"movflags": "faststart"}) as out:
        codec = next((c for c in ("libx264", "h264_videotoolbox", "mpeg4") if c in av.codecs_available), "mpeg4")
        vs = out.add_stream(codec, rate=fps)
        vs.width, vs.height, vs.pix_fmt = W, H, "yuv420p"
        if codec == "libx264":
            vs.options = {"crf": "22", "preset": "veryfast", "tune": "animation"}
        else:
            vs.bit_rate = 4_000_000
        aus = None
        if audio:
            aus = out.add_stream("aac", rate=22050)
            aus.layout = "mono"
        total = int(seconds * fps)
        for i in range(total):
            img = painter.frame(i / fps)
            frame = av.VideoFrame(W, H, "bgra")
            raw = bytes(img.constBits())
            plane = frame.planes[0]
            if plane.line_size == W * 4:
                plane.update(raw)
            else:                                            # righe con spazio in più: copia riga per riga
                buf = bytearray(plane.buffer_size)
                for y in range(H):
                    buf[y * plane.line_size:y * plane.line_size + W * 4] = raw[y * W * 4:(y + 1) * W * 4]
                plane.update(bytes(buf))
            frame.pts = i
            for pkt in vs.encode(frame):
                out.mux(pkt)
        for pkt in vs.encode():
            out.mux(pkt)
        if aus is not None:
            pcm = music(seconds, 22050, data["profit"] >= 0)
            step = 1024
            for k in range(0, len(pcm) // 2, step):
                chunk = pcm[2 * k:2 * (k + step)]
                n = len(chunk) // 2
                af = av.AudioFrame(format="s16", layout="mono", samples=n)
                af.sample_rate = 22050
                af.planes[0].update(chunk + bytes(af.planes[0].buffer_size - len(chunk)))
                af.pts = k
                for pkt in aus.encode(af):
                    out.mux(pkt)
            for pkt in aus.encode():
                out.mux(pkt)
    return str(path)
