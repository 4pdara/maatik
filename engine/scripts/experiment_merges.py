"""Experiment (changes nothing): on the line finder's test pages (the same 18 pages and the
same holdout as train_line_finder), find lines with Kraken's default line finder and measure
them line by line against the fixed lines (segtrain.line_scores): as found, and after cutting
the lines that run across the gap between two columns (columns.split_across). Also what the
merged lines are (segtrain.merge_kinds). Numbers only, never text or images."""

import json
import tempfile
import time
from pathlib import Path

import modal

DATA = Path("/data")
CPU, MEMORY_MIB = 2.0, 4096
USD_PER_CORE_SEC, USD_PER_GIB_SEC = 0.0000131, 0.00000222
app = modal.App("maatik-experiment-merges")
image = (modal.Image.debian_slim(python_version="3.12")
         .uv_pip_install("torch==2.14.0", "torchvision==0.29.1", index_url="https://download.pytorch.org/whl/cpu")
         .uv_pip_install("kraken==7.2")
         .add_local_python_source("maatik_engine"))
volume = modal.Volume.from_name("maatik-data")
HOLDOUT = ["ms-20261130-72fe", "ms-20261202-5fbc"]


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=CPU, memory=MEMORY_MIB, timeout=3600)
def run() -> dict:
    from maatik_engine import columns, segtrain

    t0 = time.time()
    volume.reload()
    root = DATA / "manuscripts"
    _, test = segtrain.pages_for_training(root, HOLDOUT)
    raw_rows, split_rows, kinds, per_page = [], [], {}, []
    with tempfile.TemporaryDirectory() as tmp:
        for slug, n in test:
            page = json.loads((root / slug / "pages" / f"{n:04d}.json").read_text(encoding="utf-8"))
            img = root / slug / "pages" / page["image"]["file"]
            true = segtrain.training_lines(page)
            found = segtrain.segment_page(img, Path(tmp) / f"{slug}-{n}", None, "cpu")
            raw = segtrain.line_scores(true, found)
            mk = segtrain.merge_kinds(true, found)
            for k, v in mk.items():
                kinds.setdefault(slug, {}).setdefault(k, 0)
                kinds[slug][k] += v
            fake = {"image": page["image"], "lines": [dict(l, status="pending", source="engine") for l in found]}
            cut = columns.split_across(fake)
            after = segtrain.line_scores(true, fake["lines"])
            raw_rows.append(raw)
            split_rows.append(after)
            per_page.append({"slug": slug, "page": n, "lines": raw["lines"], "merged_raw": raw["merged"],
                             "merged_after_split": after["merged"], "right_raw": raw["right"],
                             "right_after_split": after["right"], "cut_by_columns": cut, **mk})
    secs = time.time() - t0
    usd = round(secs * (CPU * USD_PER_CORE_SEC + MEMORY_MIB / 1024 * USD_PER_GIB_SEC), 4)
    return {"raw": segtrain.add_scores(raw_rows), "with_column_split": segtrain.add_scores(split_rows),
            "merge_kinds": kinds, "pages": per_page, "seconds": round(secs, 1), "usd_estimate": usd}


@app.local_entrypoint()
def main():
    print("MERGES " + json.dumps(run.remote(), ensure_ascii=False))
