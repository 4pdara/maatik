"""Read-only: what each kind of engine run costs, from the runs.jsonl logs (every run is logged
with its duration and estimated cost, CLAUDE.md rule 2). Per kind: how many runs, the median
and total seconds and estimated dollars, this month and in all. Numbers only. Runs in Modal."""

import json
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

import modal

DATA = Path("/data")
app = modal.App("maatik-check-costs")
image = modal.Image.debian_slim(python_version="3.12")
volume = modal.Volume.from_name("maatik-data")


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=0.25, memory=512, timeout=300)
def check() -> dict:
    t0 = time.time()
    volume.reload()
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    by = {}
    for f in list((DATA / "manuscripts").glob("*/runs.jsonl")) + list(DATA.glob("**/runs.jsonl")):
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            kind = r.get("kind") or "?"
            usd = r.get("estimated_usd", r.get("usd_estimate"))
            secs = r.get("seconds")
            when = str(r.get("started_at") or r.get("at") or "")
            if usd is None or secs is None:
                continue
            k = by.setdefault(kind, {"all": [], "month": []})
            k["all"].append((secs, usd))
            if when.startswith(month):
                k["month"].append((secs, usd))
    seen = set()
    out = {}
    for kind, v in by.items():
        row = {}
        for span in ("all", "month"):
            xs = v[span]
            if xs:
                row[span] = {"runs": len(xs), "median_seconds": round(statistics.median(s for s, _ in xs), 1),
                             "median_usd": round(statistics.median(u for _, u in xs), 5),
                             "total_usd": round(sum(u for _, u in xs), 3)}
        out[kind] = row
    return {"kinds": out, "seconds": round(time.time() - t0, 1)}


@app.local_entrypoint()
def main():
    print("COSTS " + json.dumps(check.remote(), ensure_ascii=False))
