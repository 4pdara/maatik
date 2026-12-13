"""Measurement (read-only): words the engine read without a space between them.

On the approved lines of every manuscript, each word the engine read is set against what the
person approved (maatik_engine/joined.py, align_joins): read right, read wrong, or two approved
words read as one ("joined"). Then, for the words that can be cut into two forms of the lexicon,
the language model (BEREL) weighs the two words against the joined one in the line, and the
numbers show, per threshold, how many joined words would be caught and how many words the
engine read right would be marked for nothing. Also: how the doubt marks of today treated the
joined words, and how often one approved word was read as two.

The owner's decision of 09.12.2026: the manuscripts in the system are in the public domain, so
a few example words are printed beside the numbers. Logs the run in /data/checks/runs.jsonl.

    modal run engine/scripts/joined_experiment.py
"""

import json
import random
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import modal

DATA = Path("/data")
MODELS = Path("/models")
CPU, MEMORY_MIB = 8.0, 16384
USD_PER_CORE_SEC, USD_PER_GIB_SEC = 0.0000131, 0.00000222
MAX_RIGHT = 2500     # words the engine read right that can be cut: weighed by the model, a sample
MAX_JOINED = 1200
BEREL = {"repo": "dicta-il/BEREL_3.0", "revision": "25dc07f2e622ba14eeea6c026eaa54f3586ceabf",
         "files": ["config.json", "model.safetensors", "tokenizer.json", "tokenizer_config.json", "vocab.txt"]}
PROBES = ["ארבעמאות", "ארבע", "מאות", "ושבעלפך", "ושבע", 'לפ"ק', "לפק", "לפך"]

