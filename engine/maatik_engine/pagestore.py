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


# ---------------------------------------------------------------- whole manuscript


def copies_of(ms_root: Path, slug: str) -> list[str]:
    """Manuscripts made as a copy of this one (same_as): they borrow its model."""
    return sorted(d.name for d in ms_root.iterdir()
                  if d.is_dir() and d.name != slug and _load(d / "manuscript.json").get("same_as") == slug)


def folder_size(p: Path) -> tuple[int, int]:
    total = files = 0
    for f in p.rglob("*"):
        if f.is_file():
            total += f.stat().st_size
            files += 1
    return total, files


def delete_manuscript(ms_root: Path, slug: str, log_dir: Path, *, confirm: str, by: str | None = None,
                      now: datetime | None = None) -> dict:
    """Erase a whole manuscript from the Volume (scans, pages, transcriptions, its own models),
    to free the space. Unlike a page, it cannot be restored. Kept: its cost log (runs.jsonl,
    CLAUDE.md rule 2) as log_dir/<slug>-<stamp>.runs.jsonl, and one line about it in
    log_dir/manuscripts.jsonl (name, when, by whom, size), with no text from the pages.

    confirm must be the manuscript's name (or its slug when it has none). A manuscript that
    has a copy (same_as) is not deleted: the copy borrows its model; delete the copy first."""
    ms_dir = ms_root / slug
    if not (ms_dir.is_dir() and ms_dir.parent == ms_root):
        raise FileNotFoundError(slug)
    m = _load(ms_dir / "manuscript.json")
    expected = (m.get("name") or slug).strip()
    if confirm.strip() != expected:
        raise ValueError("השם שהוקלד לא תואם את שם כתב היד")
    copies = copies_of(ms_root, slug)
    if copies:
        names = [(_load(ms_root / c / "manuscript.json").get("name") or c) for c in copies]
        raise PermissionError("יש עותק של כתב היד הזה, והוא משתמש במודל שלו. קודם מוחקים את העותק: " + ", ".join(names))
    now = now or datetime.now(timezone.utc)
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    size, files = folder_size(ms_dir)
    pages = len(list((ms_dir / "pages").glob("[0-9][0-9][0-9][0-9].jpg"))) if (ms_dir / "pages").is_dir() else 0
    log_dir.mkdir(parents=True, exist_ok=True)
    runs = ms_dir / "runs.jsonl"
    if runs.exists():
        shutil.copy2(runs, log_dir / f"{slug}-{stamp}.runs.jsonl")
    record = {"slug": slug, "name": m.get("name"), "deleted_at": now.isoformat(), "by": by, "pages": pages,
              "bytes": size, "files": files, "training_permission": m.get("training_permission"),
              "active_model": m.get("active_model")}
    with (log_dir / "manuscripts.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    shutil.rmtree(ms_dir)
    return record
