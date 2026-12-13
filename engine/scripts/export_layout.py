"""Read-only: every manuscript's manuscript.json and page JSONs (no scans unless asked), for work
on the reading order of the lines by the developer. The owner's decision, 09.12.2026: the
manuscripts in the system are in the public domain, so their text may leave Modal for review.
Printed to the log as one gzip tar in base64 between EXPORT-START and EXPORT-END.
--thumbs 900: every page's scan too, long side 900 (a small JPEG), to look at the layout.
--slugs "a,b": only those manuscripts.

    modal run engine/scripts/export_layout.py [--slugs ...] [--thumbs 900]
"""

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import modal

DATA = Path("/data")
app = modal.App("maatik-export-layout")
image = modal.Image.debian_slim(python_version="3.12").uv_pip_install("pillow==12.0.0")
volume = modal.Volume.from_name("maatik-data")


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=1, memory=2048, timeout=1200)
def export(slugs: list[str], thumbs: int, pages: list[str]) -> dict:
    import io

    from PIL import Image

    t0 = time.time()
    volume.reload()
    files = {}
    want_pages = {}
    for p in pages:
        s, n = p.rsplit(":", 1)
        want_pages.setdefault(s, set()).add(int(n))
    for d in sorted((DATA / "manuscripts").iterdir()):
        if not d.is_dir() or (slugs and d.name not in slugs):
            continue
        mf = d / "manuscript.json"
        if mf.exists():
            files[f"{d.name}/manuscript.json"] = mf.read_bytes()
        pdir = d / "pages"
        if not pdir.is_dir():
            continue
        for pj in sorted(pdir.glob("[0-9][0-9][0-9][0-9].json")):
            files[f"{d.name}/pages/{pj.name}"] = pj.read_bytes()
            n = int(pj.stem)
            size = thumbs if thumbs else (1600 if n in want_pages.get(d.name, set()) else 0)
            if size:
                try:
                    page = json.loads(pj.read_text(encoding="utf-8"))
                    with Image.open(pdir / page["image"]["file"]) as im:
                        im = im.convert("L")
                        im.thumbnail((size, size))
                        b = io.BytesIO()
                        im.save(b, "JPEG", quality=60)
                        files[f"{d.name}/scans/{pj.stem}.jpg"] = b.getvalue()
                except Exception as e:  # a missing scan should not stop the export
                    files[f"{d.name}/scans/{pj.stem}.error"] = str(e).encode()
    secs = time.time() - t0
    runs = DATA / "checks" / "runs.jsonl"
    runs.parent.mkdir(parents=True, exist_ok=True)
    with runs.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"kind": "export_layout", "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                             "seconds": round(secs, 1), "usd_estimate": round(secs * 0.0000131, 6)}) + "\n")
    volume.commit()
    return files


@app.local_entrypoint()
def main(slugs: str = "", thumbs: int = 0, pages: str = ""):
    import base64
    import io
    import tarfile

    files = export.remote([s for s in slugs.split(",") if s.strip()], thumbs, [p for p in pages.split(",") if p.strip()])
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    blob = base64.b64encode(buf.getvalue()).decode()
    print(f"EXPORTED {len(files)} files, {len(blob)} base64 chars")
    print("EXPORT-START")
    for k in range(0, len(blob), 4000):
        print(blob[k:k + 4000])
    print("EXPORT-END")
