"""Read-only survey (plus, with --fix-page, one page read for sideways writing through the
deployed engine): for every page of every manuscript, the share of its ink in blocks no
line covers (maatik_engine.sideways.uncovered), and where those blocks are. Numbers only."""

import json
import statistics
from pathlib import Path

import modal

DATA = Path("/data")
app = modal.App("maatik-survey-sideways")
image = (modal.Image.debian_slim(python_version="3.12").uv_pip_install("numpy==2.3.5", "pillow==12.0.0")
         .add_local_python_source("maatik_engine"))
volume = modal.Volume.from_name("maatik-data")


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=2.0, memory=4096, timeout=3600)
def survey(fix_slug: str = "", fix_page: int = 0) -> dict:
    from maatik_engine.sideways import uncovered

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
            u = uncovered(pg, img)
            rows.append({"slug": d.name, "page": int(p.stem), "share": u["share"], "free_share": u["free_share"],
                         "areas": [a["box"] + [a["ink_lines"]] for a in u["areas"][:3]],
                         "margin_lines": sum(1 for l in pg["lines"] if l.get("region") == "margin"),
                         "marked_right": bool(pg.get("layout_checked"))})
    shares = sorted(r["share"] for r in rows)
    out["pages"] = len(rows)
    out["share_quantiles"] = {q: shares[int(q / 100 * (len(shares) - 1))] for q in (50, 75, 90, 95, 99)} if shares else {}
    out["over_5pct"] = sorted((r for r in rows if r["share"] >= 0.05), key=lambda r: -r["share"])
    out["mean_free_share"] = round(statistics.mean(r["free_share"] for r in rows), 4) if rows else None
    return out


@app.local_entrypoint()
def main(fix_slug: str = "", fix_page: int = 0):
    print("SURVEY " + json.dumps(survey.remote(fix_slug, fix_page), ensure_ascii=False))
