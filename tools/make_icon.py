"""Genera l'icona dell'app (app/icon.png e AppIcon.icns): candele giapponesi d'oro su marmo nero con venature
d'oro (lo stesso marmo dell'app), con cornice sottile d'oro. Stile essenziale e lucido."""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

S = 1024
K = 3                       # disegno al triplo e poi riduco: bordi morbidi
W = S * K
out_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(".")

# oro lucido (fermate della sfumatura metallica, in diagonale)
ONYX = [(150, 108, 38), (214, 174, 92), (246, 222, 160), (196, 150, 66), (128, 90, 30)]
MARBLE = Path(__file__).resolve().parent.parent / "app" / "marble.jpg"
# candele: (x, corpo alto, corpo basso, stoppino alto, stoppino basso); la seconda è vuota
CANDLES = [(290, 590, 720, 540, 780), (437, 480, 640, 420, 690), (584, 540, 620, 490, 670), (731, 290, 520, 230, 580)]
HOLLOW = (1,)
BODY_W, LINE_W = 100, 16


def metal(stops):
    small = 256
    g = Image.new("RGB", (small, small))
    px = g.load()
    n = len(stops) - 1
    for y in range(small):
        for x in range(small):
            t = (x + y) / (2 * (small - 1))
            i = min(n - 1, int(t * n))
            f = t * n - i
            a, b = stops[i], stops[i + 1]
            px[x, y] = tuple(int(a[k] + (b[k] - a[k]) * f) for k in range(3))
    return g.resize((W, W), Image.BICUBIC).convert("RGBA")


def mask_of(draw):
    m = Image.new("L", (W, W), 0)
    draw(ImageDraw.Draw(m))
    return m


def make():
    # fondo: quadrato arrotondato di marmo nero con venature d'oro (un pezzo del marmo dell'app)
    shape = mask_of(lambda d: d.rounded_rectangle([52 * K, 52 * K, W - 52 * K, W - 52 * K], radius=220 * K, fill=255))
    src = Image.open(MARBLE).convert("RGB")
    side = min(src.size) * 3 // 4
    x0, y0 = int(src.size[0] * 0.04), int(src.size[1] * 0.06)
    g = src.crop((x0, y0, x0 + side, y0 + side)).resize((W, W), Image.LANCZOS).convert("RGBA")
    dark = Image.new("RGBA", (W, W), (0, 0, 0, 0))     # centro un po' più scuro: le candele risaltano
    ImageDraw.Draw(dark).ellipse([180 * K, 160 * K, W - 180 * K, W - 160 * K], fill=(0, 0, 0, 110))
    g.alpha_composite(dark.filter(ImageFilter.GaussianBlur(120 * K)))
    img = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    img.paste(g, (0, 0), shape)
    onyx = metal(ONYX)

    # cornice sottile
    img.paste(onyx, (0, 0), mask_of(lambda d: d.rounded_rectangle(
        [92 * K, 92 * K, W - 92 * K, W - 92 * K], radius=178 * K, outline=255, width=4 * K)))

    # candele con ombra morbida
    def candles(d):
        for i, (x, bt, bb, wt, wb) in enumerate(CANDLES):
            d.line([(x * K, wt * K), (x * K, wb * K)], fill=255, width=LINE_W * K)
            box = [(x - BODY_W / 2) * K, bt * K, (x + BODY_W / 2) * K, bb * K]
            if i in HOLLOW:
                d.rounded_rectangle(box, radius=8 * K, fill=0, outline=255, width=LINE_W * K)
            else:
                d.rounded_rectangle(box, radius=8 * K, fill=255)
    m = mask_of(candles)
    shadow = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    shadow.putalpha(m.filter(ImageFilter.GaussianBlur(18 * K)).point(lambda v: int(v * 0.85)))
    img.alpha_composite(shadow, (0, 14 * K))
    img.paste(onyx, (0, 0), m)

    # riflesso lucido in alto
    gloss = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    ImageDraw.Draw(gloss).ellipse([-300 * K, -700 * K, 1324 * K, 430 * K], fill=(255, 255, 255, 26))
    gloss = gloss.filter(ImageFilter.GaussianBlur(30 * K))
    img.alpha_composite(Image.composite(gloss, Image.new("RGBA", (W, W), (0, 0, 0, 0)), shape))
    return img.resize((S, S), Image.LANCZOS)


icon = make()
out_dir.mkdir(parents=True, exist_ok=True)
icon.save(out_dir / "icon.png")
icon.save(out_dir / "AppIcon.icns", sizes=[(16, 16), (32, 32), (64, 64), (128, 128), (256, 256), (512, 512), (1024, 1024)])
print("ok")
