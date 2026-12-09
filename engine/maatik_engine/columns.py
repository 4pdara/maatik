"""Lines the line finder took across the gap between two columns (a line of the right column and
the line beside it in the left column, read as one). The same rules as the editor's
web/src/lib/geometry.ts (columnKinds, gutterX, columnGap, acrossGutter, splitGeometry,
splitText), so a page split here looks as if the person pressed "split them all".

- gutter(): the x of the gap between the columns, or None on a page with one column.
- across(): ids of the lines that run across it (reaching well into both columns, with no word
  the engine read lying on the gap).
- split_across(): those lines cut at the gap, in place; the page is then put in reading order.
"""

from __future__ import annotations

import uuid


def _box(l: dict) -> tuple[float, float, float, float]:
    pts = l.get("boundary") or l.get("baseline") or [[0, 0]]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)


def kinds(lines: list[dict]) -> dict[str, str]:
    """full / R / L for each line, as layout.column_order decides."""
    if not lines:
        return {}
    boxes = {l["id"]: _box(l) for l in lines}
    lefts = sorted(b[0] for b in boxes.values())
    rights = sorted(b[0] + b[2] for b in boxes.values())
    tl, tr = lefts[len(lefts) // 10], rights[(len(rights) * 9) // 10]
    width, mid = max(tr - tl, 1), (tl + tr) / 2
    return {i: "full" if b[2] >= 0.75 * width else ("R" if b[0] + b[2] / 2 >= mid else "L") for i, b in boxes.items()}


def _body(lines):
    return [l for l in lines if l.get("region") == "main" and len(l.get("baseline") or []) >= 2]


def _base_y(l):
    return sum(p[1] for p in l["baseline"]) / len(l["baseline"])


def gutter_exact(lines: list[dict], page_width: int) -> float | None:
    """Where pieces side by side on one row leave the same gap on three rows or more."""
    body = _body(lines)
    box = {l["id"]: _box(l) for l in body}
    mids = []
    for i in range(len(body)):
        for j in range(i + 1, len(body)):
            a, b = body[i], body[j]
            A, B = box[a["id"]], box[b["id"]]
            if A[0] < B[0]:
                a, b, A, B = b, a, B, A
            if abs(_base_y(a) - _base_y(b)) >= 0.45 * min(A[3], B[3]):
                continue
            gap = A[0] - (B[0] + B[2])
            if gap < -0.05 * min(A[2], B[2]) or gap > 0.45 * page_width:
                continue
            mids.append((A[0] + B[0] + B[2]) / 2)
    best: list[float] = []
    for m in mids:
        near = [n for n in mids if abs(n - m) < 0.04 * page_width]
        if len(near) > len(best):
            best = near
    if len(best) < 3:
        return None
    best.sort()
    return best[len(best) // 2]


def two_columns(lines: list[dict]) -> bool:
    k = list(kinds(_body(lines)).values())
    r, l_ = k.count("R"), k.count("L")
    return r >= 3 and l_ >= 3 and r + l_ >= 0.25 * len(k)


def gutter(lines: list[dict], page_width: int) -> float | None:
    """The gap between the columns, also where the columns are ragged. Only on a page that has
    two columns (two_columns): on a page of one column, gaps lining up on a few rows (a margin
    note beside the text, windows) are not a gutter (09.12.2026, experiment_merges: cutting
    there cut 26 and 30 of 36 lines on two pages of one column)."""
    if not two_columns(lines):
        return None
    exact = gutter_exact(lines, page_width)
    if exact is not None:
        return exact
    body = _body(lines)
    k = kinds(body)
    r_starts = sorted(_box(l)[0] for l in body if k[l["id"]] == "R")
    l_ends = sorted(_box(l)[0] + _box(l)[2] for l in body if k[l["id"]] == "L")
    return (r_starts[int(len(r_starts) * 0.2)] + l_ends[int((len(l_ends) - 1) * 0.8)]) / 2


def across(lines: list[dict], X: float) -> list[str]:
    body = _body(lines)
    widths = sorted(_box(l)[2] for l in body)
    typical = widths[len(widths) // 2] if widths else 0
    reach = max(30, 0.15 * typical)
    out = []
    for l in body:
        x, _, w, _ = _box(l)
        if x > X - reach or x + w < X + reach:
            continue
        boxes = [wd["box"] for wd in l.get("words") or [] if wd.get("box")]
        if any(bx + 4 < X < bx + bw - 4 for bx, _, bw, _ in boxes):
            continue
        out.append(l["id"])
    # Two columns with a few rows read as one: the lines across are the exception. When most
    # lines run across, the page is one column after all.
    return out if len(out) <= 0.4 * len(body) else []


def _clip(poly, X, keep_right):
    inside = (lambda p: p[0] >= X) if keep_right else (lambda p: p[0] <= X)
    out = []
    for i, cur in enumerate(poly):
        prev = poly[i - 1]
        if inside(cur):
            if not inside(prev):
                t = (X - prev[0]) / ((cur[0] - prev[0]) or 1)
                out.append([X, prev[1] + t * (cur[1] - prev[1])])
            out.append(cur)
        elif inside(prev):
            t = (X - prev[0]) / ((cur[0] - prev[0]) or 1)
            out.append([X, prev[1] + t * (cur[1] - prev[1])])
    return [[int(round(x)), int(round(y))] for x, y in out]


def _y_at(pts, X):
    pts = sorted(pts, key=lambda p: p[0])
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        if ax <= X <= bx:
            return ay + (X - ax) / max(bx - ax, 1) * (by - ay)
    return pts[0][1] if X < pts[0][0] else pts[-1][1]


def split_line(l: dict, X: float) -> tuple[dict, dict] | None:
    """(right piece, left piece) of a line cut at x = X, or None when the cut is too near an end."""
    x, _, w, _ = _box(l)
    if X <= x + 10 or X >= x + w - 10:
        return None
    pts = sorted(([int(p[0]), int(p[1])] for p in l["baseline"]), key=lambda p: p[0])
    y = int(round(_y_at(pts, X)))
    left_base = [p for p in pts if p[0] < X] + [[int(X), y]]
    right_base = [[int(X), y]] + [p for p in pts if p[0] > X]
    poly = l.get("boundary") or l["baseline"]
    L, R = _clip(poly, X, False), _clip(poly, X, True)
    if len(left_base) < 2 or len(right_base) < 2 or len(L) < 3 or len(R) < 3:
        return None
    words = l.get("words") or []
    rw = [wd for wd in words if wd.get("box") and wd["box"][0] + wd["box"][2] / 2 >= X]
    lw = [wd for wd in words if wd.get("box") and wd["box"][0] + wd["box"][2] / 2 < X]

    def piece(base, bound, ws, order):
        text = " ".join(wd["text"] for wd in ws)
        return dict(l, id="l_" + uuid.uuid4().hex[:12], order=order, baseline=base, boundary=bound, words=ws,
                    text=text, engine_text=text, derived_from=[l["id"]])
    return piece(right_base, R, rw, l["order"]), piece(left_base, L, lw, l["order"] + 0.5)


def split_across(page: dict) -> int:
    """Cut every line that runs across the gap between the columns, in place, and put the page
    in reading order (right column, then left). Only on lines nobody worked on (pending, the
    engine's own reading). Returns how many lines were cut."""
    from .layout import reading_order

    lines = page.get("lines", [])
    X = gutter(lines, page["image"]["width"])
    if X is None:
        return 0
    ids = set(across(lines, X))
    out, n = [], 0
    for l in lines:
        pieces = (split_line(l, X) if l["id"] in ids and l.get("status") == "pending" and l.get("source") == "engine"
                  and (l.get("text") or "") == (l.get("engine_text") or "") else None)
        if pieces:
            out += pieces
            n += 1
        else:
            out.append(l)
    if n:
        page["lines"] = reading_order(out)
    return n
