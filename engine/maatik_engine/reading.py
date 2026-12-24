"""Which model reads a manuscript (the owner, 24.12.2026: a second manuscript of a writer we have
a calibrated model for should be read with that model, not with the general one).

In order: the model a person picked (manuscript.json "reading_model": "general", or "ms:<slug>" for
another manuscript's calibrated model), else the manuscript's own calibrated model, else its script
type's model, else the general model, else the base (shared.fallback). Everything that reads or
trains asks current(), so a page, a line read again, the error report, "improve the model" and what
the site says are always about the same model.

A picked model counts only while it may be used: the other manuscript exists, has a calibrated
model, and may lend it (shared.may_borrow). When not, the order goes on without it. When "improve
the model" makes a version that reads better than the picked one, that version is the manuscript's
own and the pick is over (calibrate.py).

The offer: the writer finder (writers.py) guesses each page when it is first read. When the first
pages agree on a writer who has a model, the site offers it; nothing is read with it until a person
says yes."""

from __future__ import annotations

import re
from pathlib import Path

from . import shared
from .calibrate import active_model_path, load_json
from .train import best_weights

LENT = re.compile(r"^ms:([a-z0-9][a-z0-9-]{0,63})$")
FIRST_PAGES = 10     # the offer looks at the first pages that were guessed
ENOUGH_PAGES = 3     # ... at least this many (or all, in a shorter manuscript)


def lent(ms_root: Path, slug: str, manuscript: dict, choice: str | None) -> tuple[Path, str] | None:
    """The weights and label ("<slug>:v1") of the manuscript a person picked, if it may lend them."""
    m = LENT.match(choice or "")
    if not m or m.group(1) == slug:
        return None
    src = m.group(1)
    source = load_json(ms_root / src / "manuscript.json")
    if not source or not shared.may_borrow(manuscript, src, source):
        return None
    weights, name = active_model_path(ms_root / src, source, Path("/nonexistent"))
    return (weights, f"{src}:{name}") if name != "base" else None


def current(ms_root: Path, models_root: Path, slug: str, manuscript: dict, base: Path, base_label: str) -> tuple[Path, str]:
    """The model that reads this manuscript now: its weights, and its label: "v2" (its own),
    "<slug>:v1" (another manuscript's), "general:v6", "script-<type>:v1" or "base:<model>"."""
    choice = manuscript.get("reading_model")
    if choice == "general":
        hit = shared.active_weights(models_root, "general")
        if hit:
            return hit
    elif choice:
        hit = lent(ms_root, slug, manuscript, choice)
        if hit:
            return hit
    weights, name = active_model_path(ms_root / slug, manuscript, base)
    if name != "base":
        return weights, name
    return shared.fallback(models_root, manuscript, base, base_label)


def describe(ms_root: Path, label: str) -> dict:
    """A label, told apart for the site: kind (own, writer, general, script, base) and version, and
    for another manuscript's model its name and writer."""
    if ":" not in label:
        return {"label": label, "kind": "own", "version": label}
    head, version = label.split(":", 1)
    if head == "base":
        return {"label": label, "kind": "base", "version": None}
    if head == "general" or head.startswith("script-"):
        return {"label": label, "kind": "general" if head == "general" else "script", "version": version}
    m = load_json(ms_root / head / "manuscript.json", {}) or {}
    return {"label": label, "kind": "writer", "version": version, "slug": head, "name": m.get("name"), "writer": m.get("writer")}


def now(ms_root: Path, models_root: Path, slug: str, manuscript: dict, base_label: str) -> dict:
    """What reads the manuscript now, for the site. `lost`: a picked model that cannot be used."""
    label = current(ms_root, models_root, slug, manuscript, Path("/nonexistent"), base_label)[1]
    d = describe(ms_root, label)
    choice = manuscript.get("reading_model")
    used = d["kind"] == "general" if choice == "general" else label.startswith(f"{(choice or '')[3:]}:")
    return {**d, "choice": choice, "lost": bool(choice) and not used}


