"""A line finder (Kraken baseline segmentation model) of our own, trained from the pages a
person marked "the lines on this page are found right" (page["layout_checked"]).

- seg_alto(): a page as ALTO for `ketos segtrain`: only the lines (no regions), without
  specks and stray marks (region "decoration"), so the model learns not to find those.
- line_scores(): how well the lines a model found match the lines the person fixed, line by
  line: right, end cut, merged with another line, split in pieces, missing; plus lines found
  where there is no line. This is what the proofreader feels, so models are compared on it.
- pages_for_training(): the marked pages that may teach a shared model (rule 4), split into
  training and measurement: the test pages of every manuscript (rule 6) and every marked
  page of the manuscripts set aside (holdout) are measured, never trained on.
- segment_page() / train(): run Kraken, and train + measure + keep only if better (rule 5).
"""

from __future__ import annotations

import json
import statistics
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

from .shared import ALLOWED as _ALLOWED

ALTO_NS = "http://www.loc.gov/standards/alto/ns-v4#"
SEG_LAYER = "segmentation"


def _flat(pts) -> str:
    return " ".join(f"{int(x)} {int(y)}" for x, y in pts)


def seg_alto(page: dict, image_file: str, height: int | None = None) -> str:
    """ALTO 4 with the page's text lines only: baseline and outline, no text, no regions
    (the block has no coordinates, so Kraken trains no region from it)."""
    ET.register_namespace("", ALTO_NS)
    n = lambda t: f"{{{ALTO_NS}}}{t}"
    alto = ET.Element(n("alto"))
    desc = ET.SubElement(alto, n("Description"))
    ET.SubElement(desc, n("MeasurementUnit")).text = "pixel"
    src = ET.SubElement(desc, n("sourceImageInformation"))
    ET.SubElement(src, n("fileName")).text = image_file
    W, H = page["image"]["width"], height or page["image"]["height"]
    layout = ET.SubElement(alto, n("Layout"))
    pg = ET.SubElement(layout, n("Page"), ID="page", WIDTH=str(W), HEIGHT=str(H), PHYSICAL_IMG_NR="1")
    ps = ET.SubElement(pg, n("PrintSpace"), HPOS="0", VPOS="0", WIDTH=str(W), HEIGHT=str(H))
    block = ET.SubElement(ps, n("TextBlock"), ID="block_lines")
    for l in training_lines(page):
        xs = [p[0] for p in l["boundary"]]
        ys = [p[1] for p in l["boundary"]]
        tl = ET.SubElement(block, n("TextLine"), ID=l["id"], HPOS=str(min(xs)), VPOS=str(min(ys)),
                           WIDTH=str(max(xs) - min(xs)), HEIGHT=str(max(ys) - min(ys)),
                           BASELINE=_flat(l["baseline"]))
        shape = ET.SubElement(tl, n("Shape"))
        ET.SubElement(shape, n("Polygon"), POINTS=_flat(l["boundary"]))
    return ET.tostring(alto, encoding="unicode", xml_declaration=False)


def training_lines(page: dict) -> list[dict]:
    """The lines a line finder should find: every line with a baseline and an outline, except
    specks and stray marks."""
    return [l for l in page.get("lines", []) if l.get("region") != "decoration"
            and len(l.get("baseline") or []) >= 2 and len(l.get("boundary") or []) >= 3]


# --- comparing found lines with the fixed ones ---------------------------------------------

def _y_at(pts: list, x: float) -> float:
    pts = sorted(pts, key=lambda p: p[0])
    if x <= pts[0][0]:
        return pts[0][1]
    if x >= pts[-1][0]:
        return pts[-1][1]
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        if ax <= x <= bx:
            return ay if bx == ax else ay + (by - ay) * (x - ax) / (bx - ax)
    return pts[-1][1]


def _span(pts: list) -> tuple[float, float]:
    xs = [p[0] for p in pts]
    return min(xs), max(xs)


def _overlap(t: list, p: list, tol: float, step: float = 4.0) -> float:
    """Length (in x) where the two baselines run side by side, within tol of each other."""
    a, b = _span(t)
    c, d = _span(p)
    lo, hi = max(a, c), min(b, d)
    if hi <= lo:
        return 0.0
    n = max(1, int((hi - lo) / step))
    xs = [lo + (hi - lo) * (i + 0.5) / n for i in range(n)]
    near = sum(abs(_y_at(t, x) - _y_at(p, x)) < tol for x in xs)
    return (hi - lo) * near / n


