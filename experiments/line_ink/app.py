"""Numbers only, read-only: for each line the engine found on a page, how much ink is inside
its box (share of dark pixels) against the whole page, and whether the page JSON's size
matches the scan. No image leaves Modal."""

import json
from pathlib import Path

import modal

DATA = Path("/data")
app = modal.App("maatik-line-ink")
image = modal.Image.debian_slim(python_version="3.12").uv_pip_install("pillow==11.3.0", "numpy==2.3.5")
volume = modal.Volume.from_name("maatik-data")


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=1.0, memory=2048, timeout=300)
def ink(slug: str, n: int) -> dict:
    import numpy as np
    from PIL import Image

    d = DATA / "manuscripts" / slug / "pages"
    page = json.loads((d / f"{n:04d}.json").read_text(encoding="utf-8"))
    g = np.asarray(Image.open(d / f"{n:04d}.jpg").convert("L"), dtype=np.uint8)
    H, W = g.shape
    dark = g < 110
    rows = []
    for i, l in enumerate(page["lines"]):
        b = l.get("boundary") or []
        if not b:
            continue
        x0, x1 = max(0, min(p[0] for p in b)), min(W, max(p[0] for p in b))
        y0, y1 = max(0, min(p[1] for p in b)), min(H, max(p[1] for p in b))
        box = dark[y0:y1, x0:x1]
        confs = [w["confidence"] for w in l.get("words", []) if w.get("confidence") is not None]
        rows.append({"n": i + 1, "box%": [round(100 * x0 / W, 1), round(100 * y0 / H, 1), round(100 * x1 / W, 1), round(100 * y1 / H, 1)], "w%": round(100 * (x1 - x0) / W, 1), "h_px": y1 - y0, "region": l.get("region"),
                     "conf": round(sum(confs) / len(confs), 2) if confs else None, "words": len(l.get("words", [])),
                     "ink%": round(100 * float(box.mean()), 1) if box.size else None,
                     "letters": len((l.get("engine_text") or "").replace(" ", "")), "status": l.get("status"),
                     "model": l.get("model_version")})
    # Where the ink is on the page, by bands of 10% of the height.
    bands = [round(100 * float(dark[int(H * k / 10):int(H * (k + 1) / 10)].mean()), 1) for k in range(10)]
    return {"page": f"{slug}:{n}", "scan": [W, H], "json": [page["image"]["width"], page["image"]["height"]],
            "revision": page.get("revision"), "page_ink%": round(100 * float(dark.mean()), 1),
            "ink_by_height_band%": bands, "lines": rows}


@app.local_entrypoint()
def main(pages: str):
    for item in pages.split(","):
        slug, n = item.split(":")
        print("INK " + json.dumps(ink.remote(slug, int(n))))
