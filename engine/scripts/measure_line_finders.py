"""Measure (changes nothing): Kraken's default line finder and our trained versions, line by
line, on the same test pages and holdout as train_line_finder, with the current line_scores
(match tolerance under 0.4 of the line spacing since 09.12.2026: the earlier scores counted a
line found between two dense rows as merging both). Numbers only."""

import json
import tempfile
import time
from pathlib import Path

import modal

DATA = Path("/data")
CPU, MEMORY_MIB = 4.0, 8192
USD_PER_CORE_SEC, USD_PER_GIB_SEC = 0.0000131, 0.00000222
app = modal.App("maatik-measure-line-finders")
image = (modal.Image.debian_slim(python_version="3.12")
         .uv_pip_install("torch==2.14.0", "torchvision==0.29.1", index_url="https://download.pytorch.org/whl/cpu")
         .uv_pip_install("kraken==7.2")
         .add_local_python_source("maatik_engine"))
volume = modal.Volume.from_name("maatik-data")
HOLDOUT = ["ms-20261130-72fe", "ms-20261202-5fbc"]


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=CPU, memory=MEMORY_MIB, timeout=3600)
def run(versions: list[str]) -> dict:
    from maatik_engine import segtrain
    from maatik_engine.train import best_weights

    t0 = time.time()
    volume.reload()
    _, test = segtrain.pages_for_training(DATA / "manuscripts", HOLDOUT)
    _, sig_test = segtrain.signature_pages(DATA / "manuscripts", HOLDOUT)
    out = {"test_pages": len(test), "signature_test_pages": sig_test}
    with tempfile.TemporaryDirectory() as tmp:
        for v in versions:
            model = None if v == "blla" else best_weights(DATA / "models" / "segmentation" / v)
            if v != "blla" and model is None:
                out[v] = "no weights"
                continue
            m = segtrain.measure(DATA / "manuscripts", test, model, Path(tmp) / v, "cpu", sig_test)
            out[v] = {"all": m["all"], "by_manuscript": {k: {x: s[x] for x in ("lines", "right", "cut", "merged", "split", "missing", "extra")}
                                                          for k, s in m["by_manuscript"].items()},
                      "signatures": m["signatures"], "signatures_by_manuscript": m["signatures_by_manuscript"]}
        if len(versions) == 2 and all(isinstance(out[v], dict) for v in versions):
            out["better_than"] = segtrain.better_than(out[versions[0]], out[versions[1]])
    secs = time.time() - t0
    out["seconds"] = round(secs, 1)
    out["usd_estimate"] = round(secs * (CPU * USD_PER_CORE_SEC + MEMORY_MIB / 1024 * USD_PER_GIB_SEC), 4)
    return out


@app.local_entrypoint()
def main(versions: str = "blla,v3,v4"):
    print("FINDERS " + json.dumps(run.remote([v for v in versions.split(",") if v]), ensure_ascii=False))
