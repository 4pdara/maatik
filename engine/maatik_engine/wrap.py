"""A frame the person drew around a line by hand, wrapped to the writing inside it.

The person shapes the frame loosely (a box, four corners, or an outline drawn with the pen), and
the line should then hug its own writing, as a line the line finder cut does. Here the ink in the
frame is found (Otsu threshold), pieces of writing that belong mostly to other lines (a tail of a
letter from the line above that the frame grazed) are left out, and the outline follows the top
and bottom of the remaining ink, column by column, with a small margin. A letter of this line that
sticks out of the frame a little is kept whole. The baseline is fitted to the bottoms of the ink.

Nothing is wrapped (None) when the frame holds no writing of its own; the caller then keeps the
frame as drawn."""

from __future__ import annotations

KEEP_INSIDE = 0.5      # a piece of ink is this line's if at least this share of it is in the frame
MIN_PIECE = 6          # pixels: smaller specks are noise
MARGIN = 0.12          # of the ink's height, around the ink
MIN_SHARE = 0.05       # the wrap must keep at least this share of the frame's area
ALLOW_OUT = 0.15       # of the frame's height: how far past the frame this line's ink is taken


def _otsu(values) -> float:
    import numpy as np

    hist = np.bincount(values.ravel(), minlength=256).astype(float)
    total = hist.sum()
    if total == 0:
        return 128.0
    levels = np.arange(256)
    w0 = np.cumsum(hist)
    m0 = np.cumsum(hist * levels)
    w1 = total - w0
    mean_all = m0[-1] / total
    with np.errstate(divide="ignore", invalid="ignore"):
        between = (mean_all * w0 - m0) ** 2 / (w0 * w1)
    between[~np.isfinite(between)] = 0
    return float(np.argmax(between))


