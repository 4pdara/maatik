"""Export manuscripts for a look by the developer (the owner's decision, 09.12.2026: the
manuscripts in the system are in the public domain, so scans and text may leave Modal for
review). Two kinds of output, written to ./export (the workflow uploads it as a GitHub
artifact kept for one day):

- sheets: per manuscript, one image with every page small, the lines drawn on it (green
  approved, blue waiting, purple margin, grey not text, orange signature), page numbers.
- pages: chosen pages in full, the lines drawn and numbered, plus a .txt with each line's
  number, kind, status, text and what the engine read.
"""

import io
import json
from pathlib import Path

import modal

DATA = Path("/data")
app = modal.App("maatik-export-view")
image = modal.Image.debian_slim(python_version="3.12").uv_pip_install("pillow==12.0.0")
volume = modal.Volume.from_name("maatik-data")
COLORS = {"approved": (40, 140, 60), "pending": (40, 90, 200), "margin": (130, 60, 170),
          "decoration": (140, 140, 140), "signature": (220, 120, 20)}


def _draw(page, im, scale, numbers=False):
    from PIL import ImageDraw

    d = ImageDraw.Draw(im, "RGBA")
    lines = sorted(page.get("lines", []), key=lambda l: l.get("order", 0))
    for i, l in enumerate(lines, 1):
        pts = [(p[0] * scale, p[1] * scale) for p in l.get("boundary") or []]
        if len(pts) < 3:
            continue
        reg = l.get("region")
        c = COLORS.get(reg) if reg in ("margin", "decoration", "signature") else COLORS.get(l.get("status"), (200, 40, 40))
        d.polygon(pts, outline=c + (255,), fill=c + (28,), width=max(1, int(3 * scale)))
        if numbers:
            x, y = max(p[0] for p in pts), min(p[1] for p in pts)
            d.text((x + 4, y), str(i), fill=(200, 0, 0, 255))
    return im


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=2.0, memory=4096, timeout=3600)
def export(slugs: list[str], pages: list[str], sheet_width: int) -> dict:
    from PIL import Image, ImageDraw

    volume.reload()
    files = {}
    root = DATA / "manuscripts"
    names = {}
    for d in sorted(root.iterdir()):
        mf = d / "manuscript.json"
        if mf.exists():
            names[d.name] = json.loads(mf.read_text(encoding="utf-8")).get("name") or d.name
    public = set()
    for d in sorted(root.iterdir()):
        mf = d / "manuscript.json"
        if mf.exists() and json.loads(mf.read_text(encoding="utf-8")).get("training_permission") == "public":
            public.add(d.name)
    for slug in (slugs or sorted(names)):
        # The repository is public, so the artifact is too (security review 15.12.2026): only
        # manuscripts in the public domain.
        if slug not in public:
            print("skipped, not public domain:", slug)
            continue
        d = root / slug
        thumbs = []
        for p in sorted((d / "pages").glob("*.json")):
            page = json.loads(p.read_text(encoding="utf-8"))
            img = d / "pages" / (page.get("image") or {}).get("file", "")
            if not isinstance(page, dict) or not img.is_file():
                continue
            with Image.open(img) as im:
                im = im.convert("RGB")
                scale = 360 / im.width
                small = im.resize((360, int(im.height * scale)))
            _draw(page, small, scale)
            ImageDraw.Draw(small).text((6, 6), p.stem, fill=(220, 0, 0))
            thumbs.append(small)
        if thumbs:
            cols = max(1, sheet_width // 370)
            rows = (len(thumbs) + cols - 1) // cols
            h = max(t.height for t in thumbs)
            sheet = Image.new("RGB", (cols * 370, rows * (h + 10)), "white")
            for k, t in enumerate(thumbs):
                sheet.paste(t, ((cols - 1 - k % cols) * 370, (k // cols) * (h + 10)))
            b = io.BytesIO()
            sheet.save(b, "JPEG", quality=80)
            files[f"sheets/{slug}.jpg"] = b.getvalue()
    for spec in pages:
        slug, n = spec.split(":")
        p = root / slug / "pages" / f"{int(n):04d}.json"
        page = json.loads(p.read_text(encoding="utf-8"))
        with Image.open(p.parent / page["image"]["file"]) as im:
            im = im.convert("RGB")
            scale = min(1.0, 2000 / im.width)
            big = im.resize((int(im.width * scale), int(im.height * scale)))
        _draw(page, big, scale, numbers=True)
        b = io.BytesIO()
        big.save(b, "JPEG", quality=85)
        files[f"pages/{slug}-{int(n):04d}.jpg"] = b.getvalue()
        rows = []
        for i, l in enumerate(sorted(page["lines"], key=lambda l: l.get("order", 0)), 1):
            rows.append(f"{i}\t{l.get('region')}\t{l.get('status')}\t{l.get('text') or ''}\t|\t{l.get('engine_text') or ''}")
        files[f"pages/{slug}-{int(n):04d}.txt"] = "\n".join(rows).encode("utf-8")
    files["names.json"] = json.dumps(names, ensure_ascii=False, indent=1).encode("utf-8")
    return files


@app.local_entrypoint()
def main(slugs: str = "", pages: str = "", width: int = 2600):
    out = Path("export")
    files = export.remote([s for s in slugs.split(",") if s], [p for p in pages.split(",") if p], width)
    for name, data in files.items():
        f = out / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(data)
    print(f"EXPORTED {len(files)} files")
