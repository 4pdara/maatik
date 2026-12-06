"""Read-only check of "move the baseline, and the line is cut again" (recognize.
outline_from_baseline, Kraken's polygonizer): on real pages, (1) cut each line again around its
own baseline and compare with the outline it has (how much they overlap), and (2) stretch the
baseline by 15% and see whether the new outline runs into the lines above and below. Runs in
Modal; prints numbers and line ids only, never text or images. Logs the run in runs.jsonl."""

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import modal

DATA = Path("/data")
CPU, MEMORY_MIB = 2.0, 4096
USD_PER_CORE_SEC, USD_PER_GIB_SEC = 0.0000131, 0.00000222
app = modal.App("maatik-check-polygonize")
image = (modal.Image.debian_slim(python_version="3.12")
         .uv_pip_install("torch==2.14.0", "torchvision==0.29.1", index_url="https://download.pytorch.org/whl/cpu")
         .uv_pip_install("kraken==7.2")
         .add_local_python_source("maatik_engine"))
volume = modal.Volume.from_name("maatik-data")
PAGES = [("ms-20261202-d29f", 1), ("ms-20261202-644a", 3), ("ms-20261202-3599", 4)]


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=CPU, memory=MEMORY_MIB, timeout=900)
def check() -> dict:
    from shapely.geometry import Polygon

    from maatik_engine.recognize import outline_from_baseline

    t0 = time.time()
    volume.reload()
    out = []
    for slug, n in PAGES:
        f = DATA / "manuscripts" / slug / "pages" / f"{n:04d}.json"
        if not f.exists():
            continue
        page = json.loads(f.read_text(encoding="utf-8"))
        img = f.parent / page["image"]["file"]
        lines = [l for l in sorted(page["lines"], key=lambda l: l["order"]) if len(l.get("baseline") or []) >= 2
                 and len(l.get("boundary") or []) >= 3]
        poly = lambda pts: Polygon(pts).buffer(0)
        for i, l in enumerate(lines[:8]):
            others = [o["baseline"] for o in lines if o is not l]
            t = time.time()
            same = outline_from_baseline(img, l["baseline"], others)
            secs = round(time.time() - t, 2)
            row = {"ms": slug, "page": n, "line": i + 1, "seconds": secs}
            if same:
                a, b = poly(same), poly(l["boundary"])
                row["iou_with_stored"] = round(a.intersection(b).area / max(a.union(b).area, 1), 3)
            bl = l["baseline"]
            dx, dy = bl[-1][0] - bl[0][0], bl[-1][1] - bl[0][1]
            longer = bl + [[int(bl[-1][0] + 0.15 * dx), int(bl[-1][1] + 0.15 * dy)]]
            grown = outline_from_baseline(img, longer, others)
            if grown:
                g = poly(grown)
                row["grown_area_ratio"] = round(g.area / max(poly(l["boundary"]).area, 1), 2)
                row["overlap_with_neighbours_pct"] = round(100 * sum(g.intersection(poly(o["boundary"])).area for o in lines
                                                                  if o is not l) / max(g.area, 1), 1)
            out.append(row)
    secs = time.time() - t0
    usd = round(secs * (CPU * USD_PER_CORE_SEC + MEMORY_MIB / 1024 * USD_PER_GIB_SEC), 6)
    runs = DATA / "checks" / "runs.jsonl"
    runs.parent.mkdir(parents=True, exist_ok=True)
    with runs.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"kind": "check_polygonize", "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                             "seconds": round(secs, 1), "usd_estimate": usd}) + "\n")
    volume.commit()
    return {"rows": out, "seconds": round(secs, 1), "usd_estimate": usd}


@app.local_entrypoint()
def main():
    print("POLY " + json.dumps(check.remote(), ensure_ascii=False))

