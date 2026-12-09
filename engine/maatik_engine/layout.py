"""Page layout helpers that need nothing but the standard library.

- column_order(): reading order on pages with two side-by-side columns.
- furniture_lines(): running heads, page numbers and catchwords.
- reading_order(): the order the engine stores, using column_order().
"""

from __future__ import annotations


def _xspan(l: dict) -> tuple[float, float]:
    pts = l.get("boundary") or l["baseline"]
    xs = [p[0] for p in pts]
    return min(xs), max(xs)


def fold(lines: list[dict]) -> float | None:
    """The fold of a scan of two pages side by side: an x between 30% and 70% of the text's
    width that no line crosses, with a band at least 1.5% of the width empty around it and five
    lines or more on each side. None for a single page. Same rule as web geometry.ts foldX."""
    body = [l for l in lines if l.get("region") != "decoration" and len(l.get("baseline") or []) >= 1]
    if len(body) < 10:
        return None
    spans = [_xspan(l) for l in body]
    lo, hi = min(a for a, _ in spans), max(b for _, b in spans)
    W = max(hi - lo, 1)
    step = max(2, round(W / 400))
    best, start = None, None
    x = lo + 0.3 * W
    while x <= lo + 0.7 * W + step:
        free = x <= lo + 0.7 * W and not any(a < x < b for a, b in spans)
        if free and start is None:
            start = x
        if not free and start is not None:
            width = x - start
            if best is None or width > best[1]:
                best = ((start + x - step) / 2, width)
            start = None
        x += step
    if best is None or best[1] < 0.015 * W:
        return None
    X = best[0]
    right = sum(a >= X for a, _ in spans)
    left = sum(b <= X for _, b in spans)
    return X if right >= 5 and left >= 5 else None


def pages_of_scan(lines: list[dict]) -> list[list[dict]]:
    """The lines of each page of the scan, right page first (one group for a single page)."""
    X = fold(lines)
    if X is None:
        return [lines]
    right = [l for l in lines if sum(_xspan(l)) / 2 >= X]
    ids = {id(l) for l in right}
    return [right, [l for l in lines if id(l) not in ids]]


def column_order(lines: list[dict], full_width: float = 0.75) -> list[dict]:
    """column_order_one for each page of the scan (a scan can hold two pages side by side,
    each with its own columns: Birdugo, 09.12.2026), the right page first."""
    return [l for half in pages_of_scan(lines) for l in column_order_one(half, full_width)]


def column_order_one(lines: list[dict], full_width: float = 0.75) -> list[dict]:
    """Reading order for pages with two columns, right column first (RTL).

    Kraken orders lines top to bottom, which interleaves side-by-side columns.
    A run of narrow lines (between full-width lines) is a column block: its
    right-column lines come first, then its left-column lines, each top to bottom.
    """
    if not lines:
        return []

    def xr(l):
        pts = l["boundary"] or l["baseline"]
        xs = [p[0] for p in pts]
        return min(xs), max(xs)

    def ytop(l):
        return min(p[1] for p in l["baseline"])

    lefts = sorted(xr(l)[0] for l in lines)
    rights = sorted(xr(l)[1] for l in lines)
    text_left = lefts[len(lefts) // 10]
    text_right = rights[(len(rights) * 9) // 10]
    width = max(text_right - text_left, 1)
    mid = (text_left + text_right) / 2

    def kind(l):
        a, b = xr(l)
        if (b - a) >= full_width * width:
            return "full"
        return "right" if (a + b) / 2 >= mid else "left"

    ordered, block = [], []

    def flush():
        ordered.extend(sorted((l for l in block if kind(l) == "right"), key=ytop))
        ordered.extend(sorted((l for l in block if kind(l) == "left"), key=ytop))
        block.clear()

    for l in sorted(lines, key=ytop):
        if kind(l) == "full":
            flush()
            ordered.append(l)
        else:
            block.append(l)
    flush()
    return ordered


def furniture_lines(lines: list[dict], narrow: float = 0.3) -> set[str]:
    """Ids of page furniture: running head, page number, catchword.

    Narrow lines above the first wide line or below the last wide line. A
    transcription usually leaves them out (the catchword repeats the first word
    of the next page), so they are kept out of the alignment.
    """
    if not lines:
        return set()

    def xr(l):
        pts = l["boundary"] or l["baseline"]
        xs = [p[0] for p in pts]
        return min(xs), max(xs)

    def y(l):
        return min(p[1] for p in l["baseline"])

    lefts = sorted(xr(l)[0] for l in lines)
    rights = sorted(xr(l)[1] for l in lines)
    width = max(rights[(len(rights) * 9) // 10] - lefts[len(lefts) // 10], 1)
    wide = [l for l in lines if (xr(l)[1] - xr(l)[0]) >= 0.6 * width]
    if not wide:
        return set()
    top, bottom = min(y(l) for l in wide), max(y(l) for l in wide)
    return {l["id"] for l in lines
            if (xr(l)[1] - xr(l)[0]) < narrow * width and (y(l) < top or y(l) > bottom)}


_FOLIO_MAX_CHARS = 5


def furniture_kinds(lines: list[dict]) -> dict[str, str]:
    """Page furniture by kind: {line id: "heading" | "folio" | "catchword"}.

    Uses furniture_lines() (narrow lines above or below the text block). Above the text: a
    short one with no space (a page or folio number such as "רמא" or "12") is "folio", any
    other is the running "heading". Below the text: "catchword" (the first word of the next
    page), unless it is short and a number. A guess for the person to correct in the editor.
    """
    ids = furniture_lines(lines)
    if not ids:
        return {}
    body = [l for l in lines if l["id"] not in ids]
    top = min((min(p[1] for p in l["baseline"]) for l in body), default=0)
    out = {}
    for l in lines:
        if l["id"] not in ids:
            continue
        text = (l.get("engine_text") or l.get("text") or "").strip()
        short_number = (len(text) <= _FOLIO_MAX_CHARS and " " not in text
                        and (text.isdigit() or not any(ch in text for ch in "םןץףך")))
        above = min(p[1] for p in l["baseline"]) < top
        if above:
            out[l["id"]] = "folio" if short_number and len(text) <= 4 else "heading"
        else:
            out[l["id"]] = "folio" if text.isdigit() else "catchword"
    return out


def is_sideways(line: dict) -> bool:
    """A line written up or down the page: its baseline runs more down than across."""
    b = line.get("baseline") or []
    return len(b) >= 2 and abs(b[-1][1] - b[0][1]) > abs(b[-1][0] - b[0][0])


def reading_order(lines: list[dict]) -> list[dict]:
    """Return the lines in reading order with their "order" field renumbered.

    Kraken orders lines top to bottom, which interleaves two columns; this puts
    the right column before the left one. Lines without geometry keep their
    relative place at the end.
    """
    placed = [l for l in lines if (l.get("boundary") or l.get("baseline")) and l.get("baseline")]
    rest = [l for l in lines if l not in placed]
    # Specks and stray marks (region "decoration") neither decide the columns nor come first:
    # they go after the text, top to bottom.
    # Lines written up or down the page (sideways writing in a margin) come after the text,
    # in the order they already have; they neither decide the columns nor break them.
    sideways = [l for l in placed if l.get("region") != "decoration" and is_sideways(l)]
    text = [l for l in placed if l.get("region") != "decoration" and not is_sideways(l)]
    decor = sorted((l for l in placed if l.get("region") == "decoration"), key=lambda l: min(p[1] for p in l["baseline"]))
    ordered = column_order(text) + sideways + decor + rest
    for i, l in enumerate(ordered):
        l["order"] = i
    return ordered
