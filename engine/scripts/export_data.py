"""Read-only: export one manuscript's data (no scans) for work on the alignment by the
developer: manuscript.json, every page JSON, the uploaded transcription files (and pasted page
transcriptions) and the reports. The owner's decision, 09.12.2026: the manuscripts in the
system are in the public domain, so their text may leave Modal for review. Do not run this on a
client manuscript without permission. Printed to the log as one gzip tar in base64 between
EXPORT-START and EXPORT-END (the repository's artifact storage can be full), and written to
./export-data. --scans "26,27": those pages' scans too, made smaller (long side 2000).

    modal run engine/scripts/export_data.py --manuscript "<slug or exact name>" [--scans 26]
"""

import json
from pathlib import Path

import modal

DATA = Path("/data")
app = modal.App("maatik-export-data")
image = modal.Image.debian_slim(python_version="3.12").uv_pip_install("pillow==12.0.0")
volume = modal.Volume.from_name("maatik-data")


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=0.5, memory=1024, timeout=600)
def export(name_or_slug: str, scans: list[int]) -> dict:
    volume.reload()
    root = DATA / "manuscripts"
    slug = None
    for d in sorted(root.iterdir()):
        mf = d / "manuscript.json"
        if d.name == name_or_slug or (mf.exists() and json.loads(mf.read_text(encoding="utf-8")).get("name") == name_or_slug):
            slug = d.name
            break
    if slug is None:
        raise SystemExit(f"no manuscript {name_or_slug!r}")
    d = root / slug
    files = {}
    for p in sorted(d.rglob("*")):
        rel = p.relative_to(d).as_posix()
        if not p.is_file() or p.suffix.lower() in (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp", ".safetensors", ".mlmodel"):
            continue
        if rel.startswith(("pages/", "transcription/", "reports/")) or rel == "manuscript.json":
            if p.stat().st_size <= 20 * 1024 * 1024:
                files[f"{slug}/{rel}"] = p.read_bytes()
    import io

    from PIL import Image

    for n in scans:
        page = json.loads((d / "pages" / f"{n:04d}.json").read_text(encoding="utf-8"))
        with Image.open(d / "pages" / page["image"]["file"]) as im:
            im = im.convert("RGB")
            im.thumbnail((2000, 2000))
            b = io.BytesIO()
            im.save(b, "JPEG", quality=82)
            files[f"{slug}/scans/{n:04d}.jpg"] = b.getvalue()
    return files


@app.local_entrypoint()
def main(manuscript: str, scans: str = ""):
    import base64
    import io
    import tarfile

    out = Path("export-data")
    files = export.remote(manuscript, [int(x) for x in scans.split(",") if x.strip()])
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    blob = base64.b64encode(buf.getvalue()).decode()
    print("EXPORT-START")
    for k in range(0, len(blob), 4000):
        print(blob[k:k + 4000])
    print("EXPORT-END")
    for name, data in files.items():
        f = out / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(data)
    print(f"EXPORTED {len(files)} files")
