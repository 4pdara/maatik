"""Bring an existing transcription (a Word or text file) into a manuscript.

The transcription is running text for the whole manuscript: no page or line breaks are
needed. It is aligned, character by character, with what the engine read on every line
of every page, in page order and reading order (align.align_lines). Then:

- a line whose alignment is solid gets the transcription's text and is approved: it can
  teach the model and measure it;
- a line whose alignment is unsure gets the text as a suggestion and stays pending, for
  the person to check in the editor (a wrong split would teach the model wrong text);
- page furniture (running head, page number, catchword: layout.furniture_kinds) is marked
  as such and kept out of the alignment, since transcriptions leave it out.

What the engine read (engine_text, words, confidences) is never changed, so its own
reading stays visible next to the transcription.

Pages someone already worked on in the editor are not written. They still take part in
the alignment (their text is part of the transcription), so the pages after them line up.
"""
from __future__ import annotations

import io
import re
import unicodedata
from datetime import datetime, timezone

from .align import align_lines, prepare_transcription
from .layout import furniture_kinds
from .metrics import normalize, score
from .pagejson import EDITORIAL_MARKS, without_editorial_marks

MAX_BYTES = 20 * 1024 * 1024
# A chunk much longer than what the engine read is not this line's text (e.g. the rest of a
# transcription that runs past the scanned pages ends up on the last line).
MAX_STRETCH = 3.0


