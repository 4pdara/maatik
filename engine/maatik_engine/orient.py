"""Turning a page by hand (a scan that really came in sideways or upside down), and spotting
pages whose lines were found badly.

Lines found badly (no lines, or "lines" a few percent of the page wide) used to come from
cut-out strips of a page, which the line finder blew up to the size of whole pages; strips are
now padded before line finding (recognize._padded_for_lines). A page that still looks like
that is shown as "lines not found well", to be read again or, if it is sideways, turned.

The original scan never changes: a turned copy is written next to it (NNNN.rot90.jpg), and a
small marker (NNNN.orient.json) says which image the page uses now.
"""

from __future__ import annotations

import json
from pathlib import Path

TURNS = (0, 90, 180, 270)  # clockwise degrees from the original scan


def marker(pages_dir: Path, n: int) -> Path:
    return pages_dir / f"{n:04d}.orient.json"


def current_image(pages_dir: Path, n: int) -> Path:
    """The image the page uses now: a turned copy if one was chosen, else the scan itself."""
    m = marker(pages_dir, n)
    if m.exists():
        f = pages_dir / json.loads(m.read_text(encoding="utf-8"))["file"]
        if f.exists():
            return f
    return pages_dir / f"{n:04d}.jpg"


def current_turn(pages_dir: Path, n: int) -> int:
    m = marker(pages_dir, n)
    return int(json.loads(m.read_text(encoding="utf-8")).get("degrees", 0)) if m.exists() else 0


def turned_copy(pages_dir: Path, n: int, degrees: int) -> Path:
    """Write (once) the scan turned `degrees` clockwise, and return its path."""
    from PIL import Image

    degrees %= 360
    if degrees not in TURNS:
        raise ValueError("turn by 90, 180 or 270 degrees")
    src = pages_dir / f"{n:04d}.jpg"
    if degrees == 0:
        return src
    dst = pages_dir / f"{n:04d}.rot{degrees}.jpg"
    if not dst.exists():
        how = {90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_90}[degrees]
        with Image.open(src) as im:
            im.transpose(how).convert("RGB").save(dst, "JPEG", quality=92)
    return dst


def set_turn(pages_dir: Path, n: int, degrees: int, *, auto: bool) -> Path:
    """Make the page use the scan turned `degrees` clockwise (0: the scan itself). The old
    thumbnail is removed, since it showed the other turn."""
    degrees %= 360
    img = turned_copy(pages_dir, n, degrees)
    m = marker(pages_dir, n)
    if degrees == 0:
        m.unlink(missing_ok=True)
    else:
        m.write_text(json.dumps({"degrees": degrees, "file": img.name, "auto": auto}), encoding="utf-8")
    for t in pages_dir.glob(f"{n:04d}*.thumb.jpg"):
        t.unlink()
    return img


def looks_sideways(page: dict | None) -> bool:
    """Lines found badly: no lines, or most "lines" are slivers a few percent of the page wide.
    (The name is kept for the page list's field; a sideways scan is one cause, not the only one.)"""
    if not page:
        return False
    W = (page.get("image") or {}).get("width") or 0
    widths = []
    for l in page.get("lines", []):
        pts = l.get("boundary") or l.get("baseline") or []
        if pts:
            xs = [p[0] for p in pts]
            widths.append((max(xs) - min(xs)) / W if W else 0)
    if not widths:
        return True
    widths.sort()
    return len(widths) >= 3 and widths[len(widths) // 2] < 0.08


def reading_score(page: dict) -> float:
    """How much readable text a recognition found: letters weighted by the engine's confidence."""
    s = 0.0
    for l in page.get("lines", []):
        for w in l.get("words", []):
            s += len(w.get("text") or "") * (w.get("confidence") if w.get("confidence") is not None else 0.5)
    return s
