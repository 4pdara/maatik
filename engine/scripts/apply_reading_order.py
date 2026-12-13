"""Put the lines of existing pages in the reading order of the current rule
(layout.reading_order, 13.12.2026: columns, windows, broken rows, no-fold spreads). The owner
asked for it ("תסדר ותתקן כל מה שצריך", 13.12.2026).

Only the order changes: no text, status or geometry. A page is changed only when the approved
main lines keep their order among themselves (the proofreader may have put them in order by
hand); a page where approved lines would move is listed and left as it is. The old order of
every changed page is kept under manuscripts/<slug>/backup/reading-order-<time>.json. With
--dry-run nothing is written. Prints numbers only.

    modal run engine/scripts/apply_reading_order.py [--dry-run] [--slug ms-...]
"""

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import modal

DATA = Path("/data")
app = modal.App("maatik-apply-reading-order")
image = modal.Image.debian_slim(python_version="3.12").add_local_python_source("maatik_engine")
volume = modal.Volume.from_name("maatik-data")
CPU, MEMORY_MIB = 0.5, 1024
USD_PER_CORE_SEC, USD_PER_GIB_SEC = 0.0000131, 0.00000222


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=CPU, memory=MEMORY_MIB, timeout=1800)
def run(dry_run: bool, only: str = "") -> dict:
    from maatik_engine.layout import reading_order

    t0 = time.time()
    volume.reload()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    out, totals = {}, {"pages": 0, "changed": 0, "lines_moved": 0, "skipped_approved_move": 0}
    for ms in sorted((DATA / "manuscripts").iterdir()):
        if not ms.is_dir() or (only and ms.name != only) or ms.name.startswith("synthetic"):
            continue
        rows, backup = [], {}
        for f in sorted((ms / "pages").glob("[0-9][0-9][0-9][0-9].json")):
            try:
                pg = json.loads(f.read_text(encoding="utf-8"))
            except ValueError:
                continue
            totals["pages"] += 1
            old = sorted(pg["lines"], key=lambda l: l["order"])
            new = reading_order(old)
            if [l["id"] for l in new] == [l["id"] for l in old]:
                continue
            appr = lambda seq: [l["id"] for l in seq if l.get("status") == "approved" and l.get("region") == "main"]
            moved = sum(a["id"] != b["id"] for a, b in zip(old, new))
            n = int(f.stem)
            if appr(old) != appr(new):
                rows.append({"page": n, "moved": moved, "skipped": "approved lines would change order"})
                totals["skipped_approved_move"] += 1
                continue
            rows.append({"page": n, "moved": moved})
            totals["changed"] += 1
            totals["lines_moved"] += moved
            backup[str(n)] = {"revision": pg["revision"], "order": [l["id"] for l in old]}
            if not dry_run:
                for k, l in enumerate(new):
                    l["order"] = k
                pg["lines"] = new
                pg["revision"] += 1
                f.write_text(json.dumps(pg, ensure_ascii=False), encoding="utf-8")
        if backup and not dry_run:
            (ms / "backup").mkdir(exist_ok=True)
            (ms / "backup" / f"reading-order-{stamp}.json").write_text(json.dumps(backup), encoding="utf-8")
        if rows:
            out[ms.name] = rows
    secs = time.time() - t0
    record = {"kind": "apply_reading_order", "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "dry_run": dry_run, "seconds": round(secs, 1),
              "estimated_usd": round(secs * (CPU * USD_PER_CORE_SEC + MEMORY_MIB / 1024 * USD_PER_GIB_SEC), 5), **totals}
    (DATA / "checks").mkdir(exist_ok=True)
    with (DATA / "checks" / "runs.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record) + "\n")
    volume.commit()
    return {"totals": totals, "dry_run": dry_run, "manuscripts": out}


@app.local_entrypoint()
def main(dry_run: bool = False, slug: str = ""):
    print("ORDER " + json.dumps(run.remote(dry_run, slug), ensure_ascii=False))
