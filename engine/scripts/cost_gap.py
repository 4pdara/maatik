"""Read-only: where the Modal money the engine does not log goes (15.12.2026). Prints, per hour of
this month, what the engine's runs.jsonl logged (runs, seconds, estimated dollars, by kind) as
JSON; the workflow prints Modal's own hourly bill beside it. Numbers only. Runs in Modal (a
quarter of a CPU for a few seconds)."""

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import modal

DATA = Path("/data")
app = modal.App("maatik-cost-gap")
image = modal.Image.debian_slim(python_version="3.12")
volume = modal.Volume.from_name("maatik-data")


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=0.25, memory=512, timeout=300)
def hourly() -> dict:
    t0 = time.time()
    volume.reload()
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    hours: dict = {}
    # The old logs (a line per run) and, since 15.12.2026, a file per run in runs.d/ beside them
    # (maatik_engine/runlog.py).
    texts = [line for f in sorted(set(DATA.glob("**/runs.jsonl"))) for line in f.read_text(encoding="utf-8").splitlines()]
    texts += [f.read_text(encoding="utf-8") for f in sorted(DATA.glob("**/runs.d/*.json"))]
    for line in texts:
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if r.get("status") == "started":
            continue
        usd = r.get("estimated_usd", r.get("usd_estimate", r.get("modal_usd")))
        secs = r.get("seconds")
        when = str(r.get("started_at") or r.get("at") or r.get("finished_at") or "")
        if not when.startswith(month) or usd is None:
            continue
        h = hours.setdefault(when[:13], {"runs": 0, "seconds": 0.0, "usd": 0.0, "kinds": {}})
        h["runs"] += 1
        h["seconds"] += float(secs or 0)
        h["usd"] += float(usd)
        k = r.get("kind") or "?"
        h["kinds"][k] = h["kinds"].get(k, 0) + 1
    for h in hours.values():
        h["seconds"], h["usd"] = round(h["seconds"], 1), round(h["usd"], 4)
    return {"hours": dict(sorted(hours.items())), "seconds": round(time.time() - t0, 1)}


@app.local_entrypoint()
def main():
    print("LOGGED " + json.dumps(hourly.remote(), ensure_ascii=False))
