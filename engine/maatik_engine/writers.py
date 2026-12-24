"""Who wrote a page (the owner, 14.12.2026): a fingerprint of the hand, from the page's lines of
running writing, compared with the pages whose writer is known. Our own features, no AI service:
the direction of the strokes along the edges of the ink (and pairs of directions a little apart,
which tell the curves of a hand), and the lengths of ink and gap runs, measured in units of the
line's height so the size of the scan does not matter. Nearest known pages by distance; an answer
only when the nearest is close enough, else "unknown writer".

The writer of a page: manuscript.json page_writers[page], else manuscript.json writer."""
from __future__ import annotations

from pathlib import Path

import numpy as np

DIR_BINS = 12            # stroke directions, 0..180 degrees
PAIR_OFFSETS = ((0, 3), (3, 0), (3, 3), (3, -3))
RUN_BINS = 16            # run lengths, in 1/8 of the line's height, up to 2 heights
LINE_H = 48              # each line is scaled to this height before measuring


def _gray_line(img: np.ndarray, box: tuple[int, int, int, int]) -> np.ndarray | None:
    from PIL import Image

    x, y, w, h = box
    if w < 3 * h or h < 8:
        return None
    crop = img[max(0, y):y + h, max(0, x):x + w]
    if crop.size == 0:
        return None
    im = Image.fromarray(crop).resize((max(8, round(crop.shape[1] * LINE_H / crop.shape[0])), LINE_H))
    return np.asarray(im, dtype=np.float32)


def _ink(g: np.ndarray) -> np.ndarray:
    """Ink pixels: darker than the line's background by a margin (Otsu-like split)."""
    v = g.ravel()
    hist, edges = np.histogram(v, bins=64)
    p = hist / max(1, hist.sum())
    w0 = np.cumsum(p); mu = np.cumsum(p * edges[:-1]); mt = mu[-1]
    between = (mt * w0 - mu) ** 2 / np.maximum(w0 * (1 - w0), 1e-9)
    t = edges[int(np.argmax(between)) + 1]
    return g < t


def line_features(g: np.ndarray) -> np.ndarray | None:
    ink = _ink(g)
    if ink.mean() < 0.01 or ink.mean() > 0.6:
        return None
    gy, gx = np.gradient(g)
    mag = np.hypot(gx, gy)
    edge = mag > np.percentile(mag, 85)
    ang = (np.degrees(np.arctan2(gy, gx)) + 180) % 180
    b = np.minimum((ang / 180 * DIR_BINS).astype(int), DIR_BINS - 1)
    f_dir = np.bincount(b[edge], minlength=DIR_BINS).astype(float)
    pairs = []
    for dy, dx in PAIR_OFFSETS:
        h, w = b.shape
        a1 = b[max(0, -dy):h - max(0, dy), max(0, -dx):w - max(0, dx)]
        a2 = b[max(0, dy):h - max(0, -dy) if dy < 0 else h, max(0, dx):w if dx >= 0 else w + dx]
        e1 = edge[max(0, -dy):h - max(0, dy), max(0, -dx):w - max(0, dx)]
        e2 = edge[max(0, dy):h - max(0, -dy) if dy < 0 else h, max(0, dx):w if dx >= 0 else w + dx]
        n = min(a1.shape[0], a2.shape[0]), min(a1.shape[1], a2.shape[1])
        m = e1[:n[0], :n[1]] & e2[:n[0], :n[1]]
        idx = a1[:n[0], :n[1]][m] * DIR_BINS + a2[:n[0], :n[1]][m]
        pairs.append(np.bincount(idx, minlength=DIR_BINS * DIR_BINS).astype(float))
    runs = []
    for arr in (ink, ~ink, ink.T, (~ink).T):
        lens = []
        for row in arr:
            d = np.diff(np.concatenate(([0], row.astype(int), [0])))
            s, e = np.where(d == 1)[0], np.where(d == -1)[0]
            lens.extend((e - s).tolist())
        q = np.minimum((np.asarray(lens, dtype=float) / (LINE_H / 8)).astype(int), RUN_BINS - 1) if lens else np.zeros(0, int)
        runs.append(np.bincount(q, minlength=RUN_BINS).astype(float))
    parts = [f_dir, *pairs, *runs]
    return np.concatenate([p / max(1.0, p.sum()) for p in parts])


