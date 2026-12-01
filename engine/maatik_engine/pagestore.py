"""Deleting a page from a manuscript, and bringing it back.

A deleted page is moved aside, never erased: every file of the page (scan, page JSON,
engine output, thumbnail, doubt marks) goes to deleted/<nnnn>-<stamp>/ inside the
manuscript, and manuscript.json lists it under "deleted_pages". Restoring moves the files
back. A deleted page's number is not given to a new upload, so a restore never collides
and a browser never shows an old cached scan for a new page.

The split into training and test pages is not changed (rule 6: it is set once). A deleted
test page simply has nothing left to measure; restoring it brings it back as a test page.
"""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path


def _load(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def _save(p: Path, data: dict) -> None:
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def page_files(ms_dir: Path, n: int) -> list[Path]:
    """Every file that belongs to page n (all start with its 4-digit number and a dot)."""
    return sorted((ms_dir / "pages").glob(f"{n:04d}.*"))


def deleted_numbers(manuscript: dict) -> set[int]:
    return {d["page"] for d in manuscript.get("deleted_pages", []) if not d.get("restored_at")}


def delete_page(ms_dir: Path, n: int, *, by: str | None = None, now: datetime | None = None) -> dict:
    files = page_files(ms_dir, n)
    if not any(f.name == f"{n:04d}.jpg" for f in files):
        raise FileNotFoundError(f"page {n} does not exist")
    now = now or datetime.now(timezone.utc)
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    dest = ms_dir / "deleted" / f"{n:04d}-{stamp}"
    if dest.exists():
        raise FileExistsError(f"{dest} exists")
    dest.mkdir(parents=True)
    page = _load(ms_dir / "pages" / f"{n:04d}.json")
    for f in files:
        shutil.move(str(f), dest / f.name)
    mpath = ms_dir / "manuscript.json"
    m = _load(mpath)
    test = n in set((m.get("split") or {}).get("test", []))
    lines = page.get("lines", [])
    entry = {"page": n, "label": (m.get("page_labels") or {}).get(str(n)), "deleted_at": now.isoformat(timespec="seconds"),
             "by": by, "dir": dest.relative_to(ms_dir).as_posix(), "files": len(files), "test_page": test,
             "lines": len(lines), "approved": sum(l.get("status") == "approved" for l in lines)}
    m.setdefault("deleted_pages", []).append(entry)
    _save(mpath, m)
    return entry


def restore_page(ms_dir: Path, n: int, *, by: str | None = None, now: datetime | None = None) -> dict:
    """Bring back the latest deleted copy of page n."""
    mpath = ms_dir / "manuscript.json"
    m = _load(mpath)
    open_entries = [d for d in m.get("deleted_pages", []) if d["page"] == n and not d.get("restored_at")]
    if not open_entries:
        raise FileNotFoundError(f"page {n} is not among the deleted pages")
    entry = open_entries[-1]
    if (ms_dir / "pages" / f"{n:04d}.jpg").exists():
        raise FileExistsError(f"page {n} exists again; not restored over it")
    src = ms_dir / entry["dir"]
    for f in sorted(src.iterdir()):
        shutil.move(str(f), ms_dir / "pages" / f.name)
    src.rmdir()
    entry["restored_at"] = (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")
    entry["restored_by"] = by
    _save(mpath, m)
    return entry
