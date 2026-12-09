"""Experiment (reads only, changes nothing): why a line whose box was changed in the editor is
sometimes not read to its end.

Takes every line whose box was changed and read again in the last N days (reread-line runs)
and that has an approved text, and reads it again with the manuscript's current model in
several geometries, against the approved text:
- stored:     the outline and baseline it has now (what the editor shows);
- long_base:  the same outline, the baseline stretched at both ends to the outline's sides;
- band:       the stored baseline, with an even band around it as tall as the page's typical
              line (no cut by the neighbours' outlines);
- band_long:  both (the baseline to the outline's sides, and the even band around it);
- repoly:     the stretched baseline cut again by Kraken's polygonizer (as when the person
              drags the end of the baseline).
Prints, per geometry, CER against the approved text and how many lines read under 80% of the
characters; for all lines and for the lines read short now. Numbers only, never text or
images. Logs the run in /data/checks/runs.jsonl."""

import json
import statistics
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import modal

DATA = Path("/data")
CPU, MEMORY_MIB = 2.0, 4096
USD_PER_CORE_SEC, USD_PER_GIB_SEC = 0.0000131, 0.00000222
app = modal.App("maatik-experiment-reread")
image = (modal.Image.debian_slim(python_version="3.12")
         .uv_pip_install("torch==2.14.0", "torchvision==0.29.1", index_url="https://download.pytorch.org/whl/cpu")
         .uv_pip_install("kraken==7.2")
         .add_local_python_source("maatik_engine"))
volume = modal.Volume.from_name("maatik-data")
VARIANTS = ("stored", "long_base", "band", "band_long", "repoly")


def _height(l):
    ys = [p[1] for p in l["boundary"]]
    return max(ys) - min(ys)


def _long_base(l):
    """The baseline stretched at both ends, at the height of each end, to the outline's sides."""
    base = sorted(([int(x), int(y)] for x, y in l["baseline"]), key=lambda p: p[0])
    xs = [p[0] for p in l["boundary"]]
    lo, hi = min(xs), max(xs)
    if lo < base[0][0]:
        base.insert(0, [lo, base[0][1]])
    if hi > base[-1][0]:
        base.append([hi, base[-1][1]])
    return base[::-1]  # right to left, the writing direction


