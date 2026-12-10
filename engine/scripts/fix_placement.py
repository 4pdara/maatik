"""Split the uploaded transcription over one manuscript's pages again with the current
alignment (lines placed by where their reading is in the file, columns read apart, text of
another line held back: transcription.py, 09.12.2026), and fix the waiting lines that need it.

Per page, a stored line changes only if it is waiting (not approved), came from the engine, and
now has text of another line (far from what the engine read: placement.far), shows what the
engine read, or would get text clearly closer to what the engine read (by a tenth of its length). Approved lines and lines whose text is close to the reading (right, or typed by
the proofreader) are never touched. With --dry-run nothing is written. Prints numbers only.

    modal run engine/scripts/fix_placement.py --slug ms-... [--dry-run]
"""

import copy
import json
from pathlib import Path

import modal

DATA = Path("/data")
app = modal.App("maatik-fix-placement")
image = (modal.Image.debian_slim(python_version="3.12")
         .uv_pip_install("rapidfuzz==3.14.6", "python-docx==1.2.0")
         .add_local_python_source("maatik_engine"))
volume = modal.Volume.from_name("maatik-data")


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=1.0, memory=2048, timeout=3600)
def run(slug: str, dry_run: bool) -> dict:
    from maatik_engine import placement
    from maatik_engine import transcription as tr
    from maatik_engine.calibrate import load_json, page_numbers
    from maatik_engine.metrics import edit_distance, normalize

    volume.reload()
    ms = DATA / "manuscripts" / slug
    files = [f for f in sorted((ms / "transcription").glob("*")) if f.is_file()]
    if not files:
        return {"error": "no transcription"}
    rep = load_json(ms / "reports" / "transcription.json", {}) or {}
    skip = frozenset((rep.get("transcription") or {}).get("skipped") or [])
    marks = (load_json(ms / "manuscript.json", {}) or {}).get("transcription_marks")
    text = tr.read_file(files[-1].read_bytes(), files[-1].name)
    stored = {n: load_json(ms / "pages" / f"{n:04d}.json") for n in page_numbers(ms)}
    stored = {n: p for n, p in stored.items() if p}
    rows, totals = [], {"lines_changed": 0, "wrong_before": 0, "wrong_after": 0, "held_back": 0, "approved_new": 0}
    for n, page in stored.items():
        if (ms / "transcription" / "pages" / f"{n:04d}.txt").exists():
            continue  # a page whose own text was pasted: realign from that, in the editor
        pages = [(m, copy.deepcopy(p)) for m, p in stored.items()]
        tr.realign_page(pages, text, n, skip=skip, marks=marks)
        new = {l["id"]: l for l in dict(pages)[n]["lines"]}
        before = placement.page_report(page)
        changed = 0
        for l in page["lines"]:
            nl = new.get(l["id"])
            if (nl is None or l.get("status") == "approved" or l.get("source") != "engine"
                    or l.get("region") != "main" or not l.get("engine_text")):
                continue
            wrong = placement.far(l.get("text") or "", l["engine_text"])
            # Also a waiting line whose new text is clearly closer to what the engine read
            # (by a tenth of the line's length): the old split
            # added words of the next line or of the other column (10.12.2026).
            e = normalize(l["engine_text"])
            # (Not when the new text is only what the engine read: that is "closer" by itself.)
            closer = bool(e) and nl["text"] != l["engine_text"] and (edit_distance(e, normalize(l.get("text") or "")) - edit_distance(e, normalize(nl["text"]))) >= 0.1 * len(e)
            if not (wrong or closer or l.get("text") == l["engine_text"]):
                continue
            if (nl["text"], nl["status"], bool(nl.get("unplaced"))) == (l["text"], l["status"], bool(l.get("unplaced"))):
                continue
            l["text"], l["status"] = nl["text"], nl["status"]
            for k in ("likely", "unplaced"):
                if nl.get(k):
                    l[k] = True
                else:
                    l.pop(k, None)
            totals["approved_new"] += nl["status"] == "approved"
            changed += 1
        after = placement.page_report(page)
        held = sum(bool(l.get("unplaced")) for l in page["lines"])
        totals["wrong_before"] += before["suspect"]
        totals["wrong_after"] += after["suspect"] - held
        totals["held_back"] += held
        totals["lines_changed"] += changed
        rows.append({"page": n, "changed": changed, "suspect_before": before["suspect"],
                     "wrong_after": after["suspect"] - held, "held_back": held, "off_after": after["off"]})
        if changed and not dry_run:
            volume.reload()
            cur = load_json(ms / "pages" / f"{n:04d}.json")
            if cur and cur["revision"] == page["revision"]:
                page["revision"] += 1
                (ms / "pages" / f"{n:04d}.json").write_text(json.dumps(page, ensure_ascii=False), encoding="utf-8")
            else:
                rows[-1]["skipped_changed_meanwhile"] = True
    if not dry_run:
        volume.commit()
    return {"slug": slug, "dry_run": dry_run, "totals": totals, "pages": rows}


@app.local_entrypoint()
def main(slug: str, dry_run: bool = False):
    print("FIX " + json.dumps(run.remote(slug, dry_run), ensure_ascii=False))
