"""Read-only check: which manuscripts the shared models may learn from, and how many
approved lines each has. Runs inside Modal (`modal run engine/scripts/check_shared_ready.py`),
so no page text leaves the Volume; it prints only names, settings and counts.
"""

import json
from pathlib import Path

import modal

DATA = Path("/data")
app = modal.App("maatik-check-shared")
image = modal.Image.debian_slim(python_version="3.12").add_local_python_source("maatik_engine")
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
    layers = ["general"] + [shared.layer_name(t) for t in shared.SCRIPT_TYPES]
    return {"manuscripts": rows,
            "eligible": {l: shared.eligible(mss, l) for l in layers if shared.eligible(mss, l)},
            "registry": shared.registry(DATA / "models"),
            "meta_keys": sorted({k for m in mss.values() for k in m})}


@app.local_entrypoint()
def main():
    print("CHECK " + json.dumps(check.remote(), ensure_ascii=False))
