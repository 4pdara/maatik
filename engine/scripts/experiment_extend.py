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
    # 14.12.2026: the best of 09.12 (gap0.4_run2) again, now stopped at the fold, at the gap
    # between columns, and (edgeN) N line heights past the edge of the text block.
    variants = {"gap0.4_run2": dict(max_gap=0.4, ink_share=0.02, min_run=2),
                "cols": dict(max_gap=0.4, ink_share=0.02, min_run=2, lim=None),
                "cols_edge1": dict(max_gap=0.4, ink_share=0.02, min_run=2, lim=1.0),
                "cols_edge0.5": dict(max_gap=0.4, ink_share=0.02, min_run=2, lim=0.5),
                "cols_edge0": dict(max_gap=0.4, ink_share=0.02, min_run=2, lim=0.0),
                "loose_edge0.5": dict(max_gap=0.6, ink_share=0.012, min_run=1, lim=0.5)}
    acc = {k: {"scores": [], "gains": [], "over": []} for k in ["found", *variants]}
    with tempfile.TemporaryDirectory() as tmp:
        for slug, n in test:
            page = json.loads((root / slug / "pages" / f"{n:04d}.json").read_text(encoding="utf-8"))
            img = root / slug / "pages" / page["image"]["file"]
            true = segtrain.training_lines(page)
            found = segtrain.segment_page(img, Path(tmp) / f"{slug}-{n}", model, "cpu")
            acc["found"]["scores"].append(segtrain.line_scores(true, found))
            acc["found"]["over"] += _overshoot(true, found, segtrain)
            with Image.open(img) as im:
                gray = np.asarray(im.convert("L"), dtype=np.uint8)
            for k, prm in variants.items():
                fake = {"image": page["image"], "lines": [json.loads(json.dumps(l)) for l in found]}
                for l in fake["lines"]:
                    l["region"] = l.get("region") or "main"
                prm = dict(prm)
                if "lim" in prm:
                    prm["limits"] = extend.walk_limits(fake["lines"], page["image"]["width"], prm.pop("lim"))
                rep = extend.extend_baselines(fake, gray, **prm)
                acc[k]["scores"].append(segtrain.line_scores(true, fake["lines"]))
                acc[k]["over"] += _overshoot(true, fake["lines"], segtrain)
                acc[k]["gains"] += rep["gains"]
    q = lambda xs, p: round(sorted(xs)[int(p * (len(xs) - 1))], 2) if xs else None
    out = {"line_finder": model.parent.name if model else "blla"}
    for k, a in acc.items():
        t = segtrain.add_scores(a["scores"])
        out[k] = {x: t[x] for x in ("right", "cut", "merged", "split", "missing", "extra", "coverage_mean")}
        out[k].update(extended=len(a["gains"]), gain_median=q(a["gains"], 0.5),
                      overshoot_half=sum(o > 0.5 for o in a["over"]), overshoot_two=sum(o > 2 for o in a["over"]))
    secs = time.time() - t0
    out.update(seconds=round(secs, 1), usd_estimate=round(secs * (CPU * USD_PER_CORE_SEC + MEMORY_MIB / 1024 * USD_PER_GIB_SEC), 4))
    return out


@app.local_entrypoint()
def main():
    print("EXTEND " + json.dumps(run.remote(), ensure_ascii=False))
