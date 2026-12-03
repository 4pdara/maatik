"""Numbers only, read-only: how many found lines the proposed stray-mark rule (copied from
engine/maatik_engine/pagejson.py before it ships) would turn into "decoration" on every page in
the Volume, and how many of those a person already approved as text (false alarms).
No text and no image leave Modal."""

import json
from pathlib import Path

import modal

DATA = Path("/data")
app = modal.App("maatik-stray-check")
image = modal.Image.debian_slim(python_version="3.12")
volume = modal.Volume.from_name("maatik-data")

STRAY_REF_LETTERS = 20
STRAY_MIN_REFS = 2
STRAY_MAX_REL_WIDTH = 0.20
STRAY_MAX_LETTERS = 14
STRAY_ALIGN = 0.015


def stray_marks(boxes: list, letters: list[int], page_width: float) -> list[int]:
    """Indexes of found "lines" that are pieces of signatures, flourishes or blots (see
    STRAY_*). boxes are [x0, y0, x1, y1] (or None), letters the count read in each line."""
    refs = [i for i, b in enumerate(boxes) if b and letters[i] >= STRAY_REF_LETTERS]
    if len(refs) < STRAY_MIN_REFS:
        return []

    def median(v):
        v = sorted(v)
        n = len(v)
        return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2

    ref_w = median([boxes[i][2] - boxes[i][0] for i in refs])
    ref_start = median([boxes[i][2] for i in refs])  # Hebrew: a line starts at its right edge
    ref_bottom = max(boxes[i][3] for i in refs)
    out = []
    for i, b in enumerate(boxes):
        if not b or i in refs or letters[i] > STRAY_MAX_LETTERS:
            continue
        if b[2] - b[0] >= STRAY_MAX_REL_WIDTH * ref_w:
            continue
        below = (b[1] + b[3]) / 2 > ref_bottom
        aligned = abs(b[2] - ref_start) <= STRAY_ALIGN * page_width
        if below or not aligned:
            out.append(i)
    return out

@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=1.0, memory=1024, timeout=600)
def check() -> list:
    out = []
    for ms in sorted((DATA / "manuscripts").iterdir()):
        pages_dir = ms / "pages"
        if not pages_dir.is_dir():
            continue
        tot = {"slug": ms.name, "pages": 0, "text_lines": 0, "approved": 0, "marked": 0, "marked_approved": 0,
               "false_alarms": [], "pages_marked": {}}
        for f in sorted(pages_dir.glob("[0-9][0-9][0-9][0-9].json")):
            page = json.loads(f.read_text(encoding="utf-8"))
            W = float(page["image"]["width"])
            rows = [l for l in page["lines"] if l.get("region") != "decoration"]
            boxes, letters = [], []
            for l in rows:
                pts = l.get("boundary") or l.get("baseline") or []
                boxes.append([min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)] if pts else None)
                letters.append(len((l.get("engine_text") or "").replace(" ", "")))
            hit = stray_marks(boxes, letters, W)
            tot["pages"] += 1
            tot["text_lines"] += len(rows)
            tot["approved"] += sum(1 for l in rows if l.get("status") == "approved")
            tot["marked"] += len(hit)
            if hit:
                tot["pages_marked"][int(f.stem)] = len(hit)
            for i in hit:
                if rows[i].get("status") == "approved":
                    tot["marked_approved"] += 1
                    b = boxes[i]
                    tot["false_alarms"].append({"page": int(f.stem), "order": rows[i].get("order"),
                                                "w%": round(100 * (b[2] - b[0]) / W, 1),
                                                "approved_letters": len((rows[i].get("text") or "").replace(" ", "")),
                                                "engine_letters": letters[i]})
        out.append(tot)
    return out


@app.local_entrypoint()
def main():
    for r in check.remote():
        print("STRAY " + json.dumps(r))
