"""Synthetic two-column page: (1) a 'missing' line added by two rough clicks, (2) a line running
across both columns split at the gutter. Cut with recognize.outlines_from_baselines; measure how
much of each line's own ink the outline holds and how much of the neighbours' ink it takes."""
import sys, random
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from maatik_engine.recognize import outlines_from_baselines

out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
font = ImageFont.truetype("/usr/share/fonts/truetype/freefont/FreeSerif.ttf", 34)
words = "ונתנו לו כבוד גדול והלך אל המקום אשר שם היו כל החכמים ואמרו לו דברים טובים ונחמים על כל אשר עשה".split()
rng = random.Random(3)
W, H, lead = 1400, 900, 36
img = Image.new("L", (W, H), 238); d = ImageDraw.Draw(img)
ink = []  # (id, mask)
lines = []
asc, desc = font.getmetrics()
def put(text, x_right, y):
    w = int(font.getlength(text, direction="rtl", language="he"))
    m = Image.new("L", (W, H), 0); md = ImageDraw.Draw(m)
    d.text((x_right - w, y), text, font=font, fill=30, direction="rtl", language="he")
    md.text((x_right - w, y), text, font=font, fill=255, direction="rtl", language="he")
    return x_right - w, y + asc, np.array(m) > 0
cols = [(W - 60, 760), (680, 60)]  # (right edge, left edge) of right and left column
n = 0
for c, (xr, xl) in enumerate(cols):
    for i in range(18):
        y = 60 + i * lead + rng.randint(-3, 3)
        if c == 0 and i == 9:  # a line that runs across both columns (to be split)
            t1, t2 = " ".join(rng.sample(words, 5)), " ".join(rng.sample(words, 6))
            x1, b1, m1 = put(t1, xr, y); x2, b2, m2 = put(t2, 640, y)
            lines.append({"id": "across", "baseline": [[x2 - 6, b2], [xr + 6, b1]], "masks": {"right": m1, "left": m2}})
            continue
        if c == 1 and i == 9:
            continue  # taken by the line across
        t = " ".join(rng.sample(words, 5))
        x0, b, m = put(t, xr, y)
        lines.append({"id": f"c{c}l{i}", "baseline": [[x0 - 6, b], [xr + 6, b]], "mask": m})
img.save(out / "page.png")
P = out / "page.png"
others_of = lambda skip: [l["baseline"] for l in lines if l["id"] not in skip]
allink = sum((l["mask"] if "mask" in l else l["masks"]["right"] | l["masks"]["left"]) for l in lines) > 0

def measure(poly, own):
    m = Image.new("L", (W, H), 0); ImageDraw.Draw(m).polygon([tuple(p) for p in poly], fill=255)
    inside = np.array(m) > 0
    own_in = (own & inside).sum() / own.sum()
    other = allink & ~own
    return own_in, (other & inside).sum() / max(own.sum(), 1)

# (1) the "missing" line c0l5: two clicks a little off the baseline and past the ends
miss = next(l for l in lines if l["id"] == "c0l5")
(xa, ya), (xb, yb) = miss["baseline"]
clicks = [[xa - 15, ya + 6], [xb + 10, yb - 4]]
h = lead
box = [[clicks[0][0], clicks[0][1] - 0.8 * h], [clicks[1][0], clicks[1][1] - 0.8 * h], [clicks[1][0], clicks[1][1] + 0.2 * h], [clicks[0][0], clicks[0][1] + 0.2 * h]]
poly = outlines_from_baselines(P, [clicks], others_of({"c0l5"}))[0]
print("added line, drawn box : own ink %.3f, others' ink %.3f (of own)" % measure(box, miss["mask"]))
print("added line, cut       : own ink %.3f, others' ink %.3f (of own)" % (measure(poly, miss["mask"]) if poly else (0, 0)))

# (2) the line across both columns, split at the gutter x=720
acr = next(l for l in lines if l["id"] == "across")
(xa, ya), (xb, yb) = acr["baseline"]
X = 720
yx = ya + (yb - ya) * (X - xa) / (xb - xa)
left_bl, right_bl = [[xa, ya], [X, yx]], [[X, yx], [xb, yb]]
polys = outlines_from_baselines(P, [right_bl, left_bl], others_of({"across"}))
for name, pl, m in (("right", polys[0], acr["masks"]["right"]), ("left", polys[1], acr["masks"]["left"])):
    print(f"split {name:5} piece      : own ink %.3f, others' ink %.3f (of own)" % (measure(pl, m) if pl else (0, 0)))
vis = img.convert("RGB"); dv = ImageDraw.Draw(vis)
for pl, col in ((box, (200, 120, 0)), (poly, (0, 140, 0)), (polys[0], (0, 0, 220)), (polys[1], (200, 0, 160))):
    if pl: dv.line([tuple(p) for p in pl] + [tuple(pl[0])], fill=col, width=3)
vis.save(out / "cut.png")
