"""wrap.wrap_to_ink: a hand-drawn frame wrapped to the writing inside it (synthetic page)."""
import random

import numpy as np
import pytest
from PIL import Image, ImageDraw

pytest.importorskip("scipy")
pytest.importorskip("shapely")

from maatik_engine.wrap import wrap_to_ink  # noqa: E402

W, H, LEAD, XH = 1200, 600, 44, 22  # line spacing, letter height


def page():
    rng = random.Random(5)
    img = Image.new("L", (W, H), 236)
    d = ImageDraw.Draw(img)
    masks = {}
    for i in range(10):
        base = 40 + i * LEAD + XH
        m = Image.new("L", (W, H), 0)
        md = ImageDraw.Draw(m)
        x = 1100
        while x > 150:
            w = rng.randint(10, 20)
            top = base - XH - (rng.randint(6, 12) if rng.random() < 0.15 else 0)  # ל goes up
            bot = base + (rng.randint(8, 14) if rng.random() < 0.1 else 0)  # ק ן go down
            for dd in (d, md):
                dd.rectangle([x - w, top, x, top + 3], fill=20 if dd is d else 255)
                dd.rectangle([x - 3, top, x, bot], fill=20 if dd is d else 255)
                dd.rectangle([x - w, base - 3, x, base], fill=20 if dd is d else 255)
            x -= w + rng.randint(3, 6) + (rng.randint(10, 18) if rng.random() < 0.2 else 0)
        masks[i] = np.asarray(m) > 0
    return img, masks


def share(poly, mask):
    m = Image.new("L", (W, H), 0)
    ImageDraw.Draw(m).polygon([tuple(p) for p in poly], fill=255)
    return (mask & (np.asarray(m) > 0)).sum() / max(mask.sum(), 1)


def test_loose_frame_wraps_to_own_line():
    img, masks = page()
    i = 5
    base = 40 + i * LEAD + XH
    # Drawn loosely: from halfway up the line above to halfway down the line below, wider than the line.
    frame = [[1150, base - XH - LEAD // 2], [100, base - XH - LEAD // 2], [100, base + LEAD // 2], [1150, base + LEAD // 2]]
    r = wrap_to_ink(img, frame)
    assert r is not None
    own = share(r["boundary"], masks[i])
    others = sum(share(r["boundary"], masks[j]) * masks[j].sum() for j in masks if j != i) / masks[i].sum()
    assert own >= 0.99
    # Letters of this line touch letters of the lines around in this page; the ink envelope
    # alone keeps a little of them (wrap_frame then cuts them off, below).
    assert others <= 0.06
    from shapely.geometry import Polygon
    assert Polygon(r["boundary"]).area < 0.8 * Polygon(frame).area
    (xr, yr), (xl, yl) = r["baseline"]
    assert xr > xl and abs(yr - base) <= 4 and abs(yl - base) <= 4


def test_empty_frame_is_not_wrapped():
    img, _ = page()
    assert wrap_to_ink(img, [[1190, 560], [1160, 560], [1160, 590], [1190, 590]]) is None


def test_wrap_frame_leaves_touching_letters_to_their_line(tmp_path):
    pytest.importorskip("kraken")
    from shapely.geometry import Polygon

    from maatik_engine.wrap import wrap_frame

    img, masks = page()
    path = tmp_path / "page.png"
    img.save(path)
    i = 5
    base = 40 + i * LEAD + XH
    frame = [[1150, base - XH - LEAD // 2], [100, base - XH - LEAD // 2], [100, base + LEAD // 2], [1150, base + LEAD // 2]]
    others = []
    for j, m in masks.items():
        if j != i:
            xs = np.nonzero(m)[1]
            others.append([[int(xs.min()), 40 + j * LEAD + XH], [int(xs.max()), 40 + j * LEAD + XH]])
    r = wrap_frame(path, frame, others)
    own = share(r["boundary"], masks[i])
    other = sum(share(r["boundary"], masks[j]) * masks[j].sum() for j in masks if j != i) / masks[i].sum()
    assert own >= 0.95 and other <= 0.01
    assert Polygon(r["boundary"]).area < 0.6 * Polygon(frame).area
