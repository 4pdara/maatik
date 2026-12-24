"""Proposed new ends for lines whose frame cuts a letter (maatik_engine/line_ends.py), and how
good they are (the owner, 24.12.2026: extend the lines that need it and bring them to me for
approval; and: how is this different from the tests that spoiled many lines).

Runs on the GitHub runner itself, not on Modal: files are only downloaded from the Volume, so it
costs nothing and writes nothing there. The log holds numbers only. What the review needs (line
strips, text) goes to ./out, which the workflow encrypts before printing it.

    line_end_proposals.py test          the line finder's test pages: lines found by the finder in
                                        use, then the old stretch (extend.py, from git history,
                                        --old FILE) and the new proposals, against the fixed lines
    line_end_proposals.py scan K N      every page of every Nth manuscript from the Kth: proposals,
                                        each line cut again and read in its stored outline, in the
                                        same baseline cut again, and with its new end
"""

import argparse
import importlib.util
import io
import json
import subprocess
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

import modal
import numpy as np
from PIL import Image

from maatik_engine import line_ends, segtrain, shared
from maatik_engine import pagejson as pj
from maatik_engine.calibrate import active_model_path, load_json
from maatik_engine.metrics import edit_distance, normalize
from maatik_engine.recognize import outlines_from_baselines

Image.MAX_IMAGE_PIXELS = None
ROOT, OUT = Path("vol"), Path("out")
SIDE = 2200          # long side of the page the proposals are worked out on
# The line finder's test pages (13.12.2026: rule 6 and the two manuscripts set aside).
TEST = {"ms-20261130-72fe": [3, 4, 5], "ms-20261202-3599": [3, 14], "ms-20261202-374a": [4, 12, 19],
        "ms-20261202-5fbc": [3], "ms-20261202-644a": [4, 11, 17], "ms-20261202-d29f": [3], "ms-20261206-5f56": [2],
        "ms-20261206-8aed": [4], "ms-20261206-dfe7": [6, 17, 28], "toledano-rh": [2, 10]}
vol = modal.Volume.from_name("maatik-data")


def fetch(path: str) -> Path:
    dest = ROOT / path
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".part")
        for wait in (2, 5, 15, 40, None):
            try:
                with tmp.open("wb") as f:
                    for chunk in vol.read_file(path):
                        f.write(chunk)
                break
            except (FileNotFoundError, modal.exception.NotFoundError):
                raise
            except Exception:  # noqa: BLE001
                if wait is None:
                    raise
                time.sleep(wait)
        tmp.rename(dest)
    return dest


def fetch_all(paths: list[str]) -> list[Path]:
    with ThreadPoolExecutor(12) as pool:
        return list(pool.map(fetch, paths))


def names(path: str) -> list[str]:
    """What is in a folder of the Volume; [] when there is no such folder. Any other failure (too
    many requests from the runners at once) is tried again and then stops the run: a manuscript
    must not be left out in silence."""
    for wait in (2, 5, 15, 40, None):
        try:
            return [e.path for e in vol.listdir(path)]
        except (FileNotFoundError, modal.exception.NotFoundError):
            return []
        except Exception as e:  # noqa: BLE001
            if wait is None:
                raise
            print("again:", type(e).__name__, str(e)[:120], flush=True)
            time.sleep(wait)
    return []


def small(img: Path) -> tuple[np.ndarray, float]:
    with Image.open(img) as im:
        im = im.convert("L")
        f = min(1.0, SIDE / max(im.size))
        if f < 1:
            im = im.resize((round(im.width * f), round(im.height * f)), Image.LANCZOS)
        return np.asarray(im), f


def scaled(lines: list[dict], f: float) -> list[dict]:
    return [dict(l, baseline=[[x * f, y * f] for x, y in l.get("baseline") or []],
                 boundary=[[x * f, y * f] for x, y in l.get("boundary") or []]) for l in lines]


def proposals(page: dict, img: Path) -> list[dict]:
    """Per line: {"id", "ends": [...], "baseline"} in the page's own pixels."""
    gray, f = small(img)
    by: dict[str, dict] = {}
    src = {l["id"]: l for l in page["lines"]}
    for p in line_ends.propose({"image": page["image"], "lines": scaled(page["lines"], f)}, gray):
        base = by.setdefault(p["id"], {"id": p["id"], "ends": [], "baseline": pj.reading_baseline(src[p["id"]]["baseline"])})
        new = [round(v / f) for v in p["baseline"][0 if p["side"] == "left" else -1]]
        b = base["baseline"]
        base["baseline"] = ([new] + [q for q in b if q[0] > new[0]]) if p["side"] == "left" else ([q for q in b if q[0] < new[0]] + [new])
        base["ends"].append({k: p[k] for k in ("side", "cut", "gain", "letters", "gap", "space", "tall")}
                            | {"from": round(p["from"] / f), "to": round(p["to"] / f), "xh": round(p["xh"] / f, 1)})
    return list(by.values())


