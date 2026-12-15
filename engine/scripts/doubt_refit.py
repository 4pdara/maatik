"""Re-fit the weights of the doubt score (maatik_engine/doubt_weights.py) on the owner's approved
lines, and apply new weights to the marks already made. Owner approved, 13.12.2026.

Steps (modal run engine/scripts/doubt_refit.py --step ...):
  features  BEREL once over every word the engine read that has a stored mark, in every
            manuscript. Writes numbers only (no text) to /data/checks/doubt-features/<slug>.json.gz:
            per word the score's non-lexicon features (confidence, BEREL, pieces, length), whether
            a second model disagreed (recovered exactly from the stored score), and for approved
            lines whether the engine's word is the approved one. The disagreement is recovered as
            stored score minus the score without it; a word whose difference is neither 0 nor the
            disagreement bonus was made by an older rule and is left out ("consistent": False).
  fit       read-only. Logistic regression on the same features, leave-one-manuscript-out: is it
            better than today's weights at the same catch of real errors? Prints the weights to
            put into doubt_weights.py, with thresholds that keep today's catch.
  apply     the marks of every manuscript get their score again with the weights now in
            doubt_weights.py (deploy them first), from the stored features and the stored
            lexicon count. Words without consistent features keep their score.
The approved words of a manuscript count in its lexicon; for fitting and measuring, the words of
the line's own page are taken out (leave-one-page-out), so the answer does not leak in.
Logs each run with its cost in /data/checks/runs.jsonl."""

import gzip
import json
import math
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import modal

DATA = Path("/data")
MODELS = Path("/models")
CPU, MEMORY_MIB = 8.0, 16384
USD_PER_CORE_SEC, USD_PER_GIB_SEC = 0.0000131, 0.00000222
MAX_USD = 1.5  # all containers of one run together; CLAUDE.md asks before a run over $2
BEREL = {"repo": "dicta-il/BEREL_3.0", "revision": "25dc07f2e622ba14eeea6c026eaa54f3586ceabf",
         "files": ["config.json", "model.safetensors", "tokenizer.json", "tokenizer_config.json", "vocab.txt"]}
FEAT = DATA / "checks" / "doubt-features"

app = modal.App("maatik-doubt-refit")
image = (
    modal.Image.debian_slim(python_version="3.12")
    .uv_pip_install("torch==2.14.0", index_url="https://download.pytorch.org/whl/cpu")
    .uv_pip_install("transformers==4.57.1", "huggingface_hub==0.36.2", "rapidfuzz==3.14.6", "numpy==2.3.5")
    .run_commands(
        "python -c \"from huggingface_hub import hf_hub_download; "
        + "; ".join(f"hf_hub_download(repo_id='{BEREL['repo']}', filename='{f}', revision='{BEREL['revision']}', "
                    f"local_dir='{(MODELS / 'berel').as_posix()}')" for f in BEREL["files"]) + "\"")
    .add_local_python_source("maatik_engine")
)
volume = modal.Volume.from_name("maatik-data")


def _usd(seconds: float, cpu: float = CPU, mem: int = MEMORY_MIB) -> float:
    return round(seconds * (cpu * USD_PER_CORE_SEC + mem / 1024 * USD_PER_GIB_SEC), 4)


def _log(kind: str, seconds: float, usd: float, **extra) -> None:
    (DATA / "checks").mkdir(exist_ok=True)
    with (DATA / "checks" / "runs.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"kind": kind, "at": datetime.now(timezone.utc).isoformat(), "seconds": round(seconds, 1),
                            "estimated_usd": usd, **extra}) + "\n")


