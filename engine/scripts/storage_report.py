"""Read-only: how much space the Volume holds, per top-level folder and per manuscript (with
its name and a breakdown: scans, page JSON, models, the rest). Numbers and names only.
Usage: modal run engine/scripts/storage_report.py"""

import json
import os
from pathlib import Path

import modal

DATA = Path("/data")
app = modal.App("maatik-storage-report")
image = modal.Image.debian_slim(python_version="3.12")
volume = modal.Volume.from_name("maatik-data")


def _size(p: Path) -> tuple[int, int]:
    if p.is_file():
        return p.stat().st_size, 1
    total = files = 0
    for root, _, names in os.walk(p):
        for n in names:
            try:
                total += os.path.getsize(os.path.join(root, n))
                files += 1
            except OSError:
                pass
    return total, files


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=0.25, memory=512, timeout=600)
def report() -> dict:
    volume.reload()
    top = {}
    for p in sorted(DATA.iterdir()):
        b, f = _size(p)
        top[p.name] = {"mb": round(b / 1e6, 1), "files": f}
    mss = []
    for d in sorted((DATA / "manuscripts").iterdir()):
        if not d.is_dir():
            continue
        try:
            m = json.loads((d / "manuscript.json").read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            m = {}
        parts = {"scans": 0, "page_json": 0, "models": 0, "deleted_pages": 0, "other": 0}
        for root, _, names in os.walk(d):
            rel = Path(root).relative_to(d).parts
            for n in names:
                s = os.path.getsize(os.path.join(root, n))
                if rel[:1] == ("models",):
                    parts["models"] += s
                elif rel[:2] == ("pages", "deleted") or rel[:1] == ("deleted",):
                    parts["deleted_pages"] += s
                elif rel[:1] == ("pages",) and n.endswith(".json"):
                    parts["page_json"] += s
                elif rel[:1] == ("pages",):
                    parts["scans"] += s
                else:
                    parts["other"] += s
        b, f = _size(d)
        mss.append({"slug": d.name, "name": m.get("name"), "same_as": m.get("same_as"), "mb": round(b / 1e6, 1),
                    "files": f, **{k: round(v / 1e6, 1) for k, v in parts.items()},
                    "pages": len(list((d / "pages").glob("[0-9][0-9][0-9][0-9].json"))) if (d / "pages").is_dir() else 0})
    tb, tf = _size(DATA)
    return {"total_mb": round(tb / 1e6, 1), "files": tf, "top": top, "manuscripts": mss}


@app.local_entrypoint()
def main():
    print("STORAGE " + json.dumps(report.remote(), ensure_ascii=False))
