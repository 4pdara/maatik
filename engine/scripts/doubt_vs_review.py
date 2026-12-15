"""Doubt marks against the AI page review, on pages a person already proofread (the owner's yes,
15.12.2026: "אז תריץ בדיקה"). The question: can the doubt marking (doubt.py, run after every
recognition) be dropped, leaving the AI review (review.py) to find the engine's mistakes?

Read-only for the manuscripts: no page, doubt file or review file is written. Both methods run
in memory on what the engine read when the page was recognised (each approved line's engine
words), and are scored word by word against the approved text:
- doubt: exactly as doubt_pages does it (second model, BEREL, lexicons, suggestions, joined
  words), except that the manuscript's own approved words leave this page out, as they would
  on a page that was just recognised. Words the person added to the dictionary are not marked,
  as in the editor.
- AI review: review.run on a copy of the page whose lines hold the engine's words.
Before and after, the page, doubt and review files of every chosen page are hashed; the run
says whether they are byte-identical.

Written to the volume: /data/experiments/doubt-vs-review/<stamp>.json (details), and one row in
the assistant's usage log with the Claude cost (so the monthly cap counts it). The log of the
run is public: it prints numbers and slugs only, never text.

    cd engine && modal run scripts/doubt_vs_review.py --pages 20 --max-usd 5.5
"""

import hashlib
import json
import tempfile
import time
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import modal

import modal_app as M

app = modal.App("maatik-doubt-vs-review")
# The container imports this script, and the script imports modal_app (see profile_doubt.py).
doubt_image = M.image.add_local_python_source("modal_app")
light_image = M.assistant_image.add_local_python_source("modal_app")
claude_secret = modal.Secret.from_name(M.ASSISTANT_SECRET_NAME)
OUT = M.DATA / "experiments" / "doubt-vs-review"
SKIP_REGIONS = ("decoration", "signature")


# ---------------------------------------------------------------- shared helpers
def _cmp(w: str) -> str:
    """A word as compared: the lexicon form (NFC, no edge punctuation, plain quote signs)."""
    from maatik_engine import doubt
    from maatik_engine.metrics import normalize

    return doubt.form(normalize(w or ""))


def eligible(page: dict) -> list[dict]:
    """Approved engine lines whose engine words are still what the engine read
    (words joined == engine_text), with an approved text. In reading order."""
    from maatik_engine.metrics import normalize

    out = []
    for l in sorted(page.get("lines", []), key=lambda l: l["order"]):
        if (l.get("status") != "approved" or l.get("source") != "engine" or l.get("region") in SKIP_REGIONS
                or not (l.get("text") or "").strip() or not (l.get("boundary") or l.get("baseline"))):
            continue
        ws = [w for w in l.get("words", []) if normalize(w.get("text", ""))]
        if not ws or normalize(" ".join(w["text"] for w in ws)) != normalize(l.get("engine_text") or ""):
            continue
        out.append(l)
    return out


def _words(l: dict) -> list[str]:
    from maatik_engine.metrics import normalize

    return [w["text"].strip() for w in l["words"] if normalize(w.get("text", ""))]


def _hashes(slug: str, page: int) -> dict:
    d = M._page_dir(slug)
    out = {}
    for name, p in (("page", d / f"{page:04d}.json"), ("doubt", d / f"{page:04d}.doubt.json"),
                    ("review", M._ms_dir(slug) / "reviews" / f"{page:04d}.json")):
        out[name] = hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else "absent"
    return out


def _align(hyp: list[str], ref: list[str]) -> list[int | None]:
    """For each hyp word, the index of the ref word aligned with it (None: none)."""
    n, m = len(ref), len(hyp)
    d = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        d[i][0] = i
    for j in range(m + 1):
        d[0][j] = j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (ref[i - 1] != hyp[j - 1]))
    out: list[int | None] = [None] * m
    i, j = n, m
    while i and j:
        if d[i][j] == d[i - 1][j - 1] + (ref[i - 1] != hyp[j - 1]):
            out[j - 1] = i - 1
            i, j = i - 1, j - 1
        elif d[i][j] == d[i - 1][j] + 1:
            i -= 1
        else:
            j -= 1
    return out


