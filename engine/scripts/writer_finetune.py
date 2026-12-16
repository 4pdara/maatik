"""Train a model on one writer's approved pages and compare the reading before and after
(Moti's request, 16.12.2026: "חידושי דינים" by R' Refael Even Tzur, 10 approved pages).

Modes survey, run, reread and report change nothing the editor shows:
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

Mode apply (only on the owner's word; he chose it on 16.12.2026) copies a run's model into the
manuscript's models/ as the next version, makes it active, stores the held-out pages as the
split's test pages, and reads again the lines that are not approved and still hold the engine's
reading (apply_reread, as the editor does). Approved lines are never touched. Mode rollback puts
the earlier readings and the earlier model back (the model's folder stays).

    modal run engine/scripts/writer_finetune.py --name "רפאל אבן צור" [--mode survey|run|reread|report|apply|rollback] [--stamp ...]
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


# ---- Making the new model the manuscript's own, and putting its reading into the pages ----
# The owner chose this on 16.12.2026 ("גם וגם"). Approved lines are never touched; every
# changed line keeps its earlier reading in experiments/writer-ft/<slug>/<stamp>/applied/, and
# mode rollback puts it back (and makes the earlier model active again). A model is never
# deleted or written over.

def _approved_sig(page: dict) -> str:
    import hashlib

    return hashlib.sha256(json.dumps([l for l in page["lines"] if l.get("status") == "approved"],
                                     ensure_ascii=False, sort_keys=True).encode()).hexdigest()


@app.function(image=cpu_image, volumes=VOL, cpu=0.5, memory=1024, timeout=600)
def activate(slug: str, stamp: str, held: list[int], by: str) -> dict:
    """The model trained in run <stamp> becomes the next version under the manuscript's
    models/ and its active model. The pages held out become the split's test pages (they were
    never trained on). Nothing is read again here."""
    import shutil

    M.volume.reload()
    ms = M._ms_dir(slug)
    mpath = ms / "manuscript.json"
    m = M._read_json(mpath, {})
    t = M._read_json(EXP / slug / stamp / "train.json")
    if not t:
        return {"status": "stop", "why": f"no train.json for {stamp}"}
    for v in sorted((ms / "models").glob("v*")):
        met = M._read_json(v / "metrics.json") or {}
        if met.get("from_writer_finetune") == stamp:
            if m.get("active_model") != v.name:
                return {"status": "stop", "why": f"{v.name} was made from this run but {m.get('active_model')} is active"}
            return {"status": "already", "version": v.name}
    if m.get("active_model"):
        return {"status": "stop", "why": f"the manuscript already has its own active model {m['active_model']}"}
    split = m.get("split")
    if split and not set(held) <= set(split.get("test", [])):
        return {"status": "stop", "why": f"stored split {split.get('test')} differs from the held-out pages {held}"}
    backup = EXP / slug / stamp / "backup"
    backup.mkdir(parents=True, exist_ok=True)
    if not (backup / "manuscript.json").exists():
        M._write_json(backup / "manuscript.json", m)
    src = Path(t["new_model"])
    versions = [int(p.name[1:]) for p in (ms / "models").glob("v*") if p.name[1:].isdigit()]
    version = f"v{max(versions, default=0) + 1}"
    out = ms / "models" / version
    out.mkdir(parents=True, exist_ok=False)
    shutil.copy2(src, out / src.name)
    h = t["heldout"]
    pages = sorted(int(f.stem) for f in M._page_dir(slug).glob("[0-9][0-9][0-9][0-9].json"))
    metrics = {
        "version": version, "trained_from": t["start_model"],
        "created_at": datetime.now(timezone.utc).isoformat(),
        "train_pages": sorted(t["fit_pages"] + t["validation_pages"]), "test_pages": held,
        "train_lines": t["train_lines"], "test_lines": t["test_lines"],
        "before": h["start_model"], "after": h["new_model"], "first_reading": h["first_reading"],
        "promoted": True,
        "settings": {"lrate": 0.0001, "augment": False, "max_epochs": t["training"].get("max_epochs"),
                     "frozen_batchnorm": True, "device": "cuda:0"},
        "training": t["training"], "started_by": by, "from_writer_finetune": stamp,
        "note": "trained by engine/scripts/writer_finetune.py; made active on the owner's word (16.12.2026)",
    }
    M._write_json(out / "metrics.json", metrics)
    if not split:
        m["split"] = {"test": sorted(held), "train": [p for p in pages if p not in held]}
    m["active_model"] = version
    M._write_json(mpath, m)
    M._log_run(slug, {"kind": "writer-finetune-activate", "slug": slug, "version": version, "stamp": stamp,
                      "started_by": by, "started_at": metrics["created_at"], "status": "ok",
                      "seconds": 0, "estimated_usd": 0})
    M.volume.commit()
    return {"status": "ok", "version": version, "split_test": m["split"]["test"]}


@app.function(image=cpu_image, volumes=VOL, cpu=READ_CPU, memory=READ_MEMORY_MIB, timeout=1800, retries=1)
def apply_page(slug: str, n: int, stamp: str, version: str, by: str) -> dict:
    """The lines of page n that are not approved and still hold the engine's own reading, read
    again with the manuscript's active model (it must be <version>) inside their outlines, and
    saved as the editor saves a line read again (pagejson.apply_reread)."""
    import tempfile

    from maatik_engine import pagejson as pj
    from maatik_engine.recognize import reread_lines

    t0 = time.monotonic()
    M.volume.reload()
    path = M._page_dir(slug) / f"{n:04d}.json"
    page = M._read_json(path)
    weights, mv = M._active_weights(slug)
    if mv != version:
        return {"page": n, "status": "stop", "why": f"active model is {mv}"}

    def eligible(l: dict) -> bool:
        return (l.get("status") != "approved" and l.get("source") == "engine"
                and (l.get("text") or "") == (l.get("engine_text") or "")
                and len(l.get("boundary") or []) >= 3 and l.get("model_version") != version)

    ids = [l["id"] for l in _text_lines(page) if eligible(l)]
    if not ids:
        return {"page": n, "status": "nothing", "seconds": round(time.monotonic() - t0, 2)}
    with tempfile.TemporaryDirectory() as tmp:
        read = reread_lines(page, ids, M._page_dir(slug) / page["image"]["file"], weights, Path(tmp),
                            threads=int(READ_CPU))
    M.volume.reload()
    latest = M._read_json(path)
    sig = _approved_sig(latest)
    backup = EXP / slug / stamp / "backup" / "pages"
    backup.mkdir(parents=True, exist_ok=True)
    if not (backup / f"{n:04d}.json").exists():
        M._write_json(backup / f"{n:04d}.json", latest)
    old = {l["id"]: l for l in page["lines"]}
    changed, skipped, empty, words, words_changed = [], 0, 0, 0, 0
    for i, l in enumerate(latest["lines"]):
        if l["id"] not in read:
            continue
        o = old.get(l["id"])
        if not eligible(l) or o is None or l.get("boundary") != o.get("boundary"):
            skipped += 1   # changed in the editor while it was being read
            continue
        got = read[l["id"]]
        new_text = " ".join(w["text"] for w in got)
        if not new_text.strip() and (l.get("text") or "").strip():
            empty += 1     # read as nothing: the earlier reading stays
            continue
        a, b = _changed_words(l.get("text") or "", new_text)
        words_changed += a
        words += b
        changed.append({"id": l["id"], "new_text": new_text,
                        "undo": {k: l.get(k) for k in ("text", "words", "engine_text", "model_version")}})
        latest["lines"][i] = pj.apply_reread(l, got, version)
    if _approved_sig(latest) != sig:
        raise RuntimeError("an approved line would change: nothing written")
    if changed:
        latest["revision"] = latest["revision"] + 1
        M._write_json(path, latest)
        adir = EXP / slug / stamp / "applied"
        adir.mkdir(parents=True, exist_ok=True)
        prev = M._read_json(adir / f"{n:04d}.json", {"lines": []})
        first = {r["id"]: r["undo"] for r in prev["lines"]}
        for r in changed:
            r["undo"] = first.get(r["id"], r["undo"])
        keep = {r["id"]: r for r in prev["lines"]}
        keep.update({r["id"]: r for r in changed})
        M._write_json(adir / f"{n:04d}.json", {"page": n, "version": version, "revision_written": latest["revision"],
                                               "lines": list(keep.values())})
    seconds = round(time.monotonic() - t0, 2)
    M._log_run(slug, {"kind": "writer-finetune-apply", "slug": slug, "page": n, "model": version, "started_by": by,
                      "started_at": datetime.now(timezone.utc).isoformat(), "status": "ok", "lines": len(changed),
                      "seconds": seconds, "estimated_usd": M._estimate_usd(seconds, READ_CPU, READ_MEMORY_MIB)})
    M.volume.commit()
    return {"page": n, "status": "ok", "lines": len(changed), "skipped": skipped, "empty": empty,
            "words": words, "words_changed": words_changed, "approved_unchanged": True, "seconds": seconds}


@app.function(image=cpu_image, volumes=VOL, cpu=0.5, memory=1024, timeout=600)
def rollback_page(slug: str, n: int, stamp: str) -> dict:
    """Each line changed by apply_page gets its earlier reading back, while it still holds what
    apply_page put there and is not approved. A line someone worked on since is left as it is."""
    M.volume.reload()
    applied = M._read_json(EXP / slug / stamp / "applied" / f"{n:04d}.json")
    if not applied:
        return {"page": n, "status": "nothing"}
    path = M._page_dir(slug) / f"{n:04d}.json"
    page = M._read_json(path)
    sig = _approved_sig(page)
    by_id = {l["id"]: i for i, l in enumerate(page["lines"])}
    restored, kept = 0, 0
    for r in applied["lines"]:
        i = by_id.get(r["id"])
        l = page["lines"][i] if i is not None else None
        if (l and l.get("status") != "approved" and l.get("model_version") == applied["version"]
                and (l.get("text") or "") == r["new_text"] and (l.get("engine_text") or "") == r["new_text"]):
            page["lines"][i] = dict(l, **r["undo"])
            restored += 1
        else:
            kept += 1
    if _approved_sig(page) != sig:
        raise RuntimeError("an approved line would change: nothing written")
    if restored:
        page["revision"] += 1
        M._write_json(path, page)
        M.volume.commit()
    return {"page": n, "status": "ok", "restored": restored, "kept": kept}


@app.function(image=cpu_image, volumes=VOL, cpu=0.5, memory=1024, timeout=600)
def deactivate(slug: str, stamp: str) -> dict:
    """The manuscript's active model and split as they were before activate (the model's
    folder stays: a model is never deleted)."""
    M.volume.reload()
    mpath = M._ms_dir(slug) / "manuscript.json"
    m = M._read_json(mpath, {})
    b = M._read_json(EXP / slug / stamp / "backup" / "manuscript.json")
    if b is None:
        return {"status": "nothing"}
    m["active_model"] = b.get("active_model")
    m["split"] = b.get("split")
    M._write_json(mpath, m)
    M.volume.commit()
    return {"status": "ok", "active_model": m["active_model"]}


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
    if mode in ("apply", "rollback"):
        _apply_or_rollback(s, mode, stamp, held)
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


def _apply_or_rollback(s: dict, mode: str, stamp: str, held: list[int]) -> None:
    """mode apply: activate, then read again and save the not-approved lines of every page
    that has some. mode rollback: the lines back, then the earlier model. Numbers only."""
    slug = s["slug"]
    pages = [p["page"] for p in s["pages"] if p["approved"] < p["text_lines"]]
    if not stamp:
        print("STOP: a stamp is needed")
        raise SystemExit(1)
    if mode == "rollback":
        res = list(rollback_page.starmap([(slug, n, stamp) for n in pages], return_exceptions=True))
        bad = [str(r)[:200] for r in res if isinstance(r, Exception)]
        ok = [r for r in res if not isinstance(r, Exception)]
        print("ROLLBACK " + json.dumps({"pages": len(ok), "restored": sum(r.get("restored", 0) for r in ok),
                                        "kept": sum(r.get("kept", 0) for r in ok), "failed": bad}))
        print("DEACTIVATE " + json.dumps(deactivate.remote(slug, stamp)))
        return
    if 0.1 + len(pages) * 0.004 > MAX_USD:
        print("STOP: over the cost limit")
        raise SystemExit(1)
    a = activate.remote(slug, stamp, held, "claude-session (owner's choice 16.12.2026)")
    print("ACTIVATE " + json.dumps(a))
    if a["status"] not in ("ok", "already"):
        raise SystemExit(1)
    res = list(apply_page.starmap([(slug, n, stamp, a["version"], "claude-session") for n in pages],
                                  return_exceptions=True))
    bad = [str(r)[:200] for r in res if isinstance(r, Exception)]
    ok = [r for r in res if not isinstance(r, Exception)]
    stops = [r for r in ok if r["status"] == "stop"]
    secs = sum(r.get("seconds", 0) for r in ok)
    print("APPLY " + json.dumps({"pages": len(ok), "lines": sum(r.get("lines", 0) for r in ok),
                                 "words": sum(r.get("words", 0) for r in ok),
                                 "words_changed": sum(r.get("words_changed", 0) for r in ok),
                                 "skipped_edited_meanwhile": sum(r.get("skipped", 0) for r in ok),
                                 "read_empty_kept": sum(r.get("empty", 0) for r in ok),
                                 "approved_unchanged": all(r.get("approved_unchanged", True) for r in ok),
                                 "stopped": stops, "failed": bad}))
    print("APPLY_BY_PAGE " + json.dumps([[r["page"], r.get("lines", 0), r.get("words_changed", 0)] for r in ok]))
    print(f"READ_SECONDS {secs:.0f}  READ_USD {M._estimate_usd(secs, READ_CPU, READ_MEMORY_MIB):.3f}")
    if bad or stops:
        raise SystemExit(1)
