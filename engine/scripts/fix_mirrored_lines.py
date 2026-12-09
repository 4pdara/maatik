"""One-off repair (09.12.2026): lines whose baseline was saved right to left (the four-corner
frame did that until today) were read mirrored, as nothing or as nonsense. Each such line is
read again through the deployed engine (reread_line, with its own outline), which now writes
the baseline left to right. Text a person typed or approved is kept (pagejson.apply_reread);
only the engine's reading changes. Prints numbers and ids only, never text or images."""

import json
import time
from pathlib import Path

import modal

DATA = Path("/data")
app = modal.App("maatik-fix-mirrored-lines")
volume = modal.Volume.from_name("maatik-data")


@app.function(image=modal.Image.debian_slim(python_version="3.12"), volumes={DATA.as_posix(): volume},
              cpu=0.25, memory=512, timeout=1800)
def fix() -> dict:
    reread = modal.Function.from_name("maatik-engine", "reread_line")
    volume.reload()
    done = []
    for d in sorted((DATA / "manuscripts").iterdir()):
        for p in sorted((d / "pages").glob("*.json")) if (d / "pages").is_dir() else []:
            page = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(page, dict):
                continue
            bad = [l["id"] for l in page.get("lines", []) if isinstance(l, dict)
                   and len(l.get("baseline") or []) >= 2 and l["baseline"][0][0] > l["baseline"][-1][0]
                   and len(l.get("boundary") or []) >= 3]
            for line_id in bad:
                for attempt in range(3):
                    volume.reload()
                    cur = json.loads(p.read_text(encoding="utf-8"))
                    line = next((l for l in cur["lines"] if l["id"] == line_id), None)
                    if line is None:
                        break
                    before = len((line.get("engine_text") or "").replace(" ", ""))
                    r = reread.remote(d.name, int(p.stem), line_id, {"polygon": line["boundary"]}, cur["revision"],
                                      "claude-session")
                    if r.get("status") == "conflict":
                        time.sleep(2)
                        continue
                    new = r["line"]
                    done.append({"slug": d.name, "page": int(p.stem), "line": line_id[-6:], "status": new.get("status"),
                                 "text_chars": len((new.get("text") or "").replace(" ", "")),
                                 "engine_chars_before": before,
                                 "engine_chars_after": len((new.get("engine_text") or "").replace(" ", "")),
                                 "baseline_ltr_now": new["baseline"][0][0] <= new["baseline"][-1][0]})
                    break
    return {"fixed": done}


@app.local_entrypoint()
def main():
    print("FIXED " + json.dumps(fix.remote(), ensure_ascii=False))
