"""Measurement (read-only): would suggestions from the lexicon find the right word?

On the approved lines of manuscripts with doubt marks: every word the marks flagged ("high" or
"check"), set against what the person approved (word alignment). For the words the engine read
wrong: is the approved word among the suggestions (suggest.py), first or in the first three?
For the words it read right: does its own reading stay first? Ranking variants are compared:
the language model alone, frequency alone, and combinations; with the Sefaria lexicon alone and
with the manuscript's own approved words from its other pages added. Prints numbers only, never
text. Logs the run in /data/checks/runs.jsonl. Usage: modal run engine/scripts/suggest_experiment.py"""

import json
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import modal

DATA = Path("/data")
MODELS = Path("/models")
CPU, MEMORY_MIB = 8.0, 16384
USD_PER_CORE_SEC, USD_PER_GIB_SEC = 0.0000131, 0.00000222
MAX_CASES = 700
BEREL = {"repo": "dicta-il/BEREL_3.0", "revision": "25dc07f2e622ba14eeea6c026eaa54f3586ceabf",
         "files": ["config.json", "model.safetensors", "tokenizer.json", "tokenizer_config.json", "vocab.txt"]}

app = modal.App("maatik-suggest-experiment")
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
VARIANTS = {"lm": (0.0, 0.0), "freq": None, "lm+freq": (0.15, 0.0), "lm+freq+dist": (0.15, 1.0),
            "lm+dist": (0.0, 1.0), "lm+0.3freq+dist": (0.3, 1.0), "lm+freq+0.5dist": (0.15, 0.5)}


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=CPU, memory=MEMORY_MIB, timeout=3600)
def run() -> dict:
    from maatik_engine import doubt
    from maatik_engine import suggest as sg
    from maatik_engine.metrics import normalize

    t0 = time.time()
    volume.reload()
    lm = doubt.LanguageModel(MODELS / "berel", threads=int(CPU))
    index = sg.LexiconIndex(doubt.load_lexicon(DATA / "lexicon" / "sefaria-forms.tsv.gz"))
    t_load = time.time() - t0
    cases = []
    for ms in sorted((DATA / "manuscripts").iterdir()):
        pages_dir = ms / "pages"
        if not pages_dir.is_dir():
            continue
        # The manuscript's own approved words, per page (to leave the page itself out).
        own_by_page = {}
        for f in sorted(pages_dir.glob("[0-9][0-9][0-9][0-9].json")):
            p = json.loads(f.read_text(encoding="utf-8"))
            own_by_page[int(f.stem)] = Counter(doubt.form(w) for l in p["lines"] if l["status"] == "approved"
                                               for w in normalize(l["text"]).split(" ") if w)
        own_all = sum(own_by_page.values(), Counter())
        for f in sorted(pages_dir.glob("[0-9][0-9][0-9][0-9].doubt.json")):
            n = int(f.name[:4])
            page = json.loads((pages_dir / f"{n:04d}.json").read_text(encoding="utf-8"))
            marks = json.loads(f.read_text(encoding="utf-8"))["lines"]
            lines = sorted(page["lines"], key=lambda l: l["order"])
            own = own_all - own_by_page.get(n, Counter())
            for k, l in enumerate(lines):
                m = marks.get(l["id"])
                if l["status"] != "approved" or l["source"] != "engine" or not m or m["engine_text"] != l.get("engine_text"):
                    continue
                hw = [normalize(w["text"]) for w in l.get("words", []) if normalize(w.get("text", ""))]
                if len(hw) != len(m["marks"]):
                    continue
                truth = doubt.word_align(hw, normalize(l["text"]).split(" "))
                prev = normalize(lines[k - 1].get("engine_text") or "") if k > 0 else ""
                nxt = normalize(lines[k + 1].get("engine_text") or "") if k + 1 < len(lines) else ""
                for i, (h, mk, t) in enumerate(zip(hw, m["marks"], truth)):
                    if not mk.get("level") or t is None:
                        continue
                    cases.append({"ms": ms.name, "words": hw, "i": i, "h": doubt.form(h), "t": doubt.form(t),
                                  "level": mk["level"], "prev": prev, "nxt": nxt, "own": own})
    # Wrong readings first (what suggestions are for), then right ones, up to MAX_CASES.
    wrong = [c for c in cases if c["h"] != c["t"]]
    right = [c for c in cases if c["h"] == c["t"]]
    chosen = wrong[: MAX_CASES * 2 // 3] + right[: MAX_CASES - min(len(wrong), MAX_CASES * 2 // 3)]
    stats = defaultdict(lambda: defaultdict(int))
    t1 = time.time()
    for c in chosen:
        for lex in ("sefaria", "sefaria+own"):
            rows = sg.candidates(c["h"], index, c["own"] if lex == "sefaria+own" else None)
            forms = [w for w, _, _ in rows]
            key = (lex, "wrong" if c["h"] != c["t"] else "right")
            st = stats[key]
            st["cases"] += 1
            st["truth_among"] += c["t"] in forms
            st["candidates"] += len(forms)
            lms = doubt.candidate_scores(lm, c["words"], c["i"], forms, c["prev"], c["nxt"]) if forms else []
            for name, wts in VARIANTS.items():
                if wts is None:
                    order = [w for w, _, _ in sorted(rows, key=lambda r: -r[1])]
                else:
                    order = [w for w, _ in sg.rank(rows, lms, freq=wts[0], dist=wts[1])]
                st[f"{name}:top1"] += bool(order) and order[0] == c["t"]
                st[f"{name}:top3"] += c["t"] in order[:3]
    secs = time.time() - t0
    usd = round(secs * (CPU * USD_PER_CORE_SEC + MEMORY_MIB / 1024 * USD_PER_GIB_SEC), 4)
    runs = DATA / "checks" / "runs.jsonl"
    runs.parent.mkdir(parents=True, exist_ok=True)
    with runs.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"kind": "suggest_experiment", "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                             "seconds": round(secs, 1), "usd_estimate": usd}) + "\n")
    volume.commit()
    per_ms = Counter(c["ms"] for c in chosen)
    return {"all_cases": len(cases), "wrong": len(wrong), "right": len(right), "chosen": len(chosen),
            "by_manuscript": dict(per_ms), "levels_wrong": dict(Counter(c["level"] for c in wrong)),
            "stats": {f"{a}|{b}": dict(v) for (a, b), v in stats.items()},
            "seconds": round(secs, 1), "load_seconds": round(t_load, 1), "per_case_seconds": round((time.time() - t1) / max(len(chosen), 1), 3),
            "usd_estimate": usd}


@app.local_entrypoint()
def main():
    print("SUGGEST " + json.dumps(run.remote(), ensure_ascii=False))
