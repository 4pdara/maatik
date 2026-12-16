"""Train a model on one writer's approved pages and compare the reading before and after
(Moti's request, 16.12.2026: "חידושי דינים" by R' Refael Even Tzur, 10 approved pages).

Nothing the editor shows is changed:
- the model is trained into experiments/writer-ft/<slug>/<stamp>/model on the Volume, not into
  the manuscript's models/ folder, so it is not a version of the manuscript and never active;
- the pages are not written: the new reading of the pages not yet approved is kept beside them,
  in experiments/writer-ft/<slug>/<stamp>/pages/<nnnn>.json;
- the manuscript's split (manuscript.json) is not created or changed.

Measured:
- held-out approved pages (never trained on): CER/WER of the first reading the engine stored,
  of the model it starts from read again on the approved lines, and of the new model;
- the pages not approved: how many words the new model reads differently from the first reading,
  and, on lines Moti corrected without approving, which reading is nearer his correction.

The log gets numbers only. The full report (with the text) is written to report.json and to the
Volume; the workflow encrypts report.json before it leaves the runner (writer-finetune.yml).

    modal run engine/scripts/writer_finetune.py --name "רפאל אבן צור" [--mode survey|run|reread|report] [--stamp ...]
"""

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import modal

import modal_app as M

app = modal.App("maatik-writer-finetune")
gpu_image = M.gpu_train_image.add_local_python_source("modal_app")
cpu_image = M.image.add_local_python_source("modal_app")
VOL = {M.DATA.as_posix(): M.volume}
EXP = M.DATA / "experiments" / "writer-ft"
READ_CPU, READ_MEMORY_MIB = 2.0, 4096
MAX_USD = 4.0  # the owner was told about 1.5$; over this the run stops and asks


def _text_lines(page: dict) -> list[dict]:
    from maatik_engine import pagejson as pj

    return [l for l in page["lines"] if l.get("region") not in pj.NOT_TEXT + pj.SIGNATURE]


def _start_model(slug: str) -> tuple[str, str]:
    from maatik_engine import shared
    from maatik_engine.calibrate import active_model_path

    manuscript = M._read_json(M._ms_dir(slug) / "manuscript.json", {})
    start, label = shared.fallback(M.SHARED, manuscript,
                                   M.MODELS / M.DEFAULT_MODEL / M.BASE_MODELS[M.DEFAULT_MODEL]["filename"],
                                   f"base:{M.DEFAULT_MODEL}")
    weights, name = active_model_path(M._ms_dir(slug), manuscript, start)
    return str(weights), (name if name != "base" else label)


@app.function(image=cpu_image, volumes=VOL, cpu=0.5, memory=1024, timeout=600)
def survey(name: str) -> dict:
    """Find the manuscript whose name holds every word of `name`; numbers per page."""
    M.volume.reload()
    words = name.split()
    hits = []
    for d in sorted((M.DATA / "manuscripts").iterdir()):
        m = M._read_json(d / "manuscript.json")
        if m and all(w in (m.get("name") or "") for w in words):
            hits.append((d.name, m))
    if len(hits) != 1:
        return {"error": f"{len(hits)} manuscripts match", "matches": [s for s, _ in hits]}
    slug, m = hits[0]
    pages = []
    for f in sorted((M._page_dir(slug)).glob("[0-9][0-9][0-9][0-9].json")):
        page = M._read_json(f) or {"lines": []}
        tl = _text_lines(page)
        appr = [l for l in tl if l["status"] == "approved" and l["text"].strip()]
        pages.append({"page": int(f.stem), "text_lines": len(tl), "approved": len(appr),
                      "edited_not_approved": sum(l["status"] != "approved" and (l.get("text") or "") != (l.get("engine_text") or "")
                                                 for l in tl)})
    start, start_label = _start_model(slug)
    return {"slug": slug, "name": m.get("name"), "pages": pages, "split": m.get("split"),
            "active_model": m.get("active_model"), "training_permission": m.get("training_permission"),
            "script_type": m.get("script_type"), "start_model": start_label,
            "models": sorted(p.name for p in (M._ms_dir(slug) / "models").glob("v*"))}


@app.function(image=gpu_image, volumes=VOL, gpu=M.GPU_TYPE, cpu=M.GPU_TRAIN_CPU,
              memory=M.GPU_TRAIN_MEMORY_MIB, timeout=3600)
