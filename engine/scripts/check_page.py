"""Read-only: what is wrong on one page, in numbers. For each line: place on the page (as a
share of the page), height, column (right / left / full width), order, status, where it came
from, baseline direction, how much the engine read against the line's text, and ink just
beyond its ends (an end the outline left out). For the page: lines whose outlines overlap,
lines that run across the gap between two columns, and the ink that no line covers, in
clusters (text no line holds), with where each cluster is. Runs inside Modal; prints numbers
and ids only, never text or images. Logs the run in /data/checks/runs.jsonl."""

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import modal

DATA = Path("/data")
CPU, MEMORY_MIB = 1.0, 2048
USD_PER_CORE_SEC, USD_PER_GIB_SEC = 0.0000131, 0.00000222
app = modal.App("maatik-check-page")
image = (modal.Image.debian_slim(python_version="3.12").uv_pip_install("numpy==2.3.5", "pillow==12.0.0", "scipy==1.16.3")
         .add_local_python_source("maatik_engine"))
volume = modal.Volume.from_name("maatik-data")


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=CPU, memory=MEMORY_MIB, timeout=900)
def check(name_or_slug: str, page_no: int) -> dict:
    import numpy as np
    from PIL import Image, ImageDraw
    from scipy import ndimage

    from maatik_engine.layout import column_order
    from maatik_engine.metrics import edit_distance, normalize

    t0 = time.time()
    volume.reload()
    root = DATA / "manuscripts"
    slug = None
    for d in sorted(root.iterdir()):
        mf = d / "manuscript.json"
        if d.name == name_or_slug or (mf.exists() and json.loads(mf.read_text(encoding="utf-8")).get("name") == name_or_slug):
            slug = d.name
            break
    if not slug:
        return {"error": "no such manuscript"}
    page = json.loads((root / slug / "pages" / f"{page_no:04d}.json").read_text(encoding="utf-8"))
    W, H = page["image"]["width"], page["image"]["height"]
    lines = sorted([l for l in page["lines"] if isinstance(l, dict)], key=lambda l: l["order"])
    pct = lambda v, tot: round(100 * v / tot, 1)

    with Image.open(root / slug / "pages" / page["image"]["file"]) as im:
        g = np.asarray(im.convert("L"), dtype=np.uint8)
    # Ink: darker than a local threshold (Otsu on the whole page, a little stricter).
    hist = np.bincount(g.ravel(), minlength=256).astype(float)
    w = np.cumsum(hist); m = np.cumsum(hist * np.arange(256))
    between = (m[-1] * w - m * w[-1]) ** 2 / np.maximum(w * (w[-1] - w), 1)
    thr = int(np.argmax(between)) - 10
    ink = g < thr
    ink = ndimage.binary_opening(ink, structure=np.ones((2, 2)))

    def mask_of(pts):
        mk = Image.new("1", (W, H), 0)
        ImageDraw.Draw(mk).polygon([tuple(p) for p in pts], fill=1)
        return np.asarray(mk, dtype=bool)

    body = [l for l in lines if len(l.get("boundary") or []) >= 3 and len(l.get("baseline") or []) >= 2]
    masks = {l["id"]: mask_of(l["boundary"]) for l in body}
    covered = np.zeros_like(ink)
    for mk in masks.values():
        covered |= mk
    heights = sorted(max(p[1] for p in l["boundary"]) - min(p[1] for p in l["boundary"]) for l in body)
    typical_h = heights[len(heights) // 2] if heights else 60
    # Column of each line, as the engine orders them.
    text_lines = [l for l in body if l.get("region") != "decoration"]
    ordered = column_order([dict(l) for l in text_lines])
    col_seq = [l["id"] for l in ordered]
    xs_l = sorted(min(p[0] for p in l["boundary"]) for l in text_lines)
    xs_r = sorted(max(p[0] for p in l["boundary"]) for l in text_lines)
    tl, tr = (xs_l[len(xs_l) // 10], xs_r[(len(xs_r) * 9) // 10]) if text_lines else (0, W)
    width = max(tr - tl, 1); mid = (tl + tr) / 2

    def kind(l):
        a, b = min(p[0] for p in l["boundary"]), max(p[0] for p in l["boundary"])
        return "full" if b - a >= 0.75 * width else ("R" if (a + b) / 2 >= mid else "L")

    rows = []
    for i, l in enumerate(lines, 1):
        row = {"n": i, "id": l["id"][-6:], "region": l.get("region"), "status": l.get("status"), "source": l.get("source"),
               "derived": bool(l.get("derived_from"))}
        if l in body:
            bx = [p[0] for p in l["boundary"]]; by = [p[1] for p in l["boundary"]]
            x0, x1, y0, y1 = min(bx), max(bx), min(by), max(by)
            row.update(x=f"{pct(x0, W)}-{pct(x1, W)}", y=f"{pct(y0, H)}-{pct(y1, H)}", h_vs_typical=round((y1 - y0) / max(typical_h, 1), 2),
                       col=kind(l), base_ltr=l["baseline"][0][0] <= l["baseline"][-1][0], outline_points=len(l["boundary"]))
            # Ink just beyond each end, at the line's height (an end left out of the outline).
            band = slice(max(0, y0 + (y1 - y0) // 4), min(H, y1 - (y1 - y0) // 6))
            reach = int(0.06 * W)
            left = ink[band, max(0, x0 - reach):max(0, x0 - 3)] & ~covered[band, max(0, x0 - reach):max(0, x0 - 3)]
            right = ink[band, min(W, x1 + 3):min(W, x1 + reach)] & ~covered[band, min(W, x1 + 3):min(W, x1 + reach)]
            row["ink_beyond_left_end"] = int(left.sum()); row["ink_beyond_right_end"] = int(right.sum())
            row["ink_in_line"] = int((ink & masks[l["id"]]).sum())
        text, eng = normalize(l.get("text") or ""), normalize(l.get("engine_text") or "")
        row["text_chars"] = len(text.replace(" ", "")); row["engine_chars"] = len(eng.replace(" ", ""))
        if text and eng and l.get("status") == "approved":
            row["engine_cer"] = round(edit_distance(eng, text) / len(text), 3)
        row["doubt_words"] = sum(1 for w in l.get("words") or [] if w.get("doubtful"))
        rows.append(row)

    # Overlapping outlines (share of the smaller line).
    overlaps = []
    ids = [l["id"] for l in body]
    for a in range(len(ids)):
        for b in range(a + 1, len(ids)):
            A, B = masks[ids[a]], masks[ids[b]]
            inter = int((A & B).sum())
            if inter:
                share = inter / max(1, min(int(A.sum()), int(B.sum())))
                if share > 0.08:
                    na = next(r["n"] for r in rows if r["id"] == ids[a][-6:]); nb = next(r["n"] for r in rows if r["id"] == ids[b][-6:])
                    overlaps.append({"lines": [na, nb], "share_of_smaller": round(share, 2)})
    # Ink no line covers, in clusters bigger than a few letters.
    free = ink & ~ndimage.binary_dilation(covered, iterations=3)
    lab, n = ndimage.label(ndimage.binary_dilation(free, iterations=int(max(4, typical_h // 6))))
    clusters = []
    if n:
        sizes = ndimage.sum(free, lab, index=range(1, n + 1))
        for k, s in enumerate(sizes, 1):
            if s < 0.15 * typical_h * typical_h:
                continue
            ys, xs = np.where(lab == k)
            clusters.append({"ink_px": int(s), "x": f"{pct(xs.min(), W)}-{pct(xs.max(), W)}", "y": f"{pct(ys.min(), H)}-{pct(ys.max(), H)}",
                             "height_vs_line": round((ys.max() - ys.min()) / max(typical_h, 1), 1)})
    clusters.sort(key=lambda c: -c["ink_px"])
    out = {"slug": slug, "page": page_no, "image": [W, H], "lines": len(lines), "typical_line_h": typical_h,
           "layout_checked": bool(page.get("layout_checked")), "revision": page.get("revision"),
           "imported": bool(page.get("imported")), "ink_total": int(ink.sum()),
           "ink_outside_lines_pct": round(100 * float((ink & ~covered).sum()) / max(1, int(ink.sum())), 1),
           "order_is_column_order": [l["id"] for l in lines if l.get("region") != "decoration" and l in body] == col_seq,
           "rows": rows, "overlaps": overlaps, "uncovered_clusters": clusters[:25]}
    secs = time.time() - t0
    usd = round(secs * (CPU * USD_PER_CORE_SEC + MEMORY_MIB / 1024 * USD_PER_GIB_SEC), 5)
    runs = DATA / "checks" / "runs.jsonl"
    runs.parent.mkdir(parents=True, exist_ok=True)
    with runs.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"kind": "check_page", "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                             "seconds": round(secs, 1), "usd_estimate": usd}) + "\n")
    volume.commit()
    # Plain numbers only (numpy values cannot be read where the result is printed).
    return json.loads(json.dumps({**out, "seconds": round(secs, 1), "usd_estimate": usd},
                                 default=lambda o: o.item() if hasattr(o, "item") else str(o)))


@app.local_entrypoint()
def main(manuscript: str, page: int):
    print("PAGE " + json.dumps(check.remote(manuscript, page), ensure_ascii=False))
