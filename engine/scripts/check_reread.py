"""Read-only: the lines whose box was changed in the editor and read again (reread-line runs).

For each reread of the last N days (default 5): who, when, which manuscript, page and line, and
for that line as it is now:
- how far the baseline, the outline and the words the engine read reach to the left (the end
  of a Hebrew line), in pixels and as a share of the line's width;
- how many characters the engine read against the approved/typed text (a reading much shorter
  than the text means the end of the line was not read);
- the line height, and how far the outline reaches below / above the baseline.
Also, per manuscript, how many lines had their box changed at all.
Runs inside Modal; prints numbers and ids only, never text or images.
Logs the run in /data/checks/runs.jsonl."""

import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import modal

DATA = Path("/data")
CPU, MEMORY_MIB = 0.25, 512
USD_PER_CORE_SEC, USD_PER_GIB_SEC = 0.0000131, 0.00000222
app = modal.App("maatik-check-reread")
image = modal.Image.debian_slim(python_version="3.12").add_local_python_source("maatik_engine")
volume = modal.Volume.from_name("maatik-data")


def _xs(pts):
    return [p[0] for p in pts] if pts else []


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=CPU, memory=MEMORY_MIB, timeout=600)
def check(days: int = 5) -> dict:
    t0 = time.time()
    volume.reload()
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    out = {"rereads": [], "per_manuscript": {}}
    for d in sorted((DATA / "manuscripts").iterdir()):
        runs = d / "runs.jsonl"
        if not runs.exists():
            continue
        recs = []
        for line in runs.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("kind") == "reread-line" and r.get("started_at", "") >= since and r.get("status"):
                recs.append(r)
        if not recs:
            continue
        pages = {}
        summary = {"rereads": len(recs), "failed": sum(r.get("status") != "ok" for r in recs),
                   "users": sorted({r.get("started_by") or "?" for r in recs}), "lines": len({(r["page"], r["line"]) for r in recs})}
        out["per_manuscript"][d.name] = summary
        seen = set()
        for r in sorted(recs, key=lambda r: r["started_at"], reverse=True):
            key = (r["page"], r["line"])
            if key in seen:
                continue
            seen.add(key)
            if r["page"] not in pages:
                p = d / "pages" / f"{r['page']:04d}.json"
                pages[r["page"]] = json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
            page = pages[r["page"]]
            line = next((l for l in (page or {}).get("lines", []) if l.get("id") == r["line"]), None)
            row = {"slug": d.name, "page": r["page"], "line": r["line"][-6:], "at": r["started_at"][:16],
                   "by": r.get("started_by"), "status": r.get("status"), "model": r.get("model"),
                   "seconds": r.get("seconds"), "words_read": r.get("words")}
            if line:
                bx, ox = _xs(line.get("baseline")), _xs(line.get("boundary"))
                wb = [w["box"] for w in line.get("words") or [] if w.get("box")]
                width = (max(ox) - min(ox)) if ox else 0
                if bx and ox and width:
                    row["outline_w"] = width
                    row["base_left_minus_outline_left"] = min(bx) - min(ox)
                    row["outline_right_minus_base_right"] = max(ox) - max(bx)
                    if wb:
                        row["words_left_minus_base_left"] = min(b[0] for b in wb) - min(bx)
                        row["words_left_gap_share"] = round((min(b[0] for b in wb) - min(ox)) / width, 3)
                    by = [p[1] for p in line["baseline"]]
                    oy = [p[1] for p in line["boundary"]]
                    row["outline_above_base"] = round(sum(by) / len(by) - min(oy))
                    row["outline_below_base"] = round(max(oy) - sum(by) / len(by))
                bl = line.get("baseline") or []
                if len(bl) >= 2:
                    row["base_rtl"] = bl[0][0] > bl[-1][0]
                    row["base_points"] = len(bl)
                row["outline_points"] = len(line.get("boundary") or [])
                text, eng = line.get("text") or "", line.get("engine_text") or ""
                row.update(status_line=line.get("status"), text_chars=len(text.replace(" ", "")),
                           engine_chars=len(eng.replace(" ", "")), text_is_engine=text == eng,
                           derived=bool(line.get("derived_from")))
            else:
                row["line_now"] = "gone"
            out["rereads"].append(row)
    # Baseline direction of every line, by where it came from (the engine, or a person's edit).
    dirs = {}
    for d in sorted((DATA / "manuscripts").iterdir()):
        for p in sorted((d / "pages").glob("*.json")) if (d / "pages").is_dir() else []:
            try:
                page = json.loads(p.read_text(encoding="utf-8"))
            except ValueError:
                continue
            for l in page.get("lines", []) if isinstance(page, dict) else []:
                bl = l.get("baseline") or [] if isinstance(l, dict) else []
                if len(bl) < 2:
                    continue
                kind = "manual" if l.get("source") == "manual" else ("derived" if l.get("derived_from") else "engine")
                k = f"{kind}:{'rtl' if bl[0][0] > bl[-1][0] else 'ltr'}"
                dirs[k] = dirs.get(k, 0) + 1
    out["baseline_directions"] = dirs
    secs = time.time() - t0
    usd = round(secs * (CPU * USD_PER_CORE_SEC + MEMORY_MIB / 1024 * USD_PER_GIB_SEC), 6)
    runs = DATA / "checks" / "runs.jsonl"
    runs.parent.mkdir(parents=True, exist_ok=True)
    with runs.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"kind": "check_reread", "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                             "seconds": round(secs, 1), "usd_estimate": usd}) + "\n")
    volume.commit()
    return {**out, "seconds": round(secs, 1), "usd_estimate": usd}


@app.local_entrypoint()
def main(days: int = 5):
    print("REREAD " + json.dumps(check.remote(days), ensure_ascii=False))
