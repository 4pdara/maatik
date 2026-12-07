"""Read-only: how much proofreading each manuscript took, and how much the proofreader changed.

Per manuscript and per user, from the activity log (all of it) and the page files:
- active minutes in the editor (one per user per minute of real work), pages saved,
  lines approved / corrected in the editor;
- minutes per page and lines approved per hour;
- on lines approved in the editor (not by a transcription import), how far the engine's
  reading was from the approved text (CER / WER), and how many lines needed no change.
Runs inside Modal; prints numbers, page numbers and ids only, never text or images.
Logs the run in /data/checks/runs.jsonl."""

import json
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import modal

DATA = Path("/data")
CPU, MEMORY_MIB = 0.25, 512
USD_PER_CORE_SEC, USD_PER_GIB_SEC = 0.0000131, 0.00000222
app = modal.App("maatik-check-proofreading")
image = modal.Image.debian_slim(python_version="3.12").add_local_python_source("maatik_engine")
volume = modal.Volume.from_name("maatik-data")


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=CPU, memory=MEMORY_MIB, timeout=600)
def check() -> dict:
    from maatik_engine.metrics import edit_distance, normalize

    t0 = time.time()
    volume.reload()

    minutes = defaultdict(set)            # (slug, user) -> minutes
    page_minutes = defaultdict(set)       # (slug, page) -> user-minutes
    saves = defaultdict(lambda: defaultdict(int))
    days = defaultdict(set)
    for f in sorted((DATA / "activity").glob("*/*.jsonl")) if (DATA / "activity").is_dir() else []:
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            slug, user, ts = e.get("slug"), e.get("user"), e.get("ts", "")
            if not slug or not user:
                continue
            if e.get("kind") == "active":
                minutes[(slug, user)].add(ts[:16])
                if e.get("page") is not None:
                    page_minutes[(slug, e["page"])].add((user, ts[:16]))
                days[slug].add(ts[:10])
            elif e.get("kind") == "save":
                c = e.get("changes") or {}
                s = saves[(slug, user)]
                s["saves"] += 1
                for k in ("approved", "corrected", "edited", "added", "deleted"):
                    s[k] += c.get(k, 0)

    out = {}
    root = DATA / "manuscripts"
    for d in sorted(root.iterdir()) if root.is_dir() else []:
        mpath = d / "manuscript.json"
        if not mpath.exists():
            continue
        m = json.loads(mpath.read_text(encoding="utf-8"))
        slug = d.name
        pages_total = pages_editor = pages_import_only = 0
        lines_total = approved_total = 0
        ed = {"lines": 0, "unchanged": 0, "chars": 0, "char_err": 0, "words": 0, "word_err": 0}
        for p in sorted((d / "pages").glob("*.json")):
            page = json.loads(p.read_text(encoding="utf-8"))
            # Only page files (a page JSON has a list of line objects); other JSON here is skipped.
            if not isinstance(page, dict) or not isinstance(page.get("lines"), list):
                continue
            pages_total += 1
            lines = [l for l in page["lines"] if isinstance(l, dict)]
            lines_total += len(lines)
            approved = [l for l in lines if l.get("status") == "approved" and (l.get("text") or "").strip()]
            approved_total += len(approved)
            imp = page.get("imported") or {}
            import_only = imp.get("revision") == page.get("revision")
            if import_only:
                pages_import_only += 1
                continue
            if approved:
                pages_editor += 1
            for l in approved:
                if l.get("source") != "engine" or l.get("engine_text") is None:
                    continue
                a, b = normalize(l["engine_text"]), normalize(l["text"])
                ed["lines"] += 1
                ed["unchanged"] += a == b
                ed["chars"] += len(b)
                ed["char_err"] += edit_distance(a, b)
                aw, bw = a.split(), b.split()
                ed["words"] += len(bw)
                ed["word_err"] += edit_distance(aw, bw)
        users = sorted({u for (s, u) in minutes if s == slug} | {u for (s, u) in saves if s == slug})
        per_user = {}
        for u in users:
            mins = len(minutes.get((slug, u), ()))
            s = saves.get((slug, u), {})
            per_user[u] = {"active_minutes": mins, **{k: s.get(k, 0) for k in
                           ("saves", "approved", "corrected", "edited", "added", "deleted")},
                           "approved_per_hour": round(s.get("approved", 0) / (mins / 60), 1) if mins >= 15 else None}
        all_min = sum(v["active_minutes"] for v in per_user.values())
        all_appr = sum(v["approved"] for v in per_user.values())
        worked_pages = sorted({pg for (s, pg) in page_minutes if s == slug})
        out[slug] = {
            "name_len": len(m.get("name") or ""), "script_type": m.get("script_type"),
            "active_model": m.get("active_model"),
            "pages": pages_total, "lines": lines_total, "approved": approved_total,
            "pages_import_only": pages_import_only, "pages_with_editor_approvals": pages_editor,
            "pages_with_activity": len(worked_pages),
            "minutes_per_active_page": round(all_min / len(worked_pages), 1) if worked_pages else None,
            "active_minutes": all_min, "approved_in_editor": all_appr,
            "approved_per_hour": round(all_appr / (all_min / 60), 1) if all_min >= 15 else None,
            "work_days": len(days.get(slug, ())),
            "engine_vs_approved_editor_lines": {
                **ed, "cer": round(ed["char_err"] / ed["chars"], 4) if ed["chars"] else None,
                "wer": round(ed["word_err"] / ed["words"], 4) if ed["words"] else None},
            "per_user": per_user,
        }

    secs = time.time() - t0
    usd = round(secs * (CPU * USD_PER_CORE_SEC + MEMORY_MIB / 1024 * USD_PER_GIB_SEC), 6)
    runs = DATA / "checks" / "runs.jsonl"
    runs.parent.mkdir(parents=True, exist_ok=True)
    with runs.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"kind": "check_proofreading", "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                             "seconds": round(secs, 1), "usd_estimate": usd}) + "\n")
    volume.commit()
    return {"manuscripts": out, "seconds": round(secs, 1), "usd_estimate": usd}


@app.local_entrypoint()
def main():
    print("PROOF " + json.dumps(check.remote(), ensure_ascii=False))
