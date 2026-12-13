"""Read-only: the joined-word marks of doubt.py (joined_check, as the engine runs it) on real data.

1. On the approved lines of every manuscript: of the words the engine read as two approved words
   joined, how many the new check marks (those nothing marked before) or offers the two words for
   (those marked anyway), and of the words the engine read right, how many it marks for nothing.
2. On one manuscript (--manuscript, or the one with a line the engine read with --word in it),
   the lines not yet approved:
   the words it would mark as joined, and the two words it would offer, per page and line number.

Nothing is written but a line in /data/checks/runs.jsonl. The owner's decision of 09.12.2026:
the manuscripts in the system are in the public domain, so words are printed for part 2.

    modal run engine/scripts/check_joined.py [--manuscript "<slug or exact name>"] [--word ושבעלפך]
"""

import json
import random
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import modal

DATA = Path("/data")
MODELS = Path("/models")
CPU, MEMORY_MIB = 8.0, 16384
USD_PER_CORE_SEC, USD_PER_GIB_SEC = 0.0000131, 0.00000222
MAX_MARKED_OTHER = 600
BEREL = {"repo": "dicta-il/BEREL_3.0", "revision": "25dc07f2e622ba14eeea6c026eaa54f3586ceabf",
         "files": ["config.json", "model.safetensors", "tokenizer.json", "tokenizer_config.json", "vocab.txt"]}