def wrap_to_ink(gray, frame: list) -> dict | None:
    """gray: the page as a PIL "L" image. frame: [[x, y], ...] in page pixels (3+ points).
    Returns {"boundary": [[x, y], ...], "baseline": [[x, y], [x, y]]} in page pixels, the
    baseline from right to left, or None."""
    import numpy as np
    from PIL import Image, ImageDraw
    from scipy import ndimage
    from shapely.geometry import Polygon

    W, H = gray.size
    fpoly = Polygon([tuple(p) for p in frame]).buffer(0)
    if fpoly.is_empty or fpoly.area < 64:
        return None
    x0, y0, x1, y1 = fpoly.bounds
    fh = max(y1 - y0, 1)
    # Look around the frame too, to see how much of each piece of ink lies outside it.
    pad = int(round(0.6 * fh))
    cx0, cy0 = max(0, int(x0) - pad), max(0, int(y0) - pad)
    cx1, cy1 = min(W, int(x1) + pad + 1), min(H, int(y1) + pad + 1)
    if cx1 - cx0 < 4 or cy1 - cy0 < 4:
        return None
    crop = np.asarray(gray.crop((cx0, cy0, cx1, cy1)), dtype=np.uint8)
    inner = np.asarray(gray.crop((max(0, int(x0)), max(0, int(y0)), min(W, int(x1) + 1), min(H, int(y1) + 1))), dtype=np.uint8)
    ink = crop <= _otsu(inner)
    mask_img = Image.new("L", (cx1 - cx0, cy1 - cy0), 0)
    geoms = getattr(fpoly, "geoms", [fpoly])
    for g in geoms:
        ImageDraw.Draw(mask_img).polygon([(x - cx0, y - cy0) for x, y in g.exterior.coords], fill=255)
    in_frame = np.asarray(mask_img) > 0
    labels, n = ndimage.label(ink, structure=np.ones((3, 3), dtype=int))
    if n == 0:
        return None
    total = np.bincount(labels.ravel(), minlength=n + 1)
    inside = np.bincount(labels[in_frame].ravel(), minlength=n + 1)
    keep = (inside >= MIN_PIECE) & (inside >= KEEP_INSIDE * total)
    keep[0] = False
    # A piece reaching the edge of what was looked at is a long stroke of another line.
    edge = np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))
    keep[edge[edge > 0]] &= inside[edge[edge > 0]] >= 0.9 * total[edge[edge > 0]]
    # A kept piece is taken only a little past the frame: a letter of this line that sticks out
    # a bit stays whole, but a piece joined to a letter of the next line (touching lines) does
    # not pull the outline into that line.
    near_img = Image.new("L", mask_img.size, 0)
    for g in getattr(fpoly.buffer(ALLOW_OUT * fh), "geoms", [fpoly.buffer(ALLOW_OUT * fh)]):
        ImageDraw.Draw(near_img).polygon([(x - cx0, y - cy0) for x, y in g.exterior.coords], fill=255)
    own = keep[labels] & (np.asarray(near_img) > 0)
    if own.sum() < MIN_PIECE:
        return None
    ys, xs = np.nonzero(own)
    ink_h = max(np.percentile(ys, 95) - np.percentile(ys, 5), 4)
    margin = max(3, int(round(MARGIN * ink_h)))
    step = max(4, int(round(ink_h / 3)))
    lo_x, hi_x = int(xs.min()), int(xs.max())
    tops, bottoms, bases = [], [], []
    for bx in range(lo_x, hi_x + 1, step):
        cols = own[:, bx:min(bx + step, hi_x + 1)]
        rows = np.nonzero(cols.any(axis=1))[0]
        if not len(rows):
            continue
        xa, xb = bx, min(bx + step, hi_x + 1) - 1
        tops.append((xa, xb, int(rows.min())))
        bottoms.append((xa, xb, int(rows.max())))
        # The lowest ink of each column, and its median over the step: the line the letters sit
        # on (a descender, ק ן ך ף ץ, is a few columns and does not move the median).
        col_bottom = [np.nonzero(own[:, x])[0].max() for x in range(xa, xb + 1) if own[:, x].any()]
        bases.append(((xa + xb) / 2, float(np.median(col_bottom))))
    if not tops:
        return None
    # One point per step at its middle (the ends at the ink's ends), along the top from right to
    # left and back along the bottom: a path that never turns back on itself. The margin is
    # added around it afterwards.
    mid = lambda xa, xb: (xa + xb) / 2
    top = [(mid(xa, xb), t) for xa, xb, t in tops]
    bot = [(mid(xa, xb), b) for xa, xb, b in bottoms]
    if len(top) == 1:
        top, bot = top * 2, bot * 2
    top[0], top[-1] = (lo_x, top[0][1]), (hi_x, top[-1][1])
    bot[0], bot[-1] = (lo_x, bot[0][1]), (hi_x, bot[-1][1])
    pts = list(reversed(top)) + bot
    outline = Polygon([(x + cx0, y + cy0) for x, y in pts]).buffer(0).buffer(margin, join_style="round")
    if outline.geom_type != "Polygon":
        outline = max(getattr(outline, "geoms", []), key=lambda g: g.area, default=None)
    if outline is None or outline.is_empty or outline.area < MIN_SHARE * fpoly.area:
        return None
    outline = outline.simplify(max(1.0, margin / 3), preserve_topology=True)
    boundary = [[int(round(min(max(x, 0), W))), int(round(min(max(y, 0), H)))] for x, y in list(outline.exterior.coords)[:-1]]
    # Baseline: a straight line through the bottoms of the letters, from the ink's right end to
    # its left end (Hebrew writing direction).
    bx_ = np.array([b[0] for b in bases])
    by_ = np.array([b[1] for b in bases])
    if len(bases) >= 2 and np.ptp(bx_) > 0:
        a, c = np.polyfit(bx_, by_, 1)
    else:
        a, c = 0.0, float(by_.mean())
    y_at = lambda x: a * x + c
    baseline = [[hi_x + cx0, int(round(y_at(hi_x) + cy0))], [lo_x + cx0, int(round(y_at(lo_x) + cy0))]]
    baseline = [[min(max(x, 0), W), min(max(y, 0), H)] for x, y in baseline]
    return {"boundary": boundary, "baseline": baseline}


def wrap_frame(image, frame: list, others: list[list]) -> dict | None:
    """The whole wrap of a frame drawn by hand (see the module's note), on the scan at path
    image. The ink envelope (wrap_to_ink) is then cut as the line finder cuts every line, around
    the fitted baseline with the other lines' baselines as limits (recognize.outline_from_baseline):
    where two lines touch, a joined letter of the next line is left to that line. The result is
    what both keep; if the line finder's cut keeps less than half of the envelope, the envelope
    alone is used. None when the frame holds no writing of its own."""
    from PIL import Image
    from shapely.geometry import Polygon

    from .recognize import outline_from_baseline

    with Image.open(image) as im:
        gray = im.convert("L")
        r = wrap_to_ink(gray, frame)
    if r is None:
        return None
    env = Polygon(r["boundary"]).buffer(0)
    try:
        cut = outline_from_baseline(image, r["baseline"][::-1], others)
    except Exception:  # noqa: BLE001 - the envelope alone is still a good wrap
        cut = None
    if cut and len(cut) >= 3:
        both = Polygon(cut).buffer(0).intersection(env)
        if both.geom_type != "Polygon":
            both = max(getattr(both, "geoms", []), key=lambda g: g.area, default=None)
        if both is not None and not both.is_empty and both.area >= 0.5 * env.area:
            r["boundary"] = [[int(round(x)), int(round(y))] for x, y in list(both.exterior.coords)[:-1]]
    return r


COMPLETE_INSIDE = 0.5   # a piece of ink is this line's when at least this share of it is inside
COMPLETE_OUT = 0.45     # of the line's height: how far past the cut a letter may reach


