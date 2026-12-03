"""Guard before every engine deploy (deploy-engine.yml runs it): would the engine's own rules,
as they are in this commit, mark as "decoration / not text" a line that a person approved as
text? Runs pagejson.mark_not_text on a copy of every page in the Volume, as if the page had
just been read (every line the engine found back in "main", with what the engine read), and
looks at the approved lines. Read-only on the pages; prints numbers and line ids only, never
text or images. Logs the run (duration, estimated cost) in /data/checks/runs.jsonl.

Fails (exit 1) on an approved text line that is marked and is not in approved_known.json.
Not a failure: a line the person set as page furniture (folio, catchword), which is not
delivered in the transcription anyway. Usage:
    modal run engine/scripts/check_approved.py"""

import json
import sys
import time
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

import modal

DATA = Path("/data")
CPU, MEMORY_MIB = 0.25, 512
# The same rates as engine/modal_app.py (USD_PER_CORE_SEC, USD_PER_GIB_SEC).
USD_PER_CORE_SEC, USD_PER_GIB_SEC = 0.0000131, 0.00000222
KNOWN = Path(__file__).with_name("approved_known.json")

app = modal.App("maatik-check-approved")
image = modal.Image.debian_slim(python_version="3.12").add_local_python_source("maatik_engine")
volume = modal.Volume.from_name("maatik-data")


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=CPU, memory=MEMORY_MIB, timeout=600)
def check() -> dict:
    from maatik_engine.pagejson import FURNITURE, mark_not_text

    t0 = time.time()
    volume.reload()
    per_ms, marked = {}, []
    for ms in sorted((DATA / "manuscripts").iterdir()):
        pages = ms / "pages"
        if not pages.is_dir():
            continue
        row = {"pages": 0, "approved_engine_lines": 0, "marked_text": 0, "marked_furniture": 0}
        for f in sorted(pages.glob("[0-9][0-9][0-9][0-9].json")):
            page = json.loads(f.read_text(encoding="utf-8"))
            row["pages"] += 1
            # As the engine would have it just after reading: only the lines it found, all "main".
            found = [l for l in deepcopy(page["lines"]) if l.get("source") == "engine"]
            was = {l["id"]: l.get("region") for l in found}
            for l in found:
                l["region"] = "main"
            mark_not_text(found, float(page["image"]["width"]))
            for l in found:
                # Ornaments and signatures are not running text: the stray rule may mark them.
                if l.get("status") != "approved" or was[l["id"]] in ("decoration", "signature"):
                    continue
                row["approved_engine_lines"] += 1
                if l["region"] != "decoration":
                    continue
                pts = l.get("boundary") or l.get("baseline") or []
                w = (max(p[0] for p in pts) - min(p[0] for p in pts)) / page["image"]["width"] if pts else 0
                item = {"key": f"{ms.name}/{int(f.stem)}/{l['id']}", "order": l.get("order"),
                        "region": was[l["id"]], "width%": round(100 * w, 1),
                        "engine_letters": len((l.get("engine_text") or "").replace(" ", "")),
                        "approved_letters": len((l.get("text") or "").replace(" ", ""))}
                if was[l["id"]] in FURNITURE:
                    row["marked_furniture"] += 1
                    item["furniture"] = True
                else:
                    row["marked_text"] += 1
                marked.append(item)
        per_ms[ms.name] = row
    secs = time.time() - t0
    usd = round(secs * (CPU * USD_PER_CORE_SEC + MEMORY_MIB / 1024 * USD_PER_GIB_SEC), 6)
    runs = DATA / "checks" / "runs.jsonl"
    runs.parent.mkdir(parents=True, exist_ok=True)
    with runs.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"kind": "check_approved", "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                             "seconds": round(secs, 1), "usd_estimate": usd, "cpu": CPU, "memory_mib": MEMORY_MIB}) + "\n")
    volume.commit()
    return {"manuscripts": per_ms, "marked": marked, "seconds": round(secs, 1), "usd_estimate": usd}


@app.local_entrypoint()
def main():
    known = {k["key"]: k for k in json.loads(KNOWN.read_text(encoding="utf-8"))["known"]}
    r = check.remote()
    total = sum(m["approved_engine_lines"] for m in r["manuscripts"].values())
    for slug, m in r["manuscripts"].items():
        print("MS " + json.dumps({"slug": slug, **m}))
    new = [m for m in r["marked"] if not m.get("furniture") and m["key"] not in known]
    for m in r["marked"]:
        tag = "FURNITURE" if m.get("furniture") else ("KNOWN" if m["key"] in known else "NEW")
        print(f"{tag} " + json.dumps(m))
    gone = sorted(set(known) - {m["key"] for m in r["marked"]})
    print("SUMMARY " + json.dumps({"approved_lines_checked": total, "marked_text": sum(1 for m in r["marked"] if not m.get("furniture")),
                                   "new": len(new), "known_no_longer_marked": gone,
                                   "seconds": r["seconds"], "usd_estimate": r["usd_estimate"]}))
    if new:
        print(f"FAILED: the engine's rules would hide {len(new)} approved text line(s) as 'not text'. "
              "Fix the rule, or, if the line really is not text, add it to engine/scripts/approved_known.json with a reason.")
        sys.exit(1)
    print("OK")