app = modal.App("maatik-check-joined")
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
def run(manuscript: str, word: str, only_file: bool = False) -> dict:
    from maatik_engine import doubt
    from maatik_engine import joined as J
    from maatik_engine.metrics import normalize

    t0 = time.time()
    volume.reload()
    lexicon = doubt.load_lexicon(DATA / "lexicon" / "sefaria-forms.tsv.gz")
    splitter = J.SplitIndex(lexicon, min_count=J.JOINED["part_min_count"])
    from maatik_engine import suggest
    index = suggest.LexiconIndex(lexicon)
    lm = doubt.LanguageModel(MODELS / "berel", threads=int(CPU))

    def own_of(ms_dir: Path) -> Counter:
        return Counter(doubt.form(w) for f in sorted((ms_dir / "pages").glob("[0-9][0-9][0-9][0-9].json"))
                       for l in json.loads(f.read_text(encoding="utf-8"))["lines"] if l.get("status") == "approved"
                       for w in normalize(l.get("text") or "").split(" ") if w)

    def engine_lines(ms_dir: Path):
        for f in sorted((ms_dir / "pages").glob("[0-9][0-9][0-9][0-9].json")):
            page = json.loads(f.read_text(encoding="utf-8"))
            dfile = f.with_suffix(".doubt.json")
            dmarks = json.loads(dfile.read_text(encoding="utf-8"))["lines"] if dfile.exists() else {}
            lines = sorted(page["lines"], key=lambda l: l["order"])
            for k, l in enumerate(lines):
                if l.get("source") != "engine" or l.get("region") == "decoration" or not l.get("engine_text"):
                    continue
                hw = [normalize(w["text"]) for w in l.get("words", []) if normalize(w.get("text", ""))]
                if not hw:
                    continue
                dm = dmarks.get(l["id"])
                marks = dm["marks"] if dm and dm.get("engine_text") == l.get("engine_text") and len(dm["marks"]) == len(hw) else None
                prev = normalize(lines[k - 1].get("engine_text") or "") if k > 0 else ""
                nxt = normalize(lines[k + 1].get("engine_text") or "") if k + 1 < len(lines) else ""
                yield int(f.stem), k + 1, l, hw, marks, prev, nxt

    # 1. The approved lines.
    st = Counter()
    rng = random.Random(7)
    marked_other = []
    for ms_dir in ([] if only_file else sorted((DATA / "manuscripts").iterdir())):
        if not (ms_dir / "pages").is_dir():
            continue
        own = dict(own_of(ms_dir))
        for _, _, l, hw, marks, prev, nxt in engine_lines(ms_dir):
            if l.get("status") != "approved":
                continue
            ref = normalize(l.get("text") or "").split(" ")
            al = J.align_joins(hw, ref)
            for i, (h, (op, t)) in enumerate(zip(hw, al)):
                f = doubt.form(h)
                if len(f) < 4:
                    continue
                marked = bool(marks and marks[i].get("level"))
                kind = "joined" if op == "joined" else ("right" if op == "same" else "wrong")
                st[f"{kind}:{'marked' if marked else 'unmarked'}"] += 1
                if marked and kind != "joined":
                    if len(marked_other) < MAX_MARKED_OTHER or rng.random() < 0.05:
                        marked_other.append((kind, hw, i, f, prev, nxt, own))
                    continue
                # Own approved words of the line itself left out (it is approved): as before approval.
                own_l = dict(own)
                for w in (doubt.form(x) for x in ref):
                    if own_l.get(w):
                        own_l[w] -= 1
                j = doubt.joined_check(lm, hw, i, f, prev, nxt, splitter, lexicon, own_l, marked)
                if not j:
                    continue
                truth = J.plain(" ".join(t)) == J.plain(j["split"]) if kind == "joined" else None
                if marked:
                    st["joined:marked:offered"] += 1
                    st["joined:marked:offered_first"] += j["mark"]
                    st["joined:marked:offered_right"] += bool(truth)
                else:
                    st[f"{kind}:unmarked:newly_marked"] += 1
                    if kind == "joined":
                        st["joined:unmarked:newly_marked_split_right"] += bool(truth)
    for kind, hw, i, f, prev, nxt, own in marked_other[:MAX_MARKED_OTHER]:
        j = doubt.joined_check(lm, hw, i, f, prev, nxt, splitter, lexicon, own, True)
        st[f"{kind}:marked:sampled"] += 1
        if j:
            st[f"{kind}:marked:split_offered"] += 1
            st[f"{kind}:marked:split_first"] += j["mark"]

    # 2. One manuscript's lines not yet approved.
    root = DATA / "manuscripts"
    target = None
    if manuscript:
        for d in sorted(root.iterdir()):
            mf = d / "manuscript.json"
            if d.name == manuscript or (mf.exists() and json.loads(mf.read_text(encoding="utf-8")).get("name") == manuscript):
                target = d
    elif word:
        for d in sorted(root.iterdir()):
            if not (d / "pages").is_dir():
                continue
            for f in sorted((d / "pages").glob("[0-9][0-9][0-9][0-9].json")):
                page = json.loads(f.read_text(encoding="utf-8"))
                if any(word in normalize((l.get("engine_text") or "") + " " + (l.get("text") or ""))
                       for l in page.get("lines", [])):
                    target = d
                    break
            if target:
                break
    found = []
    words = 0
    if target is not None:
        own = dict(own_of(target))
        for pg, n, l, hw, marks, prev, nxt in engine_lines(target):
            if l.get("status") == "approved":
                continue
            for i, h in enumerate(hw):
                f = doubt.form(h)
                words += 1
                if len(f) < 4:
                    continue
                marked = bool(marks and marks[i].get("level"))
                j = doubt.joined_check(lm, hw, i, f, prev, nxt, splitter, lexicon, own, marked)
                if j:
                    now = "joined"
                    if marked:
                        alt = doubt.alternatives_for(lm, hw, i, f, prev, nxt, index, own, 3)
                        now = "first" if doubt.place_split(lm, hw, i, f, prev, nxt, alt, j)[0] == j["split"] else "second"
                    found.append({"page": pg, "line": n, "word": f, "split": j["split"],
                                  "was": (marks[i].get("level") if marks else "nomarks"), "now": now})
    secs = time.time() - t0
    usd = round(secs * (CPU * USD_PER_CORE_SEC + MEMORY_MIB / 1024 * USD_PER_GIB_SEC), 4)
    runs = DATA / "checks" / "runs.jsonl"
    runs.parent.mkdir(parents=True, exist_ok=True)
    with runs.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"kind": "check_joined", "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                             "seconds": round(secs, 1), "usd_estimate": usd}) + "\n")
    volume.commit()
    name = json.loads((target / "manuscript.json").read_text(encoding="utf-8")).get("name") if target else None
    return {"approved": dict(st), "manuscript": name, "slug": target.name if target else None,
            "unapproved_words": words, "found": found, "seconds": round(secs, 1), "usd_estimate": usd}


@app.local_entrypoint()
def main(manuscript: str = "", word: str = "ושבעלפך", only_file: bool = False):
    print("CHECKJOINED " + json.dumps(run.remote(manuscript, word, only_file), ensure_ascii=False))