def train(slug: str, holdout: list[int], epochs: int, stamp: str) -> dict:
    import tempfile

    from maatik_engine.calibrate import _write_alto, build_sets, page_numbers, read_lines, split_validation
    from maatik_engine.metrics import score
    from maatik_engine.train import best_weights, finetune

    t0 = time.monotonic()
    M.volume.reload()
    ms_dir = M._ms_dir(slug)
    run = EXP / slug / stamp
    out = run / "model"
    record = {"kind": "writer-finetune-train", "slug": slug, "holdout": holdout, "max_epochs": epochs,
              "started_at": datetime.now(timezone.utc).isoformat(), "started_by": "claude-session",
              "worker": {"cpu": M.GPU_TRAIN_CPU, "memory_mib": M.GPU_TRAIN_MEMORY_MIB, "gpu": M.GPU_TYPE}}
    M._start_run(slug, record)
    try:
        start, start_label = _start_model(slug)
        start = Path(start)
        pages = page_numbers(ms_dir)
        split = {"test": holdout, "train": [p for p in pages if p not in holdout]}
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            train_files, test_files, train_lines, test_lines = build_sets(ms_dir, pages, split, tmp)
            fit, val = split_validation(train_files)
            result = finetune(start, fit, out, fmt="alto", eval_files=val, epochs=epochs, lag=3, lrate=0.0001,
                              augment=False, threads=int(M.GPU_TRAIN_CPU) - 2, workers=2, device=M.GPU_DEVICE)
            new = best_weights(out)
            if not new:
                raise RuntimeError("training gave no model")
            before = {(s, lid): hyp for s, lid, _, hyp in read_lines(start, test_files, tmp / "before", 2)}
            rows = []
            for s, lid, ref, hyp in read_lines(new, test_files, tmp / "after", 2):
                page = M._read_json(ms_dir / "pages" / f"{s}.json")
                line = next((l for l in page["lines"] if l["id"] == lid), {})
                rows.append({"page": int(s), "id": lid, "order": line.get("order", 0), "source": line.get("source"),
                             "approved": ref, "first": line.get("engine_text") if line.get("source") == "engine" else None,
                             "start_model": before.get((s, lid), ""), "new_model": hyp})
        with_first = [r for r in rows if r["first"] is not None]
        heldout = {
            "first_reading": score([(r["first"], r["approved"]) for r in with_first]),
            "start_model": score([(r["start_model"], r["approved"]) for r in rows]),
            "new_model": score([(r["new_model"], r["approved"]) for r in rows]),
            "start_model_same_lines_as_first": score([(r["start_model"], r["approved"]) for r in with_first]),
            "new_model_same_lines_as_first": score([(r["new_model"], r["approved"]) for r in with_first]),
            "by_page": {p: {"start_model": score([(r["start_model"], r["approved"]) for r in rows if r["page"] == p]),
                            "new_model": score([(r["new_model"], r["approved"]) for r in rows if r["page"] == p])}
                        for p in holdout},
        }
        res = {"heldout_pages": holdout, "start_model": start_label, "new_model": str(new), "train_lines": train_lines,
               "fit_pages": [int(p.stem) for p in fit], "validation_pages": [int(p.stem) for p in (val or [])],
               "test_lines": test_lines, "training": result, "heldout": heldout, "heldout_rows": rows}
        M._write_json(run / "train.json", res)
        record.update(status="ok", train_lines=train_lines, test_lines=test_lines,
                      heldout={k: v for k, v in heldout.items() if k != "by_page"})
        return res
    except Exception as e:  # noqa: BLE001
        record.update(status="failed", error=str(e)[:2000])
        raise
    finally:
        seconds = round(time.monotonic() - t0, 2)
        record.update(seconds=seconds, estimated_usd=M._estimate_usd(seconds, M.GPU_TRAIN_CPU, M.GPU_TRAIN_MEMORY_MIB, M.GPU_TYPE))
        M._log_run(slug, record)
        M.volume.commit()


