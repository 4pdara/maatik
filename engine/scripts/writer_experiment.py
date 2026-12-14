"""How well the writer of a page is found from its hand (maatik_engine/writers.py), measured on
every page whose writer is known (manuscript.json writer / page_writers). Numbers only.

  A  another page of the same manuscript is known: the nearest known page decides.
  B  the manuscript itself is unknown, other manuscripts of the same writer are known
     (only writers with two manuscripts or more).
  C  the writer is not known at all: is the answer "unknown writer" (distance over the threshold)?

    modal run engine/scripts/writer_experiment.py
"""

import json
from collections import Counter

import modal

import modal_app as M

app = modal.App("maatik-writer-experiment")
image = M.image.add_local_python_source("modal_app")


@app.function(image=image, retries=0, volumes={M.DATA.as_posix(): M.volume}, cpu=4.0, memory=4096, timeout=3600)
def run() -> dict:
    import time

    import numpy as np

    from maatik_engine import writers as W

    t0 = time.monotonic()
    M.volume.reload()
    root = M.DATA / "manuscripts"
    pages = []                                   # (slug, page, writer, features)
    for d in sorted(root.iterdir()):
        mf = d / "manuscript.json"
        if not mf.exists() or d.name.startswith("synthetic-"):
            continue
        m = json.loads(mf.read_text(encoding="utf-8"))
        for f in sorted((d / "pages").glob("[0-9][0-9][0-9][0-9].json")):
            n = int(f.stem)
            w = W.writer_of(m, n)
            if not w:
                continue
            page = json.loads(f.read_text(encoding="utf-8"))
            img = d / "pages" / page["image"]["file"]
            if not img.exists():
                continue
            try:
                feat = W.page_features(img, page)
            except Exception as e:  # noqa: BLE001
                print("skip", d.name, n, str(e)[:100]); continue
            if feat is not None:
                pages.append((d.name, n, w, feat))
    X = np.stack([p[3] for p in pages]) if pages else np.zeros((0, 1))
    D = np.sqrt(((X[:, None, :] - X[None, :, :]) ** 2).sum(-1)) if len(pages) else np.zeros((0, 0))
    np.fill_diagonal(D, np.inf)
    writers = Counter(p[2] for p in pages)
    ms_of = {}
    for s, _, w, _ in pages:
        ms_of.setdefault(w, set()).add(s)

    def nearest(i, allowed):
        js = [j for j in range(len(pages)) if allowed(j)]
        if not js:
            return None, None
        j = min(js, key=lambda j: D[i, j])
        return j, float(D[i, j])

    out = {"pages": len(pages), "writers": dict(writers), "manuscripts_per_writer": {w: len(s) for w, s in ms_of.items()}}
    # A: the same manuscript's other pages are known
    a_ok, a_n, a_d = 0, 0, []
    for i, (s, n, w, _) in enumerate(pages):
        j, dist = nearest(i, lambda j: j != i)
        if j is None:
            continue
        a_n += 1; a_ok += pages[j][2] == w; a_d.append(dist)
    out["A_same_manuscript"] = {"pages": a_n, "right": a_ok}
    # B: the manuscript unknown, the writer known from another manuscript
    b_ok, b_n = 0, 0
    for i, (s, n, w, _) in enumerate(pages):
        if len(ms_of[w]) < 2:
            continue
        j, _ = nearest(i, lambda j: pages[j][0] != s)
        b_n += 1; b_ok += j is not None and pages[j][2] == w
    out["B_other_manuscript"] = {"pages": b_n, "right": b_ok}
    # C: the writer unknown; the distance to the nearest page of another writer, against A's
    c_d = []
    for i, (s, n, w, _) in enumerate(pages):
        j, dist = nearest(i, lambda j: pages[j][2] != w)
        if j is not None:
            c_d.append(dist)
    if a_d and c_d:
        # The threshold that keeps 90% of A's right answers; how many unknown writers it stops.
        thr = float(np.percentile(a_d, 90))
        out["threshold"] = round(thr, 4)
        out["C_unknown_writer"] = {"pages": len(c_d), "said_unknown": int(sum(d > thr for d in c_d))}
        out["A_kept_under_threshold"] = int(sum(d <= thr for d in a_d))
    # A by manuscript, to see where it fails
    by = {}
    for i, (s, n, w, _) in enumerate(pages):
        j, _ = nearest(i, lambda j: j != i)
        r = by.setdefault(s, {"writer": w, "pages": 0, "right": 0, "wrong_as": Counter()})
        r["pages"] += 1
        if j is not None and pages[j][2] == w:
            r["right"] += 1
        elif j is not None:
            r["wrong_as"][pages[j][2]] += 1
    out["by_manuscript"] = {s: {**r, "wrong_as": dict(r["wrong_as"])} for s, r in by.items()}
    out["seconds"] = round(time.monotonic() - t0, 1)
    return out


@app.local_entrypoint()
def main():
    print("WRITERS " + json.dumps(run.remote(), ensure_ascii=False, indent=1))
