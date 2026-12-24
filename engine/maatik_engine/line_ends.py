"""Lines whose frame stops inside a letter or a word, and a proposed end for each (24.12.2026).

A PROPOSAL only: nothing here changes a page, and nothing runs by itself after a page is read.
The automatic stretch of 09.12 (any ink past the end counted) and the whole-letter outlines of
15.12 were measured worse and removed (STATUS.md, 15.12.2026). What is different here:

- a proposal starts only from a letter the frame cuts, or a letter closer to it than the space
  between two words of that same line; writing after a real space is never taken;
- it stops at the first gap as wide as a space between words, at another line, at the fold or the
  gap between columns (missing.walk_limits), and after MAX_REACH line heights;
- only the end of the baseline moves; the outline is cut again around it by Kraken's polygonizer
  (recognize.outlines_from_baselines), as when a person drags the end in "line bounds";
- a person says yes or no to each one.

propose(page, gray) -> [{"id", "side" ("left"/"right"), "baseline" (new, whole), "from", "to" (x),
"cut" (share of the end letter outside), "gain" (letter heights), "letters", ...}].
"""

from __future__ import annotations

MAX_REACH = 3.0      # never further than this many letter heights ...
MIN_GAIN = 0.12      # ... and not worth a proposal under this many
NEAR = 0.12          # a letter the frame does not touch is taken only when this close (letter heights)
FLAT = 0.3           # a stroke lower than this, going on along the row, is a filler, not a letter


def _y_at(pts, x):
    """The baseline's height at x; past its ends, on along the slope of its last stretch."""
    if x < pts[0][0] or x > pts[-1][0]:
        a, b = (pts[0], pts[-1])
        end = a if x < a[0] else b
        # The slope over the outer quarter of the line, not of its last short piece.
        reach = max(1.0, 0.25 * (b[0] - a[0]))
        inner = end[0] + reach if x < a[0] else end[0] - reach
        if not a[0] <= inner <= b[0]:
            return end[1]
        slope = (_y_at(pts, inner) - end[1]) / (inner - end[0])
        return end[1] + max(-0.25, min(0.25, slope)) * (x - end[0])
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        if ax <= x <= bx:
            return ay + (x - ax) / max(bx - ax, 1e-6) * (by - ay)
    return pts[-1][1]


def _span_at_end(poly, x, W, H):
    """Rows of the outline just inside its end."""
    ys = []
    for (ax, ay), (bx, by) in zip(poly, poly[1:] + poly[:1]):
        if min(ax, bx) <= x <= max(ax, bx) and ax != bx:
            ys.append(ay + (x - ax) / (bx - ax) * (by - ay))
    return (min(ys), max(ys)) if len(ys) >= 2 else None


