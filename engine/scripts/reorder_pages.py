"""Put the lines of pages already in the system in reading order (the rule of 13.12.2026:
right column before left, a window before the text beside it), the same as the editor's
"סדר לפי הטורים" button on each page. The owner chose, 14.12.2026: all pages whose order
changes, approved lines included.

Only the order of the lines changes, never their text, status or outline: the run checks
that every line keeps all its fields except "order" and stops a page that would differ.
Before a page is written, its file is copied to /data/backups/reorder-<time>/<slug>/NNNN.json,
so a page can be put back. Prints one line per page that changes (ids and counts only).

    modal run engine/scripts/reorder_pages.py              # dry run: nothing is written
    modal run engine/scripts/reorder_pages.py --apply      # write the pages that change
    modal run engine/scripts/reorder_pages.py --slugs a,b  # only those manuscripts
"""

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import modal

DATA = Path("/data")
app = modal.App("maatik-reorder-pages")
image = modal.Image.debian_slim(python_version="3.12").add_local_python_source("maatik_engine")
volume = modal.Volume.from_name("maatik-data")


def _moved(before: list[str], after: list[str]) -> set[str]:
    """Ids that moved: those outside the longest run kept in the same order."""
    pos = {x: i for i, x in enumerate(before)}
    seq = [pos[x] for x in after]
    import bisect
    tails, idx, prev = [], [], [-1] * len(seq)
    for i, v in enumerate(seq):
        k = bisect.bisect_left(tails, v)
        if k == len(tails):
            tails.append(v); idx.append(i)
        else:
            tails[k] = v; idx[k] = i
        prev[i] = idx[k - 1] if k else -1
    keep, i = set(), idx[-1] if idx else -1
    while i >= 0:
        keep.add(after[i]); i = prev[i]
    return set(after) - keep


def _same_but_order(a: dict, b: dict) -> bool:
    return {k: v for k, v in a.items() if k != "order"} == {k: v for k, v in b.items() if k != "order"}


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=1, memory=1024, timeout=900)
def reorder(apply: bool, slugs: list[str]) -> dict:
    from copy import deepcopy

    from maatik_engine.layout import reading_order

    t0 = time.time()
    volume.reload()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    backup = DATA / "backups" / f"reorder-{stamp}"
    out = {"pages": 0, "changed": [], "skipped": [], "written": 0, "backup": str(backup)}
    for d in sorted((DATA / "manuscripts").iterdir()):
        if not d.is_dir() or (slugs and d.name not in slugs) or not (d / "pages").is_dir():
            continue
        for pj in sorted((d / "pages").glob("[0-9][0-9][0-9][0-9].json")):
            raw = pj.read_text(encoding="utf-8")
            pg = json.loads(raw)
            out["pages"] += 1
            old = sorted(pg["lines"], key=lambda l: l["order"])
            new = reading_order(deepcopy(old))
            before = [l["id"] for l in old]
            after = [l["id"] for l in new]
            if before == after:
                continue
            olds = {l["id"]: l for l in old}
            if sorted(before) != sorted(after) or not all(_same_but_order(olds[l["id"]], l) for l in new):
                out["skipped"].append({"page": f"{d.name}/{int(pj.stem)}", "why": "lines differ beyond order"})
                continue
            moved = _moved(before, after)
            approved = sum(1 for l in new if l["id"] in moved and l.get("status") == "approved")
            rec = {"page": f"{d.name}/{int(pj.stem)}", "lines": len(after), "moved": len(moved),
                   "approved_moved": approved, "revision": pg.get("revision")}
            out["changed"].append(rec)
            if apply:
                # Read again just before writing: an edit saved since would win.
                if pj.read_text(encoding="utf-8") != raw:
                    out["skipped"].append({"page": rec["page"], "why": "saved meanwhile"})
                    continue
                (backup / d.name).mkdir(parents=True, exist_ok=True)
                (backup / d.name / pj.name).write_text(raw, encoding="utf-8")
                pg["lines"] = new
                pg["revision"] = pg.get("revision", 0) + 1
                tmp = pj.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(pg, ensure_ascii=False, indent=1), encoding="utf-8")
                tmp.replace(pj)
                out["written"] += 1
    secs = time.time() - t0
    runs = DATA / "checks" / "runs.jsonl"
    runs.parent.mkdir(parents=True, exist_ok=True)
    with runs.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"kind": "reorder_pages", "apply": apply, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                             "pages": out["pages"], "changed": len(out["changed"]), "written": out["written"],
                             "seconds": round(secs, 1), "usd_estimate": round(secs * 0.0000131, 6)}) + "\n")
    volume.commit()
    out["seconds"] = round(secs, 1)
    return out


@app.local_entrypoint()
def main(apply: bool = False, slugs: str = ""):
    out = reorder.remote(apply, [s for s in slugs.split(",") if s.strip()])
    for rec in out["changed"]:
        print("CHANGE", json.dumps(rec, ensure_ascii=False))
    for rec in out["skipped"]:
        print("SKIP", json.dumps(rec, ensure_ascii=False))
    print("SUMMARY", json.dumps({k: (len(v) if isinstance(v, list) else v) for k, v in out.items()}, ensure_ascii=False))
