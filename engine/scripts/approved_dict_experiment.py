"""Should the words of approved lines go into the dictionary by themselves? (Moti's ask, 15.12.2026;
Uriel opened the task 16.12.2026.) Measured before building it, on the marks already stored.

Read-only: no page, doubt file or dictionary is written, and no model runs (no BEREL), so it
costs a few cents of CPU at most. For every approved engine line whose stored marks still belong
to what the engine read, each engine word that is marked (high or check) is compared with the
approved word aligned with it:
- the same word: a false alarm (the word was right, and still marked);
- another word: a real catch (the engine read it wrong).
Words already in the person's dictionary are left out, as the editor does not mark them.

Then, for each rule, the "approved words" are collected from every approved line of every page
except the page being scored (as if the other pages were approved first), and we count how many
false alarms the rule takes away and how many real catches it loses:
- hard_*: the word goes into the dictionary (the editor never marks it again, anywhere);
  hard_all takes every approved word, hard_rare_T only words the lexicon counts T times or less.
- soft_*: the approved occurrences are added to the lexicon count behind the score
  (doubt.lexicon_shift, exact), times a weight, and the mark's level is computed again.
scope "all": approved words of all manuscripts; scope "same": of the same manuscript only.

The log prints numbers only, never text.

    cd engine && modal run scripts/approved_dict_experiment.py
"""

import json
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone

import modal

import modal_app as M

app = modal.App("maatik-approved-dict-experiment")
img = M.image.add_local_python_source("modal_app")
SKIP_REGIONS = ("decoration", "signature")
HARD_RARE = (0, 2, 9, 49)
SOFT_WEIGHTS = (1, 10, 100)


@app.function(image=img, retries=0, volumes={M.DATA.as_posix(): M.volume}, cpu=2.0, memory=8192, timeout=1800)
def measure() -> dict:
    from maatik_engine import doubt
    from maatik_engine.metrics import normalize

    t0 = time.monotonic()
    M.volume.reload()
    user = set(M._user_words())
    base = doubt.load_lexicon(M.LEXICON)
    extras = M._extra_lexicons()
    lex = doubt.Lexicon(base, extras)

    def f_(w: str) -> str:
        return doubt.form(normalize(w or ""))

    # Approved forms per (slug, page), counted.
    approved: dict[tuple[str, int], Counter] = {}
    pages: dict[tuple[str, int], tuple[dict, dict]] = {}
    for d in sorted((M.DATA / "manuscripts").iterdir()):
        if not d.is_dir():
            continue
        for p in sorted((d / "pages").glob("[0-9][0-9][0-9][0-9].json")):
            page = M._read_json(p) or {}
            c = Counter(f_(w) for l in page.get("lines", []) if l.get("status") == "approved"
                        and l.get("region") not in SKIP_REGIONS
                        for w in normalize(l.get("text") or "").split(" ") if f_(w))
            if c:
                approved[(d.name, int(p.stem))] = c
                dj = M._read_json(p.with_suffix(".doubt.json"))
                if dj:
                    pages[(d.name, int(p.stem))] = (page, dj)
    all_c: Counter = Counter()
    by_ms: dict[str, Counter] = defaultdict(Counter)
    for (slug, _), c in approved.items():
        all_c.update(c)
        by_ms[slug].update(c)

    rules = (["hard_all"] + [f"hard_rare_{t}" for t in HARD_RARE] + [f"soft_x{k}" for k in SOFT_WEIGHTS])
    res = {scope: {r: {"fa_removed": 0, "catch_lost": 0, "high_fa_removed": 0, "high_catch_lost": 0}
                   for r in rules} for scope in ("all", "same")}
    base_n = {"fa": 0, "catch": 0, "high_fa": 0, "high_catch": 0, "lines": 0, "pages": 0, "no_n": 0}
    rare_cache: dict[str, int] = {}

    def lexn(f: str) -> int:
        if f not in rare_cache:
            rare_cache[f] = lex.get(f, 0)
        return rare_cache[f]

    for (slug, pn), (page, dj) in pages.items():
        mine = approved[(slug, pn)]
        others = {"all": all_c - mine, "same": by_ms[slug] - mine}
        base_n["pages"] += 1
        for l in page["lines"]:
            if (l.get("status") != "approved" or l.get("source") != "engine" or l.get("region") in SKIP_REGIONS):
                continue
            stored = dj.get("lines", {}).get(l["id"])
            if not stored or stored.get("engine_text", "") != l.get("engine_text", ""):
                continue
            hyp = [f_(w["text"]) for w in doubt._engine_words(l)]
            marks = stored["marks"]
            if len(marks) != len(hyp):
                continue
            ref = [f_(w) for w in normalize(l.get("text") or "").split(" ") if f_(w)]
            al = doubt.word_align(hyp, ref)
            base_n["lines"] += 1
            for h, a, m in zip(hyp, al, marks):
                lvl = m.get("level")
                if not lvl or h in user:
                    continue
                right = a == h
                hi = lvl == "high"
                base_n["fa" if right else "catch"] += 1
                if hi:
                    base_n["high_fa" if right else "high_catch"] += 1
                if "n" not in m:
                    base_n["no_n"] += 1
                for scope, oc in others.items():
                    k = oc.get(h, 0)
                    if not k:
                        continue
                    for r in rules:
                        if r == "hard_all":
                            gone = True
                        elif r.startswith("hard_rare_"):
                            gone = lexn(h) <= int(r.rsplit("_", 1)[1])
                        else:
                            if "n" not in m:
                                continue
                            w = int(r.split("_x")[1])
                            gone = doubt.level(doubt.lexicon_shift(m["s"], m["n"], m["n"] + w * k)) is None
                        if gone:
                            x = res[scope][r]
                            x["fa_removed" if right else "catch_lost"] += 1
                            if hi:
                                x["high_fa_removed" if right else "high_catch_lost"] += 1
    secs = time.monotonic() - t0
    out = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "base": base_n, "rules": res,
           "approved_forms": len(all_c), "approved_words": sum(all_c.values()),
           "manuscripts_with_approved": len(by_ms), "user_words": len(user),
           "seconds": round(secs, 1), "usd_estimate": M._estimate_usd(secs, 2.0, 8192)}
    path = M.DATA / "experiments" / "approved-dict" / f"{out['at'][:19].replace(':', '')}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=1), encoding="utf-8")
    M.volume.commit()
    return out


@app.local_entrypoint()
def main():
    print(json.dumps(measure.remote(), indent=1))