# --- against the line finder's test pages ---------------------------------------------------

def one_test(job: tuple) -> dict | None:
    slug, n, model, old_file = job
    page = json.loads((ROOT / f"manuscripts/{slug}/pages/{n:04d}.json").read_text(encoding="utf-8"))
    if not page.get("layout_checked"):
        return None
    img = ROOT / f"manuscripts/{slug}/pages/{page['image']['file']}"
    true = segtrain.training_lines(page)
    found = segtrain.segment_page(img, Path("work") / f"{slug}-{n}", Path(model), "cpu")
    for l in found:
        l["region"] = l.get("region") or "main"
    sets = {"found": (found, {})}
    spec = importlib.util.spec_from_file_location("maatik_engine.extend_old", old_file)
    old = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(old)
    with Image.open(img) as im:
        gray = np.asarray(im.convert("L"), dtype=np.uint8)
    for name, prm in {"old_open": {}, "old_best": {"edge": 0.5}}.items():
        fake = {"image": page["image"], "lines": json.loads(json.dumps(found))}
        lim = old.walk_limits(fake["lines"], page["image"]["width"], prm["edge"]) if prm else None
        rep = old.extend_baselines(fake, gray, max_gap=0.4, ink_share=0.02, min_run=2, limits=lim)
        sets[name] = (fake["lines"], {i: 1 for i in rep["ids"]})
    fake = {l["id"]: json.loads(json.dumps(l)) for l in found}
    props = proposals({"image": page["image"], "lines": found}, img)
    for p in props:
        fake[p["id"]]["baseline"] = p["baseline"]
    sets["new"] = (list(fake.values()), {p["id"]: 1 for p in props})
    # Ends, one by one: how far each end of a found line is from the fixed line's end, in line
    # heights (minus: short of it, plus: past it), before and after.
    tol = segtrain._tolerance(true)
    hs = sorted(max(p[1] for p in l["boundary"]) - min(p[1] for p in l["boundary"]) for l in true)
    th = hs[len(hs) // 2] if hs else 60
    out = {"scores": {}, "ends": {}, "changed": {}}
    for name, (lines, changed) in sets.items():
        out["scores"][name] = segtrain.line_scores(true, lines)
        out["changed"][name] = len(changed)
        ends = {}
        for l in lines:
            best = max(true, key=lambda t: segtrain._overlap(t["baseline"], l["baseline"], tol), default=None)
            if best is None or segtrain._overlap(best["baseline"], l["baseline"], tol) <= 0:
                continue
            a, b = segtrain._span(best["baseline"])
            c, d = segtrain._span(l["baseline"])
            ends[l["id"]] = [(a - c) / th, (d - b) / th]
        out["ends"][name] = ends
    return out


def test(old_file: str) -> None:
    pages = [(s, n) for s, ns in TEST.items() for n in ns]
    fetch_all(["models/registry.json"] + [f"manuscripts/{s}/pages/{n:04d}.json" for s, n in pages])
    v = load_json(ROOT / "models/registry.json")[segtrain.SEG_LAYER]["active"]
    fetch_all([p for p in names(f"models/{segtrain.SEG_LAYER}/{v}") if Path(p).name.startswith("best_")])
    fetch_all([f"manuscripts/{s}/pages/{load_json(ROOT / f'manuscripts/{s}/pages/{n:04d}.json')['image']['file']}" for s, n in pages])
    model = segtrain.active_model(ROOT / "models")
    with ProcessPoolExecutor(2) as pool:
        got = [r for r in pool.map(one_test, [(s, n, str(model), old_file) for s, n in pages]) if r]
    print(f"TEST line finder {v}, pages {len(got)}")
    for name in ("found", "old_open", "old_best", "new"):
        t = segtrain.add_scores([g["scores"][name] for g in got])
        row = {k: t[k] for k in ("lines", "right", "cut", "merged", "split", "missing", "extra", "coverage_mean")}
        ends = [(g["ends"]["found"][i][k], e[k]) for g in got for i, e in g["ends"][name].items() if i in g["ends"]["found"] for k in (0, 1)]
        moved = [(a, b) for a, b in ends if abs(a - b) > 1e-6]
        row.update(lines_changed=sum(g["changed"][name] for g in got), ends_moved=len(moved),
                   overshoot_half=sum(max(0, e[0]) + max(0, e[1]) > 0.5 for g in got for e in g["ends"][name].values()),
                   overshoot_two=sum(max(0, e[0]) + max(0, e[1]) > 2 for g in got for e in g["ends"][name].values()),
                   moved_nearer=sum(abs(b) < abs(a) - 0.05 for a, b in moved), moved_further=sum(abs(b) > abs(a) + 0.05 for a, b in moved),
                   moved_past_half=sum(b > 0.5 and b > a + 0.05 for a, b in moved), moved_past_two=sum(b > 2 and b > a + 0.05 for a, b in moved))
        print(f"TEST {name} " + json.dumps(row), flush=True)


# --- every page ----------------------------------------------------------------------------

def one_page(job: tuple) -> dict:
    slug, n = job
    d = ROOT / f"manuscripts/{slug}/pages"
    page = load_json(d / f"{n:04d}.json")
    img = d / page["image"]["file"]
    usable = [l for l in page["lines"] if l.get("region") in ("main", "margin") and len(l.get("baseline") or []) >= 2
              and len(l.get("boundary") or []) >= 3]
    rec = {"slug": slug, "page": n, "lines": len(usable), "approved": sum(l.get("status") == "approved" for l in usable),
           "checked": bool(page.get("layout_checked")), "size": [page["image"]["width"], page["image"]["height"]],
           "revision": page["revision"], "items": []}
    try:
        items = proposals(page, img)
    except Exception as e:  # noqa: BLE001 - one page must not stop the rest
        rec["error"] = str(e)[:200]
        return rec
    if not items:
        return rec
    by = {l["id"]: l for l in page["lines"]}
    changed = {i["id"] for i in items}
    keep = [l["baseline"] for l in page["lines"] if l["id"] not in changed and len(l.get("baseline") or []) >= 2]
    W, H = page["image"]["width"], page["image"]["height"]
    order = {l["id"]: k for k, l in enumerate(sorted(page["lines"], key=lambda l: l["order"]), 1)}
    new = outlines_from_baselines(img, [i["baseline"] for i in items], keep)
    same = outlines_from_baselines(img, [pj.reading_baseline(by[i["id"]]["baseline"]) for i in items], keep)
    with Image.open(img) as im:
        im = im.convert("L")
        for i, o, s in zip(items, new, same):
            l = by[i["id"]]
            i.update(row=order[l["id"]], region=l["region"], status=l["status"], text=l.get("text") or "",
                     engine_text=l.get("engine_text") or "", old_baseline=l["baseline"], old_boundary=l["boundary"],
                     boundary=pj.clamp_points(o, W, H) if o else None, same=pj.clamp_points(s, W, H) if s else None)
            pts = l["boundary"] + (i["boundary"] or []) + i["baseline"]
            xh = i["ends"][0]["xh"]
            x0, x1 = max(0, min(p[0] for p in pts) - 3 * xh), min(W, max(p[0] for p in pts) + 3 * xh)
            y0, y1 = max(0, min(p[1] for p in pts) - xh), min(H, max(p[1] for p in pts) + xh)
            f = min(1.0, 38 / xh, 2200 / (x1 - x0))
            box = [int(x0), int(y0), int(x1), int(y1)]
            c = im.crop(box)
            c = c.resize((max(1, round(c.width * f)), max(1, round(c.height * f))), Image.LANCZOS)
            f_out = OUT / "strips" / f"{slug}-{n:04d}-{l['id']}.jpg"
            f_out.parent.mkdir(parents=True, exist_ok=True)
            c.save(f_out, "JPEG", quality=62)
            i.update(strip=f_out.name, strip_box=box, strip_scale=f)
    rec["items"] = items
    return rec


def read_all(recs: list[dict], slug: str, weights: Path, work: Path) -> None:
    """Every line with a proposal, read in its stored outline (old), cut again around the baseline
    it has (same) and with the new end (new)."""
    pairs = []
    for rec in recs:
        if not rec["items"]:
            continue
        page = load_json(ROOT / f"manuscripts/{slug}/pages/{rec['page']:04d}.json")
        by = {l["id"]: l for l in page["lines"]}
        img = (ROOT / f"manuscripts/{slug}/pages/{page['image']['file']}").resolve()
        for kind in ("old", "same", "new"):
            lines = []
            for i in rec["items"]:
                b = i["old_boundary"] if kind == "old" else i["same"] if kind == "same" else i["boundary"]
                if b:
                    lines.append(dict(by[i["id"]], baseline=pj.reading_baseline(i["baseline"] if kind == "new" else i["old_baseline"]), boundary=b))
            if lines:
                src = work / f"{slug}-{rec['page']:04d}.{kind}.xml"
                src.write_text(pj.to_alto(dict(page, lines=lines, image=dict(page["image"], file=str(img)))), encoding="utf-8")
                pairs.append((rec, kind, src, src.with_suffix(".out.xml")))
    if not pairs:
        return
    for k in range(0, len(pairs), 60):
        cmd = ["kraken", "-r", "-d", "cpu", "--threads", "4", "-f", "alto", "-a"]
        for _, _, src, out in pairs[k:k + 60]:
            cmd += ["-i", str(src), str(out)]
        proc = subprocess.run(cmd + ["ocr", "-m", str(weights), "--base-dir", "R"], capture_output=True, text=True)
        if proc.returncode != 0:
            print("READ failed", slug, proc.stderr[-800:].replace("\n", " | "))
    for rec, kind, _, out in pairs:
        if out.exists():
            got = pj.kraken_words_by_line_id(out.read_text(encoding="utf-8"))
            for i in rec["items"]:
                ws = got.get(i["id"])
                if ws is not None:
                    conf = [w["confidence"] for w in ws if w.get("confidence") is not None]
                    i.setdefault("read", {})[kind] = {"text": " ".join(w["text"] for w in ws), "conf": round(sum(conf) / len(conf), 3) if conf else None}


def scan(k: int, n: int) -> None:
    t0 = time.time()
    slugs = sorted(Path(p).name for p in names("manuscripts"))[k::n]
    fetch_all(["models/registry.json"])
    reg = load_json(ROOT / "models/registry.json")
    for layer, r in reg.items():
        if isinstance(r, dict) and r.get("active") and layer != segtrain.SEG_LAYER:
            fetch_all([p for p in names(f"models/{layer}/{r['active']}") if Path(p).name.startswith("best_")])
    work = Path("work")
    work.mkdir(exist_ok=True)
    OUT.mkdir(exist_ok=True)
    result = []
    for slug in slugs:
        try:
            fetch(f"manuscripts/{slug}/manuscript.json")
        except (FileNotFoundError, modal.exception.NotFoundError):  # not a manuscript
            continue
        m = load_json(ROOT / f"manuscripts/{slug}/manuscript.json")
        pages = sorted(p for p in names(f"manuscripts/{slug}/pages") if Path(p).suffix == ".json" and Path(p).stem.isdigit() and len(Path(p).stem) == 4)
        fetch_all(pages)
        jobs, scans = [], []
        for p in pages:
            page = load_json(ROOT / p)
            if isinstance(page, dict) and page.get("lines"):
                jobs.append((slug, int(Path(p).stem)))
                scans.append(f"manuscripts/{slug}/pages/{page['image']['file']}")
        fetch_all(scans)
        with ProcessPoolExecutor(4) as pool:
            recs = list(pool.map(one_page, jobs))
        weights, version = shared.fallback(ROOT / "models", m, Path("none"), "none")
        if m.get("active_model"):
            fetch_all([p for p in names(f"manuscripts/{slug}/models/{m['active_model']}") if Path(p).name.startswith("best_")])
            weights, name = active_model_path(ROOT / f"manuscripts/{slug}", m, weights)
            version = name if name != "base" else version
        if weights.exists():
            read_all(recs, slug, weights, work)
        tests = (m.get("split") or {}).get("test") or []
        result.append({"slug": slug, "name": m.get("name"), "writer": m.get("writer"), "permission": m.get("training_permission"),
                       "model": version, "test": tests, "pages": recs})
        ce = {"old": 0, "same": 0, "new": 0}
        cn = better = worse = equal = 0
        for r in recs:
            for i in r["items"]:
                rd = i.get("read") or {}
                if i["status"] == "approved" and i["text"].strip() and set(rd) == set(ce):
                    ref = normalize(i["text"])
                    e = {x: edit_distance(normalize(rd[x]["text"]), ref) for x in ce}
                    cn += len(ref)
                    for x in ce:
                        ce[x] += e[x]
                    better, worse, equal = better + (e["new"] < e["old"]), worse + (e["new"] > e["old"]), equal + (e["new"] == e["old"])
        print("SCAN " + json.dumps({"slug": slug, "pages": len(recs), "lines": sum(r["lines"] for r in recs),
                                    "proposed_lines": sum(len(r["items"]) for r in recs), "errors": sum("error" in r for r in recs),
                                    "model": version, "approved_chars": cn, "letters_wrong": ce, "better": better, "worse": worse, "equal": equal,
                                    "seconds": round(time.time() - t0)}), flush=True)
        for s in scans:  # disk
            (ROOT / s).unlink(missing_ok=True)
    (OUT / f"result-{k}.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=("test", "scan"))
    ap.add_argument("nums", nargs="*", type=int)
    ap.add_argument("--old")
    a = ap.parse_args()
    if a.what == "test":
        test(a.old)
    else:
        scan(*a.nums)