def _tolerance(true_lines: list[dict]) -> float:
    """How far (in y) two baselines may be and still be the same line: under half a line's
    height, and under 0.4 of the spacing between the lines (on dense pages the outlines are
    taller than the spacing, and a line found between two rows would count as both)."""
    T = [l for l in true_lines if len(l.get("baseline") or []) >= 2]
    hs = sorted(max(p[1] for p in l["boundary"]) - min(p[1] for p in l["boundary"])
                for l in T if len(l.get("boundary") or []) >= 3)
    tol = 0.45 * (hs[len(hs) // 2] if hs else 60)
    ys = [sum(p[1] for p in l["baseline"]) / len(l["baseline"]) for l in T]
    spans = [_span(l["baseline"]) for l in T]
    gaps = []
    for i in range(len(T)):
        best = None
        for k in range(len(T)):
            if k == i:
                continue
            lo, hi = max(spans[i][0], spans[k][0]), min(spans[i][1], spans[k][1])
            shorter = min(spans[i][1] - spans[i][0], spans[k][1] - spans[k][0]) or 1
            if hi - lo >= 0.3 * shorter:
                d = abs(ys[i] - ys[k])
                if d > 0 and (best is None or d < best):
                    best = d
        if best is not None:
            gaps.append(best)
    if gaps:
        gaps.sort()
        tol = min(tol, 0.4 * gaps[len(gaps) // 2])
    return tol


def line_scores(true_lines: list[dict], found: list[dict]) -> dict:
    """Each fixed line (true_lines) gets one verdict, the first that holds:
    missing (no found line covers 30% of it), merged (the found line that covers it also
    covers 30% of another fixed line: two lines or two columns read as one), split (two
    found lines cover 20% of it or more each), cut (the best found line covers under 95% of
    it: an end left out), right. Found lines that cover no fixed line (30% of their own
    length) are "extra" (a line where there is none, e.g. a speck)."""
    T = [l["baseline"] for l in true_lines if len(l.get("baseline") or []) >= 2]
    P = [l["baseline"] for l in found if len(l.get("baseline") or []) >= 2]
    tol = _tolerance(true_lines)
    out = {"lines": len(T), "right": 0, "cut": 0, "merged": 0, "split": 0, "missing": 0,
           "found": len(P), "extra": 0, "coverage": []}
    if not T:
        return out
    ov = [[_overlap(t, p, tol) for p in P] for t in T]
    tlen = [max(_span(t)[1] - _span(t)[0], 1.0) for t in T]
    for i, t in enumerate(T):
        if not P:
            out["missing"] += 1
            out["coverage"].append(0.0)
            continue
        j = max(range(len(P)), key=lambda k: ov[i][k])
        cov = ov[i][j] / tlen[i]
        out["coverage"].append(round(min(cov, 1.0), 3))
        if cov < 0.3:
            out["missing"] += 1
        elif any(k != i and ov[k][j] >= 0.3 * tlen[k] for k in range(len(T))):
            out["merged"] += 1
        elif sum(ov[i][k] >= 0.2 * tlen[i] for k in range(len(P))) >= 2:
            out["split"] += 1
        elif cov < 0.95:
            out["cut"] += 1
        else:
            out["right"] += 1
    for k, p in enumerate(P):
        plen = max(_span(p)[1] - _span(p)[0], 1.0)
        if all(ov[i][k] < 0.3 * plen for i in range(len(T))):
            out["extra"] += 1
    return out


def merge_kinds(true_lines: list[dict], found: list[dict]) -> dict:
    """What the merged lines are: for each pair of fixed lines that one found line covers,
    "same_row" (side by side: two columns, or a line cut by a window and found whole) or
    "stacked" (one above the other), and of the stacked, "with_short" when one of the two is
    under 40% of the other's length (a word or two between the lines, an addition)."""
    T = [l for l in true_lines if len(l.get("baseline") or []) >= 2]
    P = [l["baseline"] for l in found if len(l.get("baseline") or []) >= 2]
    hs = sorted(max(p[1] for p in l["boundary"]) - min(p[1] for p in l["boundary"])
                for l in T if len(l.get("boundary") or []) >= 3)
    th = hs[len(hs) // 2] if hs else 60
    tol = _tolerance(T)
    tlen = [max(_span(l["baseline"])[1] - _span(l["baseline"])[0], 1.0) for l in T]
    ov = [[_overlap(l["baseline"], p, tol) for p in P] for l in T]
    ymean = [sum(p[1] for p in l["baseline"]) / len(l["baseline"]) for l in T]
    out = {"same_row": 0, "stacked": 0, "with_short": 0}
    seen = set()
    for j in range(len(P)):
        covered = [i for i in range(len(T)) if ov[i][j] >= 0.3 * tlen[i]]
        for a in range(len(covered)):
            for b in range(a + 1, len(covered)):
                i, k = covered[a], covered[b]
                if (i, k) in seen:
                    continue
                seen.add((i, k))
                if abs(ymean[i] - ymean[k]) < 0.5 * th:
                    out["same_row"] += 1
                else:
                    out["stacked"] += 1
                    if min(tlen[i], tlen[k]) < 0.4 * max(tlen[i], tlen[k]):
                        out["with_short"] += 1
    return out


def add_scores(rows: list[dict]) -> dict:
    keys = ("lines", "right", "cut", "merged", "split", "missing", "found", "extra")
    tot = {k: sum(r[k] for r in rows) for k in keys}
    cov = [c for r in rows for c in r["coverage"]]
    tot["pages"] = len(rows)
    tot["right_share"] = round(tot["right"] / tot["lines"], 4) if tot["lines"] else None
    tot["coverage_mean"] = round(statistics.mean(cov), 4) if cov else None
    return tot


# --- which pages ---------------------------------------------------------------------------



def pages_for_training(ms_root: Path, holdout: list[str]) -> tuple[list[tuple], list[tuple]]:
    """(train, test): (slug, page number) of the marked pages of the manuscripts that may teach
    a shared model. Test: the manuscript's test pages, and every marked page of the holdout."""
    train, test, skipped = [], [], []
    for d in sorted(ms_root.iterdir()):
        mf = d / "manuscript.json"
        if not mf.exists():
            continue
        m = json.loads(mf.read_text(encoding="utf-8"))
        if m.get("training_permission") not in _ALLOWED or m.get("same_as"):
            continue
        tests = set((m.get("split") or {}).get("test") or [])
        for p in sorted((d / "pages").glob("*.json")):
            page = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(page, dict) or not page.get("layout_checked") or not training_lines(page):
                continue
            n = int(p.stem)
            # A page marked right with a heap of specks no line reads (e.g. sideways writing in
            # the margin, Iggerot 2 page 13) would teach the line finder to skip writing.
            from .sideways import speck_areas

            if speck_areas(page):
                skipped.append((d.name, n))
                continue
            (test if d.name in holdout or n in tests else train).append((d.name, n))
    pages_for_training.skipped = skipped
    return train, test


# --- running Kraken ------------------------------------------------------------------------

def _prepared_image(img: Path, work: Path) -> tuple[Path, int | None]:
    """The image as the line finder sees it in recognition (strips padded below, as
    recognize._padded_for_lines), and the padded height (None when not padded)."""
    from PIL import Image

    from .recognize import _padded_for_lines

    work.mkdir(parents=True, exist_ok=True)
    out, strip = _padded_for_lines(img, work)
    if not strip:
        return img, None
    with Image.open(out) as im:
        return out, im.size[1]


def segment_page(img: Path, work: Path, model: Path | None, device: str = "cpu") -> list[dict]:
    """Lines Kraken finds on a page (baselines and outlines), with the default line finder or
    `model`, on the image prepared as in recognition."""
    from .pagejson import from_kraken_alto

    work.mkdir(parents=True, exist_ok=True)
    src, _ = _prepared_image(img, work)
    out = work / f"{img.stem}.seg.xml"
    cmd = ["kraken", "-d", device, "-a", "-i", str(src), str(out), "segment", "-bl", "-d", "horizontal-rl"]
    if model is not None:
        cmd += ["-i", str(model)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0 or not out.exists():
        raise RuntimeError(f"kraken segment failed (exit {proc.returncode}): {(proc.stderr or proc.stdout)[-1500:]}")
    # As in recognition: lines the engine itself marks as specks ("decoration") are not shown
    # as text, so they are not counted as found lines.
    lines = from_kraken_alto(out.read_text(encoding="utf-8"), img.name, "seg")["lines"]
    return [l for l in lines if l.get("region") != "decoration"]


def default_model() -> Path:
    from importlib import resources

    return Path(str(resources.files("kraken").joinpath("blla.mlmodel")))


def measure(ms_root: Path, pages: list[tuple], model: Path | None, work: Path, device: str) -> dict:
    rows, by_ms = [], {}
    for slug, n in pages:
        page = json.loads((ms_root / slug / "pages" / f"{n:04d}.json").read_text(encoding="utf-8"))
        img = ms_root / slug / "pages" / page["image"]["file"]
        found = segment_page(img, work / f"{slug}-{n}", model, device)
        s = line_scores(training_lines(page), found)
        rows.append(s)
        by_ms.setdefault(slug, []).append(s)
    return {"all": add_scores(rows), "by_manuscript": {k: add_scores(v) for k, v in by_ms.items()}}


def registry(models_root: Path) -> dict:
    f = models_root / "registry.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def active_model(models_root: Path) -> Path | None:
    """The line finder recognition uses: ours when one is active, else None (Kraken's default)."""
    v = registry(models_root).get(SEG_LAYER, {}).get("active")
    if not v:
        return None
    from .train import best_weights

    return best_weights(models_root / SEG_LAYER / v)


def train(ms_root: Path, models_root: Path, holdout: list[str], *, epochs: int = 50, min_epochs: int = 10,
          lag: int = 8, device: str = "cpu", threads: int = 4, workers: int = 2,
          started_by: str | None = None) -> dict:
    """Train a new version from the marked pages, measure it against the line finder in use
    on the pages set aside, and make it the one in use only if it finds more lines right."""
    t0 = time.monotonic()
    train_pages, test_pages = pages_for_training(ms_root, holdout)
    if len(train_pages) < 10:
        raise ValueError(f"רק {len(train_pages)} עמודים מסומנים לאימון; צריך לפחות 10")
    if not test_pages:
        raise ValueError("אין עמודים מסומנים למדידה (עמודי בדיקה או כתבי יד בצד)")
    versions = [int(p.name[1:]) for p in (models_root / SEG_LAYER).glob("v*") if p.name[1:].isdigit()]
    version = f"v{max(versions, default=0) + 1}"
    out = models_root / SEG_LAYER / version
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f"{out} is not empty; a model is never overwritten")
    out.mkdir(parents=True, exist_ok=True)
    current = active_model(models_root)
    start = current or default_model()
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        files = []
        for slug, n in train_pages:
            page = json.loads((ms_root / slug / "pages" / f"{n:04d}.json").read_text(encoding="utf-8"))
            img, padded_h = _prepared_image(ms_root / slug / "pages" / page["image"]["file"], tmp / f"img-{slug}-{n}")
            dest = tmp / f"{slug}-{n:04d}.xml"
            dest.write_text(seg_alto(page, str(img), padded_h), encoding="utf-8")
            files.append(dest)
        # Validation (which picks the best epoch): every sixth training page.
        val = files[3::6]
        fit = [f for f in files if f not in val]
        (out / "eval_files.txt").write_text("\n".join(map(str, val)) + "\n", encoding="utf-8")
        # No "-bl": in kraken 7.2 it reaches the model as the string "False" and setup fails
        # (KeyError: 'False', blla.py:599, reproduced 09.12.2026). Without it the baseline
        # location stays the model's own (blla: baseline), as wanted.
        cmd = ["ketos", "-d", device, "--threads", str(threads), "--workers", str(workers),
               "segtrain", "-f", "alto", "-i", str(start), "--resize", "union",
               "-q", "early", "--min-epochs", str(min_epochs), "--lag", str(lag), "-N", str(epochs),
               "--augment", "-o", str(out), "-e", str(out / "eval_files.txt"), *map(str, fit)]
        t1 = time.monotonic()
        proc = subprocess.run(cmd, capture_output=True, text=True)
        train_seconds = round(time.monotonic() - t1, 1)
        (out / "ketos.log").write_text(((proc.stdout or "") + "\n" + (proc.stderr or ""))[-8000:], encoding="utf-8")
        for ckpt in out.glob("*.ckpt"):
            ckpt.unlink()
        from .train import best_weights

        weights = best_weights(out)
        before = measure(ms_root, test_pages, current, tmp / "before", device)
        after = measure(ms_root, test_pages, weights, tmp / "after", device) if weights else None
    better = bool(after and after["all"]["right"] > before["all"]["right"]
                  and after["all"]["extra"] <= before["all"]["extra"] + max(2, before["all"]["lines"] // 50))
    metrics = {
        "layer": SEG_LAYER, "version": version, "trained_from": f"{SEG_LAYER}:{registry(models_root).get(SEG_LAYER, {}).get('active')}" if current else "kraken:blla",
        "created_at": datetime.now(timezone.utc).isoformat(), "started_by": started_by,
        "holdout": holdout, "skipped_pages_ink_outside_lines": getattr(pages_for_training, "skipped", []),
        "train_pages": len(fit), "val_pages": len(val), "test_pages": len(test_pages),
        "train_lines": None, "exit_code": proc.returncode, "weights": weights.name if weights else None,
        "train_seconds": train_seconds, "before": before, "after": after, "promoted": better,
        "settings": {"epochs": epochs, "min_epochs": min_epochs, "lag": lag, "augment": True, "device": device},
        "seconds": round(time.monotonic() - t0, 1),
    }
    if proc.returncode != 0 or not weights:
        metrics["log_tail"] = ((proc.stdout or "") + (proc.stderr or ""))[-2000:]
    (out / "metrics.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=1), encoding="utf-8")
    if better:
        reg = registry(models_root)
        reg[SEG_LAYER] = {"active": version, "since": metrics["created_at"]}
        (models_root / "registry.json").write_text(json.dumps(reg, ensure_ascii=False, indent=1), encoding="utf-8")
    return metrics
