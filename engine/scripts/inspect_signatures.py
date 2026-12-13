"""Look at the signatures a line-finder version finds (changes nothing): on the test pages of
train_line_finder and the signature test pages, every found signature with its place and size,
what was read inside it, whether it matches a marked signature, the marked lines it covers
(region and status), and a small picture of it (for a person or Claude to judge; printed only
to this log). Usage: modal run engine/scripts/inspect_signatures.py --version v5 [--pictures]"""

import base64
import io
import json
import tempfile
from pathlib import Path

import modal

DATA = Path("/data")
app = modal.App("maatik-inspect-signatures")
image = (modal.Image.debian_slim(python_version="3.12")
         .uv_pip_install("torch==2.14.0", "torchvision==0.29.1", index_url="https://download.pytorch.org/whl/cpu")
         .uv_pip_install("kraken==7.2")
         .add_local_python_source("maatik_engine"))
volume = modal.Volume.from_name("maatik-data")
HOLDOUT = ["ms-20261130-72fe", "ms-20261202-5fbc"]


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=4.0, memory=8192, timeout=3600)
def run(version: str, pictures: bool) -> list:
    from PIL import Image

    from maatik_engine import segtrain
    from maatik_engine.pagejson import share_inside
    from maatik_engine.train import best_weights

    volume.reload()
    root = DATA / "manuscripts"
    _, test = segtrain.pages_for_training(root, HOLDOUT)
    _, sig_test = segtrain.signature_pages(root, HOLDOUT)
    model = best_weights(DATA / "models" / "segmentation" / version)
    out = []
    with tempfile.TemporaryDirectory() as tmp:
        for slug, n in [*test, *sig_test]:
            page = segtrain.load_page(root, slug, n)
            img = root / slug / "pages" / page["image"]["file"]
            found = segtrain.segment_page(img, Path(tmp) / f"{slug}-{n}", model, "cpu")
            truth = segtrain.signature_truth(page)
            W, H = page["image"]["width"], page["image"]["height"]
            for l in found:
                if l.get("region") != "signature":
                    continue
                b = segtrain._box(l["boundary"])
                covered = [{"region": t.get("region"), "status": t.get("status"), "source": t.get("source"),
                            "letters": len((t.get("text") or "").replace(" ", ""))}
                           for t in page.get("lines", []) if len(t.get("boundary") or []) >= 3
                           and share_inside(segtrain._box(t["boundary"]), b) >= 0.5]
                row = {"slug": slug, "page": n, "box_rel": [round(b[0] / W, 3), round(b[1] / H, 3), round(b[2] / W, 3), round(b[3] / H, 3)],
                       "w_rel": round((b[2] - b[0]) / W, 3), "h_rel": round((b[3] - b[1]) / H, 3),
                       "letters_read": len(l["text"].replace(" ", "")), "words": len(l["words"]),
                       "matches_marked": any(share_inside(t, b) >= 0.5 or share_inside(b, t) >= 0.3 for t in truth),
                       "covers_marked_lines": covered}
                if pictures:
                    with Image.open(img) as im:
                        m = 40
                        c = im.crop((max(0, int(b[0]) - m), max(0, int(b[1]) - m), min(W, int(b[2]) + m), min(H, int(b[3]) + m))).convert("L")
                        c.thumbnail((360, 360))
                        buf = io.BytesIO()
                        c.save(buf, "JPEG", quality=70)
                        row["picture"] = base64.b64encode(buf.getvalue()).decode()
                out.append(row)
    return out


@app.local_entrypoint()
def main(version: str = "v5", pictures: bool = False):
    for r in run.remote(version, pictures):
        print("SIGFOUND " + json.dumps(r, ensure_ascii=False))
