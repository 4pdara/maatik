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
    .uv_pip_install("anthropic==2.19.0")
    .add_local_python_source("maatik_engine")
)
app = modal.App("maatik-ai-options-experiment", image=image)

# Step 6 (owner's approval, 09.12.2026: every manuscript may be sent): Gemini reads the line
# image. The key comes from the GitHub secret GEMINI_API_KEY, only into this run's container;
# it is never printed or written.
import os as _os

gemini_secret = modal.Secret.from_dict({"GEMINI_API_KEY": _os.environ.get("GEMINI_API_KEY", "")})
GEMINI = {"url": "https://generativelanguage.googleapis.com/v1beta/interactions", "api_revision": "2026-05-20",
          "model": "gemini-3.8-flash", "thinking_level": "low", "resolution": "high"}
# Step 7 (owner's approval, 09.12.2026: the manuscripts are public domain; the owner's own API
# credit): Claude reads the line image, the same way as Gemini in step 6. The key comes from
# the GitHub secret ANTHROPIC_API_KEY, only into this run's container; never printed or written.
claude_secret = modal.Secret.from_dict({"ANTHROPIC_API_KEY": _os.environ.get("ANTHROPIC_API_KEY", "")})
CLAUDE = {"model": "claude-opus-5-5", "effort": "medium", "max_tokens": 16000,
          # Anthropic list prices per million tokens (claude-api skill, cached 2026-11-03).
          "usd_per_mtok_in": 4.0, "usd_per_mtok_out": 20.0}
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
                     "train_lines": tr, "train_pages_with_lines": trp, "split": "stored" if split.get("test") else "not stored", "test_pages": sorted(test), "test_lines": te})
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


_QUOTES = str.maketrans({"\u05f4": '"', "\u05f3": "'", "\u2019": "'", "\u201d": '"', "\u201c": '"', "\u2018": "'"})


def _n(t: str) -> str:
    from maatik_engine.metrics import normalize

    return normalize((t or "").translate(_QUOTES))