def line_box(l: dict) -> tuple[int, int, int, int]:
    """(x, y, w, h) of a line on the scan, from its outline (or its baseline)."""
    pts = l.get("boundary") or l.get("baseline") or [[0, 0]]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return int(min(xs)), int(min(ys)), int(max(xs) - min(xs)), int(max(ys) - min(ys))


def page_features(img_path: Path, page: dict, max_lines: int = 40) -> np.ndarray | None:
    """The mean of the features of the page's lines of running writing (body, margins)."""
    from PIL import Image

    img = np.asarray(Image.open(img_path).convert("L"))
    feats = []
    for l in page.get("lines", []):
        if l.get("region") not in ("main", "margin", "interlinear"):
            continue
        g = _gray_line(img, line_box(l))
        f = line_features(g) if g is not None else None
        if f is not None:
            feats.append(f)
        if len(feats) >= max_lines:
            break
    if len(feats) < 3:
        return None
    return np.sqrt(np.mean(feats, axis=0))          # Hellinger: square roots of the shares


def distance(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.linalg.norm(a - b))


def writer_of(manuscript: dict, page: int) -> str | None:
    return (manuscript.get("page_writers") or {}).get(str(page)) or manuscript.get("writer") or None


# ---------------------------------------------------------------- the index on the volume ------
def build_index(ms_root: Path) -> dict:
    """Features of every page whose writer is known, and the threshold for "close enough": the
    distance that keeps 90% of right answers when another page of the same manuscript is known
    (measured 14.12.2026: 131 of 138 right, threshold 0.373)."""
    import json

    rows, feats = [], []
    for d in sorted(ms_root.iterdir()):
        mf = d / "manuscript.json"
        if not mf.exists() or d.name.startswith("synthetic-"):
            continue
        m = json.loads(mf.read_text(encoding="utf-8"))
        for f in sorted((d / "pages").glob("[0-9][0-9][0-9][0-9].json")):
            n = int(f.stem)
            w = writer_of(m, n)
            if not w:
                continue
            page = json.loads(f.read_text(encoding="utf-8"))
            img = d / "pages" / page["image"]["file"]
            feat = page_features(img, page) if img.exists() else None
            if feat is not None:
                rows.append({"slug": d.name, "page": n, "writer": w})
                feats.append(feat.tolist())
    thr = None
    if len(feats) >= 4:
        X = np.asarray(feats)
        D = np.sqrt(((X[:, None, :] - X[None, :, :]) ** 2).sum(-1))
        np.fill_diagonal(D, np.inf)
        near = D.argmin(1)
        right = [D[i, near[i]] for i in range(len(rows)) if rows[near[i]]["writer"] == rows[i]["writer"]]
        thr = float(np.percentile(right, 90)) if right else None
    return {"pages": rows, "features": feats, "threshold": thr, "writers": sorted({r["writer"] for r in rows})}


def guess(index: dict, feat: np.ndarray, skip: tuple[str, int] | None = None) -> dict:
    """The nearest known writer for a page's features: name, distance, and how close it is
    ("very" under 70% of the threshold, "close" under the threshold, else unknown)."""
    best = {}
    for r, f in zip(index["pages"], index["features"]):
        if skip and (r["slug"], r["page"]) == skip:
            continue
        dist = distance(feat, np.asarray(f))
        if r["writer"] not in best or dist < best[r["writer"]]:
            best[r["writer"]] = dist
    if not best:
        return {"writer": None, "closeness": "none", "candidates": []}
    order = sorted(best.items(), key=lambda kv: kv[1])
    thr = index.get("threshold") or 0.0
    w, d = order[0]
    closeness = "very" if thr and d <= 0.7 * thr else "close" if thr and d <= thr else "unknown"
    return {"writer": w if closeness != "unknown" else None, "closeness": closeness, "distance": round(d, 4),
            "threshold": round(thr, 4), "candidates": [{"writer": a, "distance": round(b, 4)} for a, b in order[:3]]}


