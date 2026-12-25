"""One line whose stored baseline is wrong: the page as stored, and how the line reads with a
corrected baseline, before anything is saved (the owner, 24.12.2026: "I'll show you both readings
before it is saved"). Runs on the GitHub runner itself, not on Modal: files are only downloaded
from the Volume, so it costs nothing and writes nothing there.

    try_line_fix.py page            the page's JSON and its scan, printed as base64
    try_line_fix.py read            each line of the plan read in its stored outline ("old"), cut
                                    again around the stored baseline ("same") and around the
                                    corrected one ("new"), as reread_line of modal_app.py would
    try_line_fix.py save            only after the owner's yes to the readings: the deployed
                                    reread_cut_lines saves both (a Modal machine, under a cent).
                                    Stops when the page moved from the plan's revision, or when a
                                    line was typed in or approved; then checks that nothing else
                                    on the page changed

The plan is engine/scripts/try_line_fix.json: {"slug", "page", "revision", "save", "lines": {id: baseline}}.
"""

import base64
import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path

import modal

PLAN = json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf-8"))
ROOT = Path("vol")
vol = modal.Volume.from_name("maatik-data")


def fetch(path: str) -> Path:
    dest = ROOT / path
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"".join(vol.read_file(path)))
    return dest


def fetch_best(folder: str) -> None:
    for e in vol.listdir(folder):
        if Path(e.path).name.startswith("best_"):
            fetch(e.path)


def the_page() -> tuple[dict, Path]:
    d = f"manuscripts/{PLAN['slug']}/pages"
    page = json.loads(fetch(f"{d}/{PLAN['page']:04d}.json").read_text(encoding="utf-8"))
    return page, fetch(f"{d}/{page['image']['file']}")


def show_page() -> None:
    page, img = the_page()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in {"page.json": json.dumps(page, ensure_ascii=False).encode(), "scan" + img.suffix: img.read_bytes()}.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    blob = base64.b64encode(buf.getvalue()).decode()
    print("EXPORT-START")
    for k in range(0, len(blob), 4000):
        print(blob[k:k + 4000])
    print("EXPORT-END")


def read_lines() -> None:
    from maatik_engine import pagejson as pj
    from maatik_engine import segtrain, shared
    from maatik_engine.calibrate import active_model_path, load_json
    from maatik_engine.recognize import outlines_from_baselines

    page, img = the_page()
    slug, plan = PLAN["slug"], PLAN["lines"]
    m = load_json(fetch(f"manuscripts/{slug}/manuscript.json"))
    reg = load_json(fetch("models/registry.json"))
    for layer, r in reg.items():
        if isinstance(r, dict) and r.get("active") and layer != segtrain.SEG_LAYER:
            fetch_best(f"models/{layer}/{r['active']}")
    weights, version = shared.fallback(ROOT / "models", m, Path("none"), "none")
    if m.get("active_model"):
        fetch_best(f"manuscripts/{slug}/models/{m['active_model']}")
        weights, name = active_model_path(ROOT / f"manuscripts/{slug}", m, weights)
        version = name if name != "base" else version
    W, H = page["image"]["width"], page["image"]["height"]
    by = {l["id"]: l for l in page["lines"]}
    others = [l["baseline"] for l in page["lines"] if l["id"] not in plan and len(l.get("baseline") or []) >= 2]
    ids = list(plan)
    sets = {"old": {i: (by[i]["baseline"], by[i]["boundary"]) for i in ids}}
    for kind, bls in (("same", {i: by[i]["baseline"] for i in ids}), ("new", plan)):
        bl = [pj.reading_baseline(bls[i]) for i in ids]
        outs = outlines_from_baselines(img, bl, others)
        sets[kind] = {i: (b, pj.clamp_points(o, W, H)) for i, b, o in zip(ids, bl, outs) if o}
    cmd = ["kraken", "-r", "-d", "cpu", "--threads", "4", "-f", "alto", "-a"]
    for kind, got in sets.items():
        lines = [dict(by[i], baseline=pj.reading_baseline(b), boundary=o) for i, (b, o) in got.items()]
        doc = dict(page, lines=lines, image=dict(page["image"], file=str(img.resolve())))
        Path(f"{kind}.xml").write_text(pj.to_alto(doc), encoding="utf-8")
        cmd += ["-i", f"{kind}.xml", f"{kind}.out.xml"]
    subprocess.run(cmd + ["ocr", "-m", str(weights), "--base-dir", "R"], check=True)
    for kind, got in sets.items():
        words = pj.kraken_words_by_line_id(Path(f"{kind}.out.xml").read_text(encoding="utf-8"))
        for i in ids:
            ws = words.get(i) or []
            conf = [w["confidence"] for w in ws if w.get("confidence") is not None]
            print("READ " + json.dumps({"line": i, "kind": kind, "text": " ".join(w["text"] for w in ws),
                                        "confidence": round(sum(conf) / len(conf), 3) if conf else None,
                                        "boundary": got[i][1] if i in got else None}, ensure_ascii=False))
    print("INFO " + json.dumps({"model": version, "revision": page["revision"],
                                "stored": {i: {k: by[i].get(k) for k in ("status", "text", "engine_text", "model_version")} for i in ids}},
                               ensure_ascii=False))


def save_lines() -> None:
    before, _ = the_page()
    plan = PLAN["lines"]
    if before["revision"] != PLAN["revision"]:
        raise SystemExit(f"the page is at revision {before['revision']}, not {PLAN['revision']}: nothing saved")
    by = {l["id"]: l for l in before["lines"]}
    for i in plan:
        if by[i].get("status") == "approved" or (by[i].get("text") or "") != (by[i].get("engine_text") or ""):
            raise SystemExit(f"{i} was typed in or approved: nothing saved")
    r = modal.Function.from_name("maatik-engine", "reread_cut_lines").remote(
        PLAN["slug"], PLAN["page"], [{"id": i, "baseline": b} for i, b in plan.items()], before["revision"], "try_line_fix")
    print("SAVED " + json.dumps({k: r.get(k) for k in ("status", "revision", "uncut")}))
    # Read back from the Volume.
    path = f"manuscripts/{PLAN['slug']}/pages/{PLAN['page']:04d}.json"
    after = json.loads(b"".join(vol.read_file(path)))
    now = {l["id"]: l for l in after["lines"]}
    others = {k: v for k, v in before.items() if k not in ("lines", "revision")} == {k: v for k, v in after.items() if k not in ("lines", "revision")}
    print("CHECK " + json.dumps({"revision": after["revision"], "same_order": [l["id"] for l in before["lines"]] == [l["id"] for l in after["lines"]],
                                 "changed": [i for i in by if by[i] != now.get(i)], "page_fields_same": others}))
    for i in plan:
        print("NOW " + json.dumps({"line": i, **{k: now[i].get(k) for k in ("status", "text", "engine_text", "model_version", "baseline", "boundary")}}, ensure_ascii=False))
    last = max((e.path for e in vol.listdir(f"manuscripts/{PLAN['slug']}/runs.d")), key=lambda q: Path(q).name)
    print("RUN " + b"".join(vol.read_file(last)).decode())


if __name__ == "__main__":
    {"page": show_page, "read": read_lines, "save": save_lines}[sys.argv[1]]()
