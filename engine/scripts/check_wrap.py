"""Read-only: lines whose frame was changed by hand in the editor ("התאם את גבולות השורה", runs
of kind "reread-line" since SINCE), and what the wrap to the writing (maatik_engine.wrap.
wrap_frame) would make of the frame each has now. Nothing is saved. For each line: how many
points the stored outline has (a hand-drawn frame has few), the wrap's area against it, and how
much of each runs into the neighbouring lines' outlines. Prints numbers and ids only."""

import json
import os
import time
from pathlib import Path

import modal

DATA = Path("/data")
SINCE = os.environ.get("SINCE", "2026-12-12")
LIMIT = int(os.environ.get("LIMIT", "30"))
# "slug/page/line,…": also a picture of those lines (crop of the scan, outline now in orange,
# wrap in green), as base64 PNG in the log. The manuscripts are public domain (09.12.2026).
SHOW = [s for s in os.environ.get("SHOW", "").split(",") if s]
app = modal.App("maatik-check-wrap")
image = (modal.Image.debian_slim(python_version="3.12")
         .uv_pip_install("torch==2.14.0", "torchvision==0.29.1", index_url="https://download.pytorch.org/whl/cpu")
         .uv_pip_install("kraken==7.2")
         .apt_install("libfribidi0")
         .add_local_python_source("maatik_engine"))
volume = modal.Volume.from_name("maatik-data")


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=1.0, memory=2048, timeout=1800)
def check(since: str, limit: int, show: list) -> dict:
    from shapely.geometry import Polygon

    from maatik_engine.wrap import wrap_frame

    t0 = time.time()
    volume.reload()
    want = []
    for d in sorted((DATA / "manuscripts").iterdir()):
        runs = d / "runs.jsonl"
        if not runs.is_file():
            continue
        for row in runs.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(row)
            except ValueError:
                continue
            if r.get("kind") == "reread-line" and r.get("status") == "ok" and r.get("started_at", "") >= since:
                want.append((r["started_at"], d.name, r["page"], r["line"]))
    want = sorted(set(want), reverse=True)[:limit]
    poly = lambda pts: Polygon(pts).buffer(0)
    rows = []
    for at, slug, page, line_id in want:
        f = DATA / "manuscripts" / slug / "pages" / f"{page:04d}.json"
        try:
            p = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        order = {l["id"]: i + 1 for i, l in enumerate(sorted(p["lines"], key=lambda l: l["order"]))}
        line = next((l for l in p["lines"] if l["id"] == line_id), None)
        if not line or len(line.get("boundary") or []) < 3:
            continue
        others = [l for l in p["lines"] if l["id"] != line_id]
        img = DATA / "manuscripts" / slug / "pages" / p["image"]["file"]
        t = time.time()
        try:
            w = wrap_frame(img, line["boundary"], [l["baseline"] for l in others if len(l.get("baseline") or []) >= 2])
            err = None
        except Exception as e:  # noqa: BLE001
            w, err = None, str(e)[:200]
        before = poly(line["boundary"])
        obs = [poly(l["boundary"]) for l in others if len(l.get("boundary") or []) >= 3]
        into = lambda g: round(100 * sum(g.intersection(o).area for o in obs) / max(g.area, 1), 1)
        row = {"at": at[:16], "ms": slug, "page": page, "line": order.get(line_id), "points": len(line["boundary"]),
               "status": line.get("status"), "into_neighbours_pct_now": into(before), "wrapped": bool(w), "secs": round(time.time() - t, 1)}
        if err:
            row["error"] = err
        if w:
            after = poly(w["boundary"])
            if f"{slug}/{page}/{order.get(line_id)}" in show:
                row["png"] = _picture(img, line["boundary"], w["boundary"])
            row.update(area_vs_now=round(after.area / max(before.area, 1), 2), into_neighbours_pct_wrapped=into(after),
                       outside_now_pct=round(100 * after.difference(before).area / max(after.area, 1), 1))
        rows.append(row)
    return {"rows": rows, "seconds": round(time.time() - t0, 1)}


def _picture(img, now, wrapped) -> str:
    import base64
    import io

    from PIL import Image, ImageDraw

    xs = [p[0] for p in now + wrapped]
    ys = [p[1] for p in now + wrapped]
    m = 40
    with Image.open(img) as im:
        box = (max(0, min(xs) - m), max(0, min(ys) - 3 * m), min(im.width, max(xs) + m), min(im.height, max(ys) + 3 * m))
        c = im.convert("RGB").crop(box)
    d = ImageDraw.Draw(c)
    for pts, col in ((now, (230, 120, 0)), (wrapped, (0, 160, 0))):
        q = [(x - box[0], y - box[1]) for x, y in pts]
        d.line(q + [q[0]], fill=col, width=3)
    if c.width > 1400:
        c = c.resize((1400, int(c.height * 1400 / c.width)))
    b = io.BytesIO()
    c.save(b, "PNG")
    return base64.b64encode(b.getvalue()).decode()


@app.local_entrypoint()
def main():
    print("WRAP " + json.dumps(check.remote(SINCE, LIMIT, SHOW), ensure_ascii=False))
