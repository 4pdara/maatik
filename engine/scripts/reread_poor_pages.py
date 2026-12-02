"""Read again, with the deployed engine, every page whose lines were found badly
(pagejson.poor_lines) and that nobody has worked on: e.g. strips of a page read before strips
were padded. Pages with human work are never touched (recognize keeps them). Prints numbers.
With --everything, every untouched page of the given manuscripts (comma-separated --slug),
e.g. after a change in how pages are read. Usage:
    modal run engine/scripts/reread_poor_pages.py [--slug SLUG[,SLUG]] [--everything] [--dry]"""

import json
from pathlib import Path

import modal

DATA = Path("/data")
app = modal.App("maatik-reread-poor")
image = (modal.Image.debian_slim(python_version="3.12").uv_pip_install("rapidfuzz==3.14.6")
         .add_local_python_source("maatik_engine"))
volume = modal.Volume.from_name("maatik-data")


def _untouched(page: dict | None) -> bool:
    return page is None or (not page.get("removed_lines")
                            and all(l["status"] == "pending" and l["source"] == "engine" for l in page["lines"]))


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=0.25, memory=512, timeout=300)
def survey(slug: str = "", everything: bool = False) -> dict:
    from maatik_engine.calibrate import load_json, page_numbers
    from maatik_engine.pagejson import poor_lines

    volume.reload()
    out = {}
    for d in sorted((DATA / "manuscripts").iterdir()):
        if not d.is_dir() or (slug and d.name not in slug.split(",")) or d.name.startswith("synthetic-"):
            continue
        rows = []
        for n in page_numbers(d):
            page = load_json(d / "pages" / f"{n:04d}.json")
            W = (page or {}).get("image", {}).get("width") or 1
            ws = sorted((max(p[0] for p in l["boundary"]) - min(p[0] for p in l["boundary"])) / W
                        for l in (page or {}).get("lines", []) if l.get("boundary"))
            rows.append({"page": n, "poor": poor_lines(page), "untouched": _untouched(page), "lines": len(ws),
                         "text_lines": sum(l.get("region") != "decoration" for l in (page or {}).get("lines", [])),
                         "median_width": round(ws[len(ws) // 2], 3) if ws else None,
                         "letters": sum(len((l.get("engine_text") or "").replace(" ", "")) for l in (page or {}).get("lines", []))})
        if everything:
            for r in rows:
                r["poor"] = True  # read every untouched page again
        if any(r["poor"] for r in rows):
            out[d.name] = rows
    return out


@app.local_entrypoint()
def main(slug: str = "", dry: bool = False, everything: bool = False):
    before = survey.remote(slug, everything)
    todo = [(s, r["page"]) for s, rows in before.items() for r in rows if r["poor"] and r["untouched"]]
    skipped = [(s, r["page"]) for s, rows in before.items() for r in rows if r["poor"] and not r["untouched"]]
    print("TODO " + json.dumps({"reread": todo, "has_work_kept": skipped}))
    if dry or not todo:
        return
    rec = modal.Function.from_name("maatik-engine", "recognize")
    calls = [rec.spawn(s, n, "active") for s, n in todo]
    failed = 0
    for c in calls:
        try:
            c.get(timeout=1800)
        except Exception:  # noqa: BLE001
            failed += 1
    after = survey.remote(slug, False)
    pages_after = {(s, r["page"]): r for s, rows in after.items() for r in rows}
    old = {(s, r["page"]): r for s, rows in before.items() for r in rows}
    report = []
    for key in todo:
        b = old[key]
        a = pages_after.get(key, {"lines": "?", "median_width": "?", "letters": "?", "poor": False})
        report.append({"ms": key[0], "page": key[1], "before": [b["lines"], b["median_width"], b["letters"]],
                       "after": [a["lines"], a["median_width"], a["letters"], a.get("text_lines")], "still_poor": a["poor"]})
    print("REREAD " + json.dumps({"failed": failed, "pages": report}))
