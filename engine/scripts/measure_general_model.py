"""Before and after training the general model, on the GitHub runner itself: files are only
downloaded from the Volume, no Modal machine runs and nothing is written there. Prints names,
counts and scores only, never page text.
    python engine/scripts/measure_general_model.py check
        what the next training would learn from now, its cost by the site's formula, what is in
        use, and scans that are in more than one manuscript (would teach twice, or teach a test page)
    python engine/scripts/measure_general_model.py read VERSION HOLDOUT[,..] [SHARD/SHARDS]
        one version of the general model on every approved line of the held-out manuscripts, and on
        the test pages of the others (never trained on: CLAUDE.md rule 6)"""

import hashlib
import json
import sys
import tempfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from measure_writer_model import fetch, fetch_many, names, vol, weights_of

from maatik_engine import pagejson as pj
from maatik_engine import shared
from maatik_engine.calibrate import _write_alto, load_json, read_lines
from maatik_engine.metrics import edit_distance, normalize


def load(root: Path) -> tuple[dict, dict, dict]:
    """Every manuscript's settings, its folder listing, and its training pages by number."""
    slugs = [Path(p).name for p in names("manuscripts")]
    with ThreadPoolExecutor(16) as pool:
        have = dict(zip(slugs, pool.map(lambda s: {Path(e.path).name for e in vol.listdir(f"manuscripts/{s}")}, slugs)))
        slugs = [s for s in slugs if "manuscript.json" in have[s] and "pages" in have[s]]
        dirs = dict(zip(slugs, pool.map(lambda s: vol.listdir(f"manuscripts/{s}/pages"), slugs)))
    is_page = lambda n: n[:4].isdigit() and n[4:] == ".json"  # noqa: E731
    fetch_many([f"manuscripts/{s}/manuscript.json" for s in slugs]
               + [e.path for s in slugs for e in dirs[s] if is_page(Path(e.path).name)], root)
    mss = {s: load_json(root / f"manuscripts/{s}/manuscript.json") or {} for s in slugs}
    pages = {}
    for s in slugs:
        for e in dirs[s]:
            if is_page(Path(e.path).name):
                page = load_json(root / e.path)
                pages.setdefault(s, {})[int(Path(e.path).stem)] = (pj.training_page(page), page["image"]["file"])
    return mss, dirs, pages


def check(root: Path) -> None:
    mss, dirs, pages = load(root)
    reg = load_json(fetch("models/registry.json", root / "registry.json"))
    print("ACTIVE " + json.dumps(reg.get("general")))
    print("VERSIONS " + json.dumps(sorted(Path(p).name for p in names("models/general"))))
    lines = {}
    for s in shared.eligible(mss, "general"):
        test = set((mss[s].get("split") or {}).get("test", []))
        n_train = sum(len(tp["lines"]) for n, (tp, _) in pages.get(s, {}).items() if n not in test)
        n_test = sum(len(tp["lines"]) for n, (tp, _) in pages.get(s, {}).items() if n in test)
        if n_train + n_test:
            lines[s] = n_train
            print("LINES " + json.dumps({"slug": s, "name": mss[s].get("name"), "train": n_train, "test": n_test,
                                         "split": bool(mss[s].get("split"))}, ensure_ascii=False))
    total = sum(lines.values())
    print("TOTAL " + json.dumps({"eligible": len(shared.eligible(mss, "general")), "with_lines": len(lines), "train_lines": total}))
    for hold in lines:
        if hold == "ms-20261130-72fe":
            print("ESTIMATE without " + hold + " " + json.dumps([shared.estimate(total - lines[hold], e) for e in (6, 8, 10)]))
    # The same scan in two places: the same size first, then the same bytes.
    by_size = defaultdict(list)
    for s, entries in dirs.items():
        for e in entries:
            name = Path(e.path).name
            if name[:4].isdigit() and name[4:] == ".jpg":
                by_size[e.size].append(e.path)
    same = [p for ps in by_size.values() if len(ps) > 1 for p in ps]
    fetch_many(same, root)
    by_hash = defaultdict(list)
    for p in same:
        by_hash[hashlib.sha256((root / p).read_bytes()).hexdigest()].append(p)
    for ps in by_hash.values():
        if len(ps) > 1:
            row = []
            for p in ps:
                _, s, _, f = p.split("/")
                n = int(f[:4])
                tp = pages.get(s, {}).get(n)
                row.append({"slug": s, "name": mss[s].get("name"), "page": n, "approved": len(tp[0]["lines"]) if tp else 0,
                            "test": n in ((mss[s].get("split") or {}).get("test", []))})
            print("SAME " + json.dumps(row, ensure_ascii=False))


def read(root: Path, version: str, holdout: list[str], shard: int, shards: int) -> None:
    mss, _, pages = load(root)
    todo = []
    for s in shared.eligible(mss, "general"):
        test = set((mss[s].get("split") or {}).get("test", []))
        for n, (tp, img) in sorted(pages.get(s, {}).items()):
            if tp["lines"] and (s in holdout or n in test):
                todo.append((s, n, tp, f"manuscripts/{s}/pages/{img}"))
    todo = todo[shard::shards]
    fetch_many([img for *_, img in todo], root)
    work = root / "work"
    work.mkdir()
    altos = [_write_alto(tp, root / img, work / f"{s}__{n:04d}.xml") for s, n, tp, img in todo]
    rows = read_lines(weights_of(f"models/general/{version}", root), altos, work / "out", threads=4)
    # Counts and not rates, so that the shards add up.
    out = defaultdict(lambda: [0, 0, 0, 0, 0])
    for stem, _, ref, hyp in rows:
        h, r = normalize(hyp), normalize(ref)
        hw, rw = h.split(" ") if h else [], r.split(" ") if r else []
        for i, v in enumerate((1, edit_distance(h, r), len(r), edit_distance(hw, rw), len(rw))):
            out[stem.split("__")[0]][i] += v
    for s, v in out.items():
        print("READ " + json.dumps({"version": version, "slug": s, "name": mss[s].get("name"), "held_out": s in holdout,
                                    "lines": v[0], "char_errors": v[1], "chars": v[2], "word_errors": v[3], "words": v[4]},
                                   ensure_ascii=False))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        if sys.argv[1] == "check":
            check(Path(tmp))
        else:
            k, n = (int(x) for x in (sys.argv[4] if len(sys.argv) > 4 else "0/1").split("/"))
            read(Path(tmp), sys.argv[2], sys.argv[3].split(","), k, n)
