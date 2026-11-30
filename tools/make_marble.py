"""Texture di marmo nero (tipo Nero Marquina) con venature d'oro e qualche venatura chiara sottile.
(python3 tools/make_marble.py 7 app/marble.jpg)"""
import sys
import numpy as np
from PIL import Image, ImageFilter

W, H = 2000, 1300
rng = np.random.default_rng(int(sys.argv[1]) if len(sys.argv) > 1 else 7)

def noise(scale):
    h, w = max(2, H // scale), max(2, W // scale)
    a = rng.random((h, w)).astype(np.float32)
    im = Image.fromarray((a * 255).astype(np.uint8)).resize((W, H), Image.BICUBIC)
    return np.asarray(im, dtype=np.float32) / 255

def fbm(scales):
    t = sum(noise(s) * (0.5 ** i) for i, s in enumerate(scales))
    return (t - t.min()) / (t.max() - t.min())

yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
turb = fbm([1100, 550, 280, 140, 70])
fine = fbm([60, 30, 15])

def veins(angle, freq, warp, sharp, ph=0.0):
    u = (xx * np.cos(angle) + yy * np.sin(angle)) / W
    v = np.abs(np.sin((u * freq + turb * warp * freq + fine * 0.012 * freq + ph) * np.pi))
    return (1 - v) ** sharp

def fade(scale):          # le venature compaiono e svaniscono lungo il percorso
    return np.clip(fbm([scale, scale // 2]) * 1.8 - 0.45, 0, 1)

grey = (0.70 * veins(0.6, 1.7, 0.75, 22) * fade(500) + 0.45 * veins(0.45, 3.1, 0.55, 40, 0.3) * fade(350)
        + 0.30 * veins(0.9, 5.0, 0.45, 70, 0.7) * fade(260))
grey = np.clip(grey, 0, 1)
gold = np.clip(1.3 * veins(0.58, 1.2, 0.8, 90, 0.15) * fade(600) + 0.9 * veins(0.4, 2.3, 0.6, 150, 0.55) * fade(420) + 0.6 * veins(0.75, 3.4, 0.5, 220, 0.9) * fade(380), 0, 1)
cloud = fbm([500, 250, 120])
base = np.array([17, 16, 15], np.float32)                  # nero caldo, quasi lucido
img = base[None, None, :] + (cloud[..., None] - 0.5) * np.array([22, 20, 17], np.float32)
light = np.array([118, 112, 104], np.float32)              # venature chiare, molto leggere
img = img * (1 - grey[..., None] * 0.30) + light * grey[..., None] * 0.30
from PIL import Image as _I
halo = np.asarray(_I.fromarray((gold * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(7)), np.float32) / 255
img = img * (1 - halo[..., None] * 0.30) + np.array([150, 112, 40], np.float32) * halo[..., None] * 0.30
sheen = 0.70 + 0.55 * fbm([200, 100])          # oro con riflessi: più chiaro e più scuro lungo la vena
gcol = np.stack([214 * sheen, 168 * sheen, 74 * sheen], -1).clip(0, 255)
img = img * (1 - gold[..., None] * 0.85) + gcol * gold[..., None] * 0.85
out = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.6))
out.save(sys.argv[2] if len(sys.argv) > 2 else "marble.jpg", quality=88, optimize=True)
print("ok")
