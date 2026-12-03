"""Read-only check: stored lines whose outline or baseline the save check refuses
(pagejson.check_line: points must be whole numbers inside the image). Such a line makes every
save of its page fail. Runs inside Modal (`modal run engine/scripts/check_geometry.py`); prints
numbers and ids only, never text or images. Logs the run in /data/checks/runs.jsonl."""

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import modal

DATA = Path("/data")
CPU, MEMORY_MIB = 0.25, 512
USD_PER_CORE_SEC, USD_PER_GIB_SEC = 0.0000131, 0.00000222
app = modal.App("maatik-check-geometry")
image = modal.Image.debian_slim(python_version="3.12").add_local_python_source("maatik_engine")
volume = modal.Volume.from_name("maatik-data")


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=CPU, memory=MEMORY_MIB, timeout=600)
def check() -> dict:
    from maatik_engine.pagejson import check_line

    t0 = time.time()
    volume.reload()
    bad = []
    for ms in sorted((DATA / "manuscripts").iterdir()):
        for f in sorted((ms / "pages").glob("[0-9][0-9][0-9][0-9].json")) if (ms / "pages").is_dir() else []:
            page = json.loads(f.read_text(encoding="utf-8"))
            W, H = page["image"]["width"], page["image"]["height"]
            for l in page["lines"]:
                problem = check_line(l, W, H)
                if not problem:
                    continue
                key = "boundary" if "boundary" in problem else "baseline" if "baseline" in problem else None
                pts = l.get(key) or [] if key else []
                odd = [p for p in pts if not (isinstance(p, list) and len(p) == 2 and all(isinstance(v, int) for v in p)
                                              and 0 <= p[0] <= W and 0 <= p[1] <= H)]
                bad.append({"ms": ms.name, "page": int(f.stem), "line": l.get("id"), "problem": problem,
                            "source": l.get("source"), "derived": bool(l.get("derived_from")), "region": l.get("region"),
                            "points": len(pts), "odd_points": odd[:5], "types": sorted({type(v).__name__ for p in odd for v in (p if isinstance(p, list) else [p])}),
                            "W": W, "H": H, "revision": page.get("revision"), "imported_rev": (page.get("imported") or {}).get("revision")})
    secs = time.time() - t0
    usd = round(secs * (CPU * USD_PER_CORE_SEC + MEMORY_MIB / 1024 * USD_PER_GIB_SEC), 6)
    runs = DATA / "checks" / "runs.jsonl"
    runs.parent.mkdir(parents=True, exist_ok=True)
    with runs.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"kind": "check_geometry", "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                             "seconds": round(secs, 1), "usd_estimate": usd}) + "\n")
    volume.commit()
    return {"bad": bad, "seconds": round(secs, 1), "usd_estimate": usd}


@app.local_entrypoint()
def main():
    print("GEOMETRY " + json.dumps(check.remote(), ensure_ascii=False))