def _texts(obj, out):
    """Every string under a key named "text", in order (the reply's shape is not pinned)."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "text" and isinstance(v, str):
                out.append(v)
            else:
                _texts(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _texts(v, out)
    return out


def _tokens(obj, acc, under_usage=False):
    if isinstance(obj, dict):
        for k, v in obj.items():
            u = under_usage or "usage" in k.lower()
            if u and isinstance(v, int) and "token" in k.lower():
                acc[k] = acc.get(k, 0) + v
            else:
                _tokens(v, acc, u)
    elif isinstance(obj, list):
        for v in obj:
            _tokens(v, acc, under_usage)
    return acc


_STOP = {"daily_quota": False}


def _gemini(prompt: str, jpeg: bytes, schema: dict) -> tuple[dict | None, dict, str | None]:
    """(parsed JSON reply, token counts, error). Retries busy/5xx answers; once the API says
    the daily quota is used up, no more calls are made."""
    if _STOP["daily_quota"]:
        return None, {}, "skipped: daily quota"
    import base64
    import urllib.error
    import urllib.request

    body = {"model": GEMINI["model"],
            "input": [{"type": "text", "text": prompt},
                      {"type": "image", "data": base64.b64encode(jpeg).decode(), "mime_type": "image/jpeg",
                       "resolution": GEMINI["resolution"]}],
            "generation_config": {"thinking_level": GEMINI["thinking_level"]},
            "response_format": {"type": "text", "mime_type": "application/json", "schema": schema}}
    req = urllib.request.Request(GEMINI["url"], data=json.dumps(body).encode(), method="POST", headers={
        "x-goog-api-key": _os.environ["GEMINI_API_KEY"], "Content-Type": "application/json",
        "Api-Revision": GEMINI["api_revision"]})
    err = None
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                reply = json.loads(r.read())
            tok = _tokens(reply, {})
            for t in reversed(_texts(reply, [])):
                try:
                    return json.loads(t), tok, None
                except ValueError:
                    continue
            return None, tok, "no JSON in reply; top keys: " + ",".join(sorted(reply))[:200]
        except urllib.error.HTTPError as e:
            # The API's own error text (status and message), never ours.
            err = f"HTTP {e.code}: {e.read()[:300].decode(errors='replace')}"
            if e.code == 429 and "per day" in err:
                _STOP["daily_quota"] = True
                break
            if e.code not in (429, 500, 502, 503, 504):
                break
        except Exception as e:  # noqa: BLE001
            err = f"{type(e).__name__}"
        time.sleep(5 * (attempt + 1))
    return None, {}, err


def _claude(prompt: str, jpeg: bytes, schema: dict) -> tuple[dict | None, dict, str | None]:
    """(parsed JSON reply, token counts, error): Claude gets the line image and the prompt, and
    answers in the given JSON schema (structured outputs). The SDK retries rate limits and
    server errors itself. A refused request is re-run on another model by the API itself
    (server-side fallbacks); a request refused by the whole chain counts as no answer."""
    import base64

    import anthropic

    client = _claude_client()
    try:
        r = client.beta.messages.create(
            model=CLAUDE["model"], max_tokens=CLAUDE["max_tokens"],
            output_config={"effort": CLAUDE["effort"], "format": {"type": "json_schema", "schema": _strict(schema)}},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            messages=[{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                             "data": base64.standard_b64encode(jpeg).decode()}},
                {"type": "text", "text": prompt}]}])
    except anthropic.AuthenticationError:
        return None, {}, "authentication failed (key)"
    except anthropic.PermissionDeniedError:
        return None, {}, "permission denied (key)"
    except anthropic.RateLimitError:
        return None, {}, "rate limited after retries"
    except anthropic.APIStatusError as e:
        return None, {}, f"HTTP {e.status_code}: {str(e.message)[:200]}"
    except anthropic.APIConnectionError:
        return None, {}, "connection error"
    tok = {"input_tokens": r.usage.input_tokens, "output_tokens": r.usage.output_tokens}
    if r.stop_reason == "refusal":
        return None, tok, "refusal"
    text = next((b.text for b in r.content if b.type == "text"), None)
    try:
        return json.loads(text), tok, None
    except (TypeError, ValueError):
        return None, tok, f"no JSON (stop_reason {r.stop_reason})"


_CLIENT = {}


def _claude_client():
    import anthropic

    if "c" not in _CLIENT:
        _CLIENT["c"] = anthropic.Anthropic(max_retries=6)  # reads ANTHROPIC_API_KEY
    return _CLIENT["c"]


def _strict(schema):
    """Structured outputs want every object closed: additionalProperties false, all required."""
    if isinstance(schema, dict):
        out = {k: _strict(v) for k, v in schema.items()}
        if out.get("type") == "object":
            out["additionalProperties"] = False
            out["required"] = list((out.get("properties") or {}).keys())
        return out
    if isinstance(schema, list):
        return [_strict(v) for v in schema]
    return schema


def _crop(img_path: Path, boundary: list, pad: int = 12) -> bytes:
    import io

    from PIL import Image

    xs, ys = [p[0] for p in boundary], [p[1] for p in boundary]
    with Image.open(img_path) as im:
        im = im.convert("RGB")
        box = (max(0, min(xs) - pad), max(0, min(ys) - pad), min(im.width, max(xs) + pad), min(im.height, max(ys) + pad))
        c = im.crop(box)
        if c.width > 2000:
            c = c.resize((2000, max(1, round(c.height * 2000 / c.width))))
        b = io.BytesIO()
        c.save(b, "JPEG", quality=90)
        return b.getvalue()


PROMPT_FIX = """This image shows one line of a handwritten Hebrew manuscript (rabbinic, 18th to 20th century).
An OCR engine read the line as:
{reading}
These words of that reading are uncertain (position counted from the first word of the reading, which is the rightmost word in the image):
{marked}
For each uncertain word, write exactly what is written in the image at that place. If the OCR word is right, repeat it unchanged.
Copy the manuscript as written: keep its spelling and its abbreviations with ' and ". Do not expand abbreviations, do not modernize spelling, do not add or drop words, and do not change any word that is not listed."""

PROMPT_READ = """Transcribe exactly the Hebrew text in this image of one line of a handwritten manuscript (rabbinic, 18th to 20th century).
Copy it as written: keep its spelling and its abbreviations with ' and ". Do not expand abbreviations, do not add punctuation, and do not add or drop words. If a word is hard to read, give your best reading of it."""

SCHEMA_FIX = {"type": "object", "properties": {"words": {"type": "array", "items": {
    "type": "object", "properties": {"position": {"type": "integer"}, "reading": {"type": "string"}},
    "required": ["position", "reading"]}}}, "required": ["words"]}
