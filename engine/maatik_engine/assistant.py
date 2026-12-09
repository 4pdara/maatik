"""The owner's assistant in the editor, step 1: diagnosis only (owner's decision, 09.12.2026).

The owner asks a question about one page, in Hebrew. Claude gets the scan (made smaller), the
page's lines as the engine stores them (in reading order: status, marks, place on the scan,
text and what the engine read), and what the engine's own checks find (transcription placement,
a fold between two pages, columns, lines across them). It answers in simple Hebrew and may
suggest actions, only from the editor's own tools (ACTIONS). It changes nothing: no page is
written, and the suggested actions are only shown.

Spending: every request is logged with its cost (usage.jsonl); requests stop at the monthly cap
(CAP_USD, the owner's choice). The key comes from the Modal secret maatik-anthropic (the GitHub
secret ANTHROPIC_API_KEY); it is never logged.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

MODEL = "claude-opus-5-5"
EFFORT = "medium"
MAX_TOKENS = 12000
# Anthropic list prices per million tokens (the same as experiments/ai_options/app.py).
USD_PER_MTOK_IN, USD_PER_MTOK_OUT = 4.0, 20.0
CAP_USD = 10.0
MAX_QUESTION = 1000
IMAGE_LONG_SIDE = 1568

# The editor's tools the assistant may suggest: key -> the menu item the owner looks for.
ACTIONS = {
    "realign": "שבץ מחדש את התעתוק",
    "split_across": "פצל את השורות שחוצות את הטורים",
    "order_columns": "סדר לפי הטורים",
    "order_lines": "סדר את השורות (בלחיצות)",
    "merge_windows": "אחד לשורה אחת (שורה שנחתכה בגלל חלון בכתב)",
    "merge": "אחד עם השורה הבאה",
    "split": "פצל שורה",
    "edit_box": "ערוך את המסגרת של השורה",
    "reread_line": "קרא מחדש את השורה",
    "add_line": "הוסף שורה שחסרה",
    "delete_line": "מחק שורה",
    "read_sideways": "קרא כתב שכתוב לרוחב",
    "paste_page": "הדבק תעתוק לעמוד",
    "recognize_again": "זהה מחדש את העמוד",
    "check_by_hand": "לבדוק בעין ולתקן ידנית",
}

SYSTEM = """You help the owner of a Hebrew manuscript transcription service (handwritten rabbinic manuscripts, 18th-20th century) understand problems on one page of the editor. The owner is not technical.

You get the page scan (made smaller), the page's lines as stored, in reading order, and what the engine's checks found. Each line has: its number in reading order, status (approved / pending), marks, its place on the scan (x from left to right, y from top; Hebrew is read right to left, so the right column comes first), the text shown to the proofreader, and what the engine (our own OCR model) read there.

What the marks mean:
- unplaced: the uploaded transcription gave this line text far from what the engine read (another line's text), so it was held back; the line shows the engine's reading.
- suspect: the text is very far from the engine's reading (probably another line's text).
- likely: from the transcription, between two sure lines: probably right.
- derived: the line was split or merged by hand.

Rules:
- Answer in simple Hebrew only, short and concrete: what is wrong, on which lines (by number), and why.
- You change nothing. You may suggest actions, only from this list (use the key): {actions}
- Never suggest rewriting the author's words, fixing spelling or grammar, or expanding abbreviations.
- If you cannot tell from what you see, say so; do not guess. Say what to check instead.
- The engine's reading has letter errors (about 8% of letters); that alone is not a problem with the page."""

SCHEMA = {
    "type": "object",
    "properties": {
        "answer": {"type": "string"},
        "actions": {"type": "array", "items": {
            "type": "object",
            "properties": {"action": {"type": "string", "enum": list(ACTIONS)},
                           "lines": {"type": "array", "items": {"type": "integer"}},
                           "why": {"type": "string"}},
            "required": ["action", "lines", "why"], "additionalProperties": False}},
    },
    "required": ["answer", "actions"],
    "additionalProperties": False,
}


def _xs(l: dict) -> tuple[int, int, int]:
    pts = l.get("boundary") or l.get("baseline") or [[0, 0]]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return int(min(xs)), int(max(xs)), int(sum(ys) / len(ys))