def _approved_counts(pages: dict) -> dict:
    from maatik_engine import doubt
    from maatik_engine.metrics import normalize

    return {n: Counter(doubt.form(w) for l in p["lines"] if l["status"] == "approved"
                       for w in normalize(l.get("text") or "").split(" ") if w) for n, p in pages.items()}


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=CPU, memory=MEMORY_MIB, timeout=3600)
def features(slug: str) -> dict:
    from maatik_engine import doubt
    from maatik_engine.doubt_weights import WEIGHTS as W
    from maatik_engine.metrics import normalize

    t0 = time.time()
    volume.reload()
    lm = doubt.LanguageModel(MODELS / "berel", threads=int(CPU))
    pd = DATA / "manuscripts" / slug / "pages"
    pages = {int(f.stem): json.loads(f.read_text(encoding="utf-8")) for f in sorted(pd.glob("[0-9][0-9][0-9][0-9].json"))}
    own_page = _approved_counts(pages)
    out = {"slug": slug, "weights_check": W["check"], "lines": {}}
    st = Counter()
    for f in sorted(pd.glob("[0-9][0-9][0-9][0-9].doubt.json")):
        n = int(f.name[:4])
        page = pages.get(n)
        if not page:
            continue
        marks = json.loads(f.read_text(encoding="utf-8"))["lines"]
        lines = sorted(page["lines"], key=lambda l: l["order"])
        for k, l in enumerate(lines):
            v = marks.get(l["id"])
            if not v or v["engine_text"] != l.get("engine_text", "") or l["source"] != "engine":
                continue
            words = doubt._engine_words(l)
            hw = [normalize(w["text"]) for w in words]
            if not hw or len(hw) != len(v["marks"]):
                st["lines_skipped"] += 1
                continue
            prev = normalize(lines[k - 1].get("engine_text") or "") if k > 0 else ""
            nxt = normalize(lines[k + 1].get("engine_text") or "") if k + 1 < len(lines) else ""
            lms = lm.line(hw, prev, nxt)
            truth = doubt.word_align(hw, normalize(l["text"]).split(" ")) if l["status"] == "approved" else None
            rows = []
            for i, (w, h, (m, mn, pieces), mk) in enumerate(zip(words, hw, lms, v["marks"])):
                fo = doubt.form(h)
                conf = w["confidence"] if w.get("confidence") is not None else 1.0
                cnt = mk.get("n", 0)
                s0 = doubt.score(conf, m, mn, cnt, pieces, len(fo), False)
                r = mk["s"] - s0
                dis = abs(r - W["disagree"]) < 0.03
                ok = abs(r) < 0.03 or dis
                st["words"] += 1
                st["consistent"] += ok
                rows.append({"x": [round(1 - conf, 5), round(-m, 5), round(-mn, 5), pieces, len(fo)],
                             "d": int(dis), "c": int(ok), "op": own_page.get(n, Counter()).get(fo, 0),
                             **({"y": int(truth[i] == h)} if truth is not None else {})})
            out["lines"][f"{n:04d}/{l['id']}"] = {"engine_text_len": len(l.get("engine_text", "")), "w": rows}
    FEAT.mkdir(parents=True, exist_ok=True)
    with gzip.open(FEAT / f"{slug}.json.gz", "wt", encoding="utf-8") as fh:
        json.dump(out, fh)
    volume.commit()
    sec = time.time() - t0
    return {"slug": slug, **st, "seconds": round(sec, 1), "usd": _usd(sec)}


def _rows():
    """Approved, consistent words of every manuscript: (slug, x7, disagree, correct)."""
    from maatik_engine.doubt_weights import WEIGHTS as W  # noqa: F401

    rows = []
    for fp in sorted(FEAT.glob("*.json.gz")):
        d = json.load(gzip.open(fp, "rt", encoding="utf-8"))
        slug = d["slug"]
        pd = DATA / "manuscripts" / slug / "pages"
        for key, v in d["lines"].items():
            n, lid = key.split("/", 1)
            dj = json.loads((pd / f"{n}.doubt.json").read_text(encoding="utf-8"))["lines"].get(lid)
            if not dj or len(dj["marks"]) != len(v["w"]):
                continue
            for w, mk in zip(v["w"], dj["marks"]):
                if "y" not in w or not w["c"]:
                    continue
                cnt = max(0, mk.get("n", 0) - w["op"])  # leave-one-page-out
                x = [w["x"][0], w["x"][1], w["x"][2], -math.log1p(cnt), float(cnt == 0), w["x"][3], w["x"][4]]
                rows.append((slug, x, w["d"], w["y"]))
    return rows