def complete_letters(image, outline: list, others: list[list], strict: bool = False) -> list | None:
    """An outline cut around a baseline (recognize.outline_from_baseline) grown to keep this
    line's letters whole: every piece of ink mostly inside the outline, and more inside it than
    inside any other line's outline, is added with a small margin, up to COMPLETE_OUT of the
    line's height past the cut. The cut follows the baseline, and where large letters stand
    beside small writing the baseline crosses them in the middle, so their lower part was left
    out (26f9 p. 1 line 10, the owner, 15.12.2026). `others`: the other lines' outlines.
    Returns the new outline, or None when nothing is to be added."""
    import numpy as np
    from PIL import Image, ImageDraw
    from scipy import ndimage
    from shapely.geometry import Polygon

    poly = Polygon([tuple(p) for p in outline]).buffer(0)
    if poly.is_empty or poly.area < 64:
        return None
    with Image.open(image) as im:
        gray = im.convert("L")
        W, H = gray.size
        x0, y0, x1, y1 = poly.bounds
        lh = max(y1 - y0, 4)
        pad = int(round(COMPLETE_OUT * lh)) + 2
        cx0, cy0 = max(0, int(x0) - pad), max(0, int(y0) - pad)
        cx1, cy1 = min(W, int(x1) + pad + 1), min(H, int(y1) + pad + 1)
        crop = np.asarray(gray.crop((cx0, cy0, cx1, cy1)), dtype=np.uint8)
        inner = np.asarray(gray.crop((max(0, int(x0)), max(0, int(y0)), min(W, int(x1) + 1), min(H, int(y1) + 1))), dtype=np.uint8)
    ink = crop <= _otsu(inner)

    def mask(polys):
        img = Image.new("L", (cx1 - cx0, cy1 - cy0), 0)
        d = ImageDraw.Draw(img)
        for pts in polys:
            if len(pts) >= 3:
                d.polygon([(x - cx0, y - cy0) for x, y in pts], fill=255)
        return np.asarray(img) > 0

    mine = mask([[tuple(p) for p in g.exterior.coords] for g in getattr(poly, "geoms", [poly])])
    theirs = mask([o for o in others if len(o) >= 3])
    labels, n = ndimage.label(ink, structure=np.ones((3, 3), dtype=int))
    if n == 0:
        return None
    total = np.bincount(labels.ravel(), minlength=n + 1)
    inside = np.bincount(labels[mine].ravel(), minlength=n + 1)
    other = np.bincount(labels[theirs & ~mine].ravel(), minlength=n + 1)
    keep = (inside >= MIN_PIECE) & (inside >= COMPLETE_INSIDE * total) & (inside > other)
    keep[0] = False
    if strict:
        # Only letters really cut: a quarter of the piece or more outside, reaching a fifth of the
        # line's height past the cut (not the small tails nearly every line has; 15.12.2026: growing
        # for those made the reading worse).
        outside = total - inside
        tall = np.zeros(n + 1, dtype=bool)
        for k, sl in enumerate(ndimage.find_objects(labels), start=1):
            if sl is None or not keep[k] or outside[k] < 0.25 * total[k]:
                continue
            part = (labels[sl] == k) & ~mine[sl]
            rows = np.nonzero(part.any(axis=1))[0]
            tall[k] = rows.size > 0 and (rows.max() - rows.min() + 1) >= 0.2 * lh
        keep &= tall
    out_part = keep[labels] & ~mine
    if out_part.sum() < MIN_PIECE:
        return None
    # Only what reaches a little past the cut: not a long stroke into the next line.
    near = mask([[tuple(p) for p in poly.buffer(COMPLETE_OUT * lh).exterior.coords]]) if poly.geom_type == "Polygon" else np.ones_like(mine)
    add = out_part & near
    if add.sum() < MIN_PIECE:
        return None
    margin = max(2, int(round(MARGIN * lh / 2)))
    grown = ndimage.binary_dilation(add, iterations=margin)
    lab2, m = ndimage.label(grown)
    parts = []
    for k, sl in enumerate(ndimage.find_objects(lab2), start=1):
        if sl is None:
            continue
        ys, xs = sl
        parts.append(Polygon([(xs.start + cx0, ys.start + cy0), (xs.stop + cx0, ys.start + cy0),
                              (xs.stop + cx0, ys.stop + cy0), (xs.start + cx0, ys.stop + cy0)]))
    merged = poly
    for p in parts:
        merged = merged.union(p)
    merged = merged.buffer(0)
    if merged.geom_type != "Polygon":
        merged = max(getattr(merged, "geoms", []), key=lambda g: g.area, default=None)
    if merged is None or merged.is_empty or merged.area <= poly.area * 1.001:
        return None
    merged = merged.simplify(1.5, preserve_topology=True)
    return [[int(round(min(max(x, 0), W))), int(round(min(max(y, 0), H)))] for x, y in list(merged.exterior.coords)[:-1]]
