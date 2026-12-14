"""Lines the line finder missed although there is writing there (the owner, 14.12.2026: "it sees
there is ink, so why does it not mark and find them").

missing_lines(): the ink no found line covers, inside the text block, gathered into bands the
height of a line (letters joined along the row, not across rows), each band long enough to be a
line of writing and not a speck, a stain or a letter's tail. Each such band is proposed as a line:
a straight baseline along the bottom of its letters. Where the line is cut and read is the
caller's (recognition cuts it with Kraken's polygonizer, as a line added by hand).

The text block is where the found main lines are, per page of a double scan and per column
(extend.walk_limits): the margins, the edges of the scan and the space between two pages are left
alone, as are areas the sideways reader handles (writing up or down the page).
"""

from __future__ import annotations

MIN_LEN = 3.0        # a band at least this many line heights long
MIN_H, MAX_H = 0.35, 1.8   # its height, in line heights
MIN_FILL = 0.04      # share of the band's box that is free ink
EDGE = 0.5           # how far past the text block (line heights) a band may start


def missing_lines(page: dict, gray, *, min_len: float = MIN_LEN, min_fill: float = MIN_FILL,
                  edge: float = EDGE) -> list[dict]:
    """Proposed lines, each {"baseline": [[x, y], [x, y]], "box": [x0, y0, x1, y1]}. `gray`: the page
    as a 2-D uint8 numpy array, the size of page["image"]."""
    import numpy as np
    from scipy import ndimage

    from .extend import walk_limits
    from .sideways import _lines_mask, ink_mask, typical_height

    lines = page.get("lines", [])
    main = [l for l in lines if l.get("region") == "main" and len(l.get("baseline") or []) >= 2
            and len(l.get("boundary") or []) >= 3]
    if len(main) < 3:
        return []
    H, W = gray.shape
    th = typical_height(main)
    free = ink_mask(gray) & ~_lines_mask(lines, W, H, grow=max(2, th // 8))
    # The text block: per cell of the page (column / page of a double scan), from the found lines.
    cells = walk_limits(lines, W, edge)
    block = np.zeros((H, W), dtype=bool)
    tops = [min(p[1] for p in l["boundary"]) for l in main]
    bottoms = [max(p[1] for p in l["boundary"]) for l in main]
    y0, y1 = max(0, int(min(tops) - th)), min(H, int(max(bottoms) + th))
    for l in main:
        lo, hi = cells.get(l["id"], (0, W))
        block[y0:y1, max(0, int(lo)):min(W, int(hi))] = True
    free &= block
    # As dark as the page's own writing: show-through from the back of the leaf is paler
    # (14.12.2026: 3 of 8 false finds on 50 proofread pages), as in extend.py.
    ink_all = ink_mask(gray)
    own = np.concatenate([gray[max(0, int(min(p[1] for p in l["boundary"]))):int(max(p[1] for p in l["boundary"])),
                               max(0, int(min(p[0] for p in l["boundary"]))):int(max(p[0] for p in l["boundary"]))][
                              ink_all[max(0, int(min(p[1] for p in l["boundary"]))):int(max(p[1] for p in l["boundary"])),
                                      max(0, int(min(p[0] for p in l["boundary"]))):int(max(p[0] for p in l["boundary"]))]]
                          for l in main])
    dark = float(np.percentile(own, 70)) if own.size else 255.0
    free &= gray <= dark
    # Not at the edge of the scan (a dark border, a shadow, the board of the binding).
    m = max(4, int(0.02 * min(H, W)))
    free[:m] = free[-m:] = False
    free[:, :m] = free[:, -m:] = False
    # Join letters along the row (half a line height), not across rows.
    joined = ndimage.binary_closing(free, structure=np.ones((max(1, th // 6), max(3, th // 2)), dtype=bool))
    lab, n = ndimage.label(joined)
    out = []
    for k, sl in enumerate(ndimage.find_objects(lab), start=1):
        if sl is None:
            continue
        ys, xs = sl
        h, w = ys.stop - ys.start, xs.stop - xs.start
        if w < min_len * th or not (MIN_H * th <= h <= MAX_H * th):
            continue
        part = free[ys, xs] & (lab[ys, xs] == k)
        if part.mean() < min_fill:
            continue
        rows = np.nonzero(part.any(axis=1))[0]
        # The baseline: where most letters end (the 80th percentile of the ink's rows, weighted).
        weight = part.sum(axis=1)
        cum = np.cumsum(weight) / max(1, weight.sum())
        y = ys.start + int(np.searchsorted(cum, 0.8)) if rows.size else ys.start + int(0.75 * h)
        out.append({"baseline": [[int(xs.start), y], [int(xs.stop - 1), y]],
                    "box": [int(xs.start), int(ys.start), int(xs.stop), int(ys.stop)]})
    return out