def _fit(X, d, y, l2=1e-2, iters=50):
    """Logistic regression, standardized features, Newton's method. Returns WEIGHTS-like dict."""
    import numpy as np

    X = np.asarray(X, float)
    mean, std = X.mean(0), X.std(0) + 1e-9
    Z = np.column_stack([(X - mean) / std, np.asarray(d, float), np.ones(len(X))])
    t = 1.0 - np.asarray(y, float)  # 1 = the engine's word is wrong
    b = np.zeros(Z.shape[1])
    for _ in range(iters):
        p = 1 / (1 + np.exp(-Z @ b))
        g = Z.T @ (p - t) + l2 * np.r_[b[:-1], 0]
        H = (Z * (p * (1 - p))[:, None]).T @ Z + l2 * np.diag(np.r_[np.ones(len(b) - 1), 0])
        step = np.linalg.solve(H, g)
        b -= step
        if np.abs(step).max() < 1e-7:
            break
    return {"mean": mean.tolist(), "std": std.tolist(), "coef": b[:X.shape[1]].tolist(),
            "disagree": float(b[X.shape[1]]), "intercept": float(b[-1])}


def _score(Wt, x, d):
    return (sum(c * (v - m) / s for c, v, m, s in zip(Wt["coef"], x, Wt["mean"], Wt["std"])) + Wt["intercept"]
            + (Wt["disagree"] if d else 0.0))


