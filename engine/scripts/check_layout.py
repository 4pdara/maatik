"""Read-only: pages marked "the lines on this page are found right" (layout_checked), per
manuscript, with their line counts and training permission. These pages are what a line
finder (segmentation model) of our own would learn from. Also, for comparison, pages whose
lines a person changed (added, deleted, split, merged or reboxed) but did not mark.
Runs inside Modal; prints numbers and ids only, never text or images.
Logs the run in /data/checks/runs.jsonl."""

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import modal

DATA = Path("/data")
CPU, MEMORY_MIB = 0.25, 512
USD_PER_CORE_SEC, USD_PER_GIB_SEC = 0.0000131, 0.00000222
app = modal.App("maatik-check-layout")
image = modal.Image.debian_slim(python_version="3.12")
volume = modal.Volume.from_name("maatik-data")


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=CPU, memory=MEMORY_MIB, timeout=600)
def check() -> dict:
    t0 = time.time()
    volume.reload()
    out = {}
    tot = {"checked_pages": 0, "checked_lines": 0, "allowed_checked_pages": 0, "allowed_checked_lines": 0}
    for d in sorted((DATA / "manuscripts").iterdir()):
        mf = d / "manuscript.json"
        if not mf.exists():
            continue
        m = json.loads(mf.read_text(encoding="utf-8"))
        allowed = m.get("training_permission") in ("owner", "public")
        row = {"script_type": m.get("script_type"), "allowed": allowed, "pages": 0,
               "checked": [], "checked_lines": 0, "changed_not_checked": 0}
        for p in sorted((d / "pages").glob("*.json")):
            page = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(page, dict) or not isinstance(page.get("lines"), list):
                continue
            row["pages"] += 1
            n = int(p.stem)
            lines = [l for l in page["lines"] if isinstance(l, dict)]
            if page.get("layout_checked"):
                row["checked"].append(n)
                row["checked_lines"] += len(lines)
            elif page.get("removed_lines") or any(l.get("derived_from") or l.get("source") == "manual" for l in lines):
                row["changed_not_checked"] += 1
        if row["pages"]:
            out[d.name] = row
            tot["checked_pages"] += len(row["checked"])
            tot["checked_lines"] += row["checked_lines"]
            if allowed:
                tot["allowed_checked_pages"] += len(row["checked"])
                tot["allowed_checked_lines"] += row["checked_lines"]
    secs = time.time() - t0
    usd = round(secs * (CPU * USD_PER_CORE_SEC + MEMORY_MIB / 1024 * USD_PER_GIB_SEC), 6)
    runs = DATA / "checks" / "runs.jsonl"
    runs.parent.mkdir(parents=True, exist_ok=True)
    with runs.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"kind": "check_layout", "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                             "seconds": round(secs, 1), "usd_estimate": usd}) + "\n")
    volume.commit()
    return {"manuscripts": out, "total": tot, "seconds": round(secs, 1), "usd_estimate": usd}


@app.local_entrypoint()
def main():
    print("LAYOUT " + json.dumps(check.remote(), ensure_ascii=False))
