"""Experiment (changes nothing): on the line finder's test pages, find lines with the line
finder in use, then stretch the cut ends (extend.extend_baselines), and score both against the
fixed lines (segtrain.line_scores). Also how far stretched lines overshoot the fixed line's ends
(in line heights): a stretch into writing that is not the line's. Numbers only."""

import json
import tempfile
import time
from pathlib import Path

import modal

DATA = Path("/data")
CPU, MEMORY_MIB = 4.0, 8192
USD_PER_CORE_SEC, USD_PER_GIB_SEC = 0.0000131, 0.00000222
app = modal.App("maatik-experiment-extend")
image = (modal.Image.debian_slim(python_version="3.12")
         .uv_pip_install("torch==2.14.0", "torchvision==0.29.1", index_url="https://download.pytorch.org/whl/cpu")
         .uv_pip_install("kraken==7.2")
         .add_local_python_source("maatik_engine"))
volume = modal.Volume.from_name("maatik-data")
HOLDOUT = ["ms-20261130-72fe", "ms-20261202-5fbc"]


def _overshoot(true_lines, found, segtrain):
    tol = segtrain._tolerance(true_lines)
    hs = sorted(max(p[1] for p in l["boundary"]) - min(p[1] for p in l["boundary"]) for l in true_lines if len(l.get("boundary") or []) >= 3)
    th = hs[len(hs) // 2] if hs else 60
    over = []
    for f in found:
        best, bo = None, 0.0
        for t in true_lines:
            o = segtrain._overlap(t["baseline"], f["baseline"], tol)
            if o > bo:
                best, bo = t, o
        if best is None:
            continue
        a, b = segtrain._span(best["baseline"])
        c, d = segtrain._span(f["baseline"])
        over.append((max(0, a - c) + max(0, d - b)) / th)
    return over


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=CPU, memory=MEMORY_MIB, timeout=3600)
def run() -> dict:
    import numpy as np
    from PIL import Image

    from maatik_engine import extend, segtrain

    t0 = time.time()
    volume.reload()
    root = DATA / "manuscripts"
    model = segtrain.active_model(DATA / "models")
    _, test = segtrain.pages_for_training(root, HOLDOUT)
    before, after, gains, over_b, over_a, per_page = [], [], [], [], [], []
    with tempfile.TemporaryDirectory() as tmp:
        for slug, n in test:
            page = json.loads((root / slug / "pages" / f"{n:04d}.json").read_text(encoding="utf-8"))
            img = root / slug / "pages" / page["image"]["file"]
            true = segtrain.training_lines(page)
            found = segtrain.segment_page(img, Path(tmp) / f"{slug}-{n}", model, "cpu")
            sb = segtrain.line_scores(true, found)
            over_b += _overshoot(true, found, segtrain)
            fake = {"image": page["image"], "lines": [dict(l, region=l.get("region") or "main") for l in found]}
            with Image.open(img) as im:
                gray = np.asarray(im.convert("L"), dtype=np.uint8)
            rep = extend.extend_baselines(fake, gray)
            sa = segtrain.line_scores(true, fake["lines"])
            over_a += _overshoot(true, fake["lines"], segtrain)
            gains += rep["gains"]
            before.append(sb)
            after.append(sa)
            per_page.append({"slug": slug, "page": n, "lines": sb["lines"], "cut_before": sb["cut"], "cut_after": sa["cut"],
                             "right_before": sb["right"], "right_after": sa["right"], "extended": rep["extended"]})
    q = lambda xs, p: round(sorted(xs)[int(p * (len(xs) - 1))], 2) if xs else None
    secs = time.time() - t0
    return {"line_finder": model.parent.name if model else "blla",
            "before": segtrain.add_scores(before), "after": segtrain.add_scores(after),
            "extended_lines": len(gains), "gain_median": q(gains, 0.5), "gain_p90": q(gains, 0.9),
            "overshoot_over_half_line_before": sum(o > 0.5 for o in over_b),
            "overshoot_over_half_line_after": sum(o > 0.5 for o in over_a),
            "overshoot_over_two_lines_after": sum(o > 2 for o in over_a),
            "pages": per_page, "seconds": round(secs, 1),
            "usd_estimate": round(secs * (CPU * USD_PER_CORE_SEC + MEMORY_MIB / 1024 * USD_PER_GIB_SEC), 4)}


@app.local_entrypoint()
def main():
    print("EXTEND " + json.dumps(run.remote(), ensure_ascii=False))