SCHEMA_READ = {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}


@app.function(image=remark_image, volumes={DATA.as_posix(): volume}, cpu=8.0, memory=8192,
              timeout=3 * 3600, secrets=[gemini_secret, claude_secret])
def gemini(max_lines: int, per_ms: int, seed: int = 7, provider: str = "gemini") -> dict:
    """On approved lines of every manuscript's test pages that have a doubt mark today (read
    again as in remark()): (A) Gemini gets the line image, our reading and the marked words, and
    answers one reading per marked word; (B) Gemini reads the line from the image alone. Both
    are compared with the approved text; the dictionary's suggestions for the same words are
    counted alongside. Nothing is written to any page. Replies are kept only in the experiment
    folder (private volume); the log gets numbers."""
    from concurrent.futures import ThreadPoolExecutor

    from maatik_engine import doubt
    from maatik_engine import pagejson as pj
    from maatik_engine import shared, suggest
    from maatik_engine.calibrate import _write_alto as _wa, active_model_path
    from maatik_engine.metrics import edit_distance
    from maatik_engine.split import make_split

    key = "ANTHROPIC_API_KEY" if provider == "claude" else "GEMINI_API_KEY"
    if not _os.environ.get(key):
        raise ValueError(f"{key} is not set (GitHub secret)")
    ask_model = _claude if provider == "claude" else _gemini
    t0 = time.monotonic()
    lm = doubt.LanguageModel(MODELS / "berel", threads=8)
    lexicon = doubt.load_lexicon(DATA / "lexicon" / "sefaria-forms.tsv.gz")
    index = suggest.LexiconIndex(lexicon)
    small = MODELS / DEFAULT_MODEL / BASE_MODELS[DEFAULT_MODEL]["filename"]
    medium = MODELS / "ppocrv6-medium" / BASE_MODELS["ppocrv6-medium"]["filename"]
    # The lines and their marks take long to prepare (reading + BEREL); kept once, reused.
    cache = OUT_ROOT / f"gemini-candidates-{seed}.json"
    if cache.exists():
        cand = [(c[0], c[1], c[2], c[3], Path(c[4])) for c in json.loads(cache.read_text(encoding="utf-8"))]
    else:
        cand = []  # (slug, line dict with words, marks, ref, image path, boundary)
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
                mine = []
                for n in test:
                    page = _json(d / "pages" / f"{n:04d}.json")
                    if not page:
                        continue
                    tp = pj.training_page(page)
                    if not tp["lines"]:
                        continue
                    img = d / "pages" / tp["image"]["file"]
                    a = _wa(tp, img, tmp / f"{d.name}-{n}.xml")
                    first = _read_words(model, a, tmp / f"r1-{d.name}", 8)
                    second = {lid: " ".join(w["text"] for w in ws) for lid, ws in _read_words(other, a, tmp / f"r2-{d.name}", 8).items()}
                    lines = []
                    for k, l in enumerate(sorted(tp["lines"], key=lambda l: l["order"])):
                        ws = first.get(l["id"], [])
                        lines.append({"id": l["id"], "order": k, "source": "engine", "region": l.get("region"), "words": ws,
                                      "engine_text": " ".join(w["text"] for w in ws), "ref": l["text"], "boundary": l["boundary"]})
                    marks = doubt.page_doubt({"lines": lines}, lm, lexicon, second, index=index, own={})
                    for l in lines:
                        mk = marks.get(l["id"], [])
                        if any(m["level"] for m in mk) and l["boundary"]:
                            mine.append((d.name, label, l, mk, img))
                random.Random(seed).shuffle(mine)
                cand.extend(mine[:per_ms])
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps([[c[0], c[1], c[2], c[3], str(c[4])] for c in cand], ensure_ascii=False), encoding="utf-8")
        volume.commit()
    random.Random(seed).shuffle(cand)
    cand = cand[:max_lines]

    def ask(c):
        slug, label, l, mk, img = c
        jpeg = _crop(img, l["boundary"])
        hw = [w["text"] for w in l["words"] if _n(w.get("text", ""))]
        marked = [(i + 1, hw[i]) for i, m in enumerate(mk) if m["level"]]
        fix, tok_a, err_a = ask_model(PROMPT_FIX.format(reading=" ".join(hw), marked="\n".join(f"{i}: {w}" for i, w in marked)), jpeg, SCHEMA_FIX)
        read, tok_b, err_b = ask_model(PROMPT_READ, jpeg, SCHEMA_READ)
        return c, hw, marked, fix, read, tok_a, tok_b, err_a, err_b

    with ThreadPoolExecutor(8) as ex:
        answers = list(ex.map(ask, cand))

    W = {"marked_words": 0, "ours_wrong": 0, "gem_changed": 0, "gem_fixed": 0, "gem_broke": 0, "gem_changed_still_wrong": 0,
         "gem_missing": 0, "dict_top1_right_when_wrong": 0, "dict_top3_right_when_wrong": 0}
    L = {"lines": 0, "ref_chars": 0, "ours_edits": 0, "gem_read_edits": 0, "gem_read_answered": 0,
         "ours_plus_gem_fix_edits": 0, "gem_read_lines_better": 0, "gem_read_lines_worse": 0,
         "gem_read_length_off_30pct": 0}
    tokens, errors, per = {}, [], {}
    kept = []
    for c, hw, marked, fix, read, tok_a, tok_b, err_a, err_b in answers:
        slug, label, l, mk, _ = c
        for t in (tok_a, tok_b):
            for k, v in t.items():
                tokens[k] = tokens.get(k, 0) + v
        errors += [e for e in (err_a, err_b) if e]
        ref = _n(l["ref"])
        nh = [_n(w) for w in hw]
        al = doubt.word_align(nh, ref.split(" "))
        got = {}
        if fix:
            for x in fix.get("words") or []:
                if isinstance(x, dict) and isinstance(x.get("position"), int):
                    got[x["position"]] = _n(str(x.get("reading", "")))
        fixed_words = list(nh)
        for i, _w in marked:
            k = i - 1
            W["marked_words"] += 1
            wrong = al[k] != nh[k]
            W["ours_wrong"] += wrong
            g = got.get(i)
            if g is None:
                W["gem_missing"] += 1
            elif g != nh[k]:
                W["gem_changed"] += 1
                fixed_words[k] = g
                if g == al[k]:
                    W["gem_fixed"] += 1
                elif not wrong:
                    W["gem_broke"] += 1
                else:
                    W["gem_changed_still_wrong"] += 1
            alts = [_n(a) for a in (mk[k].get("alt") or [])]
            if wrong and alts:
                W["dict_top1_right_when_wrong"] += alts[0] == al[k]
                W["dict_top3_right_when_wrong"] += al[k] in alts
        ours = " ".join(nh)
        L["lines"] += 1
        L["ref_chars"] += len(ref)
        e_ours = edit_distance(ours, ref)
        L["ours_edits"] += e_ours
        L["ours_plus_gem_fix_edits"] += edit_distance(" ".join(w for w in fixed_words if w), ref)
        gr = _n(read.get("text", "")) if read else None
        if gr is not None:
            L["gem_read_answered"] += 1
            e_g = edit_distance(gr, ref)
            L["gem_read_edits"] += e_g
            L["gem_read_lines_better"] += e_g < e_ours
            L["gem_read_lines_worse"] += e_g > e_ours
            L["gem_read_length_off_30pct"] += abs(len(gr) - len(ref)) > 0.3 * max(1, len(ref))
        else:
            L["gem_read_edits"] += len(ref)
        p = per.setdefault(slug, {"model": label, "lines": 0, "ref_chars": 0, "ours_edits": 0, "gem_read_edits": 0,
                                  "ours_plus_gem_fix_edits": 0})
        p["lines"] += 1
        p["ref_chars"] += len(ref)
        p["ours_edits"] += e_ours
        p["gem_read_edits"] += edit_distance(gr, ref) if gr is not None else len(ref)
        p["ours_plus_gem_fix_edits"] += edit_distance(" ".join(w for w in fixed_words if w), ref)
        kept.append({"slug": slug, "line_id": l["id"], "ours": ours, "ref": ref, "marked": marked, "gem_fix": fix, "gem_read": gr})
    for p in per.values():
        for k in ("ours_edits", "gem_read_edits", "ours_plus_gem_fix_edits"):
            p[k.replace("_edits", "_cer")] = round(p[k] / p["ref_chars"], 4) if p["ref_chars"] else None
    cer = {k.replace("_edits", "_cer"): round(L[k] / L["ref_chars"], 4) for k in ("ours_edits", "gem_read_edits", "ours_plus_gem_fix_edits")}
    run = OUT_ROOT / f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{provider}"
    run.mkdir(parents=True)
    (run / "replies.json").write_text(json.dumps(kept, ensure_ascii=False, indent=1), encoding="utf-8")
    secs = time.monotonic() - t0
    who = ({"claude": {k: CLAUDE[k] for k in ("model", "effort")}} if provider == "claude" else {"gemini": GEMINI | {"url": None}})
    if provider == "claude":
        who["claude_usd"] = round(tokens.get("input_tokens", 0) / 1e6 * CLAUDE["usd_per_mtok_in"]
                                  + tokens.get("output_tokens", 0) / 1e6 * CLAUDE["usd_per_mtok_out"], 2)
    out = {**who, "words": W, "lines": L, "cer": cer, "per_manuscript": per,
           "tokens": tokens, "calls": 2 * len(answers), "errors": len(errors),
           "error_kinds": sorted({e[:120] for e in errors})[:5], "seconds": round(secs),
           "modal_usd": usd(secs, 8.0, 8.0, False)}
    (run / "result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    volume.commit()
    return out


@app.function(image=remark_image, volumes={DATA.as_posix(): volume}, cpu=8.0, memory=8192, timeout=3 * 3600)
def localfix(seed: int = 7, first: int = 0, context: bool = False) -> dict:
    """Suggestions for doubtful words with our own tools only (no outside service), on the lines
    prepared for the Claude/Gemini trials (gemini-candidates-<seed>.json: approved lines of the
    test pages with doubt marks). For every marked word the engine read wrong: is the right word
    the first suggestion, or among the first three?
      stored    the suggestions the trial stored (lexicon within two letters, ranked by BEREL);
      lex       the same, computed again here without the lines around (as the others);
      lex_own   plus the forms of the manuscript's approved lines on its training pages;
      berel     plus BEREL's own guesses for the masked word (whole-word tokens within two letters);
      all       lex_own and berel together.
    `first`: only the first N lines of the shuffled list (20 = the lines Claude was given)."""
    from maatik_engine import doubt
    from maatik_engine import suggest as sg
    from maatik_engine.split import make_split

    t0 = time.monotonic()
    cache = OUT_ROOT / f"gemini-candidates-{seed}.json"
    cand = json.loads(cache.read_text(encoding="utf-8"))
    random.Random(seed).shuffle(cand)
    if first:
        cand = cand[:first]
    lm = doubt.LanguageModel(MODELS / "berel", threads=8)
    lexicon = doubt.load_lexicon(DATA / "lexicon" / "sefaria-forms.tsv.gz")
    index = sg.LexiconIndex(lexicon)
    tok, torch = lm.tok, lm.torch
    own_by = {}
    for slug in sorted({c[0] for c in cand}):
        d = DATA / "manuscripts" / slug
        man = _json(d / "manuscript.json") or {}
        nums = sorted(int(f.stem) for f in (d / "pages").glob("[0-9][0-9][0-9][0-9].json"))
        test = set((man.get("split") or {}).get("test") or (make_split(nums)["test"] if len(nums) >= 2 else []))
        text = []
        for n in nums:
            if n in test:
                continue
            pg = _json(d / "pages" / f"{n:04d}.json") or {}
            text += [l["text"] for l in pg.get("lines", []) if l.get("status") == "approved"]
        own_by[slug] = dict(doubt.count_forms(" ".join(text)))

    # With context: the lines before and after, as the engine read them (the stored page), the
    # way the editor's suggestions are made (doubt.page_doubt).
    around = {}
    if context:
        for slug in sorted({c[0] for c in cand}):
            for f in sorted((DATA / "manuscripts" / slug / "pages").glob("[0-9][0-9][0-9][0-9].json")):
                ls = sorted((_json(f) or {}).get("lines", []), key=lambda l: l["order"])
                for k, l in enumerate(ls):
                    prev = _n(ls[k - 1].get("engine_text") or "") if k > 0 else ""
                    nxt = _n(ls[k + 1].get("engine_text") or "") if k + 1 < len(ls) else ""
                    around[l["id"]] = (prev, nxt)

    def berel_guesses(words, i, prev="", nxt="", k=300):
        before = tok.tokenize(prev)[-60:] if prev else []
        after = tok.tokenize(nxt)[:60] if nxt else []
        left = before + [t for w in words[:i] for t in (tok.tokenize(w) or [tok.unk_token])]
        right = [t for w in words[i + 1:] for t in (tok.tokenize(w) or [tok.unk_token])] + after
        seq = [tok.cls_token] + left + [tok.mask_token] + right + [tok.sep_token]
        ids = torch.tensor([tok.convert_tokens_to_ids(seq)])
        with torch.no_grad():
            lp = torch.log_softmax(lm.model(input_ids=ids).logits[0, 1 + len(left)], -1)
        top = torch.topk(lp, k).indices.tolist()
        return [t for t in tok.convert_ids_to_tokens(top) if t and not t.startswith("##") and t.isalpha()]

    def ranked(words, i, w, own, extra, prev="", nxt=""):
        rows = sg.candidates(w, index, own, limit=12)
        have = {r[0] for r in rows}
        for x in extra:
            d = sg.letter_distance(w, x)
            if x not in have and d <= 2.0:
                rows.append((x, lexicon.get(x, 0), d))
                have.add(x)
        if len(rows) < 2:
            return []
        lms = doubt.candidate_scores(lm, words, i, [r[0] for r in rows], prev, nxt)
        return [x for x, _ in sg.rank(rows, lms, freq=0.0, dist=1.0) if x != w][:3]

    V = ["stored", "lex", "lex_own", "berel", "all", "prod", "prod_slow"]
    res = {v: {"top1": 0, "top3": 0} for v in V}
    wrong_words = 0
    for slug, label, l, mk, _img in cand:
        hw = [_n(x["text"]) for x in l["words"] if _n(x.get("text", ""))]
        ref = _n(l["ref"]).split(" ")
        al = doubt.word_align(hw, ref)
        forms = [doubt.form(h) for h in hw]
        for k, m in enumerate(mk):
            if not m.get("level") or k >= len(hw) or al[k] == hw[k] or al[k] is None:
                continue
            wrong_words += 1
            truth = doubt.form(al[k])
            pv, nx = around.get(l["id"], ("", ""))
            guesses = berel_guesses(forms, k, pv, nx)
            got = {"stored": [doubt.form(_n(a)) for a in (m.get("alt") or [])],
                   "lex": ranked(forms, k, forms[k], None, [], pv, nx),
                   "lex_own": ranked(forms, k, forms[k], own_by.get(slug), [], pv, nx),
                   "berel": ranked(forms, k, forms[k], None, guesses, pv, nx),
                   "all": ranked(forms, k, forms[k], own_by.get(slug), guesses, pv, nx),
                   # What the engine does now (doubt.alternatives_for, with its candidate and
                   # context limits), the manuscript's own forms included.
                   "prod": [doubt.form(a) for a in doubt.alternatives_for(lm, forms, k, forms[k], pv, nx, index, own_by.get(slug), 3)],
                   "prod_slow": [doubt.form(a) for a in doubt.alternatives_for(lm, forms, k, forms[k], pv, nx, index, own_by.get(slug), 3, fast=False)]}
            for v in V:
                res[v]["top1"] += bool(got[v]) and got[v][0] == truth
                res[v]["top3"] += truth in got[v][:3]
    secs = time.monotonic() - t0
    out = {"lines": len(cand), "context": context, "with_context": sum(1 for c in cand if c[2]["id"] in around),
           "wrong_marked_words": wrong_words, "variants": res, "seconds": round(secs),
           "modal_usd": usd(secs, 8.0, 8.0, False)}
    run = OUT_ROOT / f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-localfix"
    run.mkdir(parents=True)
    (run / "result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    volume.commit()
    return out


PROMPT_CHECK = """This image shows {n} consecutive lines of a handwritten Hebrew manuscript (rabbinic, 18th to 20th century), top to bottom.
A proofreader typed these lines (line 1 is the top line in the image):
{lines}
Check the typed text against the image, the way a second proofreader would before the work is delivered. Report only real mismatches: a word that is missing, a word that is not in the image, a word that is written differently in the image, or a typed line that belongs to another line. Ignore punctuation, and do not report spelling or abbreviation choices that copy the manuscript as written. If a line matches, do not list it. Be precise: list a line only when you can see the mismatch in the image."""

SCHEMA_CHECK = {"type": "object", "properties": {"problems": {"type": "array", "items": {
    "type": "object", "properties": {"line": {"type": "integer"}, "typed": {"type": "string"},
                                     "in_image": {"type": "string"}, "kind": {"type": "string"}},
    "required": ["line", "typed", "in_image", "kind"]}}}, "required": ["problems"]}


_LOOKALIKE = {"ד": "ר", "ר": "ד", "ה": "ח", "ח": "ה", "ב": "כ", "כ": "ב", "ו": "ז", "ז": "ו", "ס": "ם", "ם": "ס",
              "ת": "ח", "ג": "נ", "נ": "ג", "י": "ו", "ע": "צ", "צ": "ע"}


def _plant(lines: list[str], rnd: random.Random, pool: list[str],
           kinds: tuple[str, ...] = ("drop", "swap", "double", "other_line")) -> tuple[list[str], dict[int, str]]:
    """About half of the lines get one known error: a word dropped, a word changed to a word from
    elsewhere in the manuscript, a word doubled, or the text of the next line. Returns the new
    lines and {index: kind}."""
    out, planted = list(lines), {}
    idx = [k for k, t in enumerate(lines) if len(t.split()) >= 4]
    rnd.shuffle(idx)
    for k in idx[: max(1, len(lines) // 2)]:
        ws = out[k].split()
        kind = rnd.choice(list(kinds))
        j = rnd.randrange(1, len(ws) - 1)
        if kind == "letter":
            # One letter of a word changed to the letter it is most often confused with.
            spots = [(a, i) for a, w in enumerate(ws) for i, ch in enumerate(w) if ch in _LOOKALIKE]
            if not spots:
                continue
            a, i = rnd.choice(spots)
            ws[a] = ws[a][:i] + _LOOKALIKE[ws[a][i]] + ws[a][i + 1:]
        elif kind == "drop":
            ws.pop(j)
        elif kind == "swap":
            ws[j] = rnd.choice([w for w in pool if _n(w) != _n(ws[j])])
        elif kind == "double":
            ws.insert(j, ws[j])
        else:
            other = [m for m in range(len(lines)) if m != k and abs(m - k) <= 2]
            ws = lines[rnd.choice(other)].split()
        out[k], planted[k] = " ".join(ws), kind
    return out, planted


def _band(img_path: Path, boundaries: list[list], pad: int = 16) -> bytes:
    import io

    from PIL import Image

    xs = [p[0] for b in boundaries for p in b]
    ys = [p[1] for b in boundaries for p in b]
    with Image.open(img_path) as im:
        im = im.convert("RGB")
        c = im.crop((max(0, min(xs) - pad), max(0, min(ys) - pad), min(im.width, max(xs) + pad), min(im.height, max(ys) + pad)))
        if c.width > 1900:
            c = c.resize((1900, max(1, round(c.height * 1900 / c.width))))
        b = io.BytesIO()
        c.save(b, "JPEG", quality=90)
        return b.getvalue()


@app.function(image=remark_image, volumes={DATA.as_posix(): volume}, cpu=2.0, memory=4096,
              timeout=3600, secrets=[claude_secret])
def proofcheck(bands: int, per_band: int = 6, seed: int = 11, kinds: str = "drop,swap,double,other_line") -> dict:
    """A last check before delivery: Claude gets a band of approved lines (the image) and their
    text, with known errors planted in about half of them, and lists the lines that do not match.
    Measured: planted errors found (per kind), and lines flagged that had no planted error (false
    alarms, or a real slip in the approved text). Nothing is written to any page; the replies are
    kept in the experiment folder; the log gets numbers."""
    from concurrent.futures import ThreadPoolExecutor

    from maatik_engine.placement import far

    if not _os.environ.get("ANTHROPIC_API_KEY"):
        raise ValueError("ANTHROPIC_API_KEY is not set (GitHub secret)")
    rnd = random.Random(seed)
    jobs = []
    for d in sorted((DATA / "manuscripts").iterdir()):
        man = _json(d / "manuscript.json")
        if not man or d.name.startswith("synthetic") or man.get("same_as"):
            continue
        runs = []
        for f in sorted((d / "pages").glob("[0-9][0-9][0-9][0-9].json")):
            page = _json(f) or {}
            ls = sorted((l for l in page.get("lines", []) if l.get("region") == "main"), key=lambda l: l["order"])
            run = []
            for l in ls + [None]:
                ok = (l is not None and l.get("status") == "approved" and l.get("boundary") and l.get("engine_text")
                      and len(_n(l["text"]).split()) >= 3 and not far(l["text"], l["engine_text"]))
                if ok:
                    run.append(l)
                    if len(run) == per_band:
                        runs.append((d, page, run))
                        run = []
                else:
                    run = []
        rnd.shuffle(runs)
        jobs.extend(runs[:2])
    rnd.shuffle(jobs)
    jobs = jobs[:bands]

    def ask(job):
        d, page, run = job
        texts = [l["text"] for l in run]
        pool = [w for l in run for w in l["text"].split()] + [w for l in run for w in (l.get("engine_text") or "").split()]
        typed, planted = _plant(texts, random.Random(rnd.random()), pool, tuple(kinds.split(",")))
        jpeg = _band(d / "pages" / page["image"]["file"], [l["boundary"] for l in run])
        prompt = PROMPT_CHECK.format(n=len(run), lines="\n".join(f"{k + 1}: {t}" for k, t in enumerate(typed)))
        reply, tok, err = _claude(prompt, jpeg, SCHEMA_CHECK)
        return d.name, typed, planted, reply, tok, err

    with ThreadPoolExecutor(6) as ex:
        answers = list(ex.map(ask, jobs))
    res = {"bands": 0, "lines": 0, "planted": 0, "found": 0, "clean_lines": 0, "clean_flagged": 0, "errors": 0,
           "by_kind": {}, "per_manuscript": {}}
    tin = tout = 0
    kept = []
    for slug, typed, planted, reply, tok, err in answers:
        tin += tok.get("input_tokens", 0)
        tout += tok.get("output_tokens", 0)
        if reply is None:
            res["errors"] += 1
            continue
        flagged = {p["line"] - 1 for p in reply.get("problems", []) if isinstance(p.get("line"), int)}
        res["bands"] += 1
        res["lines"] += len(typed)
        pm = res["per_manuscript"].setdefault(slug, {"planted": 0, "found": 0, "clean": 0, "flagged_clean": 0})
        for k in range(len(typed)):
            if k in planted:
                kd = res["by_kind"].setdefault(planted[k], {"planted": 0, "found": 0})
                kd["planted"] += 1
                res["planted"] += 1
                pm["planted"] += 1
                if k in flagged:
                    kd["found"] += 1
                    res["found"] += 1
                    pm["found"] += 1
            else:
                res["clean_lines"] += 1
                pm["clean"] += 1
                if k in flagged:
                    res["clean_flagged"] += 1
                    pm["flagged_clean"] += 1
        kept.append({"slug": slug, "typed": typed, "planted": planted, "reply": reply})
    res["tokens"] = {"in": tin, "out": tout}
    res["claude_usd"] = round(tin / 1e6 * CLAUDE["usd_per_mtok_in"] + tout / 1e6 * CLAUDE["usd_per_mtok_out"], 2)
    res["usd_per_line"] = round(res["claude_usd"] / max(res["lines"], 1), 4)
    run_dir = OUT_ROOT / ("proofcheck-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S"))
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "replies.json").write_text(json.dumps(kept, ensure_ascii=False, indent=1), encoding="utf-8")
    (run_dir / "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    volume.commit()
    return res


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
    elif step == "gemini":
        r = gemini.remote(int(budget), 25)
    elif step == "claude":
        r = gemini.remote(int(budget), 25, 7, "claude")
    elif step == "localfix-context":
        r = {"claude_lines": localfix.remote(7, 20, True), "all_lines": localfix.remote(7, 0, True)}
    elif step == "localfix-prod":
        r = {"all_lines": localfix.remote(7, 0, True)}
    elif step == "localfix":
        r = {"claude_lines": localfix.remote(7, 20), "all_lines": localfix.remote(7, 0)}
    elif step == "proofcheck":
        r = proofcheck.remote(int(budget))
    elif step == "proofcheck-letters":
        r = proofcheck.remote(int(budget), 6, 23, "letter")
    elif step == "remark":
        r = remark.remote()
    elif step == "doubtstats":
        r = doubtstats.remote()
    elif step == "seg":
        r = seg.remote([h for h in holdout.split(",") if h], [x for x in models.split(",") if x])
    else:
        raise SystemExit(f"unknown step {step}")
    print("AIOPTIONS " + json.dumps(r, ensure_ascii=False))
