"""Measurement (read-only): how many correct words do the doubt marks flag, and would a richer
lexicon unflag them without hiding real errors?

On the approved lines that still hold the engine reading their marks were made for: a word is
"correct" when the approved text has the same word there (word alignment), "wrong" otherwise.
A false alarm is a correct word with a mark. The marks are re-scored for each lexicon variant
exactly (doubt.lexicon_shift: the score is linear in the lexicon features), so no language model
is needed. The manuscript's own approved words are counted leave-one-page-out (never the page
itself). Prints numbers only, never text. Logs the run in /data/checks/runs.jsonl.
Usage: modal run engine/scripts/lexicon_experiment.py"""

import json
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import modal

DATA = Path("/data")
CPU, MEMORY_MIB = 2.0, 16384
USD_PER_CORE_SEC, USD_PER_GIB_SEC = 0.0000131, 0.00000222
EXTRAS = ["sefaria-more", "benyehuda", "wikisource"]

app = modal.App("maatik-lexicon-experiment")
image = modal.Image.debian_slim(python_version="3.12").add_local_python_source("maatik_engine")
volume = modal.Volume.from_name("maatik-data")


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=CPU, memory=MEMORY_MIB, timeout=3600)
def run() -> dict:
    from maatik_engine import doubt
    from maatik_engine.metrics import normalize

    t0 = time.time()
    volume.reload()
    lex = DATA / "lexicon"
    sef = doubt.load_lexicon(lex / "sefaria-forms.tsv.gz")
    extra = {n: doubt.load_lexicon(lex / f"extra-{n}.tsv.gz") for n in EXTRAS if (lex / f"extra-{n}.tsv.gz").exists()}
    rows = []  # (ms, s, correct, form, own count)
    for ms in sorted((DATA / "manuscripts").iterdir()):
        pd = ms / "pages"
        if not pd.is_dir():
            continue
        own_by_page = {}
        for f in sorted(pd.glob("[0-9][0-9][0-9][0-9].json")):
            p = json.loads(f.read_text(encoding="utf-8"))
            own_by_page[int(f.stem)] = Counter(doubt.form(w) for l in p["lines"] if l["status"] == "approved"
                                               for w in normalize(l.get("text") or "").split(" ") if w)
        own_all = sum(own_by_page.values(), Counter())
        for f in sorted(pd.glob("[0-9][0-9][0-9][0-9].doubt.json")):
            n = int(f.name[:4])
            page = json.loads((pd / f"{n:04d}.json").read_text(encoding="utf-8"))
            marks = json.loads(f.read_text(encoding="utf-8"))["lines"]
            own = own_all - own_by_page.get(n, Counter())
            for l in page["lines"]:
                m = marks.get(l["id"])
                if l["status"] != "approved" or l["source"] != "engine" or not m or m["engine_text"] != l.get("engine_text"):
                    continue
                hw = [normalize(w["text"]) for w in l.get("words", []) if normalize(w.get("text", ""))]
                if len(hw) != len(m["marks"]):
                    continue
                truth = doubt.word_align(hw, normalize(l["text"]).split(" "))
                for h, t, mk in zip(hw, truth, m["marks"]):
                    fo = doubt.form(h)
                    rows.append((ms.name[-4:], mk["s"], t == h, fo, own.get(fo, 0)))

    def scores(use_own: bool, extras: list[str], min_extra: int = 1, k: float = 0.0, quote_k: float = 0.0) -> list:
        import math

        out = []
        for _, s, ok, fo, own in rows:
            old = sef.get(fo, 0)
            new = old + (own if use_own else 0)
            for e in extras:
                c = extra[e].get(fo, 0)
                new += c if c >= min_extra else 0
            s2 = doubt.lexicon_shift(s, old, new) - k * math.log1p(new)
            if quote_k and ('"' in fo or "'" in fo):
                s2 -= quote_k * math.log1p(new)
            out.append((s2, ok))
        return out

    def matched(sc: list, want_marked: int, want_high: int) -> dict:
        """Thresholds that keep exactly as many real errors marked (and marked high) as today,
        and how many correct words are marked then."""
        wrong = sorted((s for s, ok in sc if not ok), reverse=True)
        t_check = wrong[want_marked - 1] if 0 < want_marked <= len(wrong) else float("inf")
        t_high = wrong[want_high - 1] if 0 < want_high <= len(wrong) else float("inf")
        return {"check_threshold": round(t_check, 4), "high_threshold": round(t_high, 4),
                "wrong_marked": sum(s >= t_check for s in wrong), "wrong_high": sum(s >= t_high for s in wrong),
                "correct_marked": sum(1 for s, ok in sc if ok and s >= t_check),
                "correct_high": sum(1 for s, ok in sc if ok and s >= t_high)}

    def variant(use_own: bool, extras: list[str], min_extra: int = 1, k: float = 0.0, quote_k: float = 0.0) -> dict:
        """k: a heavier weight on how common the word is (score minus k * log of its count);
        quote_k: the same, only for words with a quote sign (abbreviations)."""
        import math

        r = Counter()
        for _, s, ok, fo, own in rows:
            old = sef.get(fo, 0)
            new = old + (own if use_own else 0)
            for e in extras:
                c = extra[e].get(fo, 0)
                new += c if c >= min_extra else 0
            s2 = doubt.lexicon_shift(s, old, new) - k * math.log1p(new)
            if quote_k and ('"' in fo or "'" in fo):
                s2 -= quote_k * math.log1p(new)
            lv = doubt.level(s2)
            key = "correct" if ok else "wrong"
            r[key] += 1
            r[f"{key}_marked"] += lv is not None
            r[f"{key}_high"] += lv == "high"
        return dict(r)

    out = {"lines_words": len(rows), "extras_found": sorted(extra), "variants": {}}
    V = out["variants"]
    V["today"] = variant(False, [])
    V["+own"] = variant(True, [])
    for e in extra:
        V[f"+{e}"] = variant(False, [e])
    V["+all extras"] = variant(False, list(extra))
    V["+all extras +own"] = variant(True, list(extra))
    V["+all extras(>=2) +own"] = variant(True, list(extra), 2)
    V["+all extras(>=3) +own"] = variant(True, list(extra), 3)
    for k in (0.05, 0.1, 0.15, 0.2, 0.3, 0.5):
        V[f"+all extras +own, k={k}"] = variant(True, list(extra), 1, k)
    for qk in (0.1, 0.2, 0.3, 0.5):
        V[f"+all extras +own, quote_k={qk}"] = variant(True, list(extra), 1, 0.0, qk)
    # The fair comparison: the same number of real errors caught as today, fewer correct words marked?
    tw, th = V["today"]["wrong_marked"], V["today"]["wrong_high"]
    out["same_catch"] = {
        "today": matched(scores(False, []), tw, th),
        "+all extras +own": matched(scores(True, list(extra)), tw, th),
        "+all extras(>=3) +own": matched(scores(True, list(extra), 3), tw, th),
        "+all extras +own, quote_k=0.3": matched(scores(True, list(extra), 1, 0.0, 0.3), tw, th),
        **{f"+all extras +own, k={k}": matched(scores(True, list(extra), 1, k), tw, th) for k in (0.05, 0.1, 0.2)},
    }
    # Today's marks by kind of word: (quote sign?, Sefaria count bucket) -> correct/wrong, marked.
    import math
    tab = Counter()
    for _, s, ok, fo, _ in rows:
        c = sef.get(fo, 0)
        b = "0" if c == 0 else "1-9" if c < 10 else "10-999" if c < 1000 else "1000-99999" if c < 100000 else "100000+"
        q = "quote" if ('"' in fo or "'" in fo) else "plain"
        lv = doubt.level(s)
        tab[f"{q} {b} {'correct' if ok else 'wrong'} {'marked' if lv else 'clear'}"] += 1
    out["by_kind_today"] = dict(sorted(tab.items()))
    # Why today's false alarms are marked: not in the lexicon at all, or in it (the other signals).
    fa = [(s, fo) for _, s, ok, fo, _ in rows if ok and doubt.level(s)]
    out["false_alarms_today"] = {"total": len(fa), "not_in_sefaria": sum(sef.get(fo, 0) == 0 for _, fo in fa),
                                 "in_sefaria_1_9": sum(0 < sef.get(fo, 0) < 10 for _, fo in fa),
                                 "in_sefaria_10+": sum(sef.get(fo, 0) >= 10 for _, fo in fa),
                                 "with_quote_mark": sum(('"' in fo or "'" in fo) for _, fo in fa)}
    for e in extra:
        out["false_alarms_today"][f"not_in_sefaria_found_in_{e}"] = sum(sef.get(fo, 0) == 0 and extra[e].get(fo, 0) > 0 for _, fo in fa)
    per = defaultdict(list)
    for r in rows:
        per[r[0]].append(r)
    out["per_manuscript"] = {k: {"words": len(v), "correct_marked_today": sum(1 for _, s, ok, _, _ in v if ok and doubt.level(s)),
                                 "wrong": sum(1 for x in v if not x[2])} for k, v in per.items()}
    out["extra_meta"] = {e: json.loads((lex / f"extra-{e}.meta.json").read_text()) for e in extra
                         if (lex / f"extra-{e}.meta.json").exists()}
    sec = time.time() - t0
    out["seconds"] = round(sec, 1)
    out["estimated_usd"] = round(sec * (CPU * USD_PER_CORE_SEC + MEMORY_MIB / 1024 * USD_PER_GIB_SEC), 4)
    (DATA / "checks").mkdir(exist_ok=True)
    with (DATA / "checks" / "runs.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"kind": "lexicon_experiment", "at": datetime.now(timezone.utc).isoformat(),
                            "seconds": out["seconds"], "estimated_usd": out["estimated_usd"]}) + "\n")
    volume.commit()
    return out


@app.local_entrypoint()
def main():
    print(json.dumps(run.remote(), ensure_ascii=False, indent=1))