def _matched(sc, want_marked, want_high):
    wrong = sorted((s for s, ok in sc if not ok), reverse=True)
    tc = wrong[want_marked - 1] if 0 < want_marked <= len(wrong) else float("inf")
    th = wrong[want_high - 1] if 0 < want_high <= len(wrong) else float("inf")
    return {"check": round(tc, 4), "high": round(th, 4),
            "wrong_marked": sum(s >= tc for s in wrong), "wrong_high": sum(s >= th for s in wrong),
            "correct_marked": sum(1 for s, ok in sc if ok and s >= tc),
            "correct_high": sum(1 for s, ok in sc if ok and s >= th)}


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=2.0, memory=8192, timeout=3600)
def fit() -> dict:
    from maatik_engine.doubt_weights import WEIGHTS as W

    t0 = time.time()
    volume.reload()
    rows = _rows()
    today = [(_score(W, x, d), bool(y)) for _, x, d, y in rows]
    now = {"wrong": sum(not ok for _, ok in today), "correct": sum(ok for _, ok in today),
           "wrong_marked": sum(s >= W["check"] for s, ok in today if not ok),
           "wrong_high": sum(s >= W["high"] for s, ok in today if not ok),
           "correct_marked": sum(s >= W["check"] for s, ok in today if ok),
           "correct_high": sum(s >= W["high"] for s, ok in today if ok)}
    out = {"words": len(rows), "manuscripts": len({r[0] for r in rows}), "today": now, "variants": {}}
    slugs = sorted({r[0] for r in rows})
    for l2 in (1e-2, 1.0, 30.0):
        held = []
        for s in slugs:
            tr = [r for r in rows if r[0] != s]
            if len({r[3] for r in tr}) < 2:
                continue
            Wt = _fit([r[1] for r in tr], [r[2] for r in tr], [r[3] for r in tr], l2)
            held += [(_score(Wt, x, d), bool(y)) for sl, x, d, y in rows if sl == s]
        out["variants"][f"refit l2={l2}, other manuscripts"] = _matched(held, now["wrong_marked"], now["wrong_high"])
    out["variants"]["today, same thresholds rule"] = _matched(today, now["wrong_marked"], now["wrong_high"])
    allW = _fit([r[1] for r in rows], [r[2] for r in rows], [r[3] for r in rows], 1.0)
    allsc = [(_score(allW, x, d), bool(y)) for _, x, d, y in rows]
    m = _matched(allsc, now["wrong_marked"], now["wrong_high"])
    out["proposed"] = {**{k: [round(v, 6) for v in allW[k]] for k in ("mean", "std", "coef")},
                       "intercept": round(allW["intercept"], 6), "disagree": round(allW["disagree"], 4),
                       "high": m["high"], "check": m["check"], "in_sample": m}
    sec = time.time() - t0
    out["seconds"], out["estimated_usd"] = round(sec, 1), _usd(sec, 2.0, 8192)
    _log("doubt_refit_fit", sec, out["estimated_usd"])
    volume.commit()
    return out


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=2.0, memory=8192, timeout=3600)
def apply() -> dict:
    from maatik_engine import doubt
    from maatik_engine.doubt_weights import WEIGHTS as W

    t0 = time.time()
    volume.reload()
    st = Counter()
    for fp in sorted(FEAT.glob("*.json.gz")):
        d = json.load(gzip.open(fp, "rt", encoding="utf-8"))
        pd = DATA / "manuscripts" / d["slug"] / "pages"
        by_page = {}
        for key, v in d["lines"].items():
            n, lid = key.split("/", 1)
            by_page.setdefault(n, {})[lid] = v["w"]
        for n, lines in by_page.items():
            f = pd / f"{n}.doubt.json"
            if not f.exists():
                continue
            dj = json.loads(f.read_text(encoding="utf-8"))
            changed = False
            for lid, ws in lines.items():
                v = dj["lines"].get(lid)
                if not v:
                    continue
                st["marked_before"] += sum(m["level"] is not None for m in v["marks"])
                st["high_before"] += sum(m["level"] == "high" for m in v["marks"])
                if len(v["marks"]) == len(ws):
                    for w, mk in zip(ws, v["marks"]):
                        if not w["c"]:
                            st["kept"] += 1
                            continue
                        cnt = mk.get("n", 0)
                        x = [w["x"][0], w["x"][1], w["x"][2], -math.log1p(cnt), float(cnt == 0), w["x"][3], w["x"][4]]
                        s = round(_score(W, x, w["d"]), 3)
                        if s != mk["s"]:
                            mk["s"] = s
                            changed = True
                for mk in v["marks"]:
                    lv = doubt.level(mk["s"])
                    if mk.get("joined") and lv is None:
                        lv = "check"  # marked only for a missing space (joined.py)
                    if lv != mk["level"]:
                        mk["level"] = lv
                        changed = True
                st["marked_after"] += sum(m["level"] is not None for m in v["marks"])
                st["high_after"] += sum(m["level"] == "high" for m in v["marks"])
            if changed:
                dj["reweighed_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                f.write_text(json.dumps(dj, ensure_ascii=False), encoding="utf-8")
                st["files_changed"] += 1
    sec = time.time() - t0
    out = {**st, "seconds": round(sec, 1), "estimated_usd": _usd(sec, 2.0, 8192)}
    _log("doubt_refit_apply", sec, out["estimated_usd"], summary=dict(st))
    volume.commit()
    return out


@app.local_entrypoint()
def main(step: str = "fit", slugs: str = ""):
    if step == "features":
        if slugs:
            slugs = [s.strip() for s in slugs.split(",") if s.strip()]
        else:
            slugs = sorted(e.path.rstrip("/").split("/")[-1] for e in volume.iterdir("manuscripts")
                           if e.type == modal.volume.FileEntryType.DIRECTORY)
        print(f"{len(slugs)} manuscripts")
        t0, total = time.time(), 0.0
        res = []
        for r in features.map(slugs, return_exceptions=True):
            if isinstance(r, Exception):
                print("failed:", str(r)[:300])
                continue
            res.append(r)
            total += r["usd"]
            print(json.dumps(r))
        if total > MAX_USD:
            # The containers run side by side, so the cap cannot stop a run: it is reported.
            print(f"WARNING: estimated {total:.2f}$ is over the cap of {MAX_USD}$ (CLAUDE.md rule 2)")
        print(json.dumps({"manuscripts": len(res), "words": sum(r.get("words", 0) for r in res),
                          "consistent": sum(r.get("consistent", 0) for r in res), "usd_total": round(total, 4),
                          "wall_seconds": round(time.time() - t0, 1)}))
    elif step == "fit":
        print(json.dumps(fit.remote(), ensure_ascii=False, indent=1))
    elif step == "apply":
        print(json.dumps(apply.remote(), ensure_ascii=False, indent=1))
    else:
        raise SystemExit("step: features, fit or apply")