def page_context(page: dict, manuscript: dict | None = None) -> str:
    """The page as text for the assistant: checks first, then every line."""
    from . import placement
    from .columns import across, backed_across, gutter, partial_gap
    from .layout import fold, pages_of_scan

    lines = sorted(page.get("lines", []), key=lambda l: l["order"])
    main = [l for l in lines if l.get("region") == "main"]
    width = (page.get("image") or {}).get("width") or 0
    rep = placement.page_report(page)
    out = [f"Scan: {width} x {(page.get('image') or {}).get('height')} pixels. Lines: {len(lines)} ({len(main)} main text)."]
    m = manuscript or {}
    out.append(f"Manuscript has an uploaded transcription: {'yes' if m.get('has_transcription') else 'no'}.")
    if page.get("imported"):
        out.append("This page got its text from the uploaded transcription.")
    out.append(f"Transcription placement: {rep['suspect']} of {rep['main']} main lines suspect or held back; "
               f"the page as a whole {'has slipped' if rep['off'] else 'is not marked as slipped'}.")
    X = fold(main)
    halves = pages_of_scan(main)
    if X is not None:
        out.append(f"The scan holds two pages side by side; the fold is at x={int(X)} (right page first).")
    num = {l["id"]: k + 1 for k, l in enumerate(lines)}
    for h, half in enumerate(halves):
        g = (gutter(half, width) or partial_gap(half, width)) if width else None
        name = ("right page" if h == 0 else "left page") if len(halves) == 2 else "page"
        if g is None:
            out.append(f"Columns on the {name}: one column (or none found).")
        else:
            ac = [num[i] for i in backed_across(half, g, across(half, g))]
            out.append(f"Columns on the {name}: two, gap at x={int(g)}"
                       + (f"; lines across the gap (two columns read as one line): {ac}" if ac else "; no line runs across it") + ".")
    if page.get("layout_checked"):
        out.append("The owner marked the line finding on this page as checked.")
    out.append("")
    out.append("Lines (number | region | status | marks | x from-to, y | text || engine read):")
    for k, l in enumerate(lines):
        x0, x1, y = _xs(l)
        marks = [k_ for k_ in ("unplaced", "likely") if l.get(k_)]
        if placement.suspect(l) and not l.get("unplaced"):
            marks.append("suspect")
        if l.get("derived_from"):
            marks.append("derived")
        if l.get("source") == "manual":
            marks.append("drawn by hand")
        out.append(f"{k + 1} | {l.get('region')} | {l.get('status')} | {','.join(marks) or '-'} | {x0}-{x1}, {y} | "
                   f"{(l.get('text') or '')[:120]} || {(l.get('engine_text') or '')[:120]}")
    return "\n".join(out)


def small_jpeg(path: Path) -> bytes:
    import io

    from PIL import Image

    with Image.open(path) as im:
        im = im.convert("RGB")
        im.thumbnail((IMAGE_LONG_SIDE, IMAGE_LONG_SIDE))
        b = io.BytesIO()
        im.save(b, "JPEG", quality=85)
        return b.getvalue()


def month_key(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).strftime("%Y-%m")


def month_spent(usage: Path, now: datetime | None = None) -> float:
    """What the assistant cost this calendar month (UTC), from its usage log."""
    if not usage.exists():
        return 0.0
    key, total = month_key(now), 0.0
    for row in usage.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(row)
        except ValueError:
            continue
        if str(r.get("at", "")).startswith(key):
            total += float(r.get("usd") or 0)
    return round(total, 4)


def cost(input_tokens: int, output_tokens: int) -> float:
    return round(input_tokens / 1e6 * USD_PER_MTOK_IN + output_tokens / 1e6 * USD_PER_MTOK_OUT, 4)


def clean_reply(reply: dict, n_lines: int) -> dict:
    """Keep only known actions and line numbers that exist."""
    acts = []
    for a in reply.get("actions") or []:
        if not isinstance(a, dict) or a.get("action") not in ACTIONS:
            continue
        lines = [int(x) for x in a.get("lines") or [] if isinstance(x, int) and 1 <= x <= n_lines]
        acts.append({"action": a["action"], "label": ACTIONS[a["action"]], "lines": lines,
                     "why": str(a.get("why") or "")[:500]})
    return {"answer": str(reply.get("answer") or "").strip(), "actions": acts[:8]}


