"""Line ends the line finder left out: writing that runs on past where the found line stops
(in Moroccan hands the end of a line is often squeezed into the margin or drops down). The
proofreader stretched such lines by hand (182 lines in five days, 09.12.2026).

extend_baselines(): for each line, walk on from each end of its baseline, following its slope
and the ink, in small steps. A step counts as writing when it holds enough dark ink, as dark as
the ink inside the line itself (show-through from the back of the leaf is paler and does not
count). The walk stops at a gap wider than about one line height, at another line, or at the
edge of the page; the baseline is then stretched to the last writing found. Only the baseline
changes here: the outline is cut again around it by Kraken's polygonizer
(recognize.outline_from_baseline), as when a person drags the end of a baseline.
"""

from __future__ import annotations

MAX_GAP = 1.1        # a gap wider than this many line heights ends the walk
MIN_GAIN = 0.35      # stretch only when the writing found reaches this many line heights on
STEP = 0.25          # step length, in line heights
INK_SHARE = 0.012    # share of a step's area that must be dark ink


def _y_at(pts, x):
    pts = sorted(pts, key=lambda p: p[0])
    if x <= pts[0][0]:
        return pts[0][1]
    if x >= pts[-1][0]:
        return pts[-1][1]
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        if ax <= x <= bx:
            return ay + (x - ax) / max(bx - ax, 1) * (by - ay)
    return pts[-1][1]


def _others_mask(lines, skip_id, W, H):
    import numpy as np
    from PIL import Image, ImageDraw

    mk = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(mk)
    for l in lines:
        if l["id"] != skip_id and len(l.get("boundary") or []) >= 3 and l.get("region") != "decoration":
            d.polygon([tuple(p) for p in l["boundary"]], fill=255)
    return np.asarray(mk) > 0


