"""Daily alerts (the owner, 16.12.2026: "alerts on spending and failures"). Reads Modal's bill
for yesterday and this month (bill files written by the workflow) and the engine's run log for
yesterday's failed runs (a quarter of a CPU for a few seconds in Modal). Prints a short summary;
exits 1 when something needs the owner's eye, so the workflow fails and opens an issue.

Limits: yesterday over DAY_USD, this month over MONTH_USD (Modal's usage limit is 42.50$), or
FAILED_RUNS failed runs or more yesterday."""

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import modal

DAY_USD, MONTH_USD, FAILED_RUNS = 2.0, 38.0, 3
DATA = Path("/data")
app = modal.App("maatik-check-alerts")
image = modal.Image.debian_slim(python_version="3.12")
volume = modal.Volume.from_name("maatik-data")


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=0.25, memory=512, timeout=300)
def failed_runs(day: str) -> dict:
    volume.reload()
    texts = [line for f in DATA.glob("**/runs.jsonl") for line in f.read_text(encoding="utf-8").splitlines()]
    texts += [f.read_text(encoding="utf-8") for f in DATA.glob("**/runs.d/*.json")]
    kinds: dict = {}
    for t in texts:
        try:
            r = json.loads(t)
        except ValueError:
            continue
        when = str(r.get("started_at") or r.get("at") or "")
        if when.startswith(day) and r.get("status") == "failed":
            k = r.get("kind") or "?"
            kinds[k] = kinds.get(k, 0) + 1
    return kinds


def total(path: str) -> tuple[float, dict]:
    rows = json.loads(Path(path).read_text(encoding="utf-8")) if Path(path).exists() else []
    by: dict = {}
    for r in rows:
        by[r.get("description") or "?"] = by.get(r.get("description") or "?", 0) + float(r.get("cost") or 0)
    return round(sum(by.values()), 2), {k: round(v, 2) for k, v in sorted(by.items(), key=lambda x: -x[1]) if v >= 0.01}


@app.local_entrypoint()
def main(day_bill: str = "day.json", month_bill: str = "month.json"):
    day = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")
    d_total, d_by = total(day_bill)
    m_total, _ = total(month_bill)
    fails = failed_runs.remote(day)
    problems = []
    if d_total > DAY_USD:
        problems.append(f"אתמול ({day}) Modal עלה {d_total}$, מעל {DAY_USD}$: {d_by}")
    if m_total > MONTH_USD:
        problems.append(f"החודש עד עכשיו {m_total}$, מעל {MONTH_USD}$ (התקרה ב-Modal 42.50$)")
    if sum(fails.values()) >= FAILED_RUNS:
        problems.append(f"אתמול נכשלו {sum(fails.values())} הרצות: {fails}")
    summary = f"אתמול {d_total}$ · החודש {m_total}$ · הרצות שנכשלו אתמול: {sum(fails.values())}"
    print("SUMMARY " + summary)
    for p in problems:
        print("ALERT " + p)
    Path("alert.txt").write_text("\n".join(problems), encoding="utf-8")
    sys.exit(1 if problems else 0)
