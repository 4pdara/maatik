"""Training permissions of all manuscripts (CLAUDE.md rule 4): list them, or set the ones in a plan.

A plan (engine/scripts/training_permission_plans/NAME.json) is what the owner answered:
    {"by": "...", "at": "2026-12-24", "said": "...", "set": {"SLUG": {"from": "none", "to": "public"}}}
Only a manuscript whose value now is still "from" is changed, so a choice made on the site since
is never overwritten. The files' earlier values are kept in /data/backups/training-permission-*.json.
Prints names, settings and counts only, never page text.
    modal run engine/scripts/training_permission.py [--plan NAME] [--write]"""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import modal

DATA = Path("/data")
app = modal.App("maatik-training-permission")
image = (modal.Image.debian_slim(python_version="3.12").uv_pip_install("rapidfuzz==3.14.6")
         .add_local_python_source("maatik_engine"))
volume = modal.Volume.from_name("maatik-data")


def survey() -> dict:
    """Every manuscript with its permission, and what the general model may learn from."""
    from maatik_engine import shared
    from maatik_engine.calibrate import load_json, page_numbers
    from maatik_engine.pagejson import training_page

    root = DATA / "manuscripts"
    mss = {d.name: load_json(d / "manuscript.json", {}) or {} for d in sorted(root.iterdir())
           if d.is_dir() and (d / "manuscript.json").exists()}
    may = set(shared.eligible(mss, "general"))
    # The Volume is slow per file, not per byte: the pages are read side by side.
    numbers = {slug: page_numbers(root / slug) for slug in mss}
    todo = [(slug, n) for slug in mss for n in numbers[slug]]

    def count(at: tuple[str, int]) -> int:
        page = load_json(root / at[0] / "pages" / f"{at[1]:04d}.json") or {}
        return len(training_page(page)["lines"]) if page else 0

    with ThreadPoolExecutor(24) as pool:
        approved = dict(zip(todo, pool.map(count, todo)))
    rows = []
    for slug, m in mss.items():
        test = set((m.get("split") or {}).get("test", []))
        held = sum(approved[slug, n] for n in numbers[slug] if n in test)
        train = sum(approved[slug, n] for n in numbers[slug] if n not in test)
        rows.append({"slug": slug, "name": m.get("name"), "created_at": m.get("created_at"),
                     "permission": m.get("training_permission"), "script": m.get("script_type"),
                     "writer": m.get("writer"), "source": m.get("source"), "same_as": m.get("same_as"),
                     "pages": len(numbers[slug]), "approved_train": train, "approved_test": held,
                     "general_may_learn": slug in may and not slug.startswith("synthetic-")})
    return {"rows": rows, "general": {
        "manuscripts": sum(r["general_may_learn"] for r in rows),
        "with_lines": sum(r["general_may_learn"] and r["approved_train"] > 0 for r in rows),
        "lines": sum(r["approved_train"] for r in rows if r["general_may_learn"])}}


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=0.25, memory=512, timeout=600)
def run(plan: dict | None, write: bool) -> dict:
    from maatik_engine import shared

    volume.reload()
    out = {"before": survey(), "changed": [], "skipped": []}
    if not plan:
        return out
    now = datetime.now(timezone.utc)
    todo, old = [], {}
    for slug, step in plan["set"].items():
        if step["to"] not in shared.PERMISSIONS:
            raise ValueError(f"{slug}: {step['to']}")
        path = DATA / "manuscripts" / slug / "manuscript.json"
        m = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
        value = (m or {}).get("training_permission") or "none"
        if m is None or value != step["from"]:
            out["skipped"].append([slug, "no manuscript" if m is None else value])
            continue
        old[slug] = {k: m.get(k) for k in ("training_permission", "training_permission_set")}
        todo.append((slug, path, step["to"]))
    out["changed"] = [[slug, to] for slug, _, to in todo]
    if write and todo:
        backup = DATA / "backups" / f"training-permission-{now:%Y%m%dT%H%M%SZ}.json"
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup.write_text(json.dumps(old, ensure_ascii=False, indent=1), encoding="utf-8")
        out["backup"] = str(backup)
        for slug, path, to in todo:
            m = json.loads(path.read_text(encoding="utf-8"))
            m["training_permission"] = to
            m["training_permission_set"] = {"by": plan["by"], "at": now.isoformat(timespec="seconds"),
                                            "said": plan.get("said")}
            path.write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding="utf-8")
        volume.commit()
        volume.reload()
        out["after"] = survey()
    return out


@app.local_entrypoint()
def main(plan: str = "", write: bool = False):
    got = json.loads((Path(__file__).parent / "training_permission_plans" / f"{plan}.json").read_text(encoding="utf-8")) if plan else None
    out = run.remote(got, write)
    for r in (out.get("after") or out["before"])["rows"]:
        print("MS " + json.dumps(r, ensure_ascii=False))
    print("GENERAL before " + json.dumps(out["before"]["general"]))
    if "after" in out:
        print("GENERAL after " + json.dumps(out["after"]["general"]))
    print("PLAN " + json.dumps({k: out.get(k) for k in ("changed", "skipped", "backup")}, ensure_ascii=False))