def _dist(a: list[str], b: list[str]) -> int:
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def _letters(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFC", s) if c.isalpha())


def _kind(hyp: list[str], ref: list[str], j: int, i: int | None) -> str:
    """What kind of mistake hyp[j] is (aligned with ref[i])."""
    h = hyp[j]
    if i is None:
        return "extra"
    r = ref[i]
    lh = _letters(h)
    if (i + 1 < len(ref) and lh == _letters(r + ref[i + 1])) or (i > 0 and lh == _letters(ref[i - 1] + r)):
        return "joined"
    if (j + 1 < len(hyp) and _letters(h + hyp[j + 1]) == _letters(r)) or (j > 0 and _letters(hyp[j - 1] + h) == _letters(r)):
        return "split"
    if lh == _letters(r):
        return "quotes"
    return "one_letter" if _dist(list(lh), list(_letters(r))) == 1 else "more"


# ---------------------------------------------------------------- 1. choose the pages
@app.function(image=light_image, volumes={M.DATA.as_posix(): M.volume}, cpu=1.0, memory=2048, timeout=900)
def choose(n_pages: int, per_ms: int, min_lines: int) -> dict:
    """Pages a person proofread: at least `min_lines` eligible lines and 80% of the page's text
    lines, no AI review ever run on the page and no AI fix on its lines (the approved text must
    not lean on the AI). Up to `per_ms` pages a manuscript, from as many manuscripts as there
    are; within a manuscript, test pages first (never trained on), then the most lines."""
    M.volume.reload()
    cands = defaultdict(list)
    for d in sorted((M.DATA / "manuscripts").iterdir()):
        man = M._read_json(d / "manuscript.json")
        if not man or d.name.startswith("synthetic") or man.get("same_as"):
            continue
        test = set((man.get("split") or {}).get("test") or [])
        for f in sorted((d / "pages").glob("[0-9][0-9][0-9][0-9].json")):
            p = int(f.stem)
            if (d / "reviews" / f.name).exists():
                continue
            pg = M._read_json(f) or {}
            lines = pg.get("lines", [])
            if any(x.get("kind") != "signature" for l in lines for x in (l.get("ai_fixes") or [])):
                continue
            text_lines = [l for l in lines if l.get("region") not in SKIP_REGIONS and (l.get("text") or "").strip()]
            el = eligible(pg)
            if len(el) >= min_lines and len(el) >= 0.8 * len(text_lines):
                cands[d.name].append((p in test, len(el), -p))
    picked = []
    by_ms = {s: [(-c[2]) for c in sorted(v, reverse=True)] for s, v in cands.items()}
    # Round robin over the manuscripts (most candidate pages first), per_ms at most each.
    order = sorted(by_ms, key=lambda s: -len(by_ms[s]))
    for k in range(per_ms):
        for s in order:
            if len(picked) < n_pages and k < len(by_ms[s]):
                picked.append((s, by_ms[s][k]))
    picked.sort()
    return {"candidates": {s: len(v) for s, v in by_ms.items()}, "pages": picked,
            "hashes": {f"{s}/{p}": _hashes(s, p) for s, p in picked}}


# ---------------------------------------------------------------- 2. doubt marks, in memory
@app.function(image=doubt_image, retries=0, volumes={M.DATA.as_posix(): M.volume}, cpu=8.0, memory=8192, timeout=3600)
def doubt_dry(pages: list[tuple[str, int]]) -> dict:
    """The doubt marks of doubt_pages, for these pages, in memory. Nothing is written."""
    from maatik_engine import doubt, joined, suggest
    from maatik_engine.calibrate import _write_alto, read_lines
    from maatik_engine.metrics import normalize

    M.volume.reload()
    t0 = time.monotonic()
    lm = doubt.LanguageModel(M.MODELS / "berel", threads=8)
    sefaria = doubt.load_lexicon(M.LEXICON)
    index = suggest.LexiconIndex(sefaria)
    user = set(M._user_words())
    extras = M._extra_lexicons()
    splitter = joined.SplitIndex(sefaria, min_count=joined.JOINED["part_min_count"])
    load_s = time.monotonic() - t0
    out = {"load_seconds": round(load_s, 1), "pages": []}
    own_all: dict[str, Counter] = {}
    for slug, p in pages:
        if slug not in own_all:
            own_all[slug] = Counter(M._own_words(slug))
        page = M._read_json(M._page_dir(slug) / f"{p:04d}.json")
        mine = Counter(doubt.form(w) for l in page["lines"] if l.get("status") == "approved"
                       for w in normalize(l.get("text") or "").split(" ") if w)
        own = {k: v for k, v in (own_all[slug] - mine).items() if v > 0}
        lexicon = doubt.Lexicon(sefaria, extras, own)
        own_alt = {**own, **{w: own.get(w, 0) + 1 for w in user}}
        t = time.monotonic()
        versions = [l.get("model_version") for l in page["lines"] if l["source"] == "engine"]
        primary = max(set(versions), key=versions.count) if versions else None
        other = "ppocrv6-medium" if primary == f"base:{M.DEFAULT_MODEL}" else M.DEFAULT_MODEL
        with tempfile.TemporaryDirectory() as tmp:
            alto = _write_alto(page, M._page_dir(slug) / page["image"]["file"], Path(tmp) / f"{p:04d}.xml")
            second = {lid: hyp for _, lid, _, hyp in read_lines(
                M.MODELS / other / M.BASE_MODELS[other]["filename"], [alto], Path(tmp) / "out", threads=8)}
        t_second = time.monotonic() - t
        marks = doubt.page_doubt(page, lm, lexicon, second, index=index, own=own_alt, splitter=splitter)
        secs = time.monotonic() - t
        keep = {l["id"] for l in eligible(page)}
        out["pages"].append({
            "slug": slug, "page": p, "seconds": round(secs, 1), "second_read_seconds": round(t_second, 1),
            "page_words": sum(len(v) for v in marks.values()),
            "marks": {lid: [{"level": m["level"], "alt": m.get("alt", []), "joined": bool(m.get("joined")),
                             "user": bool(m["level"]) and doubt.form(normalize(w["text"])) in user}
                            for m, w in zip(ms, [w for w in next(l for l in page["lines"] if l["id"] == lid)["words"]
                                                 if normalize(w.get("text", ""))])]
                      for lid, ms in marks.items() if lid in keep}})
    out["seconds"] = round(time.monotonic() - t0, 1)
    return out


# ---------------------------------------------------------------- 3. AI review, in memory
@app.function(image=light_image, secrets=[claude_secret], retries=0, volumes={M.DATA.as_posix(): M.volume},
              cpu=1.0, memory=2048, timeout=900)
def review_dry(slug: str, p: int) -> dict:
    """review.run on a copy of the page holding only the eligible lines, each with the engine's
    words as its text and not approved (as on a page just recognised). Nothing is written."""
    from maatik_engine import review as rv

    M.volume.reload()
    page = M._read_json(M._page_dir(slug) / f"{p:04d}.json")
    lines = [dict(l, text=" ".join(_words(l)), status="pending") for l in eligible(page)]
    for l in lines:
        l.pop("ai_fixes", None)
    copy = dict(page, lines=lines)
    t = time.monotonic()
    try:
        review, _ = rv.run(copy, M._page_dir(slug) / page["image"]["file"], "experiment")
    except Exception as e:  # noqa: BLE001
        return {"slug": slug, "page": p, "error": f"{type(e).__name__}", "usd": 0.0}
    return {"slug": slug, "page": p, "seconds": round(time.monotonic() - t, 1), "usd": review["usd"],
            "input_tokens": review["input_tokens"], "output_tokens": review["output_tokens"],
            "bands": review["bands"], "errors": len(review["errors"]),
            "items": [{k: it[k] for k in ("line_id", "from", "to", "kind", "mechanical")} for it in review["items"]]}


# ---------------------------------------------------------------- 4. score
def _tally() -> dict:
    return {"words": 0, "wrong": 0, "missing_words": 0,
            "doubt": Counter(), "ai": Counter(), "both": Counter(), "kinds": Counter(),
            "kinds_doubt": Counter(), "kinds_ai": Counter()}


def _rate(a: int, b: int):
    return round(a / b, 3) if b else None


def _summary(t: dict) -> dict:
    W, wrong = t["words"], t["wrong"]
    right = W - wrong
    dz, ai, b = t["doubt"], t["ai"], t["both"]
    return {
        "words": W, "wrong_words": wrong, "words_missing_in_engine_reading": t["missing_words"],
        "doubt": {"flagged": dz["flagged"], "flagged_share": _rate(dz["flagged"], W),
                  "caught": dz["caught"], "caught_share": _rate(dz["caught"], wrong), "missed": wrong - dz["caught"],
                  "false_alarms": dz["flagged"] - dz["caught"], "false_alarm_share_of_right": _rate(dz["flagged"] - dz["caught"], right),
                  "high_flagged": dz["high"], "high_caught": dz["high_caught"],
                  "suggestion_top1_right": dz["alt1"], "suggestion_top3_right": dz["alt3"]},
        "ai": {"items": ai["items"], "flagged_words": ai["flagged"], "flagged_share": _rate(ai["flagged"], W),
               "caught": ai["caught"], "caught_share": _rate(ai["caught"], wrong), "missed": wrong - ai["caught"],
               "false_alarms": ai["flagged"] - ai["caught"], "false_alarm_share_of_right": _rate(ai["flagged"] - ai["caught"], right),
               "items_helpful": ai["helpful"], "items_exact": ai["exact"], "items_harmful": ai["harmful"],
               "items_neutral": ai["neutral"], "items_mechanical": ai["mechanical"],
               "missing_words_restored": ai["restored"],
               "word_errors_if_all_taken": ai["after_all"], "word_errors_before": ai["before_all"]},
        "overlap": {"caught_by_both": b["both"], "only_doubt": b["only_doubt"], "only_ai": b["only_ai"], "neither": b["neither"]},
        "wrong_by_kind": dict(t["kinds"]), "doubt_caught_by_kind": dict(t["kinds_doubt"]), "ai_caught_by_kind": dict(t["kinds_ai"]),
    }


@app.function(image=light_image, volumes={M.DATA.as_posix(): M.volume}, cpu=1.0, memory=2048, timeout=900)
def score(chosen: dict, doubts: list[dict], reviews: list[dict], meta: dict) -> dict:
    from maatik_engine import review as rv

    M.volume.reload()
    dmap = {(x["slug"], x["page"]): x for d in doubts for x in d["pages"]}
    rmap = {(x["slug"], x["page"]): x for x in reviews}
    total, per_ms, details = _tally(), defaultdict(_tally), []
    for slug, p in [tuple(x) for x in chosen["pages"]]:
        if (slug, p) not in dmap or (slug, p) not in rmap or rmap[(slug, p)].get("error"):
            continue
        page = M._read_json(M._page_dir(slug) / f"{p:04d}.json")
        dm, rvw = dmap[(slug, p)], rmap[(slug, p)]
        items_by_line = defaultdict(list)
        for it in rvw["items"]:
            items_by_line[it["line_id"]].append(it)
        for l in eligible(page):
            raw = _words(l)
            hyp, ref = [_cmp(w) for w in raw], [_cmp(w) for w in (l.get("text") or "").split()]
            al = _align(hyp, ref)
            wrong = [al[j] is None or ref[al[j]] != hyp[j] for j in range(len(hyp))]
            missing = len(ref) - sum(1 for x in al if x is not None)
            marks = dm["marks"].get(l["id"], [])
            if len(marks) != len(hyp):
                marks = (marks + [{"level": None}] * len(hyp))[: len(hyp)]
            dflag = [bool(m.get("level")) and not m.get("user") for m in marks]
            text = " ".join(raw)
            aflag = [False] * len(hyp)
            line_items = []
            for it in items_by_line.get(l["id"], []):
                a = rv._find(text, it["from"])
                if a < 0:
                    continue
                j0, n = text[:a].count(" "), len(it["from"].split())
                for j in range(j0, min(j0 + n, len(hyp))):
                    aflag[j] = True
                new = rv.replace_once(text, it["from"], it["to"])
                before = _dist(hyp, ref)
                after = _dist([_cmp(w) for w in new.split()], ref) if new is not None else before
                wrong_in_span = sum(wrong[j0:j0 + n])
                line_items.append({"helpful": after < before, "harmful": after > before,
                                   "exact": after < before and before - after >= max(1, wrong_in_span),
                                   "restored": max(0, len(it["to"].split()) - n) if after < before else 0,
                                   "mechanical": it["mechanical"], "from_to": (it["from"], it["to"])})
            all_new = text
            for it in items_by_line.get(l["id"], []):
                all_new = rv.replace_once(all_new, it["from"], it["to"]) or all_new
            for t in (total, per_ms[slug]):
                t["words"] += len(hyp)
                t["wrong"] += sum(wrong)
                t["missing_words"] += missing
                for j in range(len(hyp)):
                    t["doubt"]["flagged"] += dflag[j]
                    t["doubt"]["caught"] += dflag[j] and wrong[j]
                    t["doubt"]["high"] += marks[j].get("level") == "high" and dflag[j]
                    t["doubt"]["high_caught"] += marks[j].get("level") == "high" and dflag[j] and wrong[j]
                    t["ai"]["flagged"] += aflag[j]
                    t["ai"]["caught"] += aflag[j] and wrong[j]
                    if wrong[j]:
                        k = _kind(hyp, ref, j, al[j])
                        t["kinds"][k] += 1
                        t["kinds_doubt"][k] += dflag[j]
                        t["kinds_ai"][k] += aflag[j]
                        t["both"]["both" if dflag[j] and aflag[j] else "only_doubt" if dflag[j]
                                  else "only_ai" if aflag[j] else "neither"] += 1
                        if dflag[j] and al[j] is not None:
                            alts = [_cmp(x) for x in (marks[j].get("alt") or [])]
                            t["doubt"]["alt1"] += bool(alts) and alts[0] == ref[al[j]]
                            t["doubt"]["alt3"] += ref[al[j]] in alts[:3]
                for li in line_items:
                    t["ai"]["items"] += 1
                    t["ai"]["helpful"] += li["helpful"]
                    t["ai"]["exact"] += li["exact"]
                    t["ai"]["harmful"] += li["harmful"]
                    t["ai"]["neutral"] += not li["helpful"] and not li["harmful"]
                    t["ai"]["mechanical"] += li["mechanical"]
                    t["ai"]["restored"] += li["restored"]
                t["ai"]["before_all"] += _dist(hyp, ref)
                t["ai"]["after_all"] += _dist([_cmp(w) for w in all_new.split()], ref)
            details.append({"slug": slug, "page": p, "line": l["id"], "engine": raw, "approved": l.get("text"),
                            "doubt": [m.get("level") for m in marks], "ai_items": [li["from_to"] for li in line_items],
                            "ai_harmful": [li["from_to"] for li in line_items if li["harmful"]]})
    # Costs per page.
    dpages = [x for d in doubts for x in d["pages"]]
    dsec = sum(x["seconds"] for x in dpages)
    load = sum(d["load_seconds"] for d in doubts)
    per_sec = 8.0 * M.USD_PER_CORE_SEC + 8.0 * M.USD_PER_GIB_SEC
    ok_reviews = [r for r in reviews if not r.get("error")]
    claude_usd = round(sum(r["usd"] for r in reviews), 4)
    cost = {
        "doubt_pages": len(dpages), "doubt_seconds_per_page": _rate(dsec, len(dpages)),
        "doubt_seconds_per_page_range": [min(x["seconds"] for x in dpages), max(x["seconds"] for x in dpages)] if dpages else None,
        "doubt_second_read_seconds_per_page": _rate(sum(x["second_read_seconds"] for x in dpages), len(dpages)),
        "doubt_load_seconds_per_worker": _rate(load, len(doubts)),
        "doubt_usd_per_page_estimate": round(dsec * per_sec / max(1, len(dpages)), 5),
        "doubt_usd_per_page_with_load_estimate": round((dsec + load) * per_sec / max(1, len(dpages)), 5),
        "doubt_words_per_page": _rate(sum(x["page_words"] for x in dpages), len(dpages)),
        "review_pages": len(ok_reviews), "review_failed": len(reviews) - len(ok_reviews),
        "review_usd_total": claude_usd, "review_usd_per_page": _rate(claude_usd, len(ok_reviews)),
        "review_seconds_per_page": _rate(sum(r["seconds"] for r in ok_reviews), len(ok_reviews)),
        "review_band_errors": sum(r.get("errors", 0) for r in ok_reviews),
        "modal_usd_all_doubt_workers_estimate": round((dsec + load) * per_sec, 4),
    }
    # The Claude cost, in the assistant's usage log (the monthly cap counts it).
    now = datetime.now(timezone.utc)
    row = {"at": now.isoformat(timespec="seconds"), "kind": "experiment-doubt-vs-review", "slug": None,
           "by": "experiment", "usd": claude_usd, "model": rv.MODEL,
           "input_tokens": sum(r.get("input_tokens") or 0 for r in ok_reviews),
           "output_tokens": sum(r.get("output_tokens") or 0 for r in ok_reviews), "error": None}
    M.ASSISTANT_USAGE.parent.mkdir(parents=True, exist_ok=True)
    with M.ASSISTANT_USAGE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    after = {f"{s}/{p}": _hashes(s, p) for s, p in [tuple(x) for x in chosen["pages"]]}
    same = {k: after[k] == chosen["hashes"][k] for k in after}
    result = {"all": _summary(total), "manuscripts": {s: _summary(t) for s, t in per_ms.items()}, "cost": cost,
              "files_byte_identical": all(same.values()), "changed": [k for k, v in same.items() if not v], **meta}
    OUT.mkdir(parents=True, exist_ok=True)
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    M._write_json(OUT / f"{stamp}.json", {"result": result, "chosen": chosen, "doubts": doubts, "reviews": reviews, "lines": details})
    M.volume.commit()
    result["details_file"] = f"experiments/doubt-vs-review/{stamp}.json"
    return result


@app.local_entrypoint()
def main(pages: int = 20, per_ms: int = 2, min_lines: int = 12, max_usd: float = 5.5, chunk: int = 2):
    chosen = choose.remote(pages, per_ms, min_lines)
    print(json.dumps({"candidate_pages_per_manuscript": chosen["candidates"], "chosen": chosen["pages"]}))
    picked = [tuple(x) for x in chosen["pages"]]
    if not picked:
        raise SystemExit("no pages")
    # The doubt workers start now and run while the reviews go on.
    chunks = [picked[i:i + chunk] for i in range(0, len(picked), chunk)]
    dcalls = [doubt_dry.spawn(c) for c in chunks]
    # The reviews, four pages at a time, stopping before the Claude cost passes max_usd.
    reviews, spent, stopped = [], 0.0, False
    for i in range(0, len(picked), 4):
        batch = picked[i:i + 4]
        per = spent / len(reviews) if reviews else 0.25
        if spent + per * len(batch) > max_usd:
            stopped = True
            print(json.dumps({"stopped_before_budget": True, "spent": round(spent, 3), "reviewed": len(reviews)}))
            break
        for r in review_dry.starmap(batch):
            reviews.append(r)
            spent += r.get("usd") or 0.0
            print(json.dumps({"review": f"{r['slug']}/{r['page']}", "usd": r.get("usd"), "items": len(r.get("items", [])),
                              "error": r.get("error"), "spent": round(spent, 3)}))
    doubts = []
    for c in dcalls:
        try:
            doubts.append(c.get())
        except Exception as e:  # noqa: BLE001
            print(json.dumps({"doubt_worker_failed": type(e).__name__}))
    for d in doubts:
        print(json.dumps({"doubt_worker": [f"{x['slug']}/{x['page']}" for x in d["pages"]], "seconds": d["seconds"],
                          "load_seconds": d["load_seconds"], "per_page": [x["seconds"] for x in d["pages"]]}))
    res = score.remote(chosen, doubts, reviews, {"stopped_on_budget": stopped})
    print(json.dumps(res, ensure_ascii=False, indent=1))
