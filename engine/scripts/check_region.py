"""Read-only: is there text in one area of a page that no line covers, and which way is it
written? Crops the area (as shares of the page), runs Kraken's default line finder on it
turned by 0, 90, 180 and 270 degrees, and reports for each turn how many lines it finds and
how long they are (as a share of the area's width after turning). Text written sideways
gives long lines at 90 or 270. Prints numbers only, never text or images."""

import json
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import modal

DATA = Path("/data")
app = modal.App("maatik-check-region")
image = (modal.Image.debian_slim(python_version="3.12")
         .uv_pip_install("torch==2.14.0", "torchvision==0.29.1", index_url="https://download.pytorch.org/whl/cpu")
         .uv_pip_install("kraken==7.2"))
volume = modal.Volume.from_name("maatik-data")


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=2.0, memory=4096, timeout=900)
def check(slug: str, page_no: int, x0: float, x1: float, y0: float, y1: float) -> dict:
    from PIL import Image

    t0 = time.time()
    volume.reload()
    page = json.loads((DATA / "manuscripts" / slug / "pages" / f"{page_no:04d}.json").read_text(encoding="utf-8"))
    out = {}
    with Image.open(DATA / "manuscripts" / slug / "pages" / page["image"]["file"]) as im:
        W, H = im.size
        crop = im.convert("RGB").crop((int(x0 * W), int(y0 * H), int(x1 * W), int(y1 * H)))
    with tempfile.TemporaryDirectory() as tmp:
        for turn in (0, 90, 180, 270):
            img = crop.rotate(turn, expand=True, fillcolor="white")
            f = Path(tmp) / f"r{turn}.jpg"
            img.save(f, quality=92)
            xml = Path(tmp) / f"r{turn}.xml"
            p = subprocess.run(["kraken", "-a", "-i", str(f), str(xml), "segment", "-bl"], capture_output=True, text=True)
            if p.returncode != 0 or not xml.exists():
                out[str(turn)] = {"error": (p.stderr or p.stdout)[-300:]}
                continue
            root = ET.parse(xml).getroot()
            lens = []
            for tl in root.iter():
                if tl.tag.endswith("TextLine") and tl.get("BASELINE"):
                    nums = [float(v) for v in tl.get("BASELINE").replace(",", " ").split()]
                    xs = nums[0::2]
                    lens.append((max(xs) - min(xs)) / img.size[0])
            lens.sort(reverse=True)
            out[str(turn)] = {"lines": len(lens), "long_lines_over_40pct": sum(l > 0.4 for l in lens),
                              "median_len": round(lens[len(lens) // 2], 3) if lens else None,
                              "top5": [round(l, 2) for l in lens[:5]], "size": list(img.size)}
    return {"area": [x0, x1, y0, y1], "turns": out, "seconds": round(time.time() - t0, 1)}


@app.local_entrypoint()
def main(slug: str, page: int, x0: float, x1: float, y0: float, y1: float):
    print("REGION " + json.dumps(check.remote(slug, page, x0, x1, y0, y1), ensure_ascii=False))