app = modal.App("maatik-joined-experiment")
image = (
    modal.Image.debian_slim(python_version="3.12")
    .uv_pip_install("torch==2.14.0", index_url="https://download.pytorch.org/whl/cpu")
    .uv_pip_install("transformers==4.57.1", "huggingface_hub==0.36.2", "rapidfuzz==3.14.6")
    .run_commands(
        "python -c \"from huggingface_hub import hf_hub_download; "
        + "; ".join(f"hf_hub_download(repo_id='{BEREL['repo']}', filename='{f}', revision='{BEREL['revision']}', "
                    f"local_dir='{(MODELS / 'berel').as_posix()}')" for f in BEREL["files"]) + "\"")
    .add_local_python_source("maatik_engine")
)
volume = modal.Volume.from_name("maatik-data")


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=CPU, memory=MEMORY_MIB, timeout=3600)
def run() -> dict:
    from maatik_engine import doubt
    from maatik_engine import joined as J
    from maatik_engine.metrics import normalize

    t0 = time.time()
    volume.reload()
    lexicon = doubt.load_lexicon(DATA / "lexicon" / "sefaria-forms.tsv.gz")
    index = J.SplitIndex(lexicon, min_count=5, near=True)
    lm = doubt.LanguageModel(MODELS / "berel", threads=int(CPU))
    t_load = time.time() - t0
    probes = {p: lexicon.get(p, 0) for p in PROBES}

    per_ms = defaultdict(Counter)
    joined_cases, right_cases, other_cases = [], [], []
    split_by_engine = 0
    for ms in sorted((DATA / "manuscripts").iterdir()):
        pages_dir = ms / "pages"
        if not pages_dir.is_dir():
            continue
        for f in sorted(pages_dir.glob("[0-9][0-9][0-9][0-9].json")):
            page = json.loads(f.read_text(encoding="utf-8"))
            dfile = f.with_suffix(".doubt.json")
            dmarks = json.loads(dfile.read_text(encoding="utf-8"))["lines"] if dfile.exists() else {}
            lines = sorted(page["lines"], key=lambda l: l["order"])
            for k, l in enumerate(lines):
                if l.get("status") != "approved" or l.get("source") != "engine" or not l.get("engine_text"):
                    continue
                hw = [normalize(w["text"]) for w in l.get("words", []) if normalize(w.get("text", ""))]
                ref = normalize(l.get("text") or "").split(" ")
                if not hw or not ref or ref == [""]:
                    continue
                al = J.align_joins(hw, ref)
                split_by_engine += sum(op == "joined" for op, _ in J.align_joins(ref, hw))
                dm = dmarks.get(l["id"])
                marks = dm["marks"] if dm and dm.get("engine_text") == l.get("engine_text") and len(dm["marks"]) == len(hw) else None
                prev = normalize(lines[k - 1].get("engine_text") or "") if k > 0 else ""
                nxt = normalize(lines[k + 1].get("engine_text") or "") if k + 1 < len(lines) else ""
                c = per_ms[ms.name]
                for i, (h, (op, t)) in enumerate(zip(hw, al)):
                    c["words"] += 1
                    c[op] += 1
                    case = {"ms": ms.name, "words": hw, "i": i, "h": doubt.form(h), "prev": prev, "nxt": nxt,
                            "level": (marks[i].get("level") if marks else "nomarks"),
                            "alt": (marks[i].get("alt", []) if marks else [])}
                    if op == "joined":
                        case["t"] = " ".join(doubt.form(x) for x in t)
                        joined_cases.append(case)
                    elif op == "same":
                        right_cases.append(case)
                    else:
                        other_cases.append(case)

    # Which can be cut at all (no model yet): exact two forms, or one letter off.
    def cuts(c, near, abbrev=True):
        return J.splits(c["h"], index, near=near, abbrev=abbrev, limit=3)

    stats = Counter()
    for c in joined_cases:
        c["exact"] = cuts(c, False)
        c["near"] = c["exact"] or cuts(c, True)
        c["words_cut"] = cuts(c, False, False)
        stats["joined"] += 1
        stats["joined_only_space"] += J.plain(c["h"]) == J.plain(c["t"].replace(" ", ""))
        stats["joined_exact_cut"] += bool(c["exact"])
        stats["joined_exact_cut_is_truth"] += any(J.plain(s) == J.plain(c["t"]) for s, _, _ in c["exact"])
        stats["joined_near_cut"] += bool(c["near"])
        stats["joined_near_cut_is_truth"] += any(J.plain(s) == J.plain(c["t"]) for s, _, _ in c["near"])
        stats[f"joined_level:{c['level']}"] += 1
        stats["joined_in_lexicon"] += lexicon.get(c["h"], 0) > 0
    right_cut = []
    for c in right_cases:
        c["exact"] = cuts(c, False)
        c["words_cut"] = cuts(c, False, False)
        stats["right"] += 1
        if c["exact"]:
            stats["right_exact_cut"] += 1
            right_cut.append(c)
        stats["right_words_cut"] += bool(c["words_cut"])
    rng = random.Random(7)
    sample_right = rng.sample(right_cut, min(MAX_RIGHT, len(right_cut)))
    sample_joined = joined_cases[:MAX_JOINED]

    # The model: the best cut against the joined word, in its line.
    t1 = time.time()

    def weigh(c, key):
        rows = c[key]
        if not rows:
            return None
        cands = [c["h"]] + [s for s, _, _ in rows]
        sc = doubt.candidate_scores(lm, c["words"], c["i"], cands, c["prev"], c["nxt"])
        best = max(range(1, len(cands)), key=lambda j: sc[j])
        return {"margin": round(sc[best] - sc[0], 3), "best": cands[best], "count": rows[best - 1][1],
                "dist": rows[best - 1][2], "joined_lm": round(sc[0], 3)}

    for c in sample_joined:
        c["w_exact"] = weigh(c, "exact")
        c["w_near"] = weigh(c, "near") if not c["exact"] else c["w_exact"]
        c["w_words"] = weigh(c, "words_cut")
    for c in sample_right:
        c["w_exact"] = weigh(c, "exact")
        c["w_words"] = weigh(c, "words_cut")
    t_lm = time.time() - t1

    # Per threshold: margin >= T, and the smaller count of the two parts >= C.
    table = []
    for C in (5, 20, 50, 200):
        for T in (0.0, 1.0, 2.0, 3.0, 4.0, 5.0):
            def hit(w):
                return w is not None and w["margin"] >= T and w["count"] >= C
            caught = sum(hit(c["w_exact"]) for c in sample_joined)
            caught_new = sum(hit(c["w_exact"]) and c["level"] in (None, "nomarks") for c in sample_joined)
            right_truth = sum(hit(c["w_exact"]) and J.plain(c["w_exact"]["best"]) == J.plain(c["t"]) for c in sample_joined)
            false = sum(hit(c["w_exact"]) for c in sample_right)
            # scaled to all the words read right that can be cut
            false_all = round(false * len(right_cut) / max(len(sample_right), 1))
            table.append({"C": C, "T": T, "caught": caught, "caught_unmarked_today": caught_new,
                          "best_cut_is_truth": right_truth, "false_in_sample": false, "false_est_all": false_all})
    margins_joined = sorted(c["w_exact"]["margin"] for c in sample_joined if c["w_exact"])
    margins_right = sorted(c["w_exact"]["margin"] for c in sample_right if c["w_exact"])

    def q(xs):
        return [xs[int(p * (len(xs) - 1))] for p in (0.1, 0.25, 0.5, 0.75, 0.9)] if xs else []

    near_flagged = Counter()
    for c in sample_joined:
        if c["level"] in ("high", "check") and c["w_near"]:
            near_flagged["flagged_with_cut"] += 1
            near_flagged["flagged_cut_is_truth"] += J.plain(c["w_near"]["best"]) == J.plain(c["t"])
    ex_joined = [{"h": c["h"], "t": c["t"], "level": c["level"], "w": c["w_exact"] or c["w_near"],
                  "lex": lexicon.get(c["h"], 0)} for c in sample_joined[:60]]
    ex_false = sorted(({"h": c["h"], "w": c["w_exact"]} for c in sample_right if c["w_exact"] and c["w_exact"]["margin"] >= 2.0),
                      key=lambda x: -x["w"]["margin"])[:50]
    def row(c, truth):
        w = c.get("w_words")
        return [c["level"], lexicon.get(c["h"], 0), len(c["h"]),
                w and w["margin"], w and w["count"], w and (J.plain(w["best"]) == J.plain(c["t"]) if truth else None),
                c["w_exact"] and c["w_exact"]["margin"]]
    rows_joined = [row(c, True) for c in sample_joined]
    rows_right = [row(c, False) for c in sample_right]
    ex_words_false = sorted(({"h": c["h"], "w": c["w_words"], "lex": lexicon.get(c["h"], 0)} for c in sample_right
                             if c["w_words"] and c["w_words"]["margin"] >= 2.0), key=lambda x: -x["w"]["margin"])[:60]
    ex_words_joined = [{"h": c["h"], "t": c["t"], "level": c["level"], "w": c["w_words"], "lex": lexicon.get(c["h"], 0)}
                       for c in sample_joined if c["w_words"]][:80]
    secs = time.time() - t0
    usd = round(secs * (CPU * USD_PER_CORE_SEC + MEMORY_MIB / 1024 * USD_PER_GIB_SEC), 4)
    runs = DATA / "checks" / "runs.jsonl"
    runs.parent.mkdir(parents=True, exist_ok=True)
    with runs.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"kind": "joined_experiment", "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                             "seconds": round(secs, 1), "usd_estimate": usd}) + "\n")
    volume.commit()
    names = {}
    for ms in per_ms:
        mf = DATA / "manuscripts" / ms / "manuscript.json"
        names[ms] = json.loads(mf.read_text(encoding="utf-8")).get("name", ms) if mf.exists() else ms
    return {"probes": probes, "per_manuscript": {f"{names[k]} ({k})": dict(v) for k, v in per_ms.items()},
            "one_word_read_as_two": split_by_engine, "stats": dict(stats), "near_for_flagged": dict(near_flagged),
            "right_cut_total": len(right_cut), "sample_right": len(sample_right), "sample_joined": len(sample_joined),
            "margins_joined_q": q(margins_joined), "margins_right_q": q(margins_right), "table": table,
            "examples_joined": ex_joined, "examples_false": ex_false, "rows_joined": rows_joined, "rows_right": rows_right,
            "examples_words_false": ex_words_false, "examples_words_joined": ex_words_joined,
            "seconds": round(secs, 1), "load_seconds": round(t_load, 1), "lm_seconds": round(t_lm, 1), "usd_estimate": usd}


@app.local_entrypoint()
def main():
    print("JOINED " + json.dumps(run.remote(), ensure_ascii=False))