def _band(baseline, h):
    pts = sorted(baseline, key=lambda p: p[0])
    up, down = int(0.78 * h), int(0.32 * h)
    return [[x, max(0, y - up)] for x, y in pts] + [[x, y + down] for x, y in reversed(pts)]


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=CPU, memory=MEMORY_MIB, timeout=3600)
def run(days: int = 5) -> dict:
    from maatik_engine import shared
    from maatik_engine.calibrate import active_model_path
    from maatik_engine.metrics import edit_distance, normalize
    from maatik_engine.recognize import outline_from_baseline, reread_lines

    t0 = time.time()
    volume.reload()
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    rows = []
    for d in sorted((DATA / "manuscripts").iterdir()):
        runs = d / "runs.jsonl"
        if not runs.exists():
            continue
        want = {}
        for line in runs.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("kind") == "reread-line" and r.get("status") == "ok" and r.get("started_at", "") >= since:
                want.setdefault(r["page"], set()).add(r["line"])
        if not want:
            continue
        manuscript = json.loads((d / "manuscript.json").read_text(encoding="utf-8"))
        start, _ = shared.fallback(DATA / "models", manuscript, Path("/nonexistent-base"), "base")
        weights, _ = active_model_path(d, manuscript, start)
        if not Path(weights).exists():
            rows.append({"slug": d.name, "skipped": "no model on the volume"})
            continue
        for n, ids in sorted(want.items()):
            pf = d / "pages" / f"{n:04d}.json"
            if not pf.exists():
                continue
            page = json.loads(pf.read_text(encoding="utf-8"))
            img = d / "pages" / page["image"]["file"]
            body = [l for l in page["lines"] if len(l.get("baseline") or []) >= 2 and len(l.get("boundary") or []) >= 3]
            hs = sorted(_height(l) for l in body)
            typical = hs[len(hs) // 2] if hs else 120
            targets = [l for l in body if l["id"] in ids and l.get("status") == "approved" and (l.get("text") or "").strip()]
            if not targets:
                continue
            fake = []
            for l in targets:
                lb = _long_base(l)
                others = [o["baseline"] for o in body if o["id"] != l["id"]]
                repoly = outline_from_baseline(img, lb, others)
                geos = {"stored": (l["baseline"], l["boundary"]), "long_base": (lb, l["boundary"]),
                        "band": (l["baseline"], _band(l["baseline"], typical)), "band_long": (lb, _band(lb, typical))}
                if repoly:
                    geos["repoly"] = (lb, repoly)
                for v, (b, poly) in geos.items():
                    fake.append(dict(l, id=f"{l['id']}__{v}", baseline=[list(map(int, p)) for p in b],
                                     boundary=[list(map(int, p)) for p in poly]))
            sub = dict(page, lines=fake)
            with tempfile.TemporaryDirectory() as tmp:
                got = reread_lines(sub, [f["id"] for f in fake], img, Path(weights), Path(tmp), threads=int(CPU))
            for l in targets:
                text = normalize(l["text"])
                row = {"slug": d.name, "page": n, "chars": len(text.replace(" ", "")),
                       "stored_height": _height(l), "typical_height": typical}
                for v in VARIANTS:
                    words = got.get(f"{l['id']}__{v}")
                    if words is None:
                        continue
                    read = normalize(" ".join(w["text"] for w in words))
                    row[v] = {"cer": round(edit_distance(read, text) / max(len(text), 1), 4),
                              "ratio": round(len(read.replace(" ", "")) / max(len(text.replace(" ", "")), 1), 3)}
                rows.append(row)

    lines = [r for r in rows if "stored" in r]
    short = [r for r in lines if r["stored"]["ratio"] < 0.8]

    def agg(rs):
        out = {"lines": len(rs)}
        for v in VARIANTS:
            have = [r[v] for r in rs if v in r]
            if have:
                out[v] = {"n": len(have), "cer_mean": round(statistics.mean(h["cer"] for h in have), 4),
                          "cer_median": round(statistics.median(h["cer"] for h in have), 4),
                          "read_under_80pct": sum(h["ratio"] < 0.8 for h in have),
                          "better_than_stored": sum(r[v]["cer"] < r["stored"]["cer"] - 0.02 for r in rs if v in r),
                          "worse_than_stored": sum(r[v]["cer"] > r["stored"]["cer"] + 0.02 for r in rs if v in r)}
        return out

    result = {"all": agg(lines), "short_now": agg(short),
              "by_manuscript": {s: agg([r for r in lines if r["slug"] == s]) for s in sorted({r["slug"] for r in lines})},
              "short_rows": [{k: r[k] for k in ("slug", "page", "chars", "stored_height", "typical_height", *[v for v in VARIANTS if v in r])}
                             for r in short],
              "skipped": [r for r in rows if "skipped" in r]}
    secs = time.time() - t0
    usd = round(secs * (CPU * USD_PER_CORE_SEC + MEMORY_MIB / 1024 * USD_PER_GIB_SEC), 4)
    runs = DATA / "checks" / "runs.jsonl"
    runs.parent.mkdir(parents=True, exist_ok=True)
    with runs.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"kind": "experiment_reread", "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                             "seconds": round(secs, 1), "usd_estimate": usd}) + "\n")
    volume.commit()
    return {**result, "seconds": round(secs, 1), "usd_estimate": usd}


@app.local_entrypoint()
def main(days: int = 5):
    print("EXPERIMENT " + json.dumps(run.remote(days), ensure_ascii=False))
