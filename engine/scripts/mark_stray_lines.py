"""Apply the stray-mark rule (pagejson.mark_stray_lines: pieces of signatures, flourishes and
blots) to pages already read, without reading them again: it needs only the boxes and the
letters already in the page JSON. Pages with human work are never touched. Prints numbers only.
Usage:
    modal run engine/scripts/mark_stray_lines.py --slug SLUG[,SLUG] [--dry]"""

import json
from pathlib import Path

import modal

DATA = Path("/data")
app = modal.App("maatik-mark-stray")
image = (modal.Image.debian_slim(python_version="3.12").uv_pip_install("rapidfuzz==3.14.6")
         .add_local_python_source("maatik_engine"))
volume = modal.Volume.from_name("maatik-data")


def _untouched(page: dict) -> bool:
    return not page.get("removed_lines") and all(l["status"] == "pending" and l["source"] == "engine"
                                                 for l in page["lines"])


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=0.25, memory=512, timeout=300)
def mark(slugs: str, dry: bool) -> list:
    from maatik_engine.calibrate import load_json, page_numbers, save_json
    from maatik_engine.layout import reading_order
    from maatik_engine.pagejson import mark_stray_lines

    volume.reload()
    out = []
    for slug in slugs.split(","):
        d = DATA / "manuscripts" / slug
        row = {"slug": slug, "pages": 0, "pages_changed": 0, "marked": 0, "kept_has_work": 0, "per_page": {}}
        for n in page_numbers(d):
            f = d / "pages" / f"{n:04d}.json"
            page = load_json(f)
            row["pages"] += 1
            if not _untouched(page):
                row["kept_has_work"] += 1
                continue
            before = sum(l.get("region") != "decoration" for l in page["lines"])
            k = mark_stray_lines(page["lines"], float(page["image"]["width"]))
            if not k:
                continue
            row["marked"] += k
            row["pages_changed"] += 1
            row["per_page"][n] = [before, before - k]
            if not dry:
                page["lines"] = reading_order(page["lines"])
                page["revision"] = int(page.get("revision") or 0) + 1
                save_json(f, page)
        out.append(row)
    if not dry:
        volume.commit()
    return out


@app.local_entrypoint()
def main(slug: str, dry: bool = False):
    for r in mark.remote(slug, dry):
        print("STRAY " + json.dumps(r))
