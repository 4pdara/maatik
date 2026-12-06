"""Read-only: every folder under /data/manuscripts, with what is in it (numbers, names and
dates only): name, created, pages, scans, transcription files, models. To find manuscripts
that are empty and where they came from. Runs in Modal; logs the run in runs.jsonl."""

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import modal

DATA = Path("/data")
app = modal.App("maatik-check-manuscripts")
image = modal.Image.debian_slim(python_version="3.12")
volume = modal.Volume.from_name("maatik-data")


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=0.25, memory=512, timeout=300)
def check() -> dict:
    t0 = time.time()
    volume.reload()
    rows = []
    for d in sorted((DATA / "manuscripts").iterdir()):
        mj = d / "manuscript.json"
        m = json.loads(mj.read_text(encoding="utf-8")) if mj.exists() else None
        files = [p for p in d.rglob("*") if p.is_file()]
        rows.append({
            "slug": d.name, "is_dir": d.is_dir(), "has_manuscript_json": m is not None,
            "name": (m or {}).get("name"), "created_at": (m or {}).get("created_at"), "created_by": (m or {}).get("created_by"),
            "same_as": (m or {}).get("same_as"), "keys": sorted((m or {}).keys()),
            "folder_mtime": datetime.fromtimestamp(d.stat().st_mtime, timezone.utc).isoformat(timespec="seconds"),
            "scans": len(list((d / "pages").glob("[0-9][0-9][0-9][0-9].jpg"))) if (d / "pages").is_dir() else 0,
            "pages_json": len(list((d / "pages").glob("[0-9][0-9][0-9][0-9].json"))) if (d / "pages").is_dir() else 0,
            "files": len(files), "subfolders": sorted({p.relative_to(d).parts[0] for p in files if len(p.relative_to(d).parts) > 1}),
            "top_files": sorted(p.name for p in d.iterdir() if p.is_file()),
        })
    secs = time.time() - t0
    runs = DATA / "checks" / "runs.jsonl"
    runs.parent.mkdir(parents=True, exist_ok=True)
    with runs.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"kind": "check_manuscripts", "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                             "seconds": round(secs, 1), "usd_estimate": round(secs * 0.0000044, 6)}) + "\n")
    volume.commit()
    return {"rows": rows}


@app.local_entrypoint()
def main():
    print("MSS " + json.dumps(check.remote(), ensure_ascii=False))

