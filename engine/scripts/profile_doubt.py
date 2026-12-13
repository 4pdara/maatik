"""Where the time of the doubt marking goes, on one page (read-only, numbers only): the same
steps as modal_app.doubt_pages, with each step timed and the language-model passes counted.

    modal run engine/scripts/profile_doubt.py --slug ms-... --page 2
"""

import json
import tempfile
import time
from collections import defaultdict
from pathlib import Path

import modal

import modal_app as M

app = modal.App("maatik-profile-doubt")
# The container imports this script, and the script imports modal_app: it has to be there too
# (without it the container failed to start, over and over, 13.12.2026).
image = M.image.add_local_python_source("modal_app")


@app.function(image=image, retries=0, volumes={M.DATA.as_posix(): M.volume}, cpu=8.0, memory=8192, timeout=1800)
def profile(slug: str, page: int) -> dict:
    from maatik_engine import doubt, joined, suggest
    from maatik_engine.calibrate import _write_alto, read_lines

    T, N = defaultdict(float), defaultdict(int)

    def timed(name, fn):
        def w(*a, **k):
            t = time.monotonic()
            try:
                return fn(*a, **k)
            finally:
                T[name] += time.monotonic() - t
                N[name] += 1
        return w

    t = time.monotonic()
    lm = doubt.LanguageModel(M.MODELS / "berel", threads=8)
    T["load_berel"] = time.monotonic() - t
    t = time.monotonic()
    sefaria = doubt.load_lexicon(M.LEXICON)
    index = suggest.LexiconIndex(sefaria)
    own = M._own_words(slug)
    lexicon = doubt.Lexicon(sefaria, M._extra_lexicons(), own)
    splitter = joined.SplitIndex(sefaria, min_count=joined.JOINED["part_min_count"])
    T["load_lexicons"] = time.monotonic() - t
    f = M._page_dir(slug) / f"{page:04d}.json"
    pg = M._read_json(f)
    t = time.monotonic()
    with tempfile.TemporaryDirectory() as tmp:
        alto = _write_alto(pg, M._page_dir(slug) / pg["image"]["file"], Path(tmp) / "p.xml")
        second = {lid: hyp for _, lid, _, hyp in read_lines(M.MODELS / M.DEFAULT_MODEL / M.BASE_MODELS[M.DEFAULT_MODEL]["filename"], [alto], Path(tmp) / "out", threads=8)}
    T["second_reading"] = time.monotonic() - t
    seqs = defaultdict(int)
    orig_cs = doubt.candidate_scores

    def cs(lm_, words, i, cands, prev, nxt):
        seqs["candidate_scores_cands"] += len(cands)
        return orig_cs(lm_, words, i, cands, prev, nxt)

    doubt.candidate_scores = timed("candidate_scores", cs)
    doubt.LanguageModel.line = timed("lm_line", doubt.LanguageModel.line)
    doubt.fill_guesses = timed("fill_guesses", doubt.fill_guesses)
    doubt.alternatives_for = timed("alternatives_for", doubt.alternatives_for)
    doubt.joined_check = timed("joined_check", doubt.joined_check)
    doubt.place_split = timed("place_split", doubt.place_split)
    t = time.monotonic()
    marks = doubt.page_doubt(pg, lm, lexicon, second, index=index, own=own, splitter=splitter)
    T["page_doubt_total"] = time.monotonic() - t
    words = sum(len(m) for m in marks.values())
    marked = sum(bool(x["level"]) for m in marks.values() for x in m)
    return {"words": words, "marked": marked, "lines": len(marks),
            "seconds": {k: round(v, 1) for k, v in T.items()}, "calls": dict(N), "seqs": dict(seqs)}


@app.local_entrypoint()
def main(slug: str, page: int):
    print("PROFILE " + json.dumps(profile.remote(slug, page)))