def same_name(a: str | None, b: str | None) -> bool:
    """The same writer, written a little differently: a title before the name, quotes, spaces."""
    def plain(s: str | None) -> str:
        s = re.sub(r"[\"'׳״`]", "", " ".join((s or "").split()))
        return re.sub(r"^(?:(?:ר|רבי|רב|הרב|מוהר|כהר)\s+)+", "", s)
    return bool(plain(a)) and plain(a) == plain(b)


def options(ms_root: Path, manuscripts: dict[str, dict], slug: str | None = None) -> list[dict]:
    """Every other manuscript with a calibrated model, by name. `allowed`: it may lend it."""
    target = manuscripts.get(slug or "", {})
    out = []
    for src, m in manuscripts.items():
        v = m.get("active_model")
        if src == slug or not v or m.get("same_as") or src.startswith("synthetic-") or not best_weights(ms_root / src / "models" / v):
            continue
        met = load_json(ms_root / src / "models" / v / "metrics.json", {}) or {}
        out.append({"value": f"ms:{src}", "slug": src, "name": m.get("name"), "writer": m.get("writer"), "version": v,
                    "train_lines": met.get("train_lines"), "cer": (met.get("after") or {}).get("cer"),
                    "allowed": shared.may_borrow(target, src, m)})
    return sorted(out, key=lambda o: o["name"] or "")


def agreed_writer(guesses: list[tuple[int, dict]], pages: int) -> dict | None:
    """The writer the first guessed pages agree on: more than half of the pages with enough writing
    to tell, over at least ENOUGH_PAGES of them (all of them in a shorter manuscript)."""
    told = [g for _, g in sorted(guesses, key=lambda x: x[0]) if g.get("closeness") in ("very", "close", "unknown")][:FIRST_PAGES]
    if len(told) < min(ENOUGH_PAGES, max(1, pages)):
        return None
    votes: dict[str, list[str]] = {}
    for g in told:
        if g.get("writer"):
            votes.setdefault(g["writer"], []).append(g["closeness"])
    if not votes:
        return None
    writer, got = max(votes.items(), key=lambda kv: (len(kv[1]), kv[1].count("very")))
    if 2 * len(got) <= len(told):
        return None
    return {"writer": writer, "votes": len(got), "of": len(told), "very": got.count("very")}


def offer(manuscript: dict, guesses: list[tuple[int, dict]], pages: int, opts) -> dict | None:
    """A model to offer, or None. Only for a manuscript that has no model of its own and none
    picked, and not a writer whose model was turned down for it. opts: a function giving
    options(), called only when there is a writer to look for."""
    if manuscript.get("active_model") or manuscript.get("reading_model"):
        return None
    if manuscript.get("writer"):
        found = {"writer": manuscript["writer"], "votes": None, "of": None, "very": None}
    else:
        found = agreed_writer(guesses, pages)
    if not found or any(same_name(found["writer"], w) for w in manuscript.get("reading_model_declined") or []):
        return None
    theirs = [o for o in opts() if o["allowed"] and same_name(o["writer"], found["writer"])]
    if not theirs:
        return None
    best = max(theirs, key=lambda o: o["train_lines"] or 0)
    return {**found, "by": "writer" if found["of"] is None else "guess",
            "value": best["value"], "slug": best["slug"], "name": best["name"], "version": best["version"]}


def problem(ms_root: Path, slug: str, manuscript: dict, choice: str | None) -> tuple[int, str] | None:
    """Why a picked model cannot be used (HTTP status, words for the person), or None."""
    if choice in (None, "general"):
        return None
    m = LENT.match(choice) if isinstance(choice, str) else None
    if not m or m.group(1) == slug:
        return 422, "מודל לא מוכר"
    source = load_json(ms_root / m.group(1) / "manuscript.json")
    if not source:
        return 404, "כתב היד של המודל הזה לא נמצא"
    if not shared.may_borrow(manuscript, m.group(1), source):
        return 403, "המודל של כתב יד אחר מותר רק לעותק שלו, או אם יש לו הרשאת אימון"
    if not lent(ms_root, slug, manuscript, choice):
        return 409, "לכתב היד הזה אין מודל מכויל"
    return None