class AssistantError(RuntimeError):
    """A Hebrew message for the owner, and what the request cost if Claude answered at all."""

    def __init__(self, message: str, use: dict | None = None):
        super().__init__(message)
        self.use = use or {}


def ask(question: str, page: dict, image: Path, manuscript: dict | None = None) -> tuple[dict, dict]:
    """(reply, usage) from Claude. Raises AssistantError with a Hebrew message on failure."""
    import base64

    import anthropic

    client = anthropic.Anthropic(max_retries=4)  # reads ANTHROPIC_API_KEY
    system = SYSTEM.format(actions="; ".join(f"{k} ({v})" for k, v in ACTIONS.items()))
    content = [
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                     "data": base64.standard_b64encode(small_jpeg(image)).decode()}},
        {"type": "text", "text": page_context(page, manuscript) + "\n\nThe owner's question:\n" + question},
    ]
    try:
        r = client.beta.messages.create(
            model=MODEL, max_tokens=MAX_TOKENS, system=system,
            output_config={"effort": EFFORT, "format": {"type": "json_schema", "schema": SCHEMA}},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            messages=[{"role": "user", "content": content}])
    except anthropic.AuthenticationError as e:
        raise AssistantError("המפתח של Claude לא תקין.") from e
    except anthropic.RateLimitError as e:
        raise AssistantError("Claude עמוס כרגע. נסה שוב בעוד דקה.") from e
    except anthropic.APIStatusError as e:
        raise AssistantError(f"Claude החזיר שגיאה ({e.status_code}). נסה שוב.") from e
    except anthropic.APIConnectionError as e:
        raise AssistantError("אין חיבור ל-Claude כרגע. נסה שוב.") from e
    use = {"input_tokens": r.usage.input_tokens, "output_tokens": r.usage.output_tokens,
           "usd": cost(r.usage.input_tokens, r.usage.output_tokens), "model": getattr(r, "model", MODEL)}
    if r.stop_reason == "refusal":
        raise AssistantError("Claude לא ענה על השאלה הזו.", use)
    text = next((b.text for b in r.content if b.type == "text"), None)
    try:
        reply = json.loads(text or "")
    except ValueError as e:
        raise AssistantError("התשובה של Claude נקטעה. נסה שאלה קצרה יותר.", use) from e
    return clean_reply(reply, len(page.get("lines", []))), use


def usage_report(usage: Path, days: int = 30, now: datetime | None = None) -> dict:
    """The assistant's use for the statistics screen: this month against the cap, the chosen
    period (requests, cost, errors, by person and by manuscript), each of the last six months,
    and the latest requests."""
    from datetime import timedelta

    now = now or datetime.now(timezone.utc)
    rows = []
    if usage.exists():
        for line in usage.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
                r["_at"] = datetime.fromisoformat(r["at"])
            except (ValueError, KeyError, TypeError):
                continue
            rows.append(r)
    since = now - timedelta(days=days)
    period = [r for r in rows if r["_at"] >= since]
    by_user: dict[str, dict] = {}
    by_ms: dict[str, dict] = {}
    for r in period:
        for key, table in ((r.get("by") or "?", by_user), (r.get("slug") or "?", by_ms)):
            t = table.setdefault(key, {"requests": 0, "usd": 0.0})
            t["requests"] += 1
            t["usd"] = round(t["usd"] + float(r.get("usd") or 0), 4)
    months = []
    y, m = now.year, now.month
    for _ in range(6):
        key = f"{y:04d}-{m:02d}"
        rs = [r for r in rows if str(r.get("at", "")).startswith(key)]
        months.append({"month": key, "requests": len(rs), "usd": round(sum(float(r.get("usd") or 0) for r in rs), 4)})
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    recent = [{k: r.get(k) for k in ("at", "slug", "page", "by", "usd", "seconds")} | {"failed": bool(r.get("error"))}
              for r in sorted(rows, key=lambda r: r["_at"], reverse=True)[:15]]
    return {"month_usd": month_spent(usage, now), "cap_usd": CAP_USD, "days": days,
            "period": {"requests": len(period), "usd": round(sum(float(r.get("usd") or 0) for r in period), 4),
                       "failed": sum(bool(r.get("error")) for r in period),
                       "seconds_avg": round(sum(float(r.get("seconds") or 0) for r in period) / len(period), 1) if period else None},
            "by_user": by_user, "by_manuscript": by_ms, "months": months, "recent": recent}
