"""One-off (09.12.2026, the owner's choice): mark "likely right" on lines already split from an
uploaded transcription that lie between two lines whose split is sure. The transcription is
split again on copies (as experiment_sandwich); a stored line gets the mark only if it is still
waiting (not approved) and its text is exactly the text the split gives it. No text changes,
nothing is approved. With --dry-run nothing is written. Prints numbers only."""

import copy
import json
from pathlib import Path

import modal

DATA = Path("/data")
app = modal.App("maatik-mark-likely")
image = (modal.Image.debian_slim(python_version="3.12")
         .uv_pip_install("rapidfuzz==3.14.6", "python-docx==1.2.0")
         .add_local_python_source("maatik_engine"))
volume = modal.Volume.from_name("maatik-data")


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=1.0, memory=2048, timeout=3600)
def run(dry_run: bool) -> dict:
    from maatik_engine import transcription as tr
    from maatik_engine.calibrate import load_json, page_numbers
    from maatik_engine.metrics import normalize

    volume.reload()
    out = {}
    for ms in sorted((DATA / "manuscripts").iterdir()):
        files = [f for f in sorted((ms / "transcription").glob("*")) if f.is_file()] if (ms / "transcription").is_dir() else []
        if not files:
            continue
        rep = load_json(ms / "reports" / "transcription.json", {}) or {}
        skip = set((rep.get("transcription") or {}).get("skipped") or [])
        text = tr.read_file(files[-1].read_bytes(), files[-1].name)
        stored = {n: load_json(ms / "pages" / f"{n:04d}.json") for n in page_numbers(ms)}
        pages = [(n, copy.deepcopy(p)) for n, p in stored.items() if p]
        for _, p in pages:
            p.pop("imported", None)
            p["removed_lines"] = []
            for l in p["lines"]:
                if l.get("source") == "engine" and l.get("engine_text") is not None:
                    l["text"], l["status"] = l["engine_text"], "pending"
        first = tr.apply(copy.deepcopy(pages), text, skip=frozenset(skip))
        suggested = frozenset({p["i"] for p in first["transcription"]["paragraphs"] if p["suggest_skip"]} | skip)
        tr.apply(pages, text, skip=suggested)
        likely = {l["id"]: normalize(l["text"]) for _, p in pages for l in p["lines"] if l.get("likely")}
        marked, pages_changed = 0, 0
        for n, p in stored.items():
            if not p:
                continue
            changed = False
            for l in p["lines"]:
                if (l["id"] in likely and l.get("status") != "approved" and not l.get("likely")
                        and normalize(l.get("text") or "") == likely[l["id"]]):
                    l["likely"] = True
                    marked += 1
                    changed = True
            if changed:
                pages_changed += 1
                if not dry_run:
                    volume.reload()
                    cur = load_json(ms / "pages" / f"{n:04d}.json")
                    if cur and cur["revision"] == p["revision"]:
                        p["revision"] += 1
                        (ms / "pages" / f"{n:04d}.json").write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")
        out[ms.name] = {"name": (load_json(ms / "manuscript.json", {}) or {}).get("name"), "likely_found": len(likely),
                        "marked": marked, "pages": pages_changed}
    if not dry_run:
        volume.commit()
    return {"dry_run": dry_run, "manuscripts": out, "marked": sum(v["marked"] for v in out.values())}


@app.local_entrypoint()
def main(dry_run: bool = False):
    print("LIKELY " + json.dumps(run.remote(dry_run), ensure_ascii=False))
