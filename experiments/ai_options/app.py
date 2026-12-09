"""Experiments from docs/research/ai-options.md. A temporary Modal app (`modal run`): the deployed
engine is not touched, no manuscript, page or model file is written, nothing is promoted. All
output goes to /data/experiments/ai-options/<run>/ and to the log, which is public, so only
numbers and slugs are printed, never text from the manuscripts.

Steps (--step):
- inventory: per manuscript, how many approved lines it has on training and test pages, its
  permission, and whether the general model learned from it. CPU, read-only.
- pick: step 2 of the research ("which pages to proofread first"). Same budget of approved lines,
  chosen three ways, each fine-tuned from the active general model with the same settings and
  measured on the manuscript's own test pages:
    order    the first training pages in page order (what the proofreader does today);
    pages    the training pages the general model is least sure of (mean word confidence);
    lines    the lines the general model is least sure of, from any training page.
  The selection uses only the model's own confidence, never the approved text.
"""

import json
import random
import statistics
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

import modal

from maatik_engine import BASE_MODELS, DEFAULT_MODEL

DATA, MODELS = Path("/data"), Path("/models")
SHARED = DATA / "models"
OUT_ROOT = DATA / "experiments" / "ai-options"
m = BASE_MODELS[DEFAULT_MODEL]
GENIZAH = {"repo": "isaacmg/kraken-genizah-segmenter", "revision": "0f58d3f88bd0c5a17a493ebd1dde2ba3712952ae",
           "filename": "ktivseg_e10.safetensors",
           "sha256": "c4d29e841c2f1dbf9f712031c6b8cb839d4bfe363fb473e82c0dca4e40546488"}
image = (
    modal.Image.debian_slim(python_version="3.12")
    .uv_pip_install("torch==2.14.0", "torchvision==0.29.1")
    .uv_pip_install("kraken==7.2", "huggingface_hub==0.36.2")
    .apt_install("libfribidi0")
    # Step 1 of the research: a line finder trained further on 2,000 Hebrew manuscript pages
    # (Apache-2.0), pinned by commit and checked by SHA-256.
    .run_commands(
        "python -c \"from huggingface_hub import hf_hub_download; "
        f"hf_hub_download(repo_id='{GENIZAH['repo']}', filename='{GENIZAH['filename']}', "
        f"revision='{GENIZAH['revision']}', local_dir='/models/genizah-seg')\"",
        f"echo '{GENIZAH['sha256']}  /models/genizah-seg/{GENIZAH['filename']}' | sha256sum -c -")
    .add_local_python_source("maatik_engine")
)
# Step 3 again (re-marking): the engine's own pins for reading and for the doubt marks.
remark_image = (
    modal.Image.debian_slim(python_version="3.12")
    .uv_pip_install("torch==2.14.0", "torchvision==0.29.1", index_url="https://download.pytorch.org/whl/cpu")
    .uv_pip_install("kraken==7.2", "huggingface_hub==0.36.2", "transformers==4.57.1", "rapidfuzz==3.14.6")
    .run_commands(*[
        cmd for key, bm in BASE_MODELS.items() for cmd in (
            "python -c \"from huggingface_hub import hf_hub_download; "
            f"hf_hub_download(repo_id='{bm['repo']}', filename='{bm['filename']}', "
            f"revision='{bm['revision']}', local_dir='{(MODELS / key).as_posix()}')\"",
            f"echo '{bm['sha256']}  {(MODELS / key / bm['filename']).as_posix()}' | sha256sum -c -")])
    .run_commands(
        "python -c \"from huggingface_hub import hf_hub_download; "
        + "; ".join(f"hf_hub_download(repo_id='dicta-il/BEREL_3.0', filename='{f}', "
                    f"revision='25dc07f2e622ba14eeea6c026eaa54f3586ceabf', local_dir='{(MODELS / 'berel').as_posix()}')"
                    for f in ("config.json", "model.safetensors", "tokenizer.json", "tokenizer_config.json", "vocab.txt"))
        + "\"")
    .apt_install("libfribidi0")
    .add_local_python_source("maatik_engine")
)
app = modal.App("maatik-ai-options-experiment", image=image)
volume = modal.Volume.from_name("maatik-data")

USD = {"cpu_core_sec": 0.0000131, "mem_gib_sec": 0.00000222, "T4_sec": 0.000150}  # modal.com/pricing, 09.12.2026


