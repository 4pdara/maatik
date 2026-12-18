"""Read-only check: which manuscripts the shared models may learn from, and how many
approved lines each has. Runs inside Modal (`modal run engine/scripts/check_shared_ready.py`),
so no page text leaves the Volume; it prints only names, settings and counts.
"""

import json
from pathlib import Path

import modal

DATA = Path("/data")
app = modal.App("maatik-check-shared")
image = (modal.Image.debian_slim(python_version="3.12").uv_pip_install("rapidfuzz==3.14.6")
         .add_local_python_source("maatik_engine"))
volume = modal.Volume.from_name("maatik-data")


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=0.25, memory=512, timeout=300)
def check() -> dict:
    from maatik_engine import shared
    from maatik_engine.calibrate import load_json, page_numbers
    from maatik_engine.pagejson import training_page

    root = DATA / "manuscripts"
    mss = {d.name: load_json(d / "manuscript.json", {}) or {} for d in sorted(root.iterdir())
           if d.is_dir() and (d / "manuscript.json").exists() and not d.name.startswith("synthetic-")}
    rows = []
    for slug, m in mss.items():
        test = set((m.get("split") or {}).get("test", []))
        pages = page_numbers(root / slug)
        approved, approved_test, total = 0, 0, 0
        for n in pages:
            page = load_json(root / slug / "pages" / f"{n:04d}.json") or {}
            total += len(page.get("lines", []))
            k = len(training_page(page)["lines"]) if page else 0
            approved += k
            approved_test += k if n in test else 0
        rows.append({"slug": slug, "name": m.get("name"), "script_type": m.get("script_type"),
                     "training_permission": m.get("training_permission", "none"),
                     "permission_set_by": m.get("training_permission_by") or m.get("permission_by"),
                     "same_as": m.get("same_as"), "pages": len(pages), "lines": total,
                     "approved": approved, "approved_test_pages": approved_test,
                     "approved_train_pages": approved - approved_test, "test_pages": sorted(test),
                     "active_model": m.get("active_model")})
    # Per page of every manuscript with an imported transcription: may a new upload rewrite it?
    from maatik_engine.transcription import writable
    imports = {}
    for slug in mss:
        rep = load_json(root / slug / "reports" / "transcription.json")
        if not rep:
            continue
        per = []
        for n in page_numbers(root / slug):
            page = load_json(root / slug / "pages" / f"{n:04d}.json") or {}
            if not page:
                continue
            ls = page.get("lines", [])
            per.append({"page": n, "writable": writable(page), "revision": page.get("revision"),
                        "imported_revision": (page.get("imported") or {}).get("revision"),
                        "lines": len(ls), "approved": sum(l.get("status") == "approved" for l in ls),
                        "manual": sum(l.get("source") == "manual" for l in ls),
                        "removed": len(page.get("removed_lines") or [])})
        imports[slug] = {"file": rep.get("file"), "at": rep.get("at"), "totals": rep.get("totals"),
                         "transcription": {k: v for k, v in (rep.get("transcription") or {}).items()
                                           if k != "unused_tail_start"},
                         "pages": per}
    # Line finding per page (numbers only): how many lines, and how wide they are against the page.
    layout = {}
    for slug, m in mss.items():
        per_page = []
        for n in page_numbers(root / slug):
            page = load_json(root / slug / "pages" / f"{n:04d}.json") or {}
            W, H = (page.get("image") or {}).get("width") or 1, (page.get("image") or {}).get("height") or 1
            widths, heights = [], []
            for l in page.get("lines", []):
                pts = l.get("boundary") or l.get("baseline") or []
                if pts:
                    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                    widths.append((max(xs) - min(xs)) / W)
                    heights.append((max(ys) - min(ys)) / H)
            widths.sort(); heights.sort()
            med = lambda v: round(v[len(v) // 2], 3) if v else None
            per_page.append({"page": n, "w": W, "h": H, "lines": len(widths), "median_width": med(widths),
                         "narrow_lt_15pct": sum(w < 0.15 for w in widths), "median_height": med(heights),
                         "chars": sum(len(l.get("engine_text") or "") for l in page.get("lines", [])),
                         "model": next((l.get("model_version") for l in page.get("lines", []) if l.get("model_version")), None)})
        images = sorted(p.stem for p in (root / slug / "pages").glob("[0-9][0-9][0-9][0-9].jpg"))
        layout[slug] = {"name": m.get("name"), "images": len(images), "pages": per_page}
    layers = ["general"] + [shared.layer_name(t) for t in shared.SCRIPT_TYPES]
    # The shared models' versions (numbers only): when, how many lines each learned from, scores.
    versions = {}
    for layer in layers:
        for v in sorted((DATA / "models" / layer).glob("v*/metrics.json")):
            met = load_json(v) or {}
            versions.setdefault(layer, []).append({k: met.get(k) for k in (
                "version", "created_at", "train_lines", "train_pages", "train_manuscripts", "holdout", "promoted",
                "trained_from", "seconds", "train_lines_by_manuscript")} | {
                "before": {k: (met.get("before") or {}).get(k) for k in ("cer", "wer", "lines")},
                "after": {k: (met.get("after") or {}).get(k) for k in ("cer", "wer", "lines")}})
    return {"manuscripts": rows, "shared_versions": versions,
            "eligible": {l: shared.eligible(mss, l) for l in layers if shared.eligible(mss, l)},
            "registry": shared.registry(DATA / "models"), "imports": imports, "layout": layout,
            "meta_keys": sorted({k for m in mss.values() for k in m})}


@app.local_entrypoint()
def main():
    print("CHECK " + json.dumps(check.remote(), ensure_ascii=False))