@app.function(image=cpu_image, volumes=VOL, cpu=READ_CPU, memory=READ_MEMORY_MIB, timeout=1800, retries=1)
def reread(slug: str, n: int, start: str, new: str, stamp: str) -> dict:
    """The lines of page n not yet approved, read by the start model and the new model, inside
    their own outlines. Written beside the page; the page JSON is not touched."""
    import tempfile

    from maatik_engine.calibrate import _write_alto, read_lines

    t0 = time.monotonic()
    M.volume.reload()
    page = M._read_json(M._page_dir(slug) / f"{n:04d}.json")
    lines = [l for l in _text_lines(page) if l["status"] != "approved"]
    rows = []
    if lines:
        p = dict(page, lines=[dict(l, text=l.get("text") or "א") for l in lines])
        img = M._page_dir(slug) / page["image"]["file"]
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            alto = _write_alto(p, img, tmp / f"{n:04d}.xml")
            old = {lid: hyp for _, lid, _, hyp in read_lines(Path(start), [alto], tmp / "old", int(READ_CPU))}
            got = {lid: hyp for _, lid, _, hyp in read_lines(Path(new), [alto], tmp / "new", int(READ_CPU))}
        for l in lines:
            rows.append({"page": n, "id": l["id"], "order": l.get("order", 0), "source": l.get("source"),
                         "first": l.get("engine_text") if l.get("source") == "engine" else None,
                         "current": l.get("text") or "", "start_model": old.get(l["id"], ""),
                         "new_model": got.get(l["id"], "")})
        (EXP / slug / stamp / "pages").mkdir(parents=True, exist_ok=True)
        M._write_json(EXP / slug / stamp / "pages" / f"{n:04d}.json",
                      {"page": n, "revision_read": page.get("revision"), "lines": rows})
        M.volume.commit()
    return {"page": n, "rows": rows, "seconds": round(time.monotonic() - t0, 2)}


@app.function(image=cpu_image, volumes=VOL, cpu=0.25, memory=512, timeout=300)
def save(slug: str, stamp: str, report: dict, read_seconds: float, pages: int) -> None:
    M.volume.reload()
    M._write_json(EXP / slug / stamp / "report.json", report)
    M._log_run(slug, {"kind": "writer-finetune-reread", "slug": slug, "pages": pages, "started_by": "claude-session",
                      "started_at": report["started_at"], "status": "ok", "seconds": read_seconds,
                      "estimated_usd": M._estimate_usd(read_seconds, READ_CPU, READ_MEMORY_MIB)})
    M.volume.commit()


@app.function(image=cpu_image, volumes=VOL, cpu=0.25, memory=512, timeout=300)
def load_train(slug: str, stamp: str) -> dict:
    M.volume.reload()
    return M._read_json(EXP / slug / stamp / "train.json", {})


@app.function(image=cpu_image, volumes=VOL, cpu=0.25, memory=512, timeout=300)
def load(slug: str, stamp: str) -> dict:
    M.volume.reload()
    return M._read_json(EXP / slug / stamp / "report.json", {})


def _changed_words(a: str, b: str) -> tuple[int, int]:
    from maatik_engine.metrics import edit_distance, normalize

    aw, bw = normalize(a or "").split(), normalize(b or "").split()
    return edit_distance(aw, bw), len(aw)


def _cer(hyp: str, ref: str) -> tuple[int, int]:
    from maatik_engine.metrics import edit_distance, normalize

    h, r = normalize(hyp or ""), normalize(ref or "")
    return edit_distance(h, r), len(r)