def usd(seconds: float, cpu: float, mem_gib: float, gpu: bool) -> float:
    return round(seconds * (cpu * USD["cpu_core_sec"] + mem_gib * USD["mem_gib_sec"] + (USD["T4_sec"] if gpu else 0)), 4)


def _json(p: Path, default=None):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


@app.function(volumes={DATA.as_posix(): volume}, cpu=1.0, memory=2048, timeout=900)
def inventory() -> dict:
    from maatik_engine import pagejson as pj
    from maatik_engine import shared

    reg = shared.registry(SHARED)
    gen = reg.get("general", {}).get("active")
    gm = _json(SHARED / "general" / gen / "metrics.json", {}) if gen else {}
    learned = set(gm.get("train_manuscripts") or [])
    rows = []
    for d in sorted((DATA / "manuscripts").iterdir()):
        man = _json(d / "manuscript.json")
        if not man:
            continue
        split = man.get("split") or {}
        test = set(split.get("test") or [])
        tr = te = trp = 0
        for f in sorted((d / "pages").glob("[0-9][0-9][0-9][0-9].json")):
            page = _json(f) or {}
            n = len(pj.approved_lines(page)) if page.get("lines") else 0
            if int(f.stem) in test:
                te += n
            else:
                tr += n
                trp += n > 0
        rows.append({"slug": d.name, "permission": man.get("training_permission"), "script": man.get("script_type"),
                     "in_general": d.name in learned, "own_model": man.get("active_model"),
                     "train_lines": tr, "train_pages_with_lines": trp, "split": split_note, "test_pages": sorted(test), "test_lines": te})
    return {"general_active": gen, "general_holdout": gm.get("holdout"), "manuscripts": rows}


def _line_confidence(model: Path, alto: Path, work: Path, threads: int) -> dict[str, float]:
    """Mean word confidence per line id, as the model reads the line inside its own outline."""
    out = work / alto.name
    work.mkdir(parents=True, exist_ok=True)
    cmd = ["kraken", "-r", "-d", "cpu", "--threads", str(threads), "-f", "alto", "-a",
           "-i", str(alto), str(out), "ocr", "-m", str(model), "--base-dir", "R"]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"kraken failed: {p.stderr[-800:]}")
    res = {}
    for el in ET.parse(out).getroot().iter():
        if el.tag.endswith("TextLine"):
            wc = [float(s.get("WC")) for s in el.iter() if s.tag.endswith("String") and s.get("WC")]
            res[el.get("ID")] = statistics.mean(wc) if wc else 0.0
    return res


