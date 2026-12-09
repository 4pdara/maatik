"""One-off (09.12.2026), as the owner asked for "Iggerot 2" page 13: read the sideways writing
in its margin (deployed read_sideways; the page's "lines found right" mark is cleared when
lines are added), and mark line 58, a frame drawn by hand around no text (4.5 lines tall),
as "not text". Then, for every page of every manuscript, how much ink is in no line, so the
other pages with sideways writing can be found. Prints numbers and ids only."""

import json
from pathlib import Path

import modal

DATA = Path("/data")
SLUG, PAGE, FRAME = "ms-20261202-374a", 13, "03fccc"
app = modal.App("maatik-fix-page13")
image = (modal.Image.debian_slim(python_version="3.12").uv_pip_install("numpy==2.3.5", "pillow==12.0.0")
         .add_local_python_source("maatik_engine"))
volume = modal.Volume.from_name("maatik-data")


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=1.0, memory=2048, timeout=3600)
def run() -> dict:
    from maatik_engine.sideways import uncovered

    out = {"sideways": modal.Function.from_name("maatik-engine", "read_sideways").remote(SLUG, PAGE, "claude-session")}
    volume.reload()
    f = DATA / "manuscripts" / SLUG / "pages" / f"{PAGE:04d}.json"
    page = json.loads(f.read_text(encoding="utf-8"))
    frame = next((l for l in page["lines"] if l["id"].endswith(FRAME)), None)
    if frame and frame.get("source") == "manual" and not (frame.get("text") or "").strip() and frame.get("region") != "decoration":
        frame["region"] = "decoration"
        page["revision"] += 1
        f.write_text(json.dumps(page, ensure_ascii=False), encoding="utf-8")
        out["frame"] = "marked not text"
    else:
        out["frame"] = "left as it is"
    volume.commit()
    survey = []
    for d in sorted((DATA / "manuscripts").iterdir()):
        for p in sorted((d / "pages").glob("*.json")) if (d / "pages").is_dir() else []:
            pg = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(pg, dict) or not pg.get("lines") or not (pg.get("image") or {}).get("file"):
                continue
            img = d / "pages" / pg["image"]["file"]
            if not img.exists():
                continue
            u = uncovered(pg, img)
            if u["share"] >= 0.08:
                survey.append({"slug": d.name, "page": int(p.stem), "share": u["share"],
                               "areas": [a["box"] + [a["ink_lines"]] for a in u["areas"][:3]],
                               "marked_right": bool(pg.get("layout_checked"))})
    out["pages_with_ink_outside_lines"] = sorted(survey, key=lambda r: -r["share"])
    # Every read of this page so far (the first run of this script read it; a second run finds
    # the margin already covered and adds nothing).
    runs = DATA / "manuscripts" / SLUG / "runs.jsonl"
    out["runs_on_page"] = [{k: r.get(k) for k in ("started_at", "status", "report", "error")}
                           for r in map(json.loads, runs.read_text(encoding="utf-8").splitlines())
                           if r.get("kind") == "read-sideways" and r.get("page") == PAGE]
    return out


@app.local_entrypoint()
def main():
    print("FIX13 " + json.dumps(run.remote(), ensure_ascii=False))
