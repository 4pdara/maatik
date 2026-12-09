"""Experiment (changes nothing): the uploaded transcriptions split again over the pages (on
copies, as check_import does), with and without the rule that approves a line lying between
two lines whose split is sure (align.SANDWICH). For each line the split approves, its text is
compared with the line's approved text today (what the proofreading ended with): how many more
lines each rule approves, and how many of them agree. Numbers only."""

import copy
import json
import time
from pathlib import Path

import modal

DATA = Path("/data")
CPU, MEMORY_MIB = 1.0, 2048
USD_PER_CORE_SEC, USD_PER_GIB_SEC = 0.0000131, 0.00000222
app = modal.App("maatik-experiment-sandwich")
image = (modal.Image.debian_slim(python_version="3.12")
         .uv_pip_install("rapidfuzz==3.14.6", "python-docx==1.2.0")
         .add_local_python_source("maatik_engine"))
volume = modal.Volume.from_name("maatik-data")


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=CPU, memory=MEMORY_MIB, timeout=3600)
def run() -> dict:
    from maatik_engine import align
    from maatik_engine import transcription as tr
    from maatik_engine.calibrate import load_json, page_numbers
    from maatik_engine.metrics import normalize

    t0 = time.time()
    volume.reload()
    out, tot = {}, {}
    for ms in sorted((DATA / "manuscripts").iterdir()):
        files = [f for f in sorted((ms / "transcription").glob("*")) if f.is_file()] if (ms / "transcription").is_dir() else []
        if not files:
            continue
        rep = load_json(ms / "reports" / "transcription.json", {}) or {}
        skip = set((rep.get("transcription") or {}).get("skipped") or [])
        text = tr.read_file(files[-1].read_bytes(), files[-1].name)
        stored = {n: load_json(ms / "pages" / f"{n:04d}.json") for n in page_numbers(ms)}
        truth = {l["id"]: normalize(l["text"]) for p in stored.values() if p for l in p["lines"]
                 if l.get("status") == "approved" and (l.get("text") or "").strip()}
        pages = [(n, copy.deepcopy(p)) for n, p in stored.items() if p]
        for _, p in pages:
            p.pop("imported", None)
            p["removed_lines"] = []
            for l in p["lines"]:
                if l.get("source") == "engine" and l.get("engine_text") is not None:
                    l["text"], l["status"] = l["engine_text"], "pending"
        first = tr.apply(copy.deepcopy(pages), text, skip=frozenset(skip))
        suggested = frozenset({p["i"] for p in first["transcription"]["paragraphs"] if p["suggest_skip"]} | skip)
        res = {}
        approved_by = {}
        for flag in (False, True):
            align.SANDWICH = flag
            got = copy.deepcopy(pages)
            tr.apply(got, text, skip=suggested)
            ids = {l["id"]: normalize(l["text"]) for _, p in got for l in p["lines"] if l.get("status") == "approved"}
            approved_by[flag] = ids
            agree = sum(1 for i, t in ids.items() if i in truth and truth[i] == t)
            differ = sum(1 for i, t in ids.items() if i in truth and truth[i] != t)
            res["on" if flag else "off"] = {"approved": len(ids), "agree": agree, "differ": differ,
                                            "not_approved_today": len(ids) - agree - differ}
        align.SANDWICH = False
        new = {i: t for i, t in approved_by[True].items() if i not in approved_by[False]}
        res["added_by_rule"] = {"lines": len(new), "agree": sum(1 for i, t in new.items() if i in truth and truth[i] == t),
                                "differ": sum(1 for i, t in new.items() if i in truth and truth[i] != t),
                                "not_approved_today": sum(1 for i in new if i not in truth)}
        res["name"] = (load_json(ms / "manuscript.json", {}) or {}).get("name")
        out[ms.name] = res
        for k in ("off", "on", "added_by_rule"):
            for kk, v in res[k].items():
                tot.setdefault(k, {}).setdefault(kk, 0)
                tot[k][kk] += v
    secs = time.time() - t0
    return {"total": tot, "manuscripts": out, "seconds": round(secs, 1),
            "usd_estimate": round(secs * (CPU * USD_PER_CORE_SEC + MEMORY_MIB / 1024 * USD_PER_GIB_SEC), 4)}


@app.local_entrypoint()
def main():
    print("SANDWICH " + json.dumps(run.remote(), ensure_ascii=False))
