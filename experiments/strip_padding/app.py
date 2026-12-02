"""Do cut-out strips of a page read better with white space added below them?

Reads the given pages of one manuscript twice with the active model, once as they are and once
padded (recognize_page(pad_strips=...)), into a temporary folder: the manuscript is not changed.
Prints only numbers: lines found, their median width against the page, letters read.
"""

import json
import tempfile
import time
from pathlib import Path

import modal

from maatik_engine import BASE_MODELS, DEFAULT_MODEL

DATA, MODELS = Path("/data"), Path("/models")
m = BASE_MODELS[DEFAULT_MODEL]
image = (
    modal.Image.debian_slim(python_version="3.12")
    .uv_pip_install("torch==2.14.0", "torchvision==0.29.1", index_url="https://download.pytorch.org/whl/cpu")
    .uv_pip_install("kraken==7.2", "huggingface_hub==0.36.2")
    .run_commands(
        "python -c \"from huggingface_hub import hf_hub_download; "
        f"hf_hub_download(repo_id='{m['repo']}', filename='{m['filename']}', revision='{m['revision']}', "
        f"local_dir='{(MODELS / DEFAULT_MODEL).as_posix()}')\"")
    .apt_install("libfribidi0")
    .add_local_python_source("maatik_engine")
)
app = modal.App("maatik-strip-experiment", image=image)
volume = modal.Volume.from_name("maatik-data")


def stats(alto: Path) -> dict:
    from maatik_engine import pagejson as pj

    page = pj.from_kraken_alto(alto.read_text(encoding="utf-8"), "x.jpg", "base")
    W = page["image"]["width"]
    widths = sorted((max(p[0] for p in l["boundary"]) - min(p[0] for p in l["boundary"])) / W
                    for l in page["lines"] if l["boundary"])
    return {"lines": len(widths), "median_width": round(widths[len(widths) // 2], 3) if widths else None,
            "letters": sum(len(l["engine_text"].replace(" ", "")) for l in page["lines"]),
            "size": [W, page["image"]["height"]]}


def padded(image: Path, work: Path) -> tuple[Path, tuple[int, int] | None]:
    """The strip with white space below it, to a page's proportions (1.4 times as tall as wide)."""
    from PIL import Image

    with Image.open(image) as im:
        w, h = im.size
        if h >= 1.2 * w:
            return image, None
        page = Image.new("RGB", (w, int(1.4 * w)), "white")
        page.paste(im.convert("RGB"), (0, 0))
        out = work / "padded.jpg"
        page.save(out, "JPEG", quality=95)
    return out, (w, h)


@app.function(volumes={DATA.as_posix(): volume}, cpu=2.0, memory=4096, timeout=1800)
def compare(slug: str, n: int) -> dict:
    import re

    from maatik_engine.recognize import recognize_page

    img = DATA / "manuscripts" / slug / "pages" / f"{n:04d}.jpg"
    weights = MODELS / DEFAULT_MODEL / m["filename"]
    out = {"page": n}
    with tempfile.TemporaryDirectory() as tmp:
        for pad in (False, True):
            t = time.monotonic()
            alto = Path(tmp) / f"{pad}.xml"
            src, strip = padded(img, Path(tmp)) if pad else (img, None)
            recognize_page(src, alto, weights, threads=2)
            if strip:  # the strip's own size back (the lines are all inside it)
                x = alto.read_text(encoding="utf-8")
                x = re.sub(r'(<Page [^>]*?WIDTH=")[^"]*(")', rf"\g<1>{strip[0]}\2", x, count=1)
                x = re.sub(r'(<Page [^>]*?HEIGHT=")[^"]*(")', rf"\g<1>{strip[1]}\2", x, count=1)
                alto.write_text(x, encoding="utf-8")
            out["padded" if pad else "as_is"] = dict(stats(alto), seconds=round(time.monotonic() - t, 1))
    return out


@app.local_entrypoint()
def main(slug: str, pages: str):
    res = list(compare.map([slug] * len(pages.split(",")), [int(p) for p in pages.split(",")]))
    print("STRIP " + json.dumps(res))