@app.function(volumes={DATA.as_posix(): volume}, gpu="T4", cpu=4.0, memory=8192, timeout=3 * 3600)
def pick(slug: str, budgets: list[int], epochs: int, arms: list[str], seed: int = 1) -> dict:
    from maatik_engine import pagejson as pj
    from maatik_engine import shared
    from maatik_engine.calibrate import _write_alto as _wa, evaluate

    def _write_alto(page, img, dest):
        dest.parent.mkdir(parents=True, exist_ok=True)
        return _wa(page, img, dest)
    from maatik_engine.train import best_weights, finetune

    t0 = time.monotonic()
    run = OUT_ROOT / f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-pick-{slug}"
    run.mkdir(parents=True)
    ms = DATA / "manuscripts" / slug
    man = _json(ms / "manuscript.json", {})
    test = set((man.get("split") or {}).get("test") or [])
    split_note = "stored"
    if not test:
        # No split yet: the one split.make_split would store (it is deterministic), computed
        # here and NOT written, so the manuscript is unchanged and its later split is the same.
        from maatik_engine.split import make_split
        nums = sorted(int(f.stem) for f in (ms / "pages").glob("[0-9][0-9][0-9][0-9].json"))
        test = set(make_split(nums)["test"])
        split_note = "computed, not stored"
    w = shared.active_weights(SHARED, "general")
    if not w:
        raise ValueError("no active general model")
    start, start_label = w

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        pages = {}
        for f in sorted((ms / "pages").glob("[0-9][0-9][0-9][0-9].json")):
            tp = pj.training_page(_json(f))
            if tp["lines"]:
                pages[int(f.stem)] = tp
        test_files = [_write_alto(pages[n], ms / "pages" / pages[n]["image"]["file"], tmp / "test" / f"{n:04d}.xml")
                      for n in sorted(pages) if n in test]
        pool = [n for n in sorted(pages) if n not in test]
        # One fixed validation page for every arm (picks the best epoch), never selectable: the
        # training page in the middle of the pool.
        val_page = pool[len(pool) // 2]
        pool.remove(val_page)
        val_files = [_write_alto(pages[val_page], ms / "pages" / pages[val_page]["image"]["file"], tmp / "val" / f"{val_page:04d}.xml")]

        # The general model's confidence for every pool line (label-free).
        conf = {}
        for n in pool:
            a = _write_alto(pages[n], ms / "pages" / pages[n]["image"]["file"], tmp / "pool" / f"{n:04d}.xml")
            for lid, c in _line_confidence(start, a, tmp / "pool-read", 4).items():
                conf[(n, lid)] = c
        all_lines = [(n, l["id"]) for n in pool for l in pages[n]["lines"]]
        page_conf = {n: statistics.mean(conf.get((n, l["id"]), 0.0) for l in pages[n]["lines"]) for n in pool}

        def fill(order_pages, budget):
            chosen = []
            for n in order_pages:
                for l in pages[n]["lines"]:
                    if len(chosen) < budget:
                        chosen.append((n, l["id"]))
            return chosen

        if not test_files:
            raise ValueError("no approved lines on the test pages")
        before = evaluate(start, test_files, tmp / "eval-before", 4)
        result = {"slug": slug, "start": start_label, "budgets": budgets, "epochs": epochs,
                  "pool_pages": len(pool), "pool_lines": len(all_lines), "validation_page": val_page,
                  "split": split_note, "test_pages": sorted(test), "test_lines": sum(len(pages[n]["lines"]) for n in pages if n in test),
                  "before": before, "arms": {}}
        for budget in budgets:
            choice = {
                "order": lambda: fill(pool, budget),
                "pages": lambda: fill(sorted(pool, key=lambda n: page_conf[n]), budget),
                "lines": lambda: sorted(all_lines, key=lambda k: conf.get(k, 0.0))[:budget],
                "random": lambda: random.Random(seed).sample(all_lines, min(budget, len(all_lines))),
            }
            for arm in arms:
                key = f"{arm}@{budget}"
                ta = time.monotonic()
                chosen = choice[arm]()
                keep: dict[int, set] = {}
                for n, lid in chosen:
                    keep.setdefault(n, set()).add(lid)
                files = []
                for n, ids in sorted(keep.items()):
                    p = dict(pages[n], lines=[l for l in pages[n]["lines"] if l["id"] in ids])
                    files.append(_write_alto(p, ms / "pages" / p["image"]["file"], tmp / key / f"{n:04d}.xml"))
                out = run / key.replace("@", "-")
                finetune(start, files, out, fmt="alto", eval_files=val_files, epochs=epochs,
                         lrate=0.0001, threads=2, workers=2, device="cuda:0")
                bw = best_weights(out)
                after = evaluate(bw, test_files, tmp / f"eval-{key}", 4) if bw else None
                result["arms"][key] = {
                    "lines": len(chosen), "pages": len(keep),
                    "mean_conf_chosen": round(statistics.mean(conf.get(k, 0.0) for k in chosen), 4) if chosen else None,
                    "after": after, "seconds": round(time.monotonic() - ta),
                }
                # Nothing of the trained model is kept: only its numbers (rule 4: a manuscript
                # without permission teaches only its own model, and this one is thrown away).
                for f in list(out.glob("*.ckpt")) + list(out.glob("*.safetensors")):
                    f.unlink()
                volume.commit()
    secs = time.monotonic() - t0
    result.update(seconds=round(secs), estimated_usd=usd(secs, 4.0, 8.0, True))
    (run / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    volume.commit()
    return result


@app.function(volumes={DATA.as_posix(): volume}, cpu=4.0, memory=8192, timeout=3 * 3600)
def seg(holdout: list[str], models: list[str]) -> dict:
    """Step 1: the same test pages and the same scoring (segtrain.measure) as the line-finder
    training, for Kraken's default line finder, the Hebrew genizah one, and ours if active."""
    from maatik_engine import segtrain

    t0 = time.monotonic()
    _, test = segtrain.pages_for_training(DATA / "manuscripts", holdout)
    paths = {"blla": None, "genizah": Path("/models/genizah-seg") / GENIZAH["filename"]}
    ours = segtrain.active_model(SHARED)
    if ours:
        paths["ours"] = ours
    out = {"holdout": holdout, "test_pages": len(test), "ours_active": ours.parent.name if ours else None, "models": {}}
    with tempfile.TemporaryDirectory() as tmp:
        for name in models:
            if name not in paths:
                out["models"][name] = "not available"
                continue
            ts = time.monotonic()
            r = segtrain.measure(DATA / "manuscripts", test, paths[name], Path(tmp) / name, "cpu")
            r["seconds"] = round(time.monotonic() - ts)
            out["models"][name] = r
    secs = time.monotonic() - t0
    out.update(seconds=round(secs), estimated_usd=usd(secs, 4.0, 8.0, False))
    run = OUT_ROOT / f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-seg"
    run.mkdir(parents=True)
    (run / "result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    volume.commit()
    return out


@app.function(volumes={DATA.as_posix(): volume}, cpu=1.0, memory=2048, timeout=1800)
def doubtstats() -> dict:
    """Step 3, first stage (already in the engine): how well the doubt marks, second reader
    included, caught the engine's wrong words on the approved lines. The same count as the
    engine's /doubt-stats, for every manuscript, plus the share of words marked."""
    from maatik_engine import doubt
    from maatik_engine.metrics import normalize

    t0 = time.monotonic()
    out = {}
    for d in sorted((DATA / "manuscripts").iterdir()):
        t = {"pages": 0, "words": 0, "wrong": 0, "marked": 0, "wrong_marked": 0, "high": 0, "high_wrong": 0}
        for f in sorted((d / "pages").glob("[0-9][0-9][0-9][0-9].doubt.json")):
            dd, pg = _json(f), _json(f.with_name(f.name.replace(".doubt", "")))
            if not dd or not pg:
                continue
            t["pages"] += 1
            for l in pg["lines"]:
                v = dd["lines"].get(l["id"])
                if (not v or l["status"] != "approved" or l["source"] != "engine"
                        or l.get("engine_text", "") != v["engine_text"]):
                    continue
                hw = [normalize(w["text"]) for w in l["words"] if normalize(w.get("text", ""))]
                ref = doubt.word_align(hw, normalize(l["text"]).split(" "))
                for h, r, mk in zip(hw, ref, v["marks"]):
                    bad = r != h
                    t["words"] += 1
                    t["wrong"] += bad
                    t["marked"] += mk["level"] is not None
                    t["wrong_marked"] += bad and mk["level"] is not None
                    t["high"] += mk["level"] == "high"
                    t["high_wrong"] += bad and mk["level"] == "high"
        if t["words"]:
            out[d.name] = t
    secs = time.monotonic() - t0
    return {"manuscripts": out, "seconds": round(secs), "estimated_usd": usd(secs, 1.0, 2.0, False)}


def _read_words(model: Path, alto: Path, work: Path, threads: int) -> dict[str, list[dict]]:
    """{line id: words with confidence}, as the model reads each line inside its own outline."""
    from maatik_engine import pagejson as pj

    out = work / alto.name
    work.mkdir(parents=True, exist_ok=True)
    cmd = ["kraken", "-r", "-d", "cpu", "--threads", str(threads), "-f", "alto", "-a",
           "-i", str(alto), str(out), "ocr", "-m", str(model), "--base-dir", "R"]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"kraken failed: {p.stderr[-800:]}")
    return {el.get("ID"): pj._kraken_words(el) for el in ET.parse(out).getroot().iter() if el.tag.endswith("TextLine")}


@app.function(image=remark_image, volumes={DATA.as_posix(): volume}, cpu=8.0, memory=8192, timeout=3 * 3600)
def remark() -> dict:
    """Step 3 again: the doubt marks as they would be today. The approved lines of every
    manuscript's test pages (never trained on, rule 6) are read again with the model the engine
    would use now (the manuscript's own, else its script type's or the general one), and read by
    the second model as in doubt_pages; then scored with doubt.page_doubt, in memory only.
    Reported: how many of the wrong words the marks catch, at the engine's levels and when the
    top 10/15/20/25% of words by score are marked."""
    from maatik_engine import doubt
    from maatik_engine import pagejson as pj
    from maatik_engine import shared
    from maatik_engine.calibrate import _write_alto as _wa, active_model_path
    from maatik_engine.metrics import normalize
    from maatik_engine.split import make_split

    t0 = time.monotonic()
    lm = doubt.LanguageModel(MODELS / "berel", threads=8)
    lexicon = doubt.load_lexicon(DATA / "lexicon" / "sefaria-forms.tsv.gz")
    small = MODELS / DEFAULT_MODEL / BASE_MODELS[DEFAULT_MODEL]["filename"]
    medium = MODELS / "ppocrv6-medium" / BASE_MODELS["ppocrv6-medium"]["filename"]
    per, allw = {}, []
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for d in sorted((DATA / "manuscripts").iterdir()):
            man = _json(d / "manuscript.json")
            if not man or d.name.startswith("synthetic") or man.get("same_as"):
                continue
            nums = sorted(int(f.stem) for f in (d / "pages").glob("[0-9][0-9][0-9][0-9].json"))
            test = (man.get("split") or {}).get("test") or (make_split(nums)["test"] if len(nums) >= 2 else [])
            model, label = active_model_path(d, man, small)
            if label == "base":
                model, label = shared.fallback(SHARED, man, small, f"base:{DEFAULT_MODEL}")
            other = medium if label == f"base:{DEFAULT_MODEL}" else small
            rows = []
            for n in test:
                page = _json(d / "pages" / f"{n:04d}.json")
                if not page:
                    continue
                tp = pj.training_page(page)
                if not tp["lines"]:
                    continue
                a = _wa(tp, d / "pages" / tp["image"]["file"], tmp / f"{d.name}-{n}.xml")
                first = _read_words(model, a, tmp / f"r1-{d.name}", 8)
                second = {lid: " ".join(w["text"] for w in ws) for lid, ws in _read_words(other, a, tmp / f"r2-{d.name}", 8).items()}
                lines = []
                for k, l in enumerate(sorted(tp["lines"], key=lambda l: l["order"])):
                    ws = first.get(l["id"], [])
                    lines.append({"id": l["id"], "order": k, "source": "engine", "region": l.get("region"),
                                  "words": ws, "engine_text": " ".join(w["text"] for w in ws), "ref": l["text"]})
                marks = doubt.page_doubt({"lines": lines}, lm, lexicon, second)
                for l in lines:
                    hw = [normalize(w["text"]) for w in l["words"] if normalize(w.get("text", ""))]
                    ref = doubt.word_align(hw, normalize(l["ref"]).split(" "))
                    for h, r, mk in zip(hw, ref, marks.get(l["id"], [])):
                        rows.append((mk["s"], mk["level"], r != h))
            if not rows:
                continue
            allw.extend(rows)
            per[d.name] = _catch(rows) | {"model": label, "test_pages": len(test)}
    secs = time.monotonic() - t0
    return {"all": _catch(allw), "manuscripts": per, "seconds": round(secs),
            "estimated_usd": usd(secs, 8.0, 8.0, False)}


def _catch(rows: list[tuple]) -> dict:
    words, wrong = len(rows), sum(r[2] for r in rows)
    out = {"words": words, "wrong": wrong, "wrong_share": round(wrong / words, 4) if words else None}
    marked = [r for r in rows if r[1] is not None]
    out["levels"] = {"marked_share": round(len(marked) / words, 4) if words else None,
                     "caught": round(sum(r[2] for r in marked) / wrong, 4) if wrong else None,
                     "precision": round(sum(r[2] for r in marked) / len(marked), 4) if marked else None}
    ranked = sorted(rows, key=lambda r: -r[0])
    for share in (0.10, 0.15, 0.20, 0.25):
        top = ranked[: round(words * share)]
        out[f"top{int(share * 100)}"] = round(sum(r[2] for r in top) / wrong, 4) if wrong else None
    return out


@app.local_entrypoint()
def main(step: str = "inventory", slug: str = "", budget: str = "60", epochs: int = 6,
         arms: str = "order,pages,lines", holdout: str = "ms-20261130-72fe,ms-20261202-5fbc",
         models: str = "blla,genizah,ours"):
    t = time.monotonic()
    if step == "inventory":
        r = inventory.remote()
        secs = time.monotonic() - t
        r["estimated_usd"] = usd(secs, 1.0, 2.0, False)
    elif step == "pick":
        r = pick.remote(slug, [int(b) for b in str(budget).split(",") if b], epochs, [a for a in arms.split(",") if a])
    elif step == "remark":
        r = remark.remote()
    elif step == "doubtstats":
        r = doubtstats.remote()
    elif step == "seg":
        r = seg.remote([h for h in holdout.split(",") if h], [x for x in models.split(",") if x])
    else:
        raise SystemExit(f"unknown step {step}")
    print("AIOPTIONS " + json.dumps(r, ensure_ascii=False))