def read_file(data: bytes, filename: str) -> str:
    """The text of a .docx or a plain text file."""
    name = filename.lower()
    if name.endswith(".docx") or data[:2] == b"PK":
        from docx import Document

        doc = Document(io.BytesIO(data))
        parts = [p.text for p in doc.paragraphs]
        for table in doc.tables:
            for row in table.rows:
                parts.extend(c.text for c in row.cells)
        return "\n".join(parts)
    if name.endswith(".doc"):
        raise ValueError("קובץ ‎.doc‎ ישן: שמור אותו ב-Word כ-‎.docx‎ ונסה שוב.")
    for enc in ("utf-8-sig", "cp1255"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ValueError("לא הצלחתי לקרוא את הקובץ כטקסט. העלה ‎.docx‎ או קובץ טקסט.")


def _hebrew_letters(s: str) -> int:
    return len(re.findall(r"[א-ת]", s))


# A paragraph that is only a number: the transcriber's page number, not text.
_PAGE_NUMBER = re.compile(r"^\d{1,4}$")
# Numbering the transcriber put at the start of a paragraph: "א. ", "טז. ", "3) ".
_NUMBERING = re.compile(r"^(?:[א-ת]{1,3}|\d{1,3})[.)]\s+")
# Short paragraphs before the text proper (a title, years) are likely not on the page.
_OPENING_SHORT = 12
_OPENING_ENDS = 60


def clean(text: str, skip: frozenset[int] | set[int] = frozenset()) -> tuple[str, list[str], dict]:
    """The transcription as it is aligned with the lines: without the paragraphs the person
    left out (`skip`: paragraph numbers), page numbers, numbering at the start of paragraphs,
    notes in square brackets and the transcriber's punctuation. Returns (text, notes, report);
    the report lists the paragraphs, with the ones that look like they are not on the pages
    (a catalogue line, a title, years) suggested for leaving out."""
    paras, kept = [], []
    page_numbers = numbering = 0
    opening = True
    for i, raw in enumerate(text.split("\n")):
        p = unicodedata.normalize("NFC", raw).strip()
        if not p:
            continue
        if _PAGE_NUMBER.match(p):
            page_numbers += 1
            continue
        letters = _hebrew_letters(p)
        latin = bool(re.search(r"[A-Za-z]", p))
        if letters >= _OPENING_ENDS:
            opening = False
        paras.append({"i": i, "start": p[:90], "letters": letters,
                      "suggest_skip": latin or (opening and letters < _OPENING_SHORT), "skipped": i in skip})
        if i in skip:
            continue
        p, n = _NUMBERING.subn("", p, count=1)
        numbering += n
        kept.append(p)
    main, notes = prepare_transcription("\n".join(kept))
    marks = sum(main.count(m) for m in EDITORIAL_MARKS)
    main = without_editorial_marks(main)
    return main, notes, {"paragraphs": paras, "page_numbers": page_numbers, "numbering": numbering,
                         "marks_removed": marks, "skipped": sorted(skip)}


def writable(page: dict) -> bool:
    """A page nobody has worked on, or whose only work is a previous import."""
    imported = page.get("imported") or {}
    if imported.get("revision") == page["revision"]:
        return True
    return not page.get("removed_lines") and all(
        l["status"] == "pending" and l["source"] == "engine" for l in page["lines"])


def apply(pages: list[tuple[int, dict]], text: str, *, file_name: str = "", by: str | None = None,
          skip: frozenset[int] | set[int] = frozenset()) -> dict:
    """Align `text` over the pages and write it into the page dicts, in place.

    pages: (page number, page JSON) in page order. Returns the report; every changed page
    gets a new revision and an "imported" stamp."""
    main, notes, cleaning = clean(text, skip)
    if _hebrew_letters(main) < 20:
        raise ValueError("לא נמצא בקובץ טקסט עברי לשיבוץ.")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")

    order: list[tuple[int, dict]] = []   # (page number, line) for every aligned line
    per_page = {}
    for n, page in pages:
        can_write = writable(page)
        lines = sorted(page["lines"], key=lambda l: l["order"])
        kinds = furniture_kinds(lines) if can_write else {}
        info = {"page": n, "written": False, "protected": not can_write, "lines": len(lines),
                "approved": 0, "suggested": 0, "unmatched": 0,
                "heading": 0, "folio": 0, "catchword": 0}
        for l in lines:
            if can_write and l["status"] != "approved" and l["region"] == "main" and l["id"] in kinds:
                l["region"] = kinds[l["id"]]
            if l["region"] in ("heading", "folio", "catchword"):
                info[l["region"]] += 1
            if l["region"] != "main":
                continue
            order.append((n, l))
        per_page[n] = info

    def anchor(l: dict) -> str:
        # Text the person approved is the best guide; otherwise what the engine read.
        return l["text"] if l["status"] == "approved" else (l.get("engine_text") or l["text"])

    matches = align_lines([anchor(l) for _, l in order], main) if order else []
    writable_pages = {n for n, p in pages if per_page[n]["protected"] is False}
    used_until = 0
    for (n, l), m in zip(order, matches):
        if m.text:
            at = main.find(m.text, used_until)
            if at >= 0:
                used_until = at + len(m.text)
        if n not in writable_pages:
            continue
        seen = normalize(l.get("engine_text") or l["text"])
        too_long = len(m.text) > MAX_STRETCH * max(len(seen), 8)
        if not m.text or too_long:
            per_page[n]["unmatched"] += 1
            continue
        l["text"] = m.text
        if m.confident:
            l["status"] = "approved"
            per_page[n]["approved"] += 1
        else:
            l["status"] = "pending"
            per_page[n]["suggested"] += 1

    # What the engine read on its own, against the approved transcription: the "before" number.
    alone = {n: [] for n, _ in pages}
    for n, page in pages:
        if n not in writable_pages:
            continue
        page["revision"] += 1
        page["imported"] = {"at": now, "revision": page["revision"], "file": file_name, "by": by}
        per_page[n]["written"] = True
        for l in page["lines"]:
            if l["status"] == "approved" and l["source"] == "engine" and l.get("engine_text") is not None:
                alone[n].append((l["engine_text"], l["text"]))
    for n in per_page:
        per_page[n]["model_alone"] = score(alone[n]) if alone[n] else None
    all_pairs = [p for ps in alone.values() for p in ps]
    models = sorted({l.get("model_version") or "?" for _, page in pages for l in page["lines"]
                     if l["source"] == "engine"})
    leftover = main[used_until:].strip() if matches else main
    return {
        "file": file_name, "at": now, "by": by,
        "transcription": {"chars": len(main), "words": len(main.split()), "notes_in_brackets": len(notes),
                          "unused_tail_chars": len(leftover), "unused_tail_start": leftover[:120], **cleaning},
        "pages": [per_page[n] for n, _ in pages],
        "totals": {k: sum(p[k] for p in per_page.values())
                   for k in ("lines", "approved", "suggested", "unmatched", "heading", "folio", "catchword")},
        "pages_written": sum(1 for p in per_page.values() if p["written"]),
        "pages_protected": [p["page"] for p in per_page.values() if p["protected"]],
        "model_alone": {"models": models, **score(all_pairs)} if all_pairs else None,
    }


def realign_page(pages: list[tuple[int, dict]], text: str, target: int,
                 skip: frozenset[int] | set[int] = frozenset()) -> dict:
    """Split the transcription over the lines of one page again, in the page's current order
    (after the person put its lines in reading order: the import split it in the old order).

    The whole manuscript takes part in the alignment, so the page's share of the transcription
    is found as in the import. On the target page what the engine read is the guide (its texts
    were put on the wrong lines); on the other pages, approved text, as in the import. Only the
    target page is changed: its main lines get their text again, approved where the alignment
    is solid and pending otherwise. A line nothing fits gets back what the engine read, pending."""
    main, _, _ = clean(text, skip)
    if _hebrew_letters(main) < 20:
        raise ValueError("לא נמצא טקסט עברי בתעתוק שהועלה.")
    order: list[tuple[int, dict]] = []
    for n, page in pages:
        for l in sorted(page["lines"], key=lambda l: l["order"]):
            if l["region"] == "main":
                order.append((n, l))

    def anchor(n: int, l: dict) -> str:
        if n == target or l["status"] != "approved":
            return l.get("engine_text") or l["text"]
        return l["text"]

    matches = align_lines([anchor(n, l) for n, l in order], main) if order else []
    info = {"page": target, "lines": 0, "approved": 0, "suggested": 0, "unmatched": 0, "changed": 0}
    for (n, l), m in zip(order, matches):
        if n != target:
            continue
        info["lines"] += 1
        before = (l["text"], l["status"])
        seen = normalize(l.get("engine_text") or l["text"])
        if not m.text or len(m.text) > MAX_STRETCH * max(len(seen), 8):
            info["unmatched"] += 1
            if l["source"] == "engine" and l.get("engine_text"):
                l["text"], l["status"] = l["engine_text"], "pending"
        else:
            l["text"] = m.text
            l["status"] = "approved" if m.confident else "pending"
            info["approved" if m.confident else "suggested"] += 1
        info["changed"] += (l["text"], l["status"]) != before
    return info