# ---------------------------------------------------------------- a whole manuscript -----------
# Is a new manuscript in a hand we know? (the owner, 24.12.2026). A page's own distance (guess
# above) does not carry over from one manuscript to another: its threshold comes from pages of the
# same manuscript, which share the paper, the pen and the scan. Measured on the two manuscripts of
# one writer: 3 of 10 and 3 of 56 pages came under it. So the first pages are taken together, in a
# space where what changes from page to page inside a manuscript counts little (20 directions,
# whitened by that spread), and they must be as near to the known manuscript as its own pages are.
SPACE_DIRS = 20
SPACE_SHRINK = 0.2        # toward equal spread in every direction: few pages in some manuscripts
# Percent of a manuscript's own pages that are nearer to its middle than the limit. Measured by
# leaving out each manuscript (24.12.2026, first 10 pages): at 90, both manuscripts of a known
# writer were found, and 3 of 11 by a writer we do not know looked like one we do; at 75, one of
# the two was found and none of the 11 was wrong. So under the second the site says "looks like",
# and between them only "similar to".
NEAR_SHARE, SURE_SHARE = 90, 75
FIRST_PAGES = 20          # the first pages of a new manuscript that are looked at
ENOUGH_PAGES, FEWEST_PAGES = 5, 3   # at least this many; in a shorter manuscript (or one still coming in), all of them


def build_space(index: dict) -> dict | None:
    """What guess_manuscript needs, small enough to read on a request: the space, every known page in
    it, the middle of every known manuscript, and the limit. None when there is too little to go by."""
    rows, X = index.get("pages") or [], np.asarray(index.get("features") or [], dtype=float)
    slugs = sorted({r["slug"] for r in rows})
    if len(slugs) < 3 or len(rows) < 2 * SPACE_DIRS:
        return None
    of = np.asarray([slugs.index(r["slug"]) for r in rows])
    middle = np.stack([X[of == i].mean(0) for i in range(len(slugs))])
    mu = X.mean(0)
    P = np.linalg.svd(X - mu, full_matrices=False)[2][:SPACE_DIRS].T
    W = (X - middle[of]) @ P
    C = W.T @ W / len(W)
    C = (1 - SPACE_SHRINK) * C + SPACE_SHRINK * np.trace(C) / len(C) * np.eye(len(C))
    M = P @ np.linalg.cholesky(np.linalg.inv(C))
    Q = (X - mu) @ M
    mid = np.stack([Q[of == i].mean(0) for i in range(len(slugs))])
    own = np.linalg.norm(Q - mid[of], axis=1)
    return {"built_at": index.get("built_at"), "mu": np.round(mu, 5).tolist(), "matrix": np.round(M, 4).tolist(),
            "pages": np.round(Q, 3).tolist(), "writers": [r["writer"] for r in rows], "slugs": [r["slug"] for r in rows],
            "limit": round(float(np.percentile(own, NEAR_SHARE)), 3), "sure": round(float(np.percentile(own, SURE_SHARE)), 3)}


def guess_manuscript(space: dict | None, feats: list, pages: int) -> dict | None:
    """The known writer of a new manuscript, from the features of its first pages (in page order),
    or None. `pages`: how many it has. Three things must agree: most of the pages are nearest to a
    page of that writer, the nearest manuscript (its middle) is that writer's, and it is near."""
    feats = feats[:FIRST_PAGES]
    if not space or len(feats) < max(FEWEST_PAGES, min(ENOUGH_PAGES, pages)):
        return None
    Q = (np.asarray(feats, dtype=float) - np.asarray(space["mu"])) @ np.asarray(space["matrix"])
    R, who, slugs = np.asarray(space["pages"]), space["writers"], np.asarray(space["slugs"])
    votes: dict[str, int] = {}
    for q in Q:
        w = who[int(((R - q) ** 2).sum(1).argmin())]
        votes[w] = votes.get(w, 0) + 1
    writer, n = max(votes.items(), key=lambda kv: kv[1])
    best = {}
    for s in sorted(set(space["slugs"])):
        mine = slugs == s
        names = [w for w, m in zip(who, mine) if m]
        best[s] = (float(np.linalg.norm(Q.mean(0) - R[mine].mean(0))), max(set(names), key=names.count))
    d, nearest = min(best.values())
    return {"writer": writer if 2 * n > len(Q) and nearest == writer and d <= space["limit"] else None,
            "sure": d <= space["sure"], "votes": n, "of": len(Q), "distance": round(d, 3), "limit": space["limit"], "nearest": nearest, "most": writer}
