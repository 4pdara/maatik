"""Read-only: lines added by hand in the editor that the engine never read (source "manual",
nothing read), and what "cut and read" (reread_cut_lines, dry run: nothing is saved) does with
them now.
WRITE="slug/page,..." (only when the owner asked): on those pages only, the cut and the reading are
saved (not a dry run), as the editor does after "חסרה כאן שורה". Text someone typed and approved
lines are never changed. Only those pages are handled then.
For each line: the outline's area against the box drawn by the two clicks, how much of the
outline runs into the neighbouring lines before and after, how many words and characters the
engine read, and the character error rate against the text typed in the line, if any.
Prints numbers and ids only, never text or images. Each dry run is logged by the engine in the
manuscript's runs.jsonl (kind "reread-cut-lines-dry"). Uses the deployed engine (app "maatik-engine"), so run it after deploy-engine."""

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import modal

DATA = Path("/data")
CPU, MEMORY_MIB = 0.25, 512
LIMIT = int(os.environ.get("LIMIT", "12"))
WRITE = {w.strip() for w in os.environ.get("WRITE", "").split(",") if w.strip()}
app = modal.App("maatik-check-manual-lines")
image = modal.Image.debian_slim(python_version="3.12").uv_pip_install("shapely==2.1.2").add_local_python_source("maatik_engine")
volume = modal.Volume.from_name("maatik-data")


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=CPU, memory=MEMORY_MIB, timeout=600)
def find(limit: int) -> list[dict]:
    """Pages with hand-added lines that were never read, newest pages first."""
    volume.reload()
    found = []
    for d in sorted((DATA / "manuscripts").iterdir()):
        pages = d / "pages"
        if not pages.is_dir():
            continue
        for f in sorted(pages.glob("[0-9][0-9][0-9][0-9].json")):
            try:
                page = json.loads(f.read_text(encoding="utf-8"))
            except ValueError:
                continue
            manual = [l for l in page.get("lines", []) if l.get("source") == "manual" and not (l.get("engine_text") or "").strip()
                      and len(l.get("baseline") or []) >= 2 and not l.get("derived_from")]
            if manual:
                found.append({"ms": d.name, "page": int(f.stem), "revision": page["revision"], "mtime": f.stat().st_mtime,
                              "lines": manual, "all": page["lines"]})
    found.sort(key=lambda x: -x["mtime"])
    return found[:limit]


def cer(a: str, b: str) -> float | None:
    a, b = " ".join(a.split()), " ".join(b.split())
    if not b:
        return None
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return round(prev[-1] / len(b), 3)


@app.local_entrypoint()
def main():
    from shapely.geometry import Polygon

    t0 = time.time()
    reread = modal.Function.from_name("maatik-engine", "reread_cut_lines")
    poly = lambda pts: Polygon(pts).buffer(0)
    rows = []
    pages = find.remote(LIMIT if not WRITE else 10_000)
    if WRITE:
        pages = [p for p in pages if f"{p['ms']}/{p['page']}" in WRITE]
        print(f"WRITE: saving on {len(pages)} of {len(WRITE)} pages asked")
    for p in pages:
        order = {l["id"]: i + 1 for i, l in enumerate(sorted(p["all"], key=lambda l: l["order"]))}
        items = [{"id": l["id"], "baseline": l["baseline"]} for l in p["lines"]]
        try:
            r = reread.remote(p["ms"], p["page"], items, p["revision"], "check_manual_lines", dry_run=not WRITE)
        except Exception as e:  # noqa: BLE001
            rows.append({"ms": p["ms"], "page": p["page"], "error": str(e)[:300]})
            continue
        if r.get("status") != "ok":
            rows.append({"ms": p["ms"], "page": p["page"], "status": r.get("status")})
            continue
        got = {l["id"]: l for l in r["lines"]}
        for l in p["lines"]:
            n = got[l["id"]]
            before, after = poly(l["boundary"]), poly(n["boundary"])
            others = [poly(o["boundary"]) for o in p["all"] if o["id"] != l["id"] and len(o.get("boundary") or []) >= 3]
            into = lambda g: round(100 * sum(g.intersection(o).area for o in others) / max(g.area, 1), 1)
            rows.append({
                "ms": p["ms"], "page": p["page"], "line": order[l["id"]], "cut": l["id"] not in r["uncut"],
                "area_vs_drawn": round(after.area / max(before.area, 1), 2),
                "into_neighbours_pct_drawn": into(before), "into_neighbours_pct_cut": into(after),
                "words_read": len(n["words"]), "chars_read": len(n["engine_text"]),
                "chars_typed": len((l.get("text") or "").strip()), "status": l.get("status"),
                "cer_vs_typed": cer(n["engine_text"], l.get("text") or ""),
                "saved": bool(WRITE), "text_now_chars": len((n.get("text") or "").strip()),
            })
    secs = round(time.time() - t0, 1)
    print("MANUAL " + json.dumps({"rows": rows, "seconds": secs}, ensure_ascii=False))