def walk_limits(lines: list[dict], page_width: int, edge: float | None = None) -> dict[str, tuple[float, float]]:
    """How far each line's ends may be stretched, as (lowest x, highest x): never across the fold
    of a scan of two pages or the gap between two columns (where the 09.12 stretches ran on into
    the other page or column), and with `edge` (in typical line heights) no further than that
    past the edge of the text block the line stands in (the margin, where notes and catchwords
    are)."""
    from .columns import column_gaps
    from .layout import fold

    main = [l for l in lines if l.get("region") == "main" and len(l.get("baseline") or []) >= 2]
    cuts = [x for x, _ in column_gaps(lines, page_width)]
    X = fold(main)
    if X is not None:
        cuts.append(X)
    span = lambda l: (min(p[0] for p in l["baseline"]), max(p[0] for p in l["baseline"]))
    def cell(l):
        lo, hi = span(l)
        c = (lo + hi) / 2
        return (max([x for x in cuts if x <= c], default=0.0), min([x for x in cuts if x > c], default=float(page_width)))
    out = {l["id"]: cell(l) for l in lines if len(l.get("baseline") or []) >= 2}
    if edge is None or not main:
        return out
    hs = sorted(max(p[1] for p in l["boundary"]) - min(p[1] for p in l["boundary"]) for l in main if len(l.get("boundary") or []) >= 3)
    th = hs[len(hs) // 2] if hs else 40
    edges = {}
    for key in set(out.values()):
        mine = [span(l) for l in main if out.get(l["id"]) == key]
        if len(mine) < 3:
            continue
        lefts, rights = sorted(a for a, _ in mine), sorted(b for _, b in mine)
        edges[key] = (lefts[len(lefts) // 10], rights[(len(rights) * 9) // 10])
    for i, key in out.items():
        if key in edges:
            out[i] = (max(key[0], edges[key][0] - edge * th), min(key[1], edges[key][1] + edge * th))
    return out


def extend_baselines(page: dict, gray, *, max_gap: float = MAX_GAP, ink_share: float = INK_SHARE,
                     min_run: int = 1, limits: dict[str, tuple[float, float]] | None = None) -> dict:
    """Stretch baselines, in place, to writing that runs on past their ends. `gray` is the page
    as a 2-D uint8 numpy array. max_gap, ink_share: as MAX_GAP and INK_SHARE; min_run: how many
    steps of writing in a row it takes to count (a lone speck past the end does not). Returns {"extended": n, "gains": [line heights gained, ...],
    "ids": [...]}."""
    import numpy as np

    from .sideways import ink_mask

    H, W = gray.shape
    ink = ink_mask(gray)
    lines = page.get("lines", [])
    report = {"extended": 0, "gains": [], "ids": []}
    for l in lines:
        if l.get("region") not in ("main", "margin") or len(l.get("baseline") or []) < 2 or len(l.get("boundary") or []) < 3:
            continue
        bys = [p[1] for p in l["boundary"]]
        lh = max(bys) - min(bys)
        if lh < 8:
            continue
        pts = sorted(([float(x), float(y)] for x, y in l["baseline"]), key=lambda p: p[0])
        if abs(pts[-1][1] - pts[0][1]) > abs(pts[-1][0] - pts[0][0]):
            continue  # written up or down the page
        # How dark this line's own ink is: writing beyond its end must be about as dark.
        x0, x1 = int(pts[0][0]), int(pts[-1][0])
        y0, y1 = max(0, int(min(bys))), min(H, int(max(bys)))
        own = gray[y0:y1, max(0, x0):min(W, x1)][ink[y0:y1, max(0, x0):min(W, x1)]]
        if own.size < 50:
            continue
        dark = float(np.percentile(own, 70))
        others = _others_mask(lines, l["id"], W, H)
        up, down = 0.75 * lh, 0.3 * lh
        step = max(4, int(STEP * lh))
        new_ends = {}
        for side in (-1, 1):  # -1: the left end (the end of a Hebrew line), 1: the right end
            end = pts[0] if side < 0 else pts[-1]
            near = pts[1] if side < 0 else pts[-2]
            slope = (end[1] - near[1]) / (end[0] - near[0]) if end[0] != near[0] else 0.0
            slope = max(-0.35, min(0.35, slope))
            x, y = end[0], end[1]
            last_x, last_y, gap, run = None, None, 0.0, 0
            lo, hi = (limits or {}).get(l["id"], (0, W))
            while gap <= max_gap * lh:
                nx = x + side * step
                if nx < max(0, lo) or nx >= min(W, hi):
                    break
                ny = y + side * step * slope
                a, b = (int(nx), int(x)) if side < 0 else (int(x), int(nx))
                ya, yb = max(0, int(ny - up)), min(H, int(ny + down))
                if yb <= ya or b <= a:
                    break
                win_ink = ink[ya:yb, a:b] & (gray[ya:yb, a:b] <= dark)
                if others[ya:yb, a:b].mean() > 0.3:
                    break
                if win_ink.mean() >= ink_share:
                    rows = np.nonzero(win_ink.any(axis=1))[0]
                    # follow the writing down or up a little (line ends drop in these hands)
                    centre = ya + float(np.median(rows)) if rows.size else ny
                    ny = 0.7 * ny + 0.3 * (centre + 0.35 * lh)
                    run += 1
                    if run >= min_run:
                        last_x, last_y = nx, ny
                    gap = 0.0
                else:
                    gap += step
                    run = 0
                x, y = nx, ny
            if last_x is not None and abs(last_x - end[0]) >= MIN_GAIN * lh:
                new_ends[side] = [int(round(last_x)), int(round(last_y))]
        if new_ends:
            gained = 0.0
            if -1 in new_ends:
                gained += (pts[0][0] - new_ends[-1][0]) / lh
                pts.insert(0, new_ends[-1])
            if 1 in new_ends:
                gained += (new_ends[1][0] - pts[-1][0]) / lh
                pts.append(new_ends[1])
            l["baseline"] = [[int(round(px)), int(round(py))] for px, py in pts]
            report["extended"] += 1
            report["gains"].append(round(gained, 2))
            report["ids"].append(l["id"])
    return report