def propose(page: dict, gray) -> list[dict]:
    import numpy as np
    from PIL import Image, ImageDraw
    from scipy import ndimage

    from .missing import walk_limits
    from .sideways import ink_mask

    H, W = gray.shape
    lines = [l for l in page.get("lines", []) if len(l.get("baseline") or []) >= 2 and len(l.get("boundary") or []) >= 3]
    todo = [l for l in lines if l.get("region") in ("main", "margin", None)]
    if not todo:
        return []
    ink = ink_mask(gray)
    edge = max(3, int(0.008 * min(H, W)))
    ink[:edge] = ink[-edge:] = False
    ink[:, :edge] = ink[:, -edge:] = False
    lab, n = ndimage.label(ink, structure=np.ones((3, 3), dtype=int))
    boxes = ndimage.find_objects(lab)
    sizes = np.bincount(lab.ravel(), minlength=n + 1)
    # Whose each pixel is: the outline it lies in (the outline whose baseline is nearest wins).
    owner = np.zeros((H, W), dtype=np.int32)
    near = np.full((H, W), np.inf, dtype=np.float32)
    info = []
    for k, l in enumerate(lines, start=1):
        pts = sorted(([float(x), float(y)] for x, y in l["baseline"]), key=lambda p: p[0])
        poly = [(float(x), float(y)) for x, y in l["boundary"]]
        x0, x1 = max(0, int(min(p[0] for p in poly))), min(W, int(max(p[0] for p in poly)) + 1)
        y0, y1 = max(0, int(min(p[1] for p in poly))), min(H, int(max(p[1] for p in poly)) + 1)
        info.append((pts, poly, x0, x1))
        if x1 - x0 < 2 or y1 - y0 < 2:
            continue
        mk = Image.new("L", (x1 - x0, y1 - y0), 0)
        ImageDraw.Draw(mk).polygon([(x - x0, y - y0) for x, y in poly], fill=1)
        m = np.asarray(mk) > 0
        by = np.array([_y_at(pts, x) for x in range(x0, x1)])
        # Letters stand on the baseline: the middle of them is a little above it.
        d = np.abs(np.arange(y0, y1)[:, None] - (by - 0.25 * (y1 - y0) * 0.5)[None, :]).astype(np.float32)
        sub_o, sub_n = owner[y0:y1, x0:x1], near[y0:y1, x0:x1]
        take = m & (d < sub_n)
        sub_o[take] = k
        sub_n[take] = d[take]
    limits = walk_limits(lines, W)
    out = []
    for k, l in enumerate(lines, start=1):
        if l not in todo:
            continue
        pts, poly, x0, x1 = info[k - 1]
        if x1 - x0 < 8 or abs(pts[-1][1] - pts[0][1]) > 0.5 * abs(pts[-1][0] - pts[0][0]):
            continue
        # The height of this line's letters: where most of its own ink lies around the baseline.
        ys, xs = np.nonzero((owner == k) & ink) if x1 - x0 > 0.98 * W else (None, None)
        if ys is None:
            ys, xs = np.nonzero((owner[:, x0:x1] == k) & ink[:, x0:x1])
            xs = xs + x0
        if ys.size < 60:
            continue
        base = np.array([_y_at(pts, x) for x in range(0, W)])
        rel = ys - base[xs]
        top, bot = np.percentile(rel, 6), np.percentile(rel, 94)
        xh = float(bot - top)
        if xh < 5:
            continue
        dark = float(np.percentile(gray[ys, xs], 80))
        # The spaces of this line: runs of columns with no ink of its own; a space between words is
        # wider than the space between letters (the two groups of runs, split by Otsu's rule).
        cols = np.zeros(x1 - x0, dtype=bool)
        cols[xs - x0] = True
        inked = np.nonzero(cols)[0]
        gaps = np.diff(inked) - 1
        gaps = np.sort(gaps[gaps > 0]).astype(float)
        space = 0.35 * xh
        if gaps.size >= 6:
            best = None
            for c in range(1, gaps.size):
                a, b = gaps[:c], gaps[c:]
                v = c * (gaps.size - c) * (b.mean() - a.mean()) ** 2
                if best is None or v > best[0]:
                    best = (v, (a.max() + b.min()) / 2)
            space = min(max(best[1], 0.18 * xh), 0.45 * xh)
        lo, hi = limits.get(l["id"], (0, W))
        # The writing a step to each side of this line, straightened along its baseline.
        for side in ("left", "right"):
            sgn = -1 if side == "left" else 1
            end = x0 if sgn < 0 else x1 - 1
            far = end + sgn * int((MAX_REACH + 1) * xh)
            inner = end - sgn * int(2.5 * xh)
            a, b = max(0, min(inner, far)), min(W, max(inner, far) + 1)
            ya, yb = int(max(0, base[a:b].min() + top - 0.8 * xh)), int(min(H, base[a:b].max() + bot + 0.8 * xh))
            if b - a < 4 or yb - ya < 4:
                continue
            sub = lab[ya:yb, a:b]
            ids = np.unique(sub)
            cand = []   # (nearest x, furthest x, share outside, crosses)
            for c in ids[ids > 0]:
                sl = boxes[c - 1]
                cy0, cy1, cx0, cx1 = sl[0].start, sl[0].stop, sl[1].start, sl[1].stop
                if sizes[c] < 0.012 * xh * xh:
                    continue
                pix = lab[sl] == c
                yy, xx = np.nonzero(pix)
                yy, xx = yy + cy0, xx + cx0
                own = owner[yy, xx]
                past = (xx - end) * sgn > 0
                if not past.any():
                    continue
                r = yy - base[xx]
                band = (r >= top - 0.15 * xh) & (r <= bot + 0.15 * xh)
                # Writing of the next line over or under, a border, a rule, a stain: not this line's.
                if band[past].mean() < 0.6 or (cy1 - cy0) > 3 * xh or (cx1 - cx0) > 8 * xh:
                    continue
                if ((own != 0) & (own != k))[past].mean() > 0.3:
                    continue
                if np.percentile(gray[yy, xx], 40) > dark + 8:
                    continue  # paler than the line's own ink: show-through
                mine = ~past
                cand.append((float((xx[past] * sgn).min()), float(np.percentile(xx[past] * sgn, 99.5)),
                             float(past.mean()), bool((mine & (own == k)).sum() >= 0.1 * mine.size), float(past.sum()),
                             float(r[past].min()), float(r[past].max())))
            if not cand:
                continue
            # The last ink of the line inside its frame.
            last = float((xs * sgn).max())
            cand.sort()
            reach, cut, letters, mass, max_gap, rmin, rmax = last, 0.0, 0, 0.0, 0.0, 1e9, -1e9
            started = False
            for n0, n1, share, crosses, size, r0, r1 in cand:
                gap = 0.0 if crosses else n0 - reach
                if gap > min(space, NEAR * xh):
                    break
                if n1 <= end * sgn:
                    continue
                if (n1 - end * sgn) > MAX_REACH * xh:
                    break
                started = True
                max_gap = max(max_gap, gap)
                letters += 1
                mass += size
                if crosses:
                    cut = max(cut, share)
                reach = max(reach, n1)
                rmin, rmax = min(rmin, r0), max(rmax, r1)
            gain = (reach - end * sgn) / xh
            if not started or gain < MIN_GAIN or mass < 0.03 * xh * xh:
                continue
            new = reach * sgn + sgn * 0.08 * xh
            if not (max(lo, 1) <= new <= min(hi, W - 2)):
                continue
            # Not into another line on the same row.
            y = _y_at(pts, new)
            strip = owner[max(0, int(y - 0.6 * xh)):max(1, int(y + 0.1 * xh)), int(min(end + sgn * 2, new)):int(max(end + sgn * 2, new)) + 1]
            if strip.size and ((strip != 0) & (strip != k)).mean() > 0.35:
                continue
            nb = [list(p) for p in pts]
            q = [new, _y_at(pts, new)]
            nb = [q] + [p for p in nb if p[0] > new] if sgn < 0 else [p for p in nb if p[0] < new] + [q]
            # A dash drawn to fill the line, or the pulled-out end of its last letter: nothing to read.
            tall = (rmax - rmin) / xh
            if gain > 0.3 and tall < FLAT:
                continue
            out.append({"id": l["id"], "side": side, "tall": round(tall, 2), "baseline": [[int(round(x)), int(round(y))] for x, y in nb],
                        "from": int(end), "to": int(round(new)), "cut": round(cut, 3), "gain": round(gain, 2),
                        "letters": letters, "gap": round(max_gap / xh, 2), "space": round(space / xh, 2),
                        "xh": round(xh, 1)})
    return out
