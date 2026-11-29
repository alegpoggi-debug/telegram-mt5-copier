"""Genera l'icona dell'app (app/icon.png e AppIcon.icns): linea che sale con freccia su fondo sfumato."""
import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

S = 1024
K = 2                       # disegno al doppio e poi riduco: bordi morbidi
out_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(".")


def _lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(len(a)))


def make():
    W = S * K
    # sfondo: quadrato arrotondato con sfumatura diagonale (petrolio scuro → verde smeraldo)
    grad = Image.new("RGBA", (W, W))
    px = grad.load()
    c1, c2 = (14, 30, 48, 255), (18, 128, 96, 255)
    for y in range(0, W, 2):
        for x in range(0, W, 2):
            t = min(1.0, max(0.0, (x * 0.45 + y * 0.75) / (W * 1.2)))
            c = _lerp(c1, c2, t)
            px[x, y] = px[x + 1, y] = px[x, y + 1] = px[x + 1, y + 1] = c
    mask = Image.new("L", (W, W), 0)
    m = 52 * K
    ImageDraw.Draw(mask).rounded_rectangle([m, m, W - m, W - m], radius=220 * K, fill=255)
    img = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    img.paste(grad, (0, 0), mask)

    # griglia leggera (disegnata a parte e sovrapposta, così resta trasparente)
    grid = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grid)
    for gy in (380, 540, 700):
        gd.line([(170 * K, gy * K), (854 * K, gy * K)], fill=(255, 255, 255, 30), width=4 * K)
    img.alpha_composite(grid)

    # linea che sale (il segnale che diventa guadagno), con alone
    pts = [(200, 720), (390, 560), (520, 630), (760, 360)]
    pts = [(x * K, y * K) for x, y in pts]
    glow = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    ImageDraw.Draw(glow).line(pts, fill=(120, 255, 190, 150), width=90 * K, joint="curve")
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(28 * K)))
    d = ImageDraw.Draw(img)
    d.line(pts, fill=(255, 255, 255, 255), width=58 * K, joint="curve")
    for x, y in pts[:-1]:
        r = 29 * K
        d.ellipse([x - r, y - r, x + r, y + r], fill=(255, 255, 255, 255))

    # punta di freccia nella direzione dell'ultimo tratto
    (x1, y1), (x2, y2) = pts[-2], pts[-1]
    ang = math.atan2(y2 - y1, x2 - x1)
    L, Wd = 150 * K, 120 * K
    tip = (x2 + math.cos(ang) * 60 * K, y2 + math.sin(ang) * 60 * K)
    left = (tip[0] - L * math.cos(ang) + Wd * math.sin(ang), tip[1] - L * math.sin(ang) - Wd * math.cos(ang))
    right = (tip[0] - L * math.cos(ang) - Wd * math.sin(ang), tip[1] - L * math.sin(ang) + Wd * math.cos(ang))
    d.polygon([tip, left, right], fill=(255, 255, 255, 255))
    return img.resize((S, S), Image.LANCZOS)


icon = make()
out_dir.mkdir(parents=True, exist_ok=True)
icon.save(out_dir / "icon.png")
icon.save(out_dir / "AppIcon.icns", sizes=[(16, 16), (32, 32), (64, 64), (128, 128), (256, 256), (512, 512), (1024, 1024)])
print("ok")
