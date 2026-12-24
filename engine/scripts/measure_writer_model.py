"""Does the writer finder know a second manuscript of a writer it knows, and does that writer's
calibrated model read it better than the general model? (the owner, 24.12.2026)

Runs on the GitHub runner itself, not on Modal: files are only downloaded from the Volume, so it
costs nothing and writes nothing there. Prints names, counts and scores only, never page text.
    python engine/scripts/measure_writer_model.py guess
    python engine/scripts/measure_writer_model.py read TARGET:LENDER general|writer|own"""

import argparse
import json
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import modal
import numpy as np

from maatik_engine import pagejson as pj
from maatik_engine import writers
from maatik_engine.calibrate import _write_alto, load_json, read_lines
from maatik_engine.metrics import score
from maatik_engine.train import best_weights

vol = modal.Volume.from_name("maatik-data")


def fetch(path: str, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("wb") as f:
        for chunk in vol.read_file(path):
            f.write(chunk)
    return dest


def fetch_many(paths: list[str], root: Path) -> None:
    with ThreadPoolExecutor(16) as pool:
        list(pool.map(lambda p: fetch(p, root / p), paths))


def names(path: str) -> list[str]:
    return [e.path for e in vol.listdir(path)]


def guesses(root: Path) -> None:
    """Every page of the index, guessed without its own manuscript: what a new manuscript gets."""
    idx = load_json(fetch("models/writers/index.json", root / "index.json"))
    rows, X, thr = idx["pages"], np.asarray(idx["features"]), idx["threshold"]
    print(f"INDEX built {idx.get('built_at')} pages {len(rows)} writers {len(idx['writers'])} threshold {thr:.4f}")
    D = np.sqrt(((X[:, None, :] - X[None, :, :]) ** 2).sum(-1))
    by_slug: dict[str, list[int]] = {}
    for i, r in enumerate(rows):
        by_slug.setdefault(r["slug"], []).append(i)
    where = Counter()
    for r in {(r["slug"], r["writer"]) for r in rows}:
        where[r[1]] += 1
    for slug, mine in by_slug.items():
        mine.sort(key=lambda i: rows[i]["page"])
        others = [j for j in range(len(rows)) if rows[j]["slug"] != slug]
        said = []
        for i in mine:
            j = min(others, key=lambda j: D[i, j])
            said.append((rows[j]["writer"] if D[i, j] <= thr else None, float(D[i, j]), D[i, j] <= 0.7 * thr))
        truth = Counter(rows[i]["writer"] for i in mine).most_common(1)[0][0]
        known = where[truth] > 1
        out = {"slug": slug, "writer": truth, "second_manuscript": known, "pages": len(mine),
               "right": sum(w == truth for w, _, _ in said), "unknown": sum(w is None for w, _, _ in said),
               "distance_to_truth": sorted(round(float(min((D[i, j] for j in others if rows[j]["writer"] == truth), default=9)), 3) for i in mine)[::max(1, len(mine) // 6)] if known else None}
        for k in (3, 5, 10, len(mine)):
            first = said[:k]
            w, n = Counter(w for w, _, _ in first if w).most_common(1)[0] if any(w for w, _, _ in first) else (None, 0)
            out[f"first{k if k < len(mine) else 'all'}"] = {"says": w, "votes": n, "of": len(first),
                                                           "very": sum(bool(v) for x, _, v in first if x == w and w)}
        print("GUESS " + json.dumps(out, ensure_ascii=False), flush=True)


def whole_manuscripts(root: Path) -> None:
    """Guessing from the first pages together, by several ways of measuring: for every manuscript
    left out, the known writers in order of distance. Two manuscripts have a known second one."""
    idx = load_json(root / "index.json")
    rows, X = idx["pages"], np.asarray(idx["features"])
    slugs = sorted({r["slug"] for r in rows})
    of = {s: sorted((i for i, r in enumerate(rows) if r["slug"] == s), key=lambda i: rows[i]["page"]) for s in slugs}
    # Pages of one hand only: a manuscript with page writers of its own is left out as a reference.
    who = {s: Counter(rows[i]["writer"] for i in of[s]).most_common(1)[0][0] for s in slugs}

    def spaces(train: list[int]) -> dict:
        """Each way: a function from features to a space where plain distance is used. Fitted only on
        the manuscripts that stay in."""
        T = X[train]
        centers = {s: X[[i for i in of[s] if i in set(train)]].mean(0) for s in slugs if any(i in set(train) for i in of[s])}
        W = np.stack([X[i] - centers[rows[i]["slug"]] for i in train])      # spread inside manuscripts
        sd = np.sqrt((W ** 2).mean(0)) + 1e-3
        mu = T.mean(0)
        U, S, Vt = np.linalg.svd(T - mu, full_matrices=False)
        out = {"plain": lambda F: F, "scaled": lambda F: F / sd}
        for k in (10, 20, 30):
            P = Vt[:k].T
            C = (W @ P).T @ (W @ P) / len(W)
            C = 0.8 * C + 0.2 * np.trace(C) / k * np.eye(k)
            L = np.linalg.cholesky(np.linalg.inv(C))
            out[f"fisher{k}"] = lambda F, P=P, L=L: (F - mu) @ P @ L
        return out

    for first in (3, 5, 10):
        result: dict[str, list] = {}
        for s in slugs:
            train = [i for i in range(len(rows)) if rows[i]["slug"] != s]
            for name, f in spaces(train).items():
                q = f(X[of[s][:first]].mean(0))
                d = {t: float(np.linalg.norm(q - f(X[of[t]]).mean(0))) for t in slugs if t != s}
                by: dict[str, float] = {}
                for t, v in d.items():
                    by[who[t]] = min(v, by.get(who[t], 9e9))
                order = sorted(by.items(), key=lambda kv: kv[1])
                near = Counter()
                Q = f(X[of[s][:first]])
                R = f(X[train])
                for x in Q:
                    near[rows[train[int(((R - x) ** 2).sum(1).argmin())]]["writer"]] += 1
                w, n = near.most_common(1)[0]
                known = who[s] in by
                result.setdefault(name, []).append((s[-4:], who[s] if known else None, order[0][0], round(order[0][1], 3),
                                                    round(order[1][1] / order[0][1], 3), w, n,
                                                    1 + [a for a, _ in order].index(who[s]) if known else None))
        for name, rs in result.items():
            for s, truth, w, d, ratio, nw, n, rank in rs:
                print(f"WHOLE first{first} {name:9} {s} known={truth or '-'} | center: {w} {d} next/first {ratio} rank {rank} | pages nearest: {nw} {n}/{min(first, 99)}", flush=True)


def weights_of(folder: str, root: Path) -> Path:
    files = [p for p in names(folder) if Path(p).name.startswith("best_") and p.endswith(".safetensors")]
    fetch_many(files, root)
    return best_weights(root / folder)


def reading(target: str, lender: str, which: str, root: Path) -> None:
    """The target's approved lines, read by one model: the general one, the lender's, or its own."""
    fetch_many([f"manuscripts/{s}/manuscript.json" for s in (target, lender)] + ["models/registry.json"], root)
    m, src = (load_json(root / f"manuscripts/{s}/manuscript.json") for s in (target, lender))
    general = load_json(root / "models/registry.json")["general"]["active"]
    learned = load_json(fetch(f"models/general/{general}/metrics.json", root / "g.json"))
    pages = [p for p in names(f"manuscripts/{target}/pages") if Path(p).name[:4].isdigit() and Path(p).name[4:] == ".json"]
    fetch_many(pages, root)
    todo = []
    for p in sorted(pages):
        page = load_json(root / p)
        tp = pj.training_page(page)
        if tp["lines"]:
            todo.append((int(Path(p).stem), tp, f"manuscripts/{target}/pages/{page['image']['file']}"))
    fetch_many([img for _, _, img in todo], root)
    test = set((m.get("split") or {}).get("test", []))
    work = root / "work"
    work.mkdir(exist_ok=True)
    altos = [_write_alto(tp, root / img, work / f"{n:04d}.xml") for n, tp, img in todo]
    if which == "general":
        models = {f"general:{general}": weights_of(f"models/general/{general}", root)}
    else:
        who, v = (lender, src["active_model"]) if which == "writer" else (target, m["active_model"])
        models = {f"{which} {who}:{v}": weights_of(f"manuscripts/{who}/models/{v}", root)}
    print(f"READ {target} ({m.get('writer')}), lender {lender} ({src.get('writer')}); pages {[n for n, _, _ in todo]}; test {sorted(test)}; "
          f"general learned from target: {target in learned.get('train_manuscripts', [])}, from lender: {lender in learned.get('train_manuscripts', [])}")
    per_page = {}
    for name, w in models.items():
        rows = read_lines(w, altos, work / name.replace(":", "_").replace(" ", "_"), threads=4)
        pick = lambda keep: score([(hyp, ref) for stem, _, ref, hyp in rows if keep(int(stem))])  # noqa: E731
        print("SCORE " + json.dumps({"target": target, "model": name, "all": pick(lambda n: True),
                                     "test_pages": pick(lambda n: n in test) if test else None}, ensure_ascii=False), flush=True)
        for n, _, _ in todo:
            per_page.setdefault(n, {})[name] = round(pick(lambda k, n=n: k == n)["cer"], 4)
    for n, row in per_page.items():
        print(f"PAGE {target} {n} " + json.dumps(row), flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=("guess", "read"))
    ap.add_argument("pair", nargs="?")
    ap.add_argument("model", nargs="?", choices=("general", "writer", "own"))
    a = ap.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        if a.what == "guess":
            guesses(Path(tmp))
            whole_manuscripts(Path(tmp))
        else:
            reading(*a.pair.split(":"), a.model, Path(tmp))
