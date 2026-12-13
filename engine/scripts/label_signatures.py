"""Write marked signature boxes for a manuscript (engine/scripts/signature_boxes/SLUG.json) to
the Volume as manuscripts/SLUG/signature_areas.json, with the SHA-1 of each page's scan, so that
the line finder can learn to find signatures whole (maatik_engine/segtrain.py). The pages
themselves are not changed. With --permission, also sets the manuscript's training permission
(only as the owner answered it). Prints numbers only.
Usage:
    modal run engine/scripts/label_signatures.py --slug SLUG [--permission public|owner] [--by WHO] [--dry]"""

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import modal

DATA = Path("/data")
HERE = Path(__file__).parent
app = modal.App("maatik-label-signatures")
image = modal.Image.debian_slim(python_version="3.12").uv_pip_install("pillow==12.0.0")
volume = modal.Volume.from_name("maatik-data")


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=0.25, memory=512, timeout=300)
def label(slug: str, marked: dict, permission: str, by: str, dry: bool) -> dict:
    from PIL import Image

    volume.reload()
    d = DATA / "manuscripts" / slug
    m = json.loads((d / "manuscript.json").read_text(encoding="utf-8"))
    out = {"slug": slug, "pages": {}, "boxes": 0, "skipped": [], "permission_before": m.get("training_permission")}
    pages = {}
    for n, boxes in marked["pages"].items():
        pf = d / "pages" / f"{int(n):04d}.json"
        if not pf.exists():
            out["skipped"].append([n, "no page"])
            continue
        page = json.loads(pf.read_text(encoding="utf-8"))
        img = d / "pages" / page["image"]["file"]
        with Image.open(img) as im:
            size = list(im.size)
        if size != [page["image"]["width"], page["image"]["height"]] or size != marked["image_size"]:
            out["skipped"].append([n, f"scan size {size}"])
            continue
        pages[n] = {"scan_sha1": hashlib.sha1(img.read_bytes()).hexdigest(), "boxes": boxes}
        out["pages"][n] = len(boxes)
        out["boxes"] += len(boxes)
    if not dry:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        (d / "signature_areas.json").write_text(json.dumps(
            {"how": marked.get("how"), "written_at": now, "pages": pages}, ensure_ascii=False), encoding="utf-8")
        if permission:
            m["training_permission"] = permission
            m["training_permission_set"] = {"by": by, "at": now}
            (d / "manuscript.json").write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding="utf-8")
        volume.commit()
    out["permission_after"] = permission or m.get("training_permission")
    return out


@app.local_entrypoint()
def main(slug: str, permission: str = "", by: str = "", dry: bool = False):
    if permission not in ("", "public", "owner"):
        raise SystemExit("permission: public or owner")
    marked = json.loads((HERE / "signature_boxes" / f"{slug}.json").read_text(encoding="utf-8"))
    print("LABEL " + json.dumps(label.remote(slug, marked, permission, by, dry), ensure_ascii=False))
