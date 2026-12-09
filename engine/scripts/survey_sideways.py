"""Read-only survey (plus, with --fix-page, one page read for sideways writing through the
deployed engine): for every page of every manuscript, the share of its ink in blocks no
line covers (maatik_engine.sideways.uncovered), and where those blocks are. Numbers only."""

import json
from pathlib import Path

import modal

DATA = Path("/data")
app = modal.App("maatik-survey-sideways")
image = (modal.Image.debian_slim(python_version="3.12").uv_pip_install("numpy==2.3.5", "pillow==12.0.0")
         .add_local_python_source("maatik_engine"))
volume = modal.Volume.from_name("maatik-data")


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=2.0, memory=4096, timeout=3600)
def survey(fix_slug: str = "", fix_page: int = 0, try_all: bool = False) -> dict:
    from maatik_engine.sideways import speck_areas

    out = {}
    if fix_slug:
        out["fix"] = modal.Function.from_name("maatik-engine", "read_sideways").remote(fix_slug, fix_page, "claude-session")
    volume.reload()
    rows = []
    for d in sorted((DATA / "manuscripts").iterdir()):
        for p in sorted((d / "pages").glob("*.json")) if (d / "pages").is_dir() else []:
            pg = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(pg, dict) or not pg.get("lines") or not (pg.get("image") or {}).get("file"):
                continue
            img = d / "pages" / pg["image"]["file"]
            if not img.exists():
                continue
            areas = speck_areas(pg)
            rows.append({"slug": d.name, "page": int(p.stem), "areas": [a["box"] + [a["specks"]] for a in areas[:3]],
                         "specks": sum(1 for l in pg["lines"] if l.get("region") == "decoration"),
                         "margin_lines": sum(1 for l in pg["lines"] if l.get("region") == "margin"),
                         "marked_right": bool(pg.get("layout_checked"))})
    out["pages"] = len(rows)
    out["pages_with_areas"] = [r for r in rows if r["areas"]]
    if try_all:
        # Read every candidate turned, without saving anything (dry run): which ones the
        # engine would take as sideways writing, and how sure it is.
        fn = modal.Function.from_name("maatik-engine", "read_sideways")
        out["tried"] = []
        for r in out["pages_with_areas"]:
            res = fn.remote(r["slug"], r["page"], "claude-session", True)
            rep = res.get("report") or {}
            out["tried"].append({"slug": r["slug"], "page": r["page"], "would_add": rep.get("added"),
                                 "areas": [{k: a.get(k) for k in ("specks", "turn", "scores", "lines")} for a in rep.get("areas", [])]})
    out["specks_per_page_median"] = sorted(r["specks"] for r in rows)[len(rows) // 2] if rows else None
    return out


@app.local_entrypoint()
def main(fix_slug: str = "", fix_page: int = 0, try_all: bool = False):
    print("SURVEY " + json.dumps(survey.remote(fix_slug, fix_page, try_all), ensure_ascii=False))
