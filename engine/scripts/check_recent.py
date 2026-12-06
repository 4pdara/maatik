"""Read-only: what the last transcription uploads did. The transcription events of the last
three days (who, when, which manuscript and page), the stored files (date, size), the report
of the last upload, and, per page, how far each line's text is from what the engine read on it
(a line that got another line's text is far: over 60%). Runs inside Modal; prints numbers,
ids and file names only, never text or images. Logs the run in /data/checks/runs.jsonl."""

import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import modal

DATA = Path("/data")
CPU, MEMORY_MIB = 0.25, 512
USD_PER_CORE_SEC, USD_PER_GIB_SEC = 0.0000131, 0.00000222
app = modal.App("maatik-check-recent")
image = (modal.Image.debian_slim(python_version="3.12").uv_pip_install("rapidfuzz==3.14.6")
         .add_local_python_source("maatik_engine"))
volume = modal.Volume.from_name("maatik-data")


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=CPU, memory=MEMORY_MIB, timeout=600)
def check() -> dict:
    from maatik_engine.metrics import edit_distance, normalize

    t0 = time.time()
    volume.reload()
    since = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
    events = []
    for f in sorted((DATA / "activity").glob("*/*.jsonl")) if (DATA / "activity").is_dir() else []:
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if e.get("kind", "").startswith(("transcription", "pages_renumber")) and e.get("ts", "") >= since:
                events.append(e)
    events.sort(key=lambda e: e.get("ts", ""))
    out = {"events": events, "manuscripts": {}}
    for ms in sorted((DATA / "manuscripts").iterdir()):
        tdir = ms / "transcription"
        if not tdir.is_dir():
            continue
        m = json.loads((ms / "manuscript.json").read_text(encoding="utf-8"))
        files = [{"name": f.name, "bytes": f.stat().st_size} for f in sorted(tdir.glob("*")) if f.is_file()]
        pasted = sorted(int(f.stem) for f in (tdir / "pages").glob("*.txt")) if (tdir / "pages").is_dir() else []
        rep_path = ms / "reports" / "transcription.json"
        rep = json.loads(rep_path.read_text(encoding="utf-8")) if rep_path.exists() else {}
        pages = {}
        for f in sorted((ms / "pages").glob("[0-9][0-9][0-9][0-9].json")):
            pg = json.loads(f.read_text(encoding="utf-8"))
            rows = []
            for l in sorted(pg["lines"], key=lambda l: l["order"]):
                if l.get("region") != "main" or l.get("source") != "engine":
                    continue
                ref, hyp = normalize(l.get("text") or ""), normalize(l.get("engine_text") or "")
                cer = round(edit_distance(hyp, ref) / max(len(ref), 1), 2) if ref != hyp else 0.0
                rows.append([l["order"] + 1, l["status"][0], cer])
            pages[int(f.stem)] = {"revision": pg.get("revision"), "imported": pg.get("imported"),
                                  "far_lines": [r for r in rows if r[2] > 0.6], "lines": len(rows),
                                  "approved_far": sum(1 for r in rows if r[1] == "a" and r[2] > 0.6)}
        out["manuscripts"][ms.name] = {
            "name": m.get("name"), "files": files, "pasted_pages": pasted, "marks": m.get("transcription_marks"),
            "report": {k: rep.get(k) for k in ("at", "file", "by", "span", "page_order", "pages_absent", "pages_not_found",
                                                "pages_protected", "totals", "pages_written")},
            "report_pages": [{k: p.get(k) for k in ("page", "written", "protected", "approved", "suggested", "unmatched", "outside")}
                             for p in rep.get("pages", [])],
            "pages": pages}
    secs = time.time() - t0
    usd = round(secs * (CPU * USD_PER_CORE_SEC + MEMORY_MIB / 1024 * USD_PER_GIB_SEC), 6)
    runs = DATA / "checks" / "runs.jsonl"
    runs.parent.mkdir(parents=True, exist_ok=True)
    with runs.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"kind": "check_recent", "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                             "seconds": round(secs, 1), "usd_estimate": usd}) + "\n")
    volume.commit()
    return {**out, "seconds": round(secs, 1), "usd_estimate": usd}


@app.local_entrypoint()
def main():
    print("RECENT " + json.dumps(check.remote(), ensure_ascii=False))