@app.local_entrypoint()
def main(name: str = "רפאל אבן צור", mode: str = "run", holdout: str = "", epochs: int = 8, stamp: str = ""):
    out = Path("report.json")
    if mode == "report":   # the saved report of an earlier run, again (e.g. the key was lost)
        s = survey.remote(name)
        out.write_text(json.dumps(load.remote(s["slug"], stamp), ensure_ascii=False), encoding="utf-8")
        print("REPORT written")
        return
    s = survey.remote(name)
    if "error" in s:
        print("SURVEY " + json.dumps(s, ensure_ascii=False))
        raise SystemExit(1)
    full = [p["page"] for p in s["pages"] if p["text_lines"] and p["approved"] == p["text_lines"]]
    todo = [p["page"] for p in s["pages"] if p["approved"] < p["text_lines"]]
    print("SURVEY " + json.dumps({k: v for k, v in s.items() if k != "pages"}, ensure_ascii=False))
    print("PAGES " + json.dumps([[p["page"], p["approved"], p["text_lines"], p["edited_not_approved"]] for p in s["pages"]]))
    print(f"FULLY_APPROVED {full}  NOT_APPROVED {len(todo)} pages")
    if holdout:
        held = [int(x) for x in holdout.split(",") if x]
    else:
        test = [p for p in (s.get("split") or {}).get("test", []) if p in full]
        if test:
            held = test
        elif len(full) >= 6:
            held = sorted({full[int(len(full) * 0.3)], full[int(len(full) * 0.8)]})
        else:
            held = [full[len(full) // 2]] if len(full) >= 3 else []
    print(f"HOLDOUT {held}")
    est = 0.15 + len(todo) * 0.004
    print(f"ESTIMATE_USD {est:.2f}")
    if mode == "survey":
        return
    if mode not in ("run", "reread"):
        print(f"STOP: unknown mode {mode}")
        raise SystemExit(1)
    if not held or est > MAX_USD:
        print("STOP: no page to hold out, or over the cost limit")
        raise SystemExit(1)
    started = datetime.now(timezone.utc).isoformat()
    if mode == "reread":   # read again with the model an earlier run trained (no new training)
        t = load_train.remote(s["slug"], stamp)
        if not t:
            print(f"STOP: no train.json for stamp {stamp}")
            raise SystemExit(1)
        held = t.get("heldout_pages") or held
    else:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        t = train.remote(s["slug"], held, epochs, stamp)
    h = t["heldout"]
    print("TRAINED " + json.dumps({"train_lines": t["train_lines"], "test_lines": t["test_lines"],
                                   "validation_pages": t["validation_pages"], "start_model": t["start_model"],
                                   "epochs": [(e.get("epoch"), e.get("val_accuracy")) for e in t["training"].get("epochs", [])],
                                   "heldout": h}, ensure_ascii=False))
    start_path = _start_path(s["slug"])
    results = list(reread.starmap([(s["slug"], n, start_path, t["new_model"], stamp) for n in todo],
                                  return_exceptions=True))
    failed = [str(r)[:200] for r in results if isinstance(r, Exception)]
    results = [r for r in results if not isinstance(r, Exception)]
    rows = [row for r in results for row in r["rows"]]
    read_seconds = sum(r["seconds"] for r in results)
    ch_first = [_changed_words(r["first"], r["new_model"]) for r in rows if r["first"] is not None]
    ch_old = [_changed_words(r["start_model"], r["new_model"]) for r in rows]
    edited = [r for r in rows if r["first"] is not None and r["current"].strip() and r["current"] != r["first"]]
    near = {"lines": len(edited)}
    for k in ("first", "start_model", "new_model"):
        e = [_cer(r[k], r["current"]) for r in edited]
        near[k] = round(sum(a for a, _ in e) / max(1, sum(b for _, b in e)), 4)
    by_page = []
    for r in results:
        c = [_changed_words(x["first"], x["new_model"]) for x in r["rows"] if x["first"] is not None]
        by_page.append({"page": r["page"], "lines": len(r["rows"]), "words": sum(b for _, b in c),
                        "words_changed": sum(a for a, _ in c)})
    unapproved = {"pages": len(results), "lines": len(rows), "failed_pages": failed,
                  "words_first": sum(b for _, b in ch_first), "words_changed_vs_first": sum(a for a, _ in ch_first),
                  "words_changed_vs_start_model": sum(a for a, _ in ch_old),
                  "moti_edited_not_approved": near, "by_page": by_page}
    print("REREAD " + json.dumps({k: v for k, v in unapproved.items() if k != "by_page"}, ensure_ascii=False))
    print("REREAD_BY_PAGE " + json.dumps([[p["page"], p["lines"], p["words"], p["words_changed"]] for p in by_page]))
    print(f"READ_SECONDS {read_seconds:.0f}  READ_USD {M._estimate_usd(read_seconds, READ_CPU, READ_MEMORY_MIB):.3f}")
    report = {"slug": s["slug"], "name": s["name"], "stamp": stamp, "started_at": started, "survey": s,
              "holdout": held, "train": t, "unapproved": unapproved, "unapproved_rows": rows}
    save.remote(s["slug"], stamp, report, read_seconds, len(results))
    out.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    print(f"STAMP {stamp}")


def _start_path(slug: str) -> str:
    return start_path.remote(slug)


@app.function(image=cpu_image, volumes=VOL, cpu=0.25, memory=512, timeout=300)
def start_path(slug: str) -> str:
    M.volume.reload()
    return _start_model(slug)[0]
