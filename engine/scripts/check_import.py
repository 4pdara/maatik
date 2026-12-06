"""Read-only check of an imported transcription: does each page's text sit where the page
number says? For every manuscript with a transcription, compares what the engine read on each
page with every paragraph of the (cleaned) transcription and prints, per page, the paragraph
that fits best and how well. Runs inside Modal (`modal run engine/scripts/check_import.py`):
prints numbers only, never text or images. Logs the run in /data/checks/runs.jsonl."""

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import modal

DATA = Path("/data")
CPU, MEMORY_MIB = 1.0, 1024
USD_PER_CORE_SEC, USD_PER_GIB_SEC = 0.0000131, 0.00000222
app = modal.App("maatik-check-import")
image = (modal.Image.debian_slim(python_version="3.12")
         .uv_pip_install("rapidfuzz==3.14.6", "python-docx==1.2.0")
         .add_local_python_source("maatik_engine"))
volume = modal.Volume.from_name("maatik-data")


def _line_cer(pages: list[dict]) -> dict:
    """How far each line's text is from what the engine read on it (numbers only): a line that
    got its own text is about as far as the engine's errors; one that got another line's text
    is far (over 60%)."""
    from maatik_engine.metrics import edit_distance, normalize

    cers = []
    for p in pages:
        for l in (p or {}).get("lines", []):
            if l.get("region") != "main" or l.get("source") != "engine" or not l.get("engine_text"):
                continue
            ref, hyp = normalize(l["text"]), normalize(l["engine_text"])
            if ref == hyp:
                continue
            cers.append(edit_distance(hyp, ref) / max(len(ref), 1))
    cers.sort()
    return {"lines": len(cers), "median": round(cers[len(cers) // 2], 3) if cers else None,
            "over_60pct": sum(c > 0.6 for c in cers)}


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=CPU, memory=MEMORY_MIB, timeout=900)
def check() -> dict:
    from rapidfuzz import fuzz

    from maatik_engine import transcription as tr
    from maatik_engine.calibrate import load_json, page_numbers
    from maatik_engine.metrics import normalize

    t0 = time.time()
    volume.reload()
    out = {}
    for ms in sorted((DATA / "manuscripts").iterdir()):
        files = [f for f in sorted((ms / "transcription").glob("*")) if f.is_file()] if (ms / "transcription").is_dir() else []
        if not files:
            continue
        m = load_json(ms / "manuscript.json", {}) or {}
        rep = load_json(ms / "reports" / "transcription.json", {}) or {}
        skip = set((rep.get("transcription") or {}).get("skipped") or [])
        text = tr.read_file(files[-1].read_bytes(), files[-1].name)
        paras = []
        for i, raw in enumerate(text.split("\n")):
            if i in skip or not raw.strip():
                continue
            main, _, _ = tr.clean(raw)
            if len(main.replace(" ", "")) >= 30:
                paras.append((i, main))
        report_pages = {p["page"]: p for p in rep.get("pages", [])}
        rows = []
        for n in page_numbers(ms):
            page = load_json(ms / "pages" / f"{n:04d}.json") or {}
            lines = sorted(page.get("lines", []), key=lambda l: l["order"])
            seen = normalize(" ".join(l.get("engine_text") or "" for l in lines if l.get("region") == "main"))
            scores = sorted(((fuzz.ratio(seen, p), k) for k, (_, p) in enumerate(paras)), reverse=True)
            best = scores[0] if scores else (0, -1)
            second = scores[1][0] if len(scores) > 1 else 0
            r = report_pages.get(n, {})
            rows.append({"page": n, "lines": len(lines), "chars": len(seen),
                         "best_para": best[1], "best_score": round(best[0]), "second_score": round(second),
                         "best_para_chars": len(paras[best[1]][1]) if best[1] >= 0 else 0,
                         "import": {k: r.get(k) for k in ("written", "protected", "approved", "suggested", "unmatched")},
                         "now_approved": sum(l.get("status") == "approved" for l in lines)})
        # The import again, as it would run now (a copy: nothing is written), with the pages
        # placed by their text: page order found, and the counts.
        import copy
        pages = [(n, load_json(ms / "pages" / f"{n:04d}.json")) for n in page_numbers(ms)]
        pages = [(n, p) for n, p in pages if p]
        for _, p in pages:  # as before the first import: every engine line pending, with what it read
            p.pop("imported", None)
            p["removed_lines"] = []
            for l in p["lines"]:
                if l.get("source") == "engine" and l.get("engine_text") is not None:
                    l["text"], l["status"] = l["engine_text"], "pending"
        # As the upload window does now: a first look, then the split without the paragraphs it
        # suggests leaving out (introductions, source lists: on none of the scans).
        first_look = tr.apply(copy.deepcopy(pages), text, skip=frozenset(skip))
        suggested = sorted({p["i"] for p in first_look["transcription"]["paragraphs"] if p["suggest_skip"]} | set(skip))
        on_pages = sorted(p.get("on_pages") for p in first_look["transcription"]["paragraphs"] if p.get("on_pages") is not None)
        again_pages = copy.deepcopy(pages)
        again = tr.apply(again_pages, text, skip=frozenset(suggested))
        main, _, _ = tr.clean(text, frozenset(suggested))
        _, where = tr.text_order(pages, main)
        out_again = {"suggested_skip": len(suggested), "paragraphs": len(first_look["transcription"]["paragraphs"]),
                     "on_pages_scores": on_pages, "span": again.get("span"), "page_order": again["page_order"], "reordered": again["reordered"],
                     "not_found": again["pages_not_found"], "absent": again.get("pages_absent"), "outside_per_page": {p["page"]: p.get("outside") for p in again["pages"]}, "totals": again["totals"],
                     "where": [{k: w.get(k) for k in ("page", "share", "margin", "found", "placed", "gap_share")} for w in where],
                     "line_cer": _line_cer([p for _, p in again_pages]), "line_cer_stored": _line_cer(
                         [load_json(ms / "pages" / f"{n:04d}.json") for n in page_numbers(ms)])}
        # After "put the pages in the order of the transcription": are the pages whole, and in order?
        jpgs = sorted(int(f.stem) for f in (ms / "pages").glob("[0-9][0-9][0-9][0-9].jpg"))
        integrity = {"renumbered": [{"at": r.get("at"), "moved": len(r.get("map", {}))} for r in m.get("renumbered", [])],
                     "leftover_temp_files": len(list((ms / "pages").glob(".renumber-*"))),
                     "json_without_scan": sorted({int(f.stem) for f in (ms / "pages").glob("[0-9][0-9][0-9][0-9].json")} - set(jpgs)),
                     "image_file_mismatch": [n for n, p in pages if p["image"]["file"] != f"{n:04d}.jpg"],
                     "order_by_text_now": out_again["page_order"],
                     "test_pages": (m.get("split") or {}).get("test")}
        # Texts pasted for single pages: is each one in the uploaded file, and where (which
        # paragraph, how well)? And how close is it to what the engine read on its page?
        from rapidfuzz import fuzz
        pasted = {}
        for f in sorted((ms / "transcription" / "pages").glob("*.txt")) if (ms / "transcription" / "pages").is_dir() else []:
            pt, _, _ = tr.clean(f.read_text(encoding="utf-8"))
            if len(pt) < 30:
                continue
            al = fuzz.partial_ratio_alignment(pt, main)
            para_at = None
            acc = 0
            for k, (_, ptxt) in enumerate(paras):
                if main.find(ptxt[:40]) >= 0 and main.find(ptxt[:40]) <= al.dest_start:
                    para_at = k
            pg = dict(pages).get(int(f.stem))
            seen = normalize(" ".join(l.get("engine_text") or "" for l in sorted(pg["lines"], key=lambda l: l["order"]) if l.get("region") == "main")) if pg else ""
            pasted[int(f.stem)] = {"chars": len(pt), "in_file_score": round(al.score), "file_pos": round(al.dest_start / max(len(main), 1), 3),
                                   "file_paragraph": para_at, "vs_engine_ratio": round(fuzz.ratio(seen, pt)),
                                   "vs_engine_partial": round(fuzz.partial_ratio(pt[:200], seen))}
        paragraph_sizes = [len(p) for _, p in paras]
        # Each paragraph of the file: on which page, and from which line, does it fit best?
        page_lines = {n: [normalize(l.get("engine_text") or "") for l in sorted(p["lines"], key=lambda l: l["order"])
                          if l.get("region") == "main"] for n, p in pages}
        para_where = []
        for k, (_, ptxt) in enumerate(paras):
            best = (0, None, None)
            for n, ls in page_lines.items():
                h = " ".join(ls)
                if not h:
                    continue
                al = fuzz.partial_ratio_alignment(ptxt[:300], h)
                if al.score > best[0]:
                    acc, li = 0, 0
                    for i, l in enumerate(ls):
                        if acc + len(l) >= al.dest_start:
                            li = i
                            break
                        acc += len(l) + 1
                    best = (round(al.score), n, li + 1)
            para_where.append({"para": k, "chars": len(ptxt), "score": best[0], "page": best[1], "line": best[2]})
        out[ms.name] = {"para_where": para_where, "pasted": pasted, "paragraph_sizes": paragraph_sizes, "integrity": integrity, "again": out_again, "name": m.get("name"), "file_paragraphs": len(paras), "skipped": sorted(skip),
                        "pages": rows, "totals": rep.get("totals")}
    secs = time.time() - t0
    usd = round(secs * (CPU * USD_PER_CORE_SEC + MEMORY_MIB / 1024 * USD_PER_GIB_SEC), 6)
    runs = DATA / "checks" / "runs.jsonl"
    runs.parent.mkdir(parents=True, exist_ok=True)
    with runs.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"kind": "check_import", "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                             "seconds": round(secs, 1), "usd_estimate": usd}) + "\n")
    volume.commit()
    return {"manuscripts": out, "seconds": round(secs, 1), "usd_estimate": usd}


@app.local_entrypoint()
def main():
    print("IMPORT " + json.dumps(check.remote(), ensure_ascii=False))




